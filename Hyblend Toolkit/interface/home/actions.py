"""Ações dos botões da Home. O que troca de arquivo fecha a Home antes e roda a ação num timer com o contexto da janela."""

import os

import bpy

from ..gpu_ui import home_host as host

_importing = []      # timer do import de personagem ainda não disparado (1 por vez; cancel() no unregister)


def _override(window):
    area = host._largest_view3d(window) if window is not None else None
    if area is None and window is not None:
        area = max(window.screen.areas, key=lambda a: a.width * a.height, default=None)
    region = next((r for r in area.regions if r.type == "WINDOW"), None) if area else None
    ctx = {"window": window, "screen": window.screen}
    if area is not None:
        ctx["area"] = area
    if region is not None:
        ctx["region"] = region
    return ctx


def new_file(f=None):
    """Arquivo novo. Na abertura do Blender o arquivo já é novo: só fecha."""
    def then(window):
        if bpy.data.is_dirty or bpy.data.filepath:
            with bpy.context.temp_override(**_override(window)):
                bpy.ops.wm.read_homefile("INVOKE_DEFAULT")
    host.close_home(then)


def open_dialog(f=None):
    def then(window):
        with bpy.context.temp_override(**_override(window)):
            bpy.ops.wm.open_mainfile("INVOKE_DEFAULT", True)    # True: entra nos recentes (ver open_file)
    host.close_home(then)


def open_file(f, path):
    if not os.path.isfile(path):
        from . import t as tr
        f.toast(tr("home.recent.missing"), error=True)
        return

    def then(window):
        with bpy.context.temp_override(**_override(window)):
            # INVOKE sem seletor (ainda pergunta sobre alterações); undo=True, senão o arquivo não entra em Open Recent.
            bpy.ops.wm.open_mainfile("INVOKE_DEFAULT", True, filepath=path, display_file_selector=False)
    host.close_home(then)


def open_folder(f, folder):
    if os.path.isdir(folder):
        bpy.ops.wm.path_open(filepath=folder)


def copy_path(f, path):
    from . import t as tr
    bpy.context.window_manager.clipboard = path
    f.toast(tr("home.menu.copied"))


def remove_recent(f, path):
    """Tira o arquivo dos recentes do Blender: reescreve o recent-files.txt e manda reler (wm.read_history)."""
    from . import data, thumbs
    from . import t as tr
    history = os.path.join(bpy.utils.user_resource("CONFIG"), "recent-files.txt")
    keep = [p for p in thumbs.recent_blends() if p != path]
    try:
        with open(history, "w", encoding="utf-8") as handle:
            handle.writelines(p + "\n" for p in keep)
        bpy.ops.wm.read_history()
    except Exception as error:
        f.toast("%s %s" % (tr("home.error_prefix"), error), error=True)
        return
    data.refresh()
    f.toast(tr("home.menu.removed"))


def import_character(f, ident, name, choices=None):
    """Personagem do jogo (aba Personagens): importa na cena aberta COM a Home aberta (erro = aviso na Home, que
    continua aberta); deu certo = fecha a Home e enquadra o personagem. Avisos (anexo sem modelo...) vão pra barra
    de status do Blender, como no File > Import. Num timer: fora do clique e do draw handler da Home.
    choices = escolhas do painel de opções (catalog.pick_attachments + "body"); None = o padrão do jogo."""
    import json
    from . import t as tr
    from ...common import game_found
    if not game_found():
        f.toast(tr("model.error.no_game"), error=True)
        return
    if _importing:                         # clique duplo: um import só
        return
    f.toast(tr("home.characters.importing").format(name=name))
    ptr = host._host[0].window.as_pointer() if host.is_open() else None

    def run():
        _importing.clear()
        window = host._find_window(ptr) if ptr else None
        if window is None:
            wm = bpy.context.window_manager
            window = wm.windows[0] if wm.windows else None
        if window is None:
            return None
        try:
            with bpy.context.temp_override(**_override(window)):
                obj = bpy.context.view_layer.objects.active
                if obj is not None and obj.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                # "EXEC_DEFAULT", True = com passo de undo (Ctrl+Z desfaz o import inteiro)
                result = bpy.ops.hyblend.import_character("EXEC_DEFAULT", True, character_id=ident,
                                                          choices=json.dumps(choices) if choices else "")
        except RuntimeError as error:          # report ERROR do operador vira exceção no Python
            host.toast(str(error).replace("Error: ", "", 1).strip(), error=True)
            return None
        if "FINISHED" in result:
            host.close_home(_frame_selected)
        return None
    _importing.append(run)
    bpy.app.timers.register(run, first_interval=0.05)


def cancel():
    for fn in _importing:
        if bpy.app.timers.is_registered(fn):
            bpy.app.timers.unregister(fn)
    _importing.clear()


def _frame_selected(window):
    """Depois de fechar a Home: enquadra o que foi importado (fica selecionado) na maior 3D Viewport."""
    ctx = _override(window)
    if ctx.get("area") is None or ctx["area"].type != "VIEW_3D" or ctx.get("region") is None:
        return
    with bpy.context.temp_override(**ctx):
        try:
            bpy.ops.view3d.view_selected()
        except RuntimeError:
            pass


def open_url(f, url):
    """Links (YouTube, GitHub): abrem no navegador, a Home continua aberta."""
    if url:
        bpy.ops.wm.url_open(url=url)


def preferences(f=None):
    def then(window):
        with bpy.context.temp_override(**_override(window)):
            # Mesmo operador da engrenagem do N-Panel (Preferences do Toolkit).
            bpy.ops.hytale.open_addon_preferences()
    host.close_home(then)
