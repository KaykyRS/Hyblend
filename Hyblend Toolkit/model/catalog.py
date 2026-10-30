"""Personagens/criaturas do jogo: os JSON de Server/Models (Model, Texture, Icon, anexos), lidos direto do
Assets.zip, e o import do personagem completo (corpo + anexos, cada um com a textura dele).

Herança: "Parent" = outro id de Server/Models; o filho sobrescreve as chaves do pai (Kweebec_Sapling_Red herda o
Model do Kweebec_Sapling e troca a Texture). Anexos: DefaultAttachments (todos) + RandomAttachmentSets (de cada
grupo, o de MAIOR Weight, empate = o primeiro do arquivo; padrão 1; "null" = nenhum).
Icon só conta se o PRÓPRIO JSON tiver (herdado do pai mostraria a cor errada numa variante).
GradientSet/GradientId andam COM a Texture: só valem se vierem do JSON que deu a Texture ou de um filho mais perto
(Yeti/Shrouded_Figure têm Parent "Player" e textura colorida própria: herdar o Skin "02" do Player estragaria a cor).
IMPORTANTE: nada daqui no desenho (lê o zip); a Home chama por timer/operador.
"""

import json
import os
import posixpath
import zipfile
from pathlib import Path

from .. import hyblend_hub
from ..assets_source import ZipAssetsSource

MODELS_DIR = ("Server", "Models")
GRADIENT_SETS = "Cosmetics/CharacterCreator/GradientSets.json"
# Fora da biblioteca: não são personagens (pastas em qualquer nível e pedaços do id).
SKIP_FOLDERS = {"projectiles", "deployables", "test", "vehicles", "scifi", "showcase"}
SKIP_ID_PARTS = ("marker", "test", "preview", "warp")
_MAX_PARENTS = 8

_state = {"zip": None, "stamp": None, "source": None, "index": None, "gradients": None, "gradient_colors": None,
          "characters": None}


class CatalogError(Exception):
    """Mensagem por key de tradução: CatalogError(key, **campos)."""

    def __init__(self, key, **fields):
        super().__init__(key)
        self.key = key
        self.fields = fields


def cache_dir():
    return os.path.join(hyblend_hub.documents_dir(), "Hyblend", "Toolkit", "assets_cache")


def _zip_stamp(zip_path):
    """(tamanho, data) do Assets.zip: muda quando o jogo atualiza na mesma pasta."""
    try:
        st = os.stat(zip_path)
        return (st.st_size, st.st_mtime_ns)
    except OSError:
        return None


def source():
    """ZipAssetsSource do Assets.zip da pasta do Hytale atual (refeito se a pasta mudar ou o jogo atualizar)."""
    from ..interface.gpu_ui import game, hytale_install
    hytale_dir = game.hytale_dir()
    if hytale_dir is None:
        raise CatalogError("model.error.no_game")
    zip_path = hytale_install.resolve(hytale_dir, hytale_install.ASSETS_ZIP)
    current = _zip_stamp(zip_path)
    if _state["zip"] != zip_path or _state["stamp"] != current or _state["source"] is None:
        forget()
        try:
            _state["source"] = ZipAssetsSource(zip_path, Path(cache_dir()), refresh=True)
        except (OSError, zipfile.BadZipFile) as exc:
            raise CatalogError("model.error.assets_zip", error=exc) from exc
        _state["zip"], _state["stamp"] = zip_path, current
    return _state["source"]


def stamp():
    """Identidade do zip lido por último ((caminho, tamanho, data) ou None): muda = lista nova."""
    return (_state["zip"], _state["stamp"]) if _state["source"] is not None else None


def forget():
    """Fecha o zip e esquece o índice (pasta do Hytale mudou, unregister)."""
    if _state["source"] is not None:
        try:
            _state["source"].close()
        except OSError:
            pass
    _state.update(zip=None, stamp=None, source=None, index=None, gradients=None, gradient_colors=None,
                  characters=None)


def _skipped(rel_parts, ident):
    low = ident.lower()
    return any(p.lower() in SKIP_FOLDERS for p in rel_parts) or any(s in low for s in SKIP_ID_PARTS)


def index():
    """{id: (caminho no zip, categoria)} de todo JSON de Server/Models (o 1º id repetido vence)."""
    if _state["index"] is None:
        out = {}
        base = len("/".join(MODELS_DIR)) + 1
        for path in source().list_files(*MODELS_DIR):
            if not path.lower().endswith(".json"):
                continue
            parts = path[base:].split("/")
            ident = posixpath.splitext(parts[-1])[0]
            out.setdefault(ident, (path, parts[0] if len(parts) > 1 else ""))
        _state["index"] = out
    return _state["index"]


def raw(ident):
    """JSON do id sem herança, ou None."""
    entry = index().get(ident)
    if entry is None:
        return None
    try:
        text = source().read_text(entry[0])
        data = json.loads(text) if text else None
    except ValueError:          # inclui UnicodeDecodeError
        return None
    return data if isinstance(data, dict) else None


def resolved(ident):
    """JSON com a herança do Parent aplicada (o filho vence), ou None."""
    chain = []
    current = ident
    while current and len(chain) < _MAX_PARENTS:
        data = raw(current)
        if data is None or current in (c[0] for c in chain):
            break
        chain.append((current, data))
        current = data.get("Parent")
    if not chain:
        return None
    merged = {}
    for _, data in reversed(chain):
        merged.update(data)
    merged.pop("Parent", None)
    merged["Icon"] = chain[0][1].get("Icon")
    # gradiente acima do nível que deu a Texture não vale (era de outra textura)
    texture_level = next((i for i, (_, data) in enumerate(chain) if "Texture" in data), len(chain) - 1)
    for key in ("GradientSet", "GradientId"):
        own = next((data[key] for _, data in chain[:texture_level + 1] if key in data), None)
        if own is None:
            merged.pop(key, None)
        else:
            merged[key] = own
    return merged


def characters():
    """[{id, category, icon, parent, model}] dos personagens/criaturas (com Model, fora as pastas de SKIP), por
    categoria e id. parent = "Parent" do PRÓPRIO JSON ("" sem); model = Model já com a herança.
    Cacheado até a pasta do jogo mudar (forget)."""
    if _state["characters"] is not None and _state["source"] is source():
        return _state["characters"]
    out = []
    for ident, (path, category) in index().items():
        parts = path.split("/")[len(MODELS_DIR):-1]
        if _skipped(parts, ident):
            continue
        data = resolved(ident)
        if not data or not data.get("Model"):
            continue
        own = raw(ident) or {}
        out.append({"id": ident, "category": category, "icon": data.get("Icon") or "",
                    "parent": own.get("Parent") or "", "model": data["Model"]})
    out.sort(key=lambda c: (c["category"].lower(), c["id"].lower()))
    _state["characters"] = out
    return out


def _default_key(options):
    """Chave da opção de maior Weight (padrão 1; empate = a 1ª do arquivo) de um RandomAttachmentSet, ou None."""
    best, best_weight = None, None
    for key, option in options.items():
        if not isinstance(option, dict):
            continue
        try:
            weight = float(option.get("Weight", 1.0))
        except (TypeError, ValueError):
            weight = 1.0
        if best_weight is None or weight > best_weight:
            best, best_weight = key, weight
    return best


def _random_sets(data):
    return [(name, options) for name, options in (data.get("RandomAttachmentSets") or {}).items()
            if isinstance(options, dict)]


def pick_attachments(data, choices=None):
    """[{Model, Texture, ...}] que o personagem usa: o padrão (ver o topo do arquivo) ou o que o painel de opções
    da Home escolheu. choices (tudo opcional): {"off": [índice de DefaultAttachments desligado],
    "random": {conjunto: chave | "" = nenhum}, "grad": {"d<índice>" | "r<conjunto>": GradientId},
    "body": GradientId do corpo}. Anexo com o MESMO gradiente do corpo (pele do rosto/orelhas/boca) segue o "body"."""
    choices = choices or {}
    off = set(choices.get("off") or ())
    grads = choices.get("grad") or {}
    picked = choices.get("random") or {}
    body = (data.get("GradientSet"), data.get("GradientId"))

    def recolor(entry, slot):
        gid = grads.get(slot)
        if not gid and choices.get("body") and (entry.get("GradientSet"), entry.get("GradientId")) == body:
            gid = choices["body"]
        if gid and entry.get("GradientSet"):
            entry = dict(entry, GradientId=gid)
        return entry
    chosen = [recolor(a, "d%d" % i) for i, a in enumerate(data.get("DefaultAttachments") or [])
              if isinstance(a, dict) and a.get("Model") and i not in off]
    for name, options in _random_sets(data):
        key = picked[name] if name in picked else _default_key(options)
        option = options.get(key) if key else None
        if isinstance(option, dict) and option.get("Model"):
            chosen.append(recolor(option, "r" + name))
    return chosen


def gradient_choices(set_id):
    """[(GradientId, cor "#rrggbb" ou "")] do conjunto, na ordem do GradientSets.json (cor = 1º BaseColor)."""
    _gradients()
    return list((_state["gradient_colors"] or {}).get(set_id, []))


def _model_name(rel):
    return posixpath.splitext(posixpath.basename(rel or ""))[0]


def _unique_names(rows, entries):
    """Duas opções com o mesmo modelo (folha verde/vermelha): o nome ganha a textura ("Leaves · Leaves_Red")."""
    counts = {}
    for row in rows:
        counts[row["name"]] = counts.get(row["name"], 0) + 1
    for row, entry in zip(rows, entries):
        if counts[row["name"]] > 1 and entry.get("Texture"):
            row["name"] = "%s · %s" % (row["name"], _model_name(entry["Texture"]))


def options(ident):
    """O que dá pra escolher no import de `ident` (painel da Home). Lê o zip: só fora do desenho.
    {"body": {"set", "id"} | None, "defaults": [{"index", "name", "set", "id", "linked"}], "random": [{"name",
    "default", "choices": [{"key", "name", "set", "id"}]}]}. set/id = GradientSet/GradientId (None = sem gradiente);
    linked = mesmo gradiente do corpo: segue a cor do corpo, sem escolha própria."""
    data = resolved(ident) or {}

    def grad(entry):
        has = entry.get("GradientSet") and entry.get("GradientId") and gradient_choices(entry["GradientSet"])
        return (entry["GradientSet"], entry["GradientId"]) if has else (None, None)
    body = grad(data)
    out = {"body": {"set": body[0], "id": body[1]} if body[0] else None, "defaults": [], "random": []}
    used = []
    for i, entry in enumerate(data.get("DefaultAttachments") or []):
        if isinstance(entry, dict) and entry.get("Model"):
            gs, gid = grad(entry)
            out["defaults"].append({"index": i, "name": _model_name(entry["Model"]), "set": gs, "id": gid,
                                    "linked": bool(gs) and (gs, gid) == body})
            used.append(entry)
    _unique_names(out["defaults"], used)
    for name, opts in _random_sets(data):
        choices, used = [], []
        for key, entry in opts.items():
            if isinstance(entry, dict) and entry.get("Model"):
                gs, gid = grad(entry)
                choices.append({"key": key, "name": _model_name(entry["Model"]), "set": gs, "id": gid})
                used.append(entry)
        _unique_names(choices, used)
        if choices:
            default = _default_key(opts)
            out["random"].append({"name": name, "choices": choices,
                                  "default": default if any(c["key"] == default for c in choices) else ""})
    return out


def _gradients():
    """Lê o GradientSets.json uma vez: rampas {set: {id: textura}} e cores {set: [(id, "#rrggbb")]}."""
    if _state["gradients"] is None:
        sets, colors = {}, {}
        try:
            for entry in json.loads(source().read_text(GRADIENT_SETS) or "[]"):
                grads = entry.get("Gradients") or {}
                sets[entry.get("Id")] = {k: v.get("Texture") for k, v in grads.items()}
                colors[entry.get("Id")] = [(k, ((v.get("BaseColor") or [""])[0] or "")) for k, v in grads.items()]
        except (ValueError, AttributeError, TypeError):
            sets, colors = {}, {}
        _state["gradients"], _state["gradient_colors"] = sets, colors
    return _state["gradients"]


def gradient_ramp(set_id, gradient_id):
    """Caminho (relativo a Common/) da rampa de um GradientSet/GradientId, ou None."""
    return (_gradients().get(set_id) or {}).get(gradient_id)


def common_file(rel):
    """Arquivo de Assets/Common/ extraído pro cache (Path) ou None se não existir no zip."""
    if not rel:
        return None
    path = source().resolve_common(*rel.replace("\\", "/").split("/"))
    return path if path.is_file() else None


def read_model(rel):
    """JSON de um .blockymodel de Common/, ou levanta CatalogError."""
    try:
        text = source().read_text("Common/" + rel.replace("\\", "/"))
        if text is None:
            raise CatalogError("model.error.model_missing", path=rel)
        data = json.loads(text)
    except ValueError as exc:
        raise CatalogError("model.error.read", error=exc) from exc
    if not isinstance(data, dict) or not data.get("nodes"):
        raise CatalogError("model.error.no_nodes")
    return data
