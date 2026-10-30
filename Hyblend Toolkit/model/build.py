"""Monta um .blockymodel numa Armature: um bone por nó (rest certa) e as malhas presas aos bones
(parent + modifier Armature + vertex group com peso 1: visual rígido, mas dá pra repintar os pesos).

Dois jeitos: Armature nova, ou anexar numa existente (attachment: roupa, cabelo, arma...). No anexo, a raiz do
arquivo e os nós com isPiece ancoram no bone de mesmo nome que já existe (como o plugin do Blockbench); os filhos
vão num bone "wrapper" "{arquivo}:{nó}" dentro dele.
Não mexe no texto de nada: avisos voltam como (nível, key, campos) pra quem chama traduzir.
"""

import contextlib
import json
import math
import os
import re
from dataclasses import dataclass, field

import bpy
from mathutils import Euler, Matrix, Vector

from . import geometry
from .props import (
    ARMATURE_MODEL_FORMAT_PROP,
    ATTACHMENTS_COLLECTION_PROP,
    BONE_DISPLAY_LENGTH,
    BONE_FOLLOWS_PROP,
    BONE_ORIGINAL_NAME_PROP,
    BONE_SHAPE_JSON_PROP,
    BONE_SHAPE_OFFSET_PROP,
    BONE_WRAPPER_PROP,
    RIG_LAYER_PROP,
    MAIN_COLLECTION_PROP,
    MODEL_FORMAT_CHARACTER,
    FOLLOW_CONSTRAINT,
    MODEL_FORMAT_PROP,
    armature_model_format,
    bone_file_name,
    follow_owner,
    normalize_model_format,
    store_import_rest,
)

# No objeto de malha: "{arquivo}:{nó}" de onde veio (reimportar o mesmo anexo não duplica, mesmo com ".001").
SOURCE_PROP = "hytale_source"
# Na Armature (registrada pelo Anim, Bone Settings): peças com o modificador Armature (pesos repintáveis).
EDITABLE_WEIGHTS_PROP = "hytale_editable_weights"


@dataclass
class Result:
    armature: object
    objects: list = field(default_factory=list)       # malhas criadas
    bones: list = field(default_factory=list)         # bones criados (pai antes do filho), nunca os reaproveitados
    warnings: list = field(default_factory=list)      # (nível, key, campos)
    nodes: int = 0


def model_name(filepath):
    """Nome do modelo = arquivo sem extensão (o .blockymodel não guarda nome)."""
    base = os.path.basename(filepath or "")
    if base.lower().endswith(".blockymodel"):
        base = base[:-len(".blockymodel")]
    return base or "Hytale_Model"


def resolve_format(choice, data, filepath="", attach_armature=None):
    """Character/Prop (ordem do plugin): escolha manual, "format" no arquivo, [anexo] o da Armature, pasta
    "Blocks" -> prop, senão character."""
    if choice in ("CHARACTER", "PROP"):
        return MODEL_FORMAT_PROP if choice == "PROP" else MODEL_FORMAT_CHARACTER
    if data.get("format"):
        return normalize_model_format(data["format"])
    if attach_armature is not None and ARMATURE_MODEL_FORMAT_PROP in attach_armature:
        return armature_model_format(attach_armature)
    if "Blocks" in re.split(r"[\\/]", os.path.normpath(filepath or ""))[:-1]:
        return MODEL_FORMAT_PROP
    return MODEL_FORMAT_CHARACTER


# --- Collections ---

def child_collection(parent, name):
    for child in parent.children:
        if child.name == name:
            return child
    coll = bpy.data.collections.new(name)
    parent.children.link(coll)
    return coll


def new_armature(context, name, model_format=MODEL_FORMAT_CHARACTER):
    """Armature nova nas collections do personagem: <nome> > Rig - <nome> e Meshes - <nome> > Main / Mesh
    Attachments (o sufixo evita ".001" com vários personagens). Devolve (objeto, collection Main)."""
    data = bpy.data.armatures.new(name)
    obj = bpy.data.objects.new(name, data)
    top = bpy.data.collections.new(obj.name)
    context.scene.collection.children.link(top)
    name = obj.name
    rig = child_collection(top, f"Rig - {name}")
    meshes = child_collection(top, f"Meshes - {name}")
    main = child_collection(meshes, f"Main - {name}")
    attachments = child_collection(meshes, f"Mesh Attachments - {name}")
    rig.objects.link(obj)
    obj[MAIN_COLLECTION_PROP] = main.name
    obj[ATTACHMENTS_COLLECTION_PROP] = attachments.name
    obj[ARMATURE_MODEL_FORMAT_PROP] = model_format
    return obj, main


def attachments_collection(context, armature_obj):
    """(collection "Mesh Attachments" da Armature, criada agora?). Sem a propriedade (import antigo ou feito à
    mão) cria uma ao lado da Armature e grava."""
    existing = bpy.data.collections.get(armature_obj.get(ATTACHMENTS_COLLECTION_PROP) or "")
    if existing is not None:
        return existing, False
    parent = armature_obj.users_collection[0] if armature_obj.users_collection else context.scene.collection
    coll = child_collection(parent, f"Mesh Attachments - {armature_obj.name}")
    armature_obj[ATTACHMENTS_COLLECTION_PROP] = coll.name
    return coll, True


def bone_collection(cache, top, armature_name, bone_name, ancestor_of):
    """Collection das malhas de um bone ("{bone} - {armature}"), dentro da do ancestral com malha (aninhado) ou
    direto em `top`. `ancestor_of(bone)` = bone ancestral com malha ou None; `cache` = dict da chamada."""
    key = (top.name, bone_name)
    if key in cache:
        return cache[key]
    ancestor = ancestor_of(bone_name)
    parent = (bone_collection(cache, top, armature_name, ancestor, ancestor_of)
              if ancestor is not None and ancestor != bone_name else top)
    cache[key] = child_collection(parent, f"{bone_name} - {armature_name}")
    return cache[key]


def _collection_sources(coll, out):
    """Origem ("{arquivo}:{nó}") e nome de todo objeto da collection e sub-collections."""
    for obj in coll.objects:
        out.add(obj.get(SOURCE_PROP, ""))
        out.add(obj.name)
    for child in coll.children:
        _collection_sources(child, out)


# --- Bones ---

def unique_bone_name(name, edit_bones):
    """Nome livre com sufixo ".dupNN" (não o ".001" do Blender); o original vai em BONE_ORIGINAL_NAME_PROP."""
    if name not in edit_bones:
        return name
    n = 1
    while f"{name}.dup{n:02d}" in edit_bones:
        n += 1
    return f"{name}.dup{n:02d}"


class _Builder:
    def __init__(self, armature_obj, unit_scale, attach, stem, result):
        self.edit_bones = armature_obj.data.edit_bones
        self.unit_scale = unit_scale
        self.attach = attach
        self.stem = stem
        self.result = result
        # Só bones de ANTES deste import podem ser reaproveitados (nome repetido no arquivo vira bone novo).
        self.reusable = set(armature_obj.data.bones.keys()) if attach else set()
        self.world = {}           # id(nó) -> matriz do bone (espaço da Armature)
        self.bone_of = {}         # id(nó) -> nome do bone
        self.own_offset = {}      # id(nó) -> shape.offset resolvido (escalado)

    def _anchor(self, name):
        """Bone existente pra ancorar: nome exato; senão ignorando maiúsculas/espaços; senão pelo nome do arquivo
        (bone renomeado no Blender). Só com UM candidato. Devolve (bone, nome do nó pro wrapper) ou (None, None)."""
        bones = self.edit_bones
        if name in self.reusable and name in bones:
            return bones[name], name
        needle = name.strip().lower()
        same = [n for n in self.reusable if n.strip().lower() == needle and n in bones]
        if len(same) == 1:
            return bones[same[0]], same[0]
        renamed = [n for n in self.reusable if n in bones and (bone_file_name(bones[n]) or "").strip().lower() == needle]
        if len(renamed) == 1:
            return bones[renamed[0]], name        # wrapper segue o nome do ARQUIVO, como o plugin
        return None, None

    def _channel_owner(self, name):
        """Bone que já estava na Armature com o nome `name` (exato, senão pelo nome do arquivo de um bone
        renomeado; só com UM candidato): o anexo usa o canal de animação dele. Nome repetido dentro do mesmo
        arquivo não conta (pastas iguais do Blockbench são bones diferentes)."""
        bones = self.edit_bones
        if name in self.reusable and name in bones and not follow_owner(bones[name]):
            return name
        renamed = [n for n in self.reusable if n in bones and not follow_owner(bones[n])
                   and bone_file_name(bones[n]) == name]
        return renamed[0] if len(renamed) == 1 else None

    def _same_orientation(self, bone, owner):
        """Rest local (em relação ao pai) com a mesma rotação: copiar a pose Local dá o mesmo canal do jogo."""
        def local(b):
            m = b.matrix
            return (b.parent.matrix.inverted() @ m) if b.parent is not None else m
        diff = local(bone).to_quaternion().rotation_difference(local(owner).to_quaternion())
        return abs(diff.angle) < 1e-4 or abs(diff.angle - 2.0 * math.pi) < 1e-4

    def _new_bone(self, name, matrix, parent_name):
        bone = self.edit_bones.new(name)
        bone.head = (0.0, 0.0, 0.0)
        bone.tail = (0.0, BONE_DISPLAY_LENGTH * self.unit_scale, 0.0)
        bone.matrix = matrix
        if parent_name is not None and parent_name in self.edit_bones:
            bone.parent = self.edit_bones[parent_name]
            bone.use_connect = False
        self.result.bones.append(bone.name)
        return bone

    def visit(self, node, parent_name, parent_world, parent_offset):
        name = node.get("name") or "Bone"
        is_root = parent_name is None
        anchor_candidate = bool((node.get("shape") or {}).get("settings", {}).get("isPiece")) or is_root
        bone, wrapper_node = self._anchor(name) if (self.attach and anchor_candidate) else (None, None)

        if bone is not None:
            world = bone.matrix.copy()
            children_parent = bone.name
            if self.stem:
                wrapper = self._new_bone(f"{self.stem}:{wrapper_node}", world, bone.name)
                wrapper[BONE_WRAPPER_PROP] = True
                children_parent = wrapper.name
            stored = bone.get(BONE_SHAPE_OFFSET_PROP)
            # Filhos ancoram no centro da caixa do bone do modelo principal (gravado no 1º import), não no offset
            # que o anexo traz (plugin: parseNode + getMainShape).
            offset = Vector(stored) if stored is not None else Vector((0.0, 0.0, 0.0))
        else:
            if self.attach and is_root:
                self.result.warnings.append(("WARNING", "model.warn.anchor_missing", {"name": name}))
            world = parent_world @ geometry.local_matrix(node, parent_offset, self.unit_scale)
            owner = self._channel_owner(name) if self.attach else None
            final = unique_bone_name(name, self.edit_bones)
            if final != name and owner is None:
                self.result.warnings.append(("WARNING", "model.warn.duplicate_bone", {"name": name, "new": final}))
            bone = self._new_bone(final, world, parent_name)
            store_import_rest(bone)
            if final != name:
                bone[BONE_ORIGINAL_NAME_PROP] = name
            if owner is not None:
                bone[BONE_FOLLOWS_PROP] = owner
                if not self._same_orientation(bone, self.edit_bones[owner]):
                    self.result.warnings.append(("WARNING", "model.warn.follow_orientation",
                                                 {"name": final, "owner": owner}))
            offset = geometry.shape_offset(node, self.unit_scale)
            bone[BONE_SHAPE_OFFSET_PROP] = tuple(offset)
            bone[BONE_SHAPE_JSON_PROP] = json.dumps([node.get("shape", {})])   # lista: mesmo formato do .bbmodel
            children_parent = bone.name

        self.world[id(node)] = world.copy()
        self.bone_of[id(node)] = bone.name
        self.own_offset[id(node)] = offset
        self.result.nodes += 1
        for child in node.get("children") or []:
            self.visit(child, children_parent, world, offset)


def _reattach(edit_bones, children, warnings):
    """Religa por nome bones de fora que eram filhos de bones recriados (apagar um bone sobe os filhos pro avô)."""
    missing = []
    for child_name, parent_name in children.items():
        child = edit_bones.get(child_name)
        if child is None:
            continue
        parent = edit_bones.get(parent_name)
        if parent is None:
            missing.append(child_name)
            continue
        child.parent = parent
        child.use_connect = False
    if missing:
        warnings.append(("WARNING", "model.warn.reattach_missing", {"names": ", ".join(missing)}))


def build(context, data, armature_obj, *, unit_scale, attach=False, stem="", collection=None, meshes=True,
          generate_uvs=True, missing_face_mode="SKIP", flat_collections=False, bone_collections=True, atlas=None,
          material=None, reattach_children=None):
    """Bones (e malhas, com `meshes`) do .blockymodel `data` na `armature_obj`, que fica ativa em Object Mode.
    `attach`: ancora nos bones que já existem. `stem`: nome do arquivo (bone wrapper e o reimport não duplicar).
    `collection`: onde as malhas vão; com `bone_collections` cada bone ganha a sua dentro dela ("{bone} - {arm}",
    aninhadas ou, com `flat_collections`, lado a lado); sem, todas direto nela (CC: peça trocada sem sobrar
    collection vazia). `atlas`: (w, h) da textura; sem ele, estimado pelo arquivo. `material`: posto em todas as
    malhas. `reattach_children`: {bone de fora: pai} a religar por nome. Devolve Result."""
    result = Result(armature_obj)
    roots = data.get("nodes") or []
    builder = _Builder(armature_obj, unit_scale, attach, stem, result)
    view_layer = context.view_layer
    if context.object is not None and context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    view_layer.objects.active = armature_obj
    armature_obj.select_set(True)

    # IMPORTANTE: X-Axis Mirror ligado reseta o bone R criado antes do par L. Desligado durante o import.
    arm = armature_obj.data
    mirror = arm.use_mirror_x
    arm.use_mirror_x = False
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        for root in roots:
            builder.visit(root, None, Matrix.Identity(4), Vector((0.0, 0.0, 0.0)))
        if reattach_children:
            _reattach(arm.edit_bones, reattach_children, result.warnings)
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
        arm.use_mirror_x = mirror
    adopt_legacy_followers(armature_obj)

    if meshes and collection is not None:
        _add_meshes(armature_obj, roots, builder, result, collection, stem, generate_uvs, missing_face_mode,
                    flat_collections, bone_collections, atlas or geometry.atlas_size(roots), material)
        if not getattr(armature_obj.data, EDITABLE_WEIGHTS_PROP, False):
            set_pieces_rigid(armature_obj, True, result.objects)
    return result


def _source_file(bone):
    """Arquivo de onde o bone veio: o do wrapper "{arquivo}:{nó}" mais perto (ele ou acima); None = modelo principal."""
    while bone is not None:
        if ":" in bone.name:
            return bone.name.split(":", 1)[0]
        bone = bone.parent
    return None


def _legacy_wrapper(bone):
    """Wrapper de antes de BONE_WRAPPER_PROP: `{arquivo}:{nó}` filho do bone `nó` (ou renomeado de `nó`), com o
    mesmo descanso."""
    parent = bone.parent
    if ":" not in bone.name or parent is None or RIG_LAYER_PROP in bone.keys():
        return False
    node = bone.name.split(":", 1)[1]
    if node not in (parent.name, bone_file_name(parent)):
        return False
    a, b = bone.matrix_local, parent.matrix_local
    return all(abs(a[i][j] - b[i][j]) < 1e-5 for i in range(4) for j in range(4))


def adopt_legacy_followers(armature_obj):
    """Marca wrappers e seguidores de antes das marcas (Toolkit <= 0.9.8) e liga os seguidores.
    Seguidor antigo = bone de anexo renomeado por colisão cujo nome original é de um bone de OUTRO arquivo; do
    mesmo arquivo continua independente (pastas iguais do Blockbench). Wrapper renomeado = não dá pra saber: fica
    como está."""
    bones = armature_obj.data.bones
    for bone in bones:
        if not bone.get(BONE_WRAPPER_PROP) and _legacy_wrapper(bone):
            bone[BONE_WRAPPER_PROP] = True
    for bone in bones:
        original = bone.get(BONE_ORIGINAL_NAME_PROP)
        if not original or original == bone.name or follow_owner(bone):
            continue
        owner = bones.get(original)
        if owner is None or follow_owner(owner):
            continue
        mine = _source_file(bone)
        if mine is not None and mine != _source_file(owner):
            bone[BONE_FOLLOWS_PROP] = original
    link_followers(armature_obj)


def release_followers(armature_obj, names):
    """Solta o alvo da FOLLOW_CONSTRAINT que mira um destes bones (vão ser apagados): sem isso o Blender reclama no
    console até o próximo build religar (link_followers, pelo nome gravado)."""
    names = set(names)
    for pbone in armature_obj.pose.bones:
        con = pbone.constraints.get(FOLLOW_CONSTRAINT)
        if con is not None and con.subtarget in names and pbone.name not in names:
            con.subtarget = ""


def link_followers(armature_obj):
    """Constraint FOLLOW_CONSTRAINT de todo bone com BONE_FOLLOWS_PROP: copia a pose Local do bone seguido (o mesmo
    canal de animação, no pivô do próprio bone). "Antes do original": pose própria do bone soma por cima (só no
    Blender; o export avisa). Religa pelo nome gravado (dono apagado e recriado: troca de corpo no CC) e acompanha
    o Rename Bones (o Blender renomeia o alvo da constraint)."""
    bones = armature_obj.data.bones
    for pbone in armature_obj.pose.bones:
        owner = follow_owner(pbone)
        if not owner:
            continue
        con = pbone.constraints.get(FOLLOW_CONSTRAINT)
        if con is None:
            con = pbone.constraints.new("COPY_TRANSFORMS")
            con.name = FOLLOW_CONSTRAINT
            con.owner_space = "LOCAL"
            con.target_space = "LOCAL"
            con.mix_mode = "BEFORE_FULL"
        # IMPORTANTE: sempre a 1ª. Depois de outra (o ORG_to_MCH do rig) ela somaria o canal de novo por cima.
        index = pbone.constraints.find(FOLLOW_CONSTRAINT)
        if index > 0:
            pbone.constraints.move(index, 0)
        con.target = armature_obj
        if con.subtarget and con.subtarget != owner and con.subtarget in bones and con.subtarget != pbone.name:
            pbone.bone[BONE_FOLLOWS_PROP] = con.subtarget        # dono renomeado
        elif owner in bones and owner != pbone.name:
            con.subtarget = owner


def _add_meshes(armature_obj, roots, builder, result, top, stem, generate_uvs, missing_face_mode, flat,
                per_bone, atlas, material):
    nodes = [n for n in geometry.walk(roots) if geometry.is_visual(n)]
    before = set()
    _collection_sources(top, before)
    cache = {}
    bones = armature_obj.data.bones
    with_mesh = {builder.bone_of[id(n)] for n in nodes}

    def ancestor_of(bone_name):
        if flat:
            return None
        bone = bones.get(bone_name)
        parent = bone.parent if bone is not None else None
        while parent is not None:
            if parent.name in with_mesh:
                return parent.name
            parent = parent.parent
        return None

    atlas_w, atlas_h = atlas
    for node in nodes:
        name = node.get("name") or "Mesh"
        source = f"{stem}:{name}"
        # O mesmo anexo já importado (por este import ou o "_ref" do Anim 0.1.0): não duplica.
        if builder.attach and (source in before or f"{name}_ref" in before):
            continue
        bone_name = builder.bone_of[id(node)]
        mesh = geometry.shape_mesh(name, node["shape"], builder.unit_scale, atlas_w, atlas_h, generate_uvs,
                                   missing_face_mode)
        obj = bpy.data.objects.new(name, mesh)
        if stem:
            obj[SOURCE_PROP] = source
        target = bone_collection(cache, top, armature_obj.name, bone_name, ancestor_of) if per_bone else top
        target.objects.link(obj)
        if material is not None:
            mesh.materials.append(material)
        # IMPORTANTE: × matrix_world (no anexo a Armature já pode estar girada/movida).
        obj.parent = armature_obj
        obj.matrix_world = (armature_obj.matrix_world @ builder.world[id(node)]
                            @ Matrix.Translation(builder.own_offset[id(node)]))
        group = obj.vertex_groups.new(name=bone_name)
        group.add(range(len(mesh.vertices)), 1.0, "REPLACE")
        obj.modifiers.new(name="Armature", type="ARMATURE").object = armature_obj
        result.objects.append(obj)


# --- Peças: rígidas (presas no bone) ou com pesos (modificador Armature) ---
# IMPORTANTE: peça rígida = parent no bone com Relative Parenting (`use_relative_parent`): o Blender só move o
# objeto (o modificador recalculava os vértices de toda peça a todo frame: ~15 fps a menos com 100 peças) e o
# resultado é IDÊNTICO ao do modificador, inclusive com o pivô movido no Edit Mode (parent no bone comum, não:
# o objeto vai junto com o bone). As matrizes do objeto não mudam entre os dois jeitos. O vertex group fica (o
# Texture Picker e a volta pros pesos usam). Relative Parenting vale pro BONE: outro objeto preso nele (câmera
# de primeira pessoa) é compensado ao ligar; quem prende objeto em bone usa bone_space_parent_inverse().

def bound_to_armature(obj, armature_obj):
    """Malha que segue a Armature: peça rígida (presa num bone dela) ou com o modificador Armature dela."""
    return (obj.type == "MESH" and ((obj.parent is armature_obj and obj.parent_type == "BONE")
            or any(m.type == "ARMATURE" and m.object is armature_obj for m in obj.modifiers)))


def _piece_bone(obj, armature_obj):
    """Bone da peça (malha filha da Armature com UM vertex group, nome de bone, presa nele ou com o modificador
    Armature dela) ou None."""
    if obj.type != "MESH" or obj.parent is not armature_obj or len(obj.vertex_groups) != 1:
        return None
    name = obj.vertex_groups[0].name
    if name not in armature_obj.data.bones:
        return None
    if obj.parent_type == "BONE":       # só a peça rígida (Relative Parenting); outra malha presa no bone não
        return name if obj.parent_bone == name and armature_obj.data.bones[name].use_relative_parent else None
    if obj.parent_type == "OBJECT" and any(m.type == "ARMATURE" and m.object is armature_obj for m in obj.modifiers):
        return name
    return None


def _rigid_weights(obj):
    """Todo vértice no grupo com peso 1 (peça sem pesos repintados)."""
    for vertex in obj.data.vertices:
        if len(vertex.groups) != 1 or abs(vertex.groups[0].weight - 1.0) > 1e-6:
            return False
    return True


def bone_space_parent_inverse(bone):
    """matrix_parent_inverse pra prender um objeto em `bone` com location/rotation no espaço do bone (na cabeça),
    com ou sem Relative Parenting."""
    if bone.use_relative_parent:
        return bone.matrix_local.copy()
    return Matrix.Translation((0.0, -bone.length, 0.0))


def _make_relative(armature_obj, bone):
    """Liga o Relative Parenting do bone; outro objeto já preso nele fica onde estava (em qualquer pose)."""
    if bone.use_relative_parent:
        return
    fix = bone.matrix_local @ Matrix.Translation((0.0, bone.length, 0.0))
    for obj in armature_obj.children:
        if obj.parent_type == "BONE" and obj.parent_bone == bone.name and _piece_bone(obj, armature_obj) is None:
            obj.matrix_parent_inverse = fix @ obj.matrix_parent_inverse
    bone.use_relative_parent = True


def set_pieces_rigid(armature_obj, rigid, objects=None):
    """Peças da Armature (ou só `objects`) rígidas ou com pesos. Peça com pesos repintados nunca vira rígida.
    Devolve (convertidas, mantidas por ter pesos repintados)."""
    changed, kept = [], []
    for obj in list(objects if objects is not None else armature_obj.children):
        bone_name = _piece_bone(obj, armature_obj)
        if bone_name is None:
            continue
        mods = [m for m in obj.modifiers if m.type == "ARMATURE" and m.object is armature_obj]
        if rigid and obj.parent_type == "OBJECT":
            if not _rigid_weights(obj):
                kept.append(obj.name)
                continue
            _make_relative(armature_obj, armature_obj.data.bones[bone_name])
            pinv, basis = obj.matrix_parent_inverse.copy(), obj.matrix_basis.copy()
            for mod in mods:
                obj.modifiers.remove(mod)
            obj.parent_type, obj.parent_bone = "BONE", bone_name
            obj.matrix_parent_inverse, obj.matrix_basis = pinv, basis
            changed.append(obj.name)
        elif not rigid and obj.parent_type == "BONE":
            pinv, basis = obj.matrix_parent_inverse.copy(), obj.matrix_basis.copy()
            obj.parent_type, obj.parent_bone = "OBJECT", ""
            obj.matrix_parent_inverse, obj.matrix_basis = pinv, basis
            mod = obj.modifiers.new(name="Armature", type="ARMATURE")
            mod.object = armature_obj
            obj.modifiers.move(len(obj.modifiers) - 1, 0)
            changed.append(obj.name)
    return changed, kept


@contextlib.contextmanager
def pieces_with_weights(armature_obj, objects=None):
    """Durante o bloco, as peças rígidas ficam com o modificador (FBX com pele, como sempre); voltam no fim."""
    changed, _kept = set_pieces_rigid(armature_obj, False, objects)
    try:
        yield
    finally:
        set_pieces_rigid(armature_obj, True, [bpy.data.objects[n] for n in changed if n in bpy.data.objects])


def orient_z_up(armature_obj):
    """Y-up do jogo -> Z-up do Blender (só visual: rotação no objeto)."""
    armature_obj.rotation_euler = Euler((math.radians(90.0), 0.0, 0.0), "XYZ")
