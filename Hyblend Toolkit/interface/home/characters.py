"""Aba Characters da Home: lista de personagens do jogo (model.catalog) agrupada pro filtro, com a imagem de cada um.
O catálogo lê o Assets.zip: só num timer (refresh() ao entrar na aba ou abrir a Home já nela), nunca no desenho.
O desenho lê só status()/items(); a imagem é um caminho no disco que o renderer decodifica no timer dele.

Imagem, ICON_BATCH por rodada de timer: 1) o "Icon" do JSON (Icons/ModelsGenerated/<Id>.png, 128 px) extraído pro
cache do catálogo; 2) senão, uma miniatura renderizada em thumb_path(id), se existir; 3) senão "" = placeholder.
O render das que faltam ainda NÃO existe (pendente nas notas): quando vier, ele só grava o PNG em thumb_path(id) e
chama thumb_ready(id); a lista, o card e o cache já funcionam com ele.
Jogo atualizado na mesma pasta (outro Assets.zip): catalog.stamp() muda e a lista é refeita.
"""

import os

import bpy

# Grupos do filtro (ordem das abas) e as pastas de Server/Models de cada um; pasta fora da tabela = OTHER.
GROUPS = ("INTELLIGENT", "UNDEAD", "BEAST", "WILDLIFE", "CRITTER", "LIVESTOCK", "ELEMENTAL", "BOSS", "OTHER")
_FOLDER_GROUP = {
    "intelligent": "INTELLIGENT",
    "undead": "UNDEAD",
    "beast": "BEAST", "flying_beast": "BEAST", "swimming_beast": "BEAST",
    "wildlife": "WILDLIFE", "flying_wildlife": "WILDLIFE", "swimming_wildlife": "WILDLIFE",
    "critter": "CRITTER", "flying_critter": "CRITTER", "swimming_critter": "CRITTER",
    "livestock": "LIVESTOCK", "pets": "LIVESTOCK",
    "elemental": "ELEMENTAL", "void": "ELEMENTAL",
    "boss": "BOSS",
}

# Sempre no começo da lista (em "Todos" e no grupo dele).
PINNED = ("Player",)

ICON_BATCH = 16           # PNGs de ~15 KB: extrair 16 por rodada não trava a Home

_state = {"status": "idle", "items": [], "error": None, "dir": None, "stamp": None}
_icon_queue = []           # itens esperando a extração do Icon


def group_of(folder):
    return _FOLDER_GROUP.get((folder or "").lower(), "OTHER")


def display_name(ident):
    """Kweebec_Sapling_Red -> Kweebec Sapling Red (o jogo não tem nome traduzido de NPC)."""
    return " ".join(part for part in ident.replace("-", "_").split("_") if part)


def thumb_dir():
    """Miniaturas renderizadas dos personagens sem ícone do jogo (render futuro)."""
    from ... import hyblend_hub
    return os.path.join(hyblend_hub.documents_dir(), "Hyblend", "Toolkit", "character_thumbs")


def thumb_path(ident):
    return os.path.join(thumb_dir(), ident + ".png")


def thumb_ready(ident):
    """Chamado (em timer) por quem gravou thumb_path(ident): o card passa a mostrar o PNG."""
    from ..gpu_ui.framework import renderer
    path = thumb_path(ident)
    for item in _state["items"]:
        if item["id"] == ident and os.path.isfile(path):
            renderer.forget_images([path])
            item["image"] = path
            _redraw()


def matches(item, query):
    """Busca: toda palavra digitada aparece no nome, no id ou no id de uma variante (sem maiúscula)."""
    hay = " ".join([item["name"]] + item["variants"]).lower()
    return all(word in hay for word in query.lower().split())


def _group_variants(found):
    """{id: id do card} -- variante de cor vira parte do card do pai: Parent no próprio JSON, mesmo Model e sem
    ícone próprio diferente (Kweebec_Sapling_Red -> Kweebec_Sapling). Com ícone próprio (Wolf_White, Bear_Polar)
    ou outro Model (montarias), é card próprio."""
    by_id = {c["id"]: c for c in found}

    def parent_card(c):
        p = by_id.get(c["parent"])
        if p is None or p["model"] != c["model"] or (c["icon"] and c["icon"] != p["icon"]):
            return None
        return p
    root = {}
    for c in found:
        seen, cur = {c["id"]}, c
        while True:
            p = parent_card(cur)
            if p is None or p["id"] in seen:
                break
            seen.add(p["id"])
            cur = p
        root[c["id"]] = cur["id"]
    return root


def variant_label(base, ident):
    """Rótulo da variante no painel: o que o id tem a mais que o do card (Kweebec_Sapling_Red -> Red)."""
    if ident == base:
        return ""
    if ident.startswith(base + "_"):
        return display_name(ident[len(base) + 1:])
    return display_name(ident)


def status():
    """"idle" | "loading" | "ready" | "no_game" | "error"."""
    return _state["status"]


def items():
    """[{id, name, category, group, icon, image, variants}]: PINNED primeiro, depois na ordem das abas (GROUPS) e
    por nome. image = PNG no disco ("" enquanto não extraído ou sem imagem do jogo); variants = [id do card] + as
    variantes de cor agrupadas nele (_group_variants)."""
    return _state["items"]


def error_text(t):
    """Erro da última leitura, traduzido (CatalogError traz key + campos; outro erro vai como veio)."""
    exc = _state["error"]
    if exc is None:
        return ""
    key = getattr(exc, "key", None)
    return t(key).format(**exc.fields) if key else str(exc)


def refresh():
    """Agenda a leitura do catálogo (barata se já carregado pra mesma pasta). FORA do desenho."""
    if not bpy.app.timers.is_registered(_load_tick):
        bpy.app.timers.register(_load_tick, first_interval=0.05)


def _load_tick():
    from ...model import catalog
    from ..gpu_ui import game
    hytale_dir = game.hytale_dir()
    if hytale_dir is None:
        _state.update(status="no_game", items=[], error=None, dir=None)
        _redraw()
        return None
    if _state["status"] == "ready" and _state["dir"] == hytale_dir:
        try:
            catalog.source()                  # barato: só confere o tamanho/data do zip
        except catalog.CatalogError:
            pass
        if catalog.stamp() == _state["stamp"]:
            _queue_icons()                    # extração interrompida (addon desligado no meio): continua
            return None
    if _state["status"] != "loading":
        _state["status"] = "loading"      # 1º tique: a página desenha "Carregando…" antes da leitura (pode levar ~1 s)
        _redraw()
        return 0.05
    try:
        found = catalog.characters()
    except catalog.CatalogError as exc:
        _state.update(status="no_game" if exc.key == "model.error.no_game" else "error", items=[],
                      error=exc, dir=None)
        _redraw()
        return None
    except Exception as exc:              # zip estranho: a aba mostra o erro, a Home segue
        import traceback
        traceback.print_exc()
        _state.update(status="error", items=[], error=exc, dir=None)
        _redraw()
        return None
    _forget_images()                          # lista nova (jogo atualizado): o renderer relê os PNGs
    root = _group_variants(found)
    out = [{"id": c["id"], "name": display_name(c["id"]), "category": c["category"],
            "group": group_of(c["category"]), "icon": c["icon"], "image": "",
            "variants": [c["id"]] + sorted(v["id"] for v in found if v["id"] != c["id"] and root[v["id"]] == c["id"])}
           for c in found if root[c["id"]] == c["id"]]
    out.sort(key=lambda c: (c["id"] not in PINNED, GROUPS.index(c["group"]), c["name"].lower()))
    _state.update(status="ready", error=None, dir=hytale_dir, stamp=catalog.stamp(), items=out)
    _icon_queue.clear()
    _queue_icons()
    _redraw()
    return None


def _forget_images():
    from ..gpu_ui.framework import renderer
    paths = [c["image"] for c in _state["items"] if c["image"]]
    if paths:
        renderer.forget_images(paths)


def _queue_icons():
    _icon_queue[:] = [c for c in _state["items"] if not c["image"] and not c.get("icon_done")]
    if _icon_queue and not bpy.app.timers.is_registered(_icon_tick):
        bpy.app.timers.register(_icon_tick, first_interval=0.0)


def _icon_tick():
    """Acha a imagem de ICON_BATCH itens (ícone do jogo, senão miniatura renderizada) e entrega o caminho ao card."""
    from ...model import catalog
    batch, _icon_queue[:] = _icon_queue[:ICON_BATCH], _icon_queue[ICON_BATCH:]
    for item in batch:
        path = None
        if item["icon"]:
            try:
                path = catalog.common_file(item["icon"])
            except Exception as exc:      # zip sumiu/trocou no meio: tenta a miniatura
                print("[Hyblend] Home: character icon:", item["icon"], exc)
        if path is None and os.path.isfile(thumb_path(item["id"])):
            path = thumb_path(item["id"])
        item["image"] = str(path) if path else ""
        item["icon_done"] = True             # já procurado (nada achado = placeholder)
    if batch:
        _redraw()
    return 0.0 if _icon_queue else None


def sheet(item, variant=None):
    """Dados do painel de opções do card `item` (variante `variant`, padrão = o próprio card), ou None se não há
    nada pra escolher (o clique importa direto). LÊ O ZIP: só em evento/timer, nunca no desenho. As cores de cada
    GradientSet já vão junto (o desenho não pode ler o GradientSets.json)."""
    from ...model import catalog
    variant = variant if variant in item["variants"] else item["id"]
    opts = catalog.options(variant)
    if len(item["variants"]) < 2 and not (opts["body"] or opts["defaults"] or opts["random"]):
        return None
    used = {opts["body"]["set"]} if opts["body"] else set()
    used |= {d["set"] for d in opts["defaults"] if d["set"]}
    used |= {c["set"] for r in opts["random"] for c in r["choices"] if c["set"]}
    return {"card": item["id"], "name": item["name"], "image": item["image"], "variants": list(item["variants"]),
            "variant": variant, "opts": opts, "colors": {gs: catalog.gradient_choices(gs) for gs in used},
            "choices": default_choices(opts), "scroll": "home.sheet.scroll." + variant}     # rolagem própria


def default_choices(opts):
    """Escolhas iniciais do painel = o que o jogo usa (mesmo formato de catalog.pick_attachments + "body")."""
    choices = {"body": opts["body"]["id"] if opts["body"] else None, "off": [], "grad": {},
               "random": {r["name"]: r["default"] for r in opts["random"]}}
    for d in opts["defaults"]:
        if d["set"] and not d["linked"]:
            choices["grad"]["d%d" % d["index"]] = d["id"]
    for r in opts["random"]:
        chosen = next((c for c in r["choices"] if c["key"] == r["default"]), None)
        if chosen and chosen["set"]:
            choices["grad"]["r" + r["name"]] = chosen["id"]
    return choices


def _redraw():
    from ..gpu_ui import home_host
    home_host.refresh_all()


def cancel_timers():
    _icon_queue.clear()
    for fn in (_load_tick, _icon_tick):
        if bpy.app.timers.is_registered(fn):
            bpy.app.timers.unregister(fn)
