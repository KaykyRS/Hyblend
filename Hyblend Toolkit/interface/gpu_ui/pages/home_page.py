"""Home do Hyblend em tela cheia.

  ┌────────────────────────────────────────────────────────────────────┐
  │ fundo do jogo (Zone*Blurred) + GradientOverlay da esquerda          │
  │  HYBLEND             ┌──────────── ornamento ─────────────┐   [X]   │
  │  BLENDER + HYTALE    │ TÍTULO DOURADO / subtítulo          │         │
  │  [ NOVO ] [ ABRIR ]  │ ─────────────────────────────────── │         │
  │                      │ conteúdo da seção (rola)           ▐│         │
  │  ─ RECENTES          │                                     │         │
  │    PERSONAGENS       └──────────── ornamento ─────────────┘         │
  │    APRENDER                                                         │
  │    ADD-ONS                                                          │
  │    CHANGELOG          ESC · IR PARA O BLENDER                [WIP]  │
  │  PREFERÊNCIAS / IR PARA O BLENDER / [x] Mostrar ao abrir            │
  │ TRUPE FORGE                                                         │
  └────────────────────────────────────────────────────────────────────┘

Visual dos .ui do menu do jogo: itens (HomePage.ui), cards de arquivo (Adventure/WorldTile.ui),
cards em pé (GameModeTile) e a mesma moldura do Toolkit.
build/layout/draw rodam no draw handler (nada de bpy.data); ações em interface/home/actions.py, dados em interface/home/.
"""

import random

from ... import home as home_pkg
from ...home import actions, addons, characters, data, releases, videos
from ...welcome import addon_version
from .. import game, home_host as host, markdown
from ..framework import renderer
from ..framework.core import (Button, Column, Fade, Label, Rect, Row, ScrollView, Segmented, Spacer, Style, TextField,
                             Widget, fit_text, heading, skin, wrap_text)
from ..framework.motion import forget, mix
from ..app import GOLD_TITLE, HARDCORE_RED, MENU_GOLD_LEFT, MENU_GOLD_RIGHT, MENU_TEXT, TILE_TEXT
from ..richtext import RichText
from ..widgets import CheckBox, CheckLabel, Ornament, Paragraph, card

PAGES = ("RECENT", "CHARACTERS", "LEARNING", "ADDONS", "CHANGELOG")      # ordem do menu
# Páginas ainda fechadas (escuras, "Em breve"); pra liberar tire daqui.
COMING_SOON = set()
_session = {"page": "RECENT", "background": None,      # sobrevive entre aberturas (mesma sessão)
            "changelog": "ALL",                         # filtro do Changelog: "ALL" ou prefixo de releases.TAG_PREFIXES
            "characters": "ALL"}                        # filtro dos Personagens: "ALL" ou characters.GROUPS


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


# --- Abertura (fora do desenho): escolhe o fundo, relê os recentes ---

def _prepare_art():
    """Escolhe o fundo e enfileira a arte da Home pra decodificar."""
    p = home_pkg.prefs()
    zone = getattr(p, "home_background", "ZONE3") if p else "ZONE3"
    if p is not None and p.home_background_mode == "RANDOM":
        zone = random.choice(game.BACKGROUNDS)
    blur = bool(getattr(p, "home_background_blur", True)) if p else True
    _session["background"] = "bg_%s%s" % (zone.lower(), "_blur" if blur else "")
    path = game.art(_session["background"])[0]
    if path:
        renderer.allow_full_res(path)
    # Arte só da Home (fora do sync); só o fundo escolhido, antes dos PNGs do N-Panel.
    others = [game.art(name)[0] for name in sorted(game.HOME_ART) if not name.startswith("bg_")]
    renderer.preload([p_ for p_ in [path] + others if p_])
    game.sync()


def preload():
    """Pré-carga no register; o on_open seguinte usa o mesmo fundo (o aleatório não sorteia de novo)."""
    _prepare_art()
    _session["preloaded"] = True


def discard_preload():
    """A Home não abriu depois do preload(): solta o fundo da memória."""
    if _session.pop("preloaded", False):
        release()


def on_open(page=None):
    if not _session.pop("preloaded", False):
        _prepare_art()
    if page in PAGES and page not in COMING_SOON:
        _session["page"] = page
    _session["changelog"] = _session["characters"] = "ALL"      # os filtros sempre abrem em "Todos"
    data.refresh()
    addons.scan()                      # Add-ons: o que está instalado (manifests no disco)
    releases.refresh()                 # Changelog/Add-ons: busca em segundo plano se o cache estiver velho
    videos.refresh()                   # Aprender: playlist do YouTube (idem)
    if _session["page"] == "CHARACTERS":
        characters.refresh()           # Personagens: catálogo do Assets.zip (timer); senão só ao entrar na aba


def release():
    """Home fechou: tira o fundo (1920x1080, ~16 MB) da GPU."""
    path = background_path()
    if path:
        renderer.drop_image(path)


def background_path():
    name = _session["background"] or "bg_zone3_blur"
    return game.art(name)[0]


# --- Medidas da tela (iguais no build e no layout) ---

class Metrics:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.margin = clamp(h * 0.045, 18.0, 52.0)
        self.left_w = clamp(w * 0.29, 300.0, 560.0)
        self.left_pad = clamp(self.left_w * 0.16, 30.0, 84.0)
        self.panel = Rect(self.left_w, self.margin, max(200.0, w - self.left_w - self.margin),
                          max(200.0, h - 2 * self.margin))
        self.body_pad = (34.0, 26.0, 30.0, 26.0)
        # largura útil do conteúdo (descontando moldura, padding e barra de rolagem)
        self.inner_w = max(160.0, self.panel.w - self.body_pad[0] - self.body_pad[2] - ScrollView.BAR)


# --- Widgets da Home ---

class HomeScreen(Widget):
    """Raiz: posiciona os blocos por medidas absolutas (não é flex)."""

    def __init__(self, metrics, background, left, panel, overlays):
        super().__init__(key="home", children=[background, left, panel] + [o for o in overlays if o])
        self.m, self.background, self.left, self.panel_widget = metrics, background, left, panel
        self.overlays = [o for o in overlays if o]

    def _extent(self, f, width):
        return (self.m.h, self.m.h, self.m.h)

    def layout(self, f, rect, clip=None):
        super().layout(f, rect, clip)
        m = self.m
        self.background.layout(f, rect)
        self.left.layout(f, Rect(m.left_pad, m.margin, m.left_w - m.left_pad - 28, m.h - 2 * m.margin))
        self.panel_widget.layout(f, m.panel)
        for widget in self.overlays:
            widget.layout(f, widget.place(m))


class Background(Widget):
    """Fundo do jogo (cover) escurecido + GradientOverlay do menu principal
    (750x1080 no jogo) atrás da coluna da esquerda + vinheta embaixo."""

    def draw(self, f):
        th, r, rect = f.theme, f.renderer, self.rect
        if not r.image(rect, background_path(), fit="cover", smooth=True):
            r.rect(rect, th.canvas)
        r.rect(rect, th.canvas[:3] + (0.30,))                          # tom azul-marinho por cima
        width = min(rect.w * 0.62, 750.0 * rect.h / 1080.0 * 1.15)
        if not r.image(Rect(rect.x, rect.y, width, rect.h), game.art("menu_gradient")[0], fit="stretch",
                       smooth=True):
            r.gradient(Rect(rect.x, rect.y, width, rect.h), th.canvas[:3] + (0.85,),   # reserva procedural
                       th.canvas[:3] + (0.0,), power=1.5, horizontal=True)
        # vinheta de baixo: degradê contínuo no shader (antes eram 10 faixas
        # sobrepostas em 0,5 px -- degraus e linhas finas nas emendas)
        r.gradient(Rect(rect.x, rect.y, rect.w, rect.h * 0.22),
                   (0.02, 0.03, 0.05, 0.45), (0.02, 0.03, 0.05, 0.0), power=2.0)


class Logo(Widget):
    """HYBLEND com BLENDER + HYTALE embaixo e a versão na mesma linha (desce se não couber)."""

    VERSION_SIZE = 11.0
    VERSION_INDENT = 10.0       # a versão começa um pouco pra dentro do "H" (pedido do autor)

    def __init__(self, width, subtitle, version):
        super().__init__(style=Style())
        self.size = clamp(width * 0.215, 42.0, 86.0)
        self.subtitle, self.version = subtitle, version
        self._inline = True

    def _parts(self):
        size = self.size
        sub = max(11.0, size * 0.2)
        return size, sub, size * renderer.CAP_RATIO, sub * renderer.CAP_RATIO

    def fit(self, f, width):
        """Tela pequena: o título encolhe até caber na coluna. Devolve a
        largura do "HYBLEND" (NOVO/ABRIR e o subtítulo centralizam por ela)."""
        natural = f.renderer.text_width("HYBLEND", self.size, "Title")
        if natural > width > 0:
            self.size = max(28.0, self.size * width / natural)
        return f.renderer.text_width("HYBLEND", self.size, "Title")

    def _widths(self, f):
        """(largura do HYBLEND, do subtítulo, da versão)."""
        r = f.renderer
        size, sub, _, _ = self._parts()
        return (r.text_width("HYBLEND", size, "Title"), r.text_width(self.subtitle, sub, "Title", sub * 0.22),
                r.text_width(self.version, self.VERSION_SIZE, "Bold"))

    def _extent(self, f, width):
        self.fit(f, width)
        size, sub, cap, sub_cap = self._parts()
        logo_w, sub_w, ver_w = self._widths(f)
        # cabe a versão à esquerda do subtítulo centralizado (com folga)?
        self._inline = (logo_w - sub_w) / 2 >= self.VERSION_INDENT + ver_w + 10
        h = cap + size * 0.28 + sub_cap + (0 if self._inline else 20) + 6
        return (h, h, h)

    def measure(self, f, max_w):
        return (max_w, self.extent(f, max_w)[1])

    def draw(self, f):
        th, r, rect = f.theme, f.renderer, self.rect
        size, sub, cap, sub_cap = self._parts()
        logo_w, sub_w, _ = self._widths(f)
        top = rect.top
        r.text(Rect(rect.x - 2, top - cap, rect.w + 40, cap), "HYBLEND", (1, 1, 1, 1), size=size,
               weight="Title", truncate=False, shadow=((0.0, 0.0, 0.0, 0.55), 2.0, -3.0))
        base = top - cap - size * 0.28 - sub_cap               # linha de base do subtítulo
        r.text(Rect(rect.x + max(0.0, (logo_w - sub_w) / 2), base, sub_w + 40, sub_cap), self.subtitle,
               GOLD_TITLE, size=sub, weight="Title", tracking=sub * 0.22, truncate=False,
               shadow=((0.0, 0.0, 0.0, 0.6), 1.0, -1.0))
        ver_cap = self.VERSION_SIZE * renderer.CAP_RATIO
        ver_base = base if self._inline else base - 20         # mesma linha de base do subtítulo
        r.text(Rect(rect.x + self.VERSION_INDENT, ver_base, rect.w, ver_cap), self.version, th.text_muted[:3] + (0.8,),
               size=self.VERSION_SIZE, weight="Bold", truncate=False)


class ActionButton(Button):
    """NOVO / ABRIR: botões do jogo (Primary azul / Secondary) maiores."""

    def _label(self, th):
        text, weight, tracking = heading(th, self.text)
        return text, weight, 1.0, 13.5


class MenuItem(Widget):
    """Item do menu (@PrimaryButton do HomePage.ui): vai da borda até o fim do texto, hover com Runes.png;
    texto Lexend em degradê (azul-claro; hover laranja), 30 -> 37 no hover."""
    interactive = True
    GROW = 37.0 / 30.0 - 1.0

    DISABLED = 0.32           # opacidade do item "em breve" (escuro, sem hover)

    def __init__(self, key, text, on_click, active=False, size=28.0, height=50.0, tooltip=None, enabled=True):
        super().__init__(key, Style(height=height), tooltip)
        self.text, self.callback, self.active, self.size = text.upper(), on_click, active, size
        self.enabled = enabled
        self._base = size
        self._hit_w = None

    def measure(self, f, max_w):
        return (max_w, self.style.height)

    def _text_w(self, f, size):
        return f.renderer.text_width(self.text, size, "Title", size * 0.04)

    def layout(self, f, rect, clip=None):
        super().layout(f, rect, clip)
        # coluna estreita: o texto (já crescido pelo hover) nunca passa da coluna
        self.size = self._base
        widest = self._text_w(f, self.size * (1 + self.GROW))
        if widest > rect.w > 0:
            self.size *= rect.w / widest
        self._hit_w = self._text_w(f, self.size * (1 + self.GROW)) + 24

    def hit(self, x, y):
        # só a faixa do texto (+ folga): o resto da linha não é botão
        if not self.visible_at(x, y):
            return None
        return self if x <= self.rect.x + (self._hit_w or self.rect.w) else None

    def draw(self, f):
        r, rect = f.renderer, self.rect
        live = self.enabled
        h = f.animate(self.key + ".hover", 1.0 if (live and f.hover == self.key) else 0.0, 0.14)
        p = f.animate(self.key + ".press", 1.0 if (live and f.pressed == self.key) else 0.0, 0.06)
        a = f.animate(self.key + ".active", 1.0 if self.active else 0.0, 0.25)
        lit = max(h, a)                                                  # dourado (hover ou página atual)
        size = self.size * (1.0 + self.GROW * h)
        tracking = size * 0.04
        text_w = self._text_w(f, size)
        cap = size * renderer.CAP_RATIO
        cy = rect.y + rect.h / 2
        if lit > 0.01:
            # Runes.png = fundo do botão: da borda da tela (x=0) até o fim do texto,
            # altura do botão (60 no jogo pra fonte 30 = 2x o tamanho).
            band_h = self.size * 2.0 * (1.0 + self.GROW * h)
            old, r.opacity = r.opacity, r.opacity * lit
            if not r.image(Rect(0.0, cy - band_h / 2, rect.x + text_w, band_h), game.art("menu_runes")[0],
                           fit="stretch"):
                r.rect(Rect(0.0, cy - 1.0, rect.x - 12, 2.0), MENU_GOLD_RIGHT[:3] + (0.6,))
            r.opacity = old
        if lit < 0.01:
            # parado: cor única (azul-claro) -> UMA chamada de desenho pro item todo
            color = mix(MENU_TEXT, (0.73, 0.72, 0.72, 1.0), p)
            shade = 0.5
            if not live:
                color, shade = color[:3] + (color[3] * self.DISABLED,), 0.5 * self.DISABLED
            r.text(Rect(rect.x, cy - cap / 2, text_w + 20, cap), self.text, color, size=size, weight="Title",
                   tracking=tracking, truncate=False, shadow=((0.0, 0.0, 0.0, shade), 1.5, -2.0))
            return
        # dourado: letra por letra -- a cor de cada letra = o degradê na posição dela
        step = max(1, round(tracking * r.scale)) / r.scale if tracking else 0.0
        x = rect.x
        for i, ch in enumerate(self.text):
            t = (x - rect.x) / max(text_w, 1.0)
            color = mix(MENU_TEXT, mix(MENU_GOLD_LEFT, MENU_GOLD_RIGHT, t), lit)
            color = mix(color, (0.73, 0.72, 0.72, 1.0), p)                # Pressed #bbb9b9
            if ch != " ":
                r.text(Rect(x, cy - cap / 2, size * 2, cap), ch, color, size=size, weight="Title",
                       truncate=False, shadow=((0.0, 0.0, 0.0, 0.5), 1.5, -2.0))
            x = rect.x + r.text_width(self.text[:i + 1], size, "Title") + step * (i + 1)

    def on_click(self, f, x, y):
        if self.callback and self.enabled:
            self.callback(f)


class Placed(Widget):
    """Widget com posição absoluta calculada a partir das Metrics."""

    def __init__(self, child, place):
        super().__init__(children=[child])
        self.place = place

    def layout(self, f, rect, clip=None):
        super().layout(f, rect, clip)
        self.children[0].layout(f, rect, clip)


class FreeText(Widget):
    def __init__(self, text, size, color, weight="Title", tracking=0.0, align="LEFT"):
        super().__init__()
        self.text, self.size, self.color, self.weight, self.tracking, self.align = (text, size, color, weight,
                                                                                    tracking, align)

    def draw(self, f):
        f.renderer.text(self.rect, self.text, self.color, size=self.size, weight=self.weight,
                        tracking=self.tracking, align=self.align, truncate=False)


class WipBadge(Widget):
    """Selo WIP do jogo (Common/WIPLogo) no canto do painel."""

    def __init__(self, tooltip):
        super().__init__(key="home.wip", tooltip=tooltip)

    def draw(self, f):
        r = f.renderer
        h = f.animate(self.key + ".hover", 1.0 if f.hover == self.key else 0.0, 0.14)
        rect = self.rect.expand(2 * h)
        r.shadow(rect.expand(-10), 20, f.theme.shadow[:3] + (0.5,), blur=14, dy=-3)
        if not r.image(rect, game.art("wip_logo")[0], fit="contain"):
            r.icon(rect, "experimental", f.theme.warning)


# ---- painel --------------------------------------------------------------

class PanelFrame(Column):
    """[ornamento, corpo (ContainerPatch opaco), ornamento]; o de cima é
    desenhado POR ÚLTIMO (a metade vazia do PNG cai por cima do corpo)."""

    def draw(self, f):
        for child in self.children[1:] + self.children[:1]:
            child.draw(f)


class PanelBody(Column):
    """Corpo com a moldura do jogo; o topo usa a mesma moldura espelhada (o PNG só tem o chanfro embaixo)."""

    def draw_box(self, f):
        s, r, rect = self.style, f.renderer, self.rect
        if not s.frame:
            return super().draw_box(f)
        path, slices, scale = s.frame
        if s.shadow:
            r.shadow(rect, s.radius, f.theme.shadow)
        edge = slices[1] * scale                          # altura lógica da borda (46 px @2x -> 23)
        top = Rect(rect.x, rect.top - edge, rect.w, edge)
        rest = Rect(rect.x, rect.y, rect.w, rect.h - edge)
        drew = False
        for clip, flip in ((rest, False), (top, True)):
            r.push_clip(clip if self.clip is None else self.clip.intersect(clip))
            try:
                if s.frame_base:
                    r.nine_slice(rect, path, slices, scale=scale, tint=s.frame_base, silhouette=True, flip_y=flip)
                drew = r.nine_slice(rect, path, slices, scale=scale, flip_y=flip) or drew
            finally:
                r.pop_clip()
        if not drew:
            r.rect(rect, s.background or (0, 0, 0, 0), radius=s.radius, border=s.border)


class PageTitle(Widget):
    """Título dourado + subtítulo cinza em caixa alta ("SELECIONE UM MUNDO")."""

    def __init__(self, title, subtitle):
        super().__init__(style=Style(height=62.0, flex=1))
        self.title, self.subtitle = title.upper(), subtitle.upper()

    def measure(self, f, max_w):
        return (max_w, 62.0)

    def draw(self, f):
        th, r, rect = f.theme, f.renderer, self.rect
        size, tracking = fit_text(r, self.title, rect.w, 30.0, "Title", 1.2, min_size=18.0)
        cap = size * renderer.CAP_RATIO
        top = rect.top - 6
        r.text(Rect(rect.x, top - cap, rect.w, cap), self.title, GOLD_TITLE, size=size, weight="Title",
               tracking=tracking, shadow=((0.0, 0.0, 0.0, 0.5), 1.0, -1.5))
        r.text(Rect(rect.x, top - cap - 12 - 13 * renderer.CAP_RATIO, rect.w, 13 * renderer.CAP_RATIO),
               self.subtitle, th.text_muted, size=13.0, weight="Medium", tracking=0.6)


class Divider(Widget):
    def __init__(self):
        super().__init__(style=Style(height=9.0))

    def draw(self, f):
        th, r, rect = f.theme, f.renderer, self.rect
        r.rect(Rect(rect.x, rect.y + rect.h / 2 - 0.5, rect.w, 1.0), th.border[:3] + (0.55,))


class SectionLabel(Widget):
    def __init__(self, text, detail=""):
        super().__init__(style=Style(height=22.0))
        self.text, self.detail = text.upper(), detail

    def draw(self, f):
        th, r, rect = f.theme, f.renderer, self.rect
        r.text(rect, self.text, th.text_muted, size=12.0, weight="Title", tracking=0.9)
        if self.detail:
            w = r.text_width(self.text, 12.0, "Title", 0.9)
            r.text(Rect(rect.x + w + 10, rect.y, rect.w - w - 10, rect.h), self.detail,
                   th.text_muted[:3] + (0.6,), size=11.5, weight="Bold")


# ---- cards ---------------------------------------------------------------

def _pressable(widget, f):
    """(hover, press) animados de um widget interativo."""
    h = f.animate(widget.key + ".hover", 1.0 if f.hover == widget.key else 0.0, 0.12)
    p = f.animate(widget.key + ".press", 1.0 if (f.hover == widget.key and f.pressed == widget.key) else 0.0,
                  0.06)
    return h, p


def _image_or_placeholder(r, rect, path, radius=0.0):
    """Miniatura (ampliação suave: é foto da cena, não pixel art) ou o
    NoPreview do jogo; sem nada, um cinza."""
    if path and r.image(rect, path, fit="cover", radius=radius, smooth=True):
        return True
    if r.image(rect, game.art("no_preview")[0], fit="cover", radius=radius):
        return False
    r.rect(rect, (0.16, 0.2, 0.27, 1.0), radius=radius)
    return False


class FileTile(Widget):
    """Card de arquivo recente = card de mundo do jogo (WorldTile.ui)."""
    interactive = True

    def __init__(self, key, item, t, on_click, style):
        super().__init__(key, style, tooltip=lambda: t("home.recent.tooltip_open").format(
            name=item["name"], path=item["path"]))
        self.item, self.t, self.callback = item, t, on_click

    def draw(self, f):
        th, r = f.theme, f.renderer
        h, p = _pressable(self, f)
        rect = self.rect.expand(-1.2 * p)
        k = rect.w / 311.0
        item = self.item
        old = r.opacity
        if not item["exists"]:
            r.opacity = old * 0.55
        _image_or_placeholder(r, rect, item["thumb"], radius=3 * k)
        part = "world_tile_hover" if h > 0.5 else "world_tile"
        if not r.image(rect, game.art(part)[0], fit="stretch"):
            r.rect(Rect(rect.x, rect.y, rect.w, 62 * k), th.canvas[:3] + (0.85,))
            r.rect(rect, (0, 0, 0, 0), radius=3, border=mix(th.border, th.primary, h))
        name_size = clamp(18 * k, 11.0, 20.0)
        date_size = clamp(11 * k, 8.5, 12.0)
        badge_w = 69 * k
        r.text(Rect(rect.x + 11 * k, rect.y + 47 * k, rect.w - 22 * k - badge_w * 0.6, 24 * k),
               item["name"].upper(), TILE_TEXT, size=name_size, weight="Bold")
        r.opacity = old
        if item["exists"]:
            when = data.relative_time(item["mtime"], self.t).upper()
            r.text(Rect(rect.x + 11 * k, rect.y + 13 * k, rect.w * 0.6, 16 * k), when, TILE_TEXT,
                   size=date_size, weight="Bold")
            badge = Rect(rect.right - 7 * k - badge_w, rect.y + 9 * k, badge_w, 60 * k)
            r.image(badge, game.art("mode_icon_creative")[0], fit="contain")
        else:
            r.text(Rect(rect.x + 11 * k, rect.y + 13 * k, rect.w - 22 * k, 16 * k),
                   self.t("home.recent.missing").upper(), HARDCORE_RED, size=date_size, weight="Bold")

    def on_click(self, f, x, y):
        self.callback(f)

    def on_context(self, f, x, y):
        recent_menu(f, x, y, self.item, self.t)


class EmptyTile(Widget):
    """Espaço livre da grade (EmptyWorldTilePatch do jogo)."""

    def draw(self, f):
        if not skin(f, self.rect, "world_tile_empty", opacity=0.9):
            f.renderer.rect(self.rect, (1, 1, 1, 0.025), radius=3)


class ThumbBox(Widget):
    """Miniatura grande do card "Último arquivo" (clique abre; direito = menu)."""
    interactive = True

    def __init__(self, item, t, style):
        super().__init__("home.hero.thumb", style, tooltip=lambda: t("home.recent.tooltip_open").format(
            name=item["name"], path=item["path"]))
        self.item, self.t = item, t

    def draw(self, f):
        th, r, rect = f.theme, f.renderer, self.rect
        h, _ = _pressable(self, f)
        r.shadow(rect, 3, th.shadow[:3] + (0.5,), blur=10, dy=-3)
        _image_or_placeholder(r, rect, self.item["thumb"], radius=3)
        r.rect(rect, (0, 0, 0, 0), radius=3, border=mix(th.border, th.primary, h))
        chip = Rect(rect.x + 10, rect.top - 34, 24, 24)
        r.rect(chip, th.canvas[:3] + (0.82,), radius=3)
        r.icon(chip.inset(4, 4, 4, 4), "history", GOLD_TITLE)

    def on_click(self, f, x, y):
        if self.item["exists"]:
            actions.open_file(f, self.item["path"])

    def on_context(self, f, x, y):
        recent_menu(f, x, y, self.item, self.t)


# ---- menu de contexto ------------------------------------------------------

def recent_menu(f, x, y, item, t):
    """Clique direito num recente: abrir pasta / copiar caminho / remover da lista."""
    path, folder = item["path"], item["folder"]
    f.state["_popup"] = {"x": x, "y": y, "entries": (
        ("folder", t("home.menu.open_folder"), lambda f: actions.open_folder(f, folder), item["exists"]),
        ("copy", t("home.menu.copy_path"), lambda f: actions.copy_path(f, path), True),
        ("trash", t("home.menu.remove"), lambda f: actions.remove_recent(f, path), True),
    )}


class ContextMenu(Widget):
    """Menu flutuante no mouse. Por baixo, um "fundo" invisível do tamanho da
    tela: clique fora fecha o menu sem clicar no que está atrás."""
    ROW, PAD, ICON = 32.0, 6.0, 14.0

    def __init__(self, popup):
        self.popup = popup
        entries = [_MenuEntry("home.menu.%d" % i, icon, label, run, enabled)
                   for i, (icon, label, run, enabled) in enumerate(popup["entries"])]
        super().__init__(key="home.menu", children=[_MenuBackdrop()] + entries)
        self.box = Rect(0, 0, 0, 0)

    def layout(self, f, rect, clip=None):
        super().layout(f, rect, clip)
        r = f.renderer
        entries = self.children[1:]
        text_w = max((r.text_width(e.label, 12.5, "Bold") for e in entries), default=0.0)
        w = max(200.0, text_w + self.ICON + 3 * 12)
        h = len(entries) * self.ROW + 2 * self.PAD
        # abre pra baixo/direita do mouse; perto da borda, vira pro outro lado
        x, y = self.popup["x"], self.popup["y"]
        bx = x + 2 if x + 2 + w <= rect.right - 8 else x - 2 - w
        top = min(y - 2 if y - 2 - h >= rect.y + 8 else y + 2 + h, rect.top - 8)
        self.box = Rect(clamp(bx, rect.x + 8, rect.right - w - 8), top - h, w, h)
        self.children[0].layout(f, rect)
        for i, entry in enumerate(entries):
            entry.layout(f, Rect(self.box.x + self.PAD, self.box.top - self.PAD - (i + 1) * self.ROW,
                                 w - 2 * self.PAD, self.ROW))

    def draw(self, f):
        th, r, box = f.theme, f.renderer, self.box
        r.shadow(box, 4, th.shadow, blur=16, dy=-4)
        r.rect(box, th.canvas[:3] + (0.98,), radius=4, border=th.border)
        r.rect(Rect(box.x + 1, box.top - 2, box.w - 2, 1), GOLD_TITLE[:3] + (0.35,))   # filete do jogo
        for child in self.children[1:]:
            child.draw(f)


class _MenuBackdrop(Widget):
    interactive = True

    def __init__(self):
        super().__init__(key="home.menu.backdrop")

    def on_click(self, f, x, y):
        f.state.pop("_popup", None)


class _MenuEntry(Widget):
    interactive = True

    def __init__(self, key, icon, label, run, enabled):
        super().__init__(key=key)
        self.icon, self.label, self.run, self.enabled = icon, label, run, enabled

    def draw(self, f):
        th, r, rect = f.theme, f.renderer, self.rect
        h = f.animate(self.key + ".hover", 1.0 if (f.hover == self.key and self.enabled) else 0.0, 0.1)
        if h > 0.01:
            r.rect(rect, mix(th.canvas, th.primary, 0.35)[:3] + (h,), radius=3)
        color = mix(th.text, GOLD_TITLE, h) if self.enabled else th.text_muted[:3] + (0.45,)
        size = ContextMenu.ICON
        r.icon(Rect(rect.x + 10, rect.y + (rect.h - size) / 2, size, size), self.icon, color)
        r.text(Rect(rect.x + 10 + size + 10, rect.y, rect.w - size - 26, rect.h), self.label, color,
               size=12.5, weight="Bold")

    def on_click(self, f, x, y):
        f.state.pop("_popup", None)
        if self.enabled:
            self.run(f)


def context_menu(f):
    popup = f.state.get("_popup")
    if not popup:
        return None
    return Placed(ContextMenu(popup), lambda mm: Rect(0, 0, mm.w, mm.h))


class CharacterTile(Widget):
    """Card em pé (GameModeTile do jogo): imagem do personagem (ou o placeholder [X]) + nome."""
    interactive = True
    SLICES = (64, 64, 64, 64)

    def __init__(self, key, name, kind, selected, on_click, style, image=""):
        super().__init__(key, style, tooltip=name)
        self.name, self.kind, self.selected, self.callback = name, kind, selected, on_click
        self.image = image        # PNG no disco ("" = placeholder); decodificado pelo renderer no timer dele

    def draw(self, f):
        th, r = f.theme, f.renderer
        h, p = _pressable(self, f)
        sel = f.animate(self.key + ".sel", 1.0 if self.selected else 0.0, 0.18)
        rect = self.rect.expand(-1.2 * p)
        scale = min(0.32, rect.w / 863.0 * 1.1)
        base = game.art("mode_tile")[0]
        drew = r.nine_slice(rect, base, self.SLICES, scale=scale)
        if drew and h > 0.01:
            r.nine_slice(rect, game.art("mode_tile_hover")[0], self.SLICES, scale=scale, opacity=h)
        if drew and sel > 0.01:
            r.nine_slice(rect, game.art("mode_tile_selected")[0], self.SLICES, scale=scale, opacity=sel)
        if not drew:
            r.rect(rect, th.surface, radius=3, border=mix(mix(th.border, th.primary, h), GOLD_TITLE, sel))
        # área da imagem: o PNG do personagem; enquanto não existe/decodifica, o placeholder [X]
        art = rect.inset(14, 14, 14, 58)
        r.rect(art, (1, 1, 1, 0.03 + 0.02 * h), radius=2)
        ready = bool(self.image) and r.texture(self.image) is not None
        shown = f.animate(self.key + ".img", 1.0 if ready else 0.0, 0.25)   # já pronta ao aparecer: sem fade
        if shown < 0.999:
            x_size = min(art.w, art.h) * 0.42
            r.icon(Rect(art.x + (art.w - x_size) / 2, art.y + (art.h - x_size) / 2, x_size, x_size), "close",
                   mix(th.text_muted, GOLD_TITLE, max(h * 0.5, sel))[:3] + ((0.32 + 0.25 * h) * (1 - shown),))
        if ready:
            r.image(art.inset(6, 6, 6, 6), self.image, fit="contain", smooth=True, opacity=shown)
        name, weight, tracking = heading(th, self.name)
        size, tracking = fit_text(r, name, rect.w - 24, 15.0, weight, 0.6, min_size=10.0)
        r.text(Rect(rect.x + 12, rect.y + 28, rect.w - 24, 18), name, mix(TILE_TEXT, GOLD_TITLE, sel),
               size=size, weight=weight, tracking=tracking, align="CENTER")
        r.text(Rect(rect.x + 12, rect.y + 12, rect.w - 24, 12), self.kind.upper(), th.text_muted, size=9.5,
               weight="Bold", align="CENTER", tracking=0.5)

    def on_click(self, f, x, y):
        self.callback(f)


class VideoCard(Widget):
    """Card de vídeo (estilo dos cards de notícia do launcher): miniatura do YouTube + play, duração no selo."""
    interactive = True
    TEXT_H = 92.0

    def __init__(self, key, video, lang, chip, on_click, style):
        self.title = videos.text(video["title"], lang)
        self.desc = videos.text(video.get("description"), lang)
        super().__init__(key, style, tooltip=self.title)
        self.video, self.chip, self.callback = video, chip, on_click

    def draw(self, f):
        th, r = f.theme, f.renderer
        h, p = _pressable(self, f)
        rect = self.rect.expand(-1.0 * p)
        if not skin(f, rect, "card"):
            r.rect(rect, th.surface, radius=4, border=th.border)
        if h > 0.01:
            r.rect(rect.expand(-1), (0, 0, 0, 0), radius=3, border=GOLD_TITLE[:3] + (0.55 * h,), border_width=1.5)
        thumb = Rect(rect.x + 8, rect.y + self.TEXT_H, rect.w - 16, rect.h - self.TEXT_H - 8)
        real = _image_or_placeholder(r, thumb, self.video.get("thumb") or None, radius=2)
        shade = 0.22 if real else 0.38                                       # miniatura de verdade: menos escuro
        r.rect(thumb, (0.02, 0.04, 0.08, shade - 0.12 * h), radius=2)
        d = clamp(thumb.h * 0.36, 34.0, 64.0) * (1 + 0.06 * h)                # botão de play
        circle = Rect(thumb.x + (thumb.w - d) / 2, thumb.y + (thumb.h - d) / 2, d, d)
        r.shadow(circle, d / 2, th.shadow, blur=10, dy=-2)
        r.rect(circle, mix(th.primary, th.primary_hover, h), radius=d / 2, border=(1, 1, 1, 0.35))
        icon = d * 0.42
        r.icon(Rect(circle.x + (d - icon) / 2 + d * 0.04, circle.y + (d - icon) / 2, icon, icon), "play",
               (1, 1, 1, 1))
        if self.chip:                    # duração (ou, sem ela na lista, quando saiu)
            dw = r.text_width(self.chip, 10.5, "Bold") + 12
            chip = Rect(thumb.right - dw - 6, thumb.y + 6, dw, 18)
            r.rect(chip, th.canvas[:3] + (0.88,), radius=2)
            r.text(chip, self.chip, th.text, size=10.5, weight="Bold", align="CENTER")
        title, desc = self.title, self.desc
        r.text(Rect(rect.x + 12, rect.y + self.TEXT_H - 32, rect.w - 24, 20), title,
               mix(th.text, GOLD_TITLE, h), size=14.5, weight="Bold")
        lines = wrap_text(r, desc, rect.w - 24, 11.5)[:2]
        top = rect.y + self.TEXT_H - 40
        for line in lines:
            r.text(Rect(rect.x + 12, top - 16, rect.w - 24, 16), line, th.text_muted, size=11.5)
            top -= 16

    def on_click(self, f, x, y):
        self.callback(f)


class Pill(Widget):
    def __init__(self, text, color):
        super().__init__(style=Style(height=20.0))
        self.text, self.color = text.upper(), color

    def measure(self, f, max_w):
        return (min(max_w, f.renderer.text_width(self.text, 9.5, "Title", 0.6) + 16), 20.0)

    def draw(self, f):
        r, rect = f.renderer, self.rect
        w = min(rect.w, r.text_width(self.text, 9.5, "Title", 0.6) + 16)
        box = Rect(rect.x, rect.y + (rect.h - 18) / 2, w, 18)
        r.rect(box, self.color[:3] + (0.16,), radius=2, border=self.color[:3] + (0.6,))
        r.text(box, self.text, self.color, size=9.5, weight="Title", tracking=0.6, align="CENTER")


class VersionLabel(Widget):
    def __init__(self, text):
        super().__init__(style=Style(height=34.0))
        self.text = text

    def draw(self, f):
        f.renderer.text(self.rect, self.text, GOLD_TITLE, size=26.0, weight="Title", tracking=0.6,
                        shadow=((0, 0, 0, 0.5), 1.0, -1.5))


# --- Páginas ---

def _grid(widgets, cols, tile_w, tile_h, gap, filler=None, min_rows=0):
    rows = []
    count = max(len(widgets), min_rows * cols)
    count = -(-count // cols) * cols if filler else len(widgets)
    for start in range(0, max(count, 0), cols):
        cells = []
        for i in range(start, start + cols):
            if i < len(widgets):
                cells.append(widgets[i])
            elif filler is not None:
                cells.append(filler(Style(width=tile_w, height=tile_h)))
            else:
                cells.append(Spacer(size=tile_w))
        rows.append(Row(cells, style=Style(height=tile_h, gap=gap)))
    return Column(rows, style=Style(gap=gap))


def _cols(inner_w, min_w, gap, lo, hi):
    cols = int(clamp((inner_w + gap) // (min_w + gap), lo, hi))
    return cols, (inner_w - gap * (cols - 1)) / cols


def page_recent(ui):
    t, m = ui.t, ui.m
    items = data.recent_files()
    if not items:
        return [card(Paragraph(t("home.recent.empty"), size=13, color=ui.theme.text_muted))]
    content = []
    last = items[0]
    hero_h = clamp(m.inner_w * 0.24, 170.0, 250.0)
    thumb_w = hero_h * 16 / 10
    info_w = m.inner_w - 20 - thumb_w - 18 - 8               # card (padding) - miniatura - gap - padding
    button_w = clamp((info_w - 8) / 2, 110.0, 190.0)
    info = [
        Label(t("home.recent.last").upper(), size=11.5, weight="Title", color=GOLD_TITLE, style=Style(height=18)),
        _TitleLine(last["name"].upper()),
        Paragraph(last["path"], size=11, color=ui.theme.text_muted, style=Style()),
        Label(t("home.recent.modified").format(when=data.relative_time(last["mtime"], t))
              + ("  ·  " + data.human_size(last["size"]) if last["exists"] else ""),
              size=12, color=ui.theme.text, style=Style(height=20)),
        Spacer(),
        Row(ActionButton("home.resume", t("home.recent.resume"),
                         lambda f, p=last["path"]: actions.open_file(f, p), icon="play", variant="primary",
                         enabled=last["exists"], style=Style(width=button_w, height=38)),
            ActionButton("home.folder", t("home.recent.open_folder"),
                         lambda f, d=last["folder"]: actions.open_folder(f, d), icon="folder",
                         variant="secondary", enabled=last["exists"], style=Style(width=button_w, height=38)),
            style=Style(gap=8, height=38)),
    ]
    hero = Row(ThumbBox(last, t, Style(width=thumb_w, height=hero_h)),
               Column(info, style=Style(flex=1, gap=6, padding=(4, 4, 4, 2))),
               style=Style(height=hero_h, gap=18))
    content.append(card(hero, key="home.hero"))
    rest = items[1:]
    gap = 16.0
    cols, tile_w = _cols(m.inner_w, 210.0, gap, 2, 5)
    tile_h = tile_w * 297.0 / 311.0
    tiles = [FileTile("home.file.%d" % i, item, t, (lambda f, p=item["path"]: actions.open_file(f, p)),
                      Style(width=tile_w, height=tile_h)) for i, item in enumerate(rest)]
    if rest:
        content.append(SectionLabel(t("home.recent.more"), str(len(rest))))
    content.append(_grid(tiles, cols, tile_w, tile_h, gap, filler=lambda st: EmptyTile(style=st), min_rows=1))
    return content


class _TitleLine(Widget):
    def __init__(self, text):
        super().__init__(style=Style(height=30.0))
        self.text = text

    def draw(self, f):
        r = f.renderer
        size, tracking = fit_text(r, self.text, self.rect.w, 22.0, "Title", 0.6, min_size=13.0)
        r.text(self.rect, self.text, f.theme.text, size=size, weight="Title", tracking=tracking)


def _characters_filter(ui):
    """Abas Todos + characters.GROUPS; sem espaço, a faixa arrasta pros lados (ScrollTabs)."""
    def pick(f, value):
        if value != _session["characters"]:
            _session["characters"] = value
            forget(f.state, "home.page.enter")        # a lista nova entra com o mesmo fade da página
    options = [("ALL", ui.t("home.characters.filter_all"))] + [
        (g, ui.t("home.characters.group." + g.lower())) for g in characters.GROUPS]
    return ScrollTabs("home.char.filter", options, _session["characters"], pick, style=Style(height=34))


def page_characters(ui):
    t, th, m, st = ui.t, ui.theme, ui.m, ui.f.state
    state = characters.status()
    if state == "no_game":
        return [card(Column([
            Paragraph(t("home.characters.no_game"), size=13, color=th.text_muted),
            Row(ActionButton("home.char.prefs", t("home.nav.preferences"), actions.preferences, icon="gear",
                             variant="secondary", style=Style(width=200, height=34)), style=Style(height=34)),
        ], style=Style(gap=12)))]
    if state == "error":
        return [card(Paragraph(t("home.characters.error").format(error=characters.error_text(t)), size=13,
                               color=th.warning))]
    if state != "ready":
        return [card(Paragraph(t("home.characters.loading"), size=13, color=th.text_muted))]
    current = _session["characters"] if _session["characters"] in characters.GROUPS else "ALL"
    query = (st.get("home.char.search") or "").strip()
    items = [c for c in characters.items() if (current == "ALL" or c["group"] == current)
             and (not query or characters.matches(c, query))]
    content = [_characters_filter(ui),
               TextField("home.char.search", t("home.characters.search"), icon="search", style=Style(height=34))]
    if not items:
        empty = t("home.characters.no_match").format(query=query) if query else t("home.characters.empty")
        content.append(card(Paragraph(empty, size=13, color=th.text_muted)))
        return content
    gap = 18.0
    cols, tile_w = _cols(m.inner_w, 190.0, gap, 3, 6)
    tile_h = tile_w * 1.3
    selected = st.get("home.character")

    def pick(c):
        def run(f):            # evento (não desenho): pode ler o zip
            f.state["home.character"] = c["id"]
            try:
                data = characters.sheet(c)
            except Exception as error:
                f.toast(_error_text(t, error), error=True)
                return
            if data is None:
                actions.import_character(f, c["id"], c["name"])      # nada pra escolher: importa direto
            else:
                f.state["_sheet"] = data
        return run

    def kind(c):           # Player = "Modelo base"; o resto, o grupo (+ "N variantes")
        text = t("home.characters.kind_player") if c["id"] in characters.PINNED else \
            t("home.characters.group." + c["group"].lower())
        if len(c["variants"]) > 1:
            text += "  ·  " + t("home.characters.variants").format(n=len(c["variants"]))
        return text
    tiles = [CharacterTile("home.char." + c["id"], c["name"], kind(c), c["id"] == selected,
                           pick(c), Style(width=tile_w, height=tile_h), image=c["image"])
             for c in items]
    content.append(_grid(tiles, cols, tile_w, tile_h, gap))
    return content


def _error_text(t, error):
    key = getattr(error, "key", None)
    return t(key).format(**error.fields) if key else "%s %s" % (t("home.error_prefix"), error)


# --- Painel de opções do personagem (state["_sheet"], dados de characters.sheet) ---

def _hex(color):
    """'#rrggbb' -> (r, g, b, 1) sRGB; inválido = cinza."""
    try:
        c = color.lstrip("#")
        return (int(c[0:2], 16) / 255.0, int(c[2:4], 16) / 255.0, int(c[4:6], 16) / 255.0, 1.0)
    except (ValueError, AttributeError, IndexError):
        return (0.5, 0.5, 0.5, 1.0)


class Chip(Widget):
    """Opção de escolha única (variante, peça sorteada): pílula com o texto, dourada quando escolhida."""
    interactive = True
    H = 28.0

    def __init__(self, key, text, selected, on_click, tooltip=None):
        super().__init__(key, Style(height=self.H), tooltip)
        self.text, self.selected, self.callback = text, selected, on_click

    def width(self, f):
        return f.renderer.text_width(self.text, 11.5, "Bold") + 26.0

    def draw(self, f):
        th, r = f.theme, f.renderer
        h = f.animate(self.key + ".hover", 1.0 if f.hover == self.key else 0.0, 0.12)
        sel = f.animate(self.key + ".sel", 1.0 if self.selected else 0.0, 0.16)
        rect = self.rect
        r.rect(rect, mix(mix(th.surface, th.surface_hover, h), GOLD_TITLE[:3] + (0.16,), sel), radius=3,
               border=mix(mix(th.border, (1, 1, 1, 0.25), h), GOLD_TITLE, sel))
        r.text(rect, self.text, mix(mix(th.text_muted, th.text, h), GOLD_TITLE, sel), size=11.5, weight="Bold",
               align="CENTER")

    def on_click(self, f, x, y):
        self.callback(f)


class Swatch(Widget):
    """Uma cor de um GradientSet (bolinha com o BaseColor do jogo); tooltip = o GradientId."""
    interactive = True
    SIZE = 24.0

    def __init__(self, key, color, selected, on_click, tooltip):
        super().__init__(key, Style(width=self.SIZE, height=self.SIZE), tooltip)
        self.color, self.selected, self.callback = color, selected, on_click

    def draw(self, f):
        r = f.renderer
        h = f.animate(self.key + ".hover", 1.0 if f.hover == self.key else 0.0, 0.12)
        sel = f.animate(self.key + ".sel", 1.0 if self.selected else 0.0, 0.16)
        d = self.SIZE - 6
        dot = Rect(self.rect.x + 3, self.rect.y + 3, d, d)
        r.rect(dot.expand(1.0 + 1.5 * sel), (0, 0, 0, 0), radius=d / 2 + 2.5,
               border=mix(mix((1, 1, 1, 0.0), (1, 1, 1, 0.45), h), GOLD_TITLE, sel), border_width=1.5)
        r.rect(dot, _hex(self.color), radius=d / 2, border=(0, 0, 0, 0.35))

    def on_click(self, f, x, y):
        self.callback(f)


def _wrap(widgets, avail, gap, height):
    """Quebra de linha: widgets com style.width fixo, da esquerda pra direita."""
    rows, row, used = [], [], 0.0
    for w in widgets:
        if row and used + gap + w.style.width > avail:
            rows.append(Row(row, style=Style(height=height, gap=gap)))
            row, used = [], 0.0
        used += (gap if row else 0.0) + w.style.width
        row.append(w)
    if row:
        rows.append(Row(row, style=Style(height=height, gap=gap)))
    return Column(rows, style=Style(gap=gap))


class _SheetThumb(Widget):
    def __init__(self, image, size):
        super().__init__(style=Style(width=size, height=size))
        self.image = image

    def draw(self, f):
        th, r = f.theme, f.renderer
        r.rect(self.rect, (1, 1, 1, 0.04), radius=3, border=th.border)
        if not (self.image and r.image(self.rect.inset(4, 4, 4, 4), self.image, fit="contain", smooth=True)):
            s = self.rect.w * 0.4
            r.icon(Rect(self.rect.x + (self.rect.w - s) / 2, self.rect.y + (self.rect.h - s) / 2, s, s), "close",
                   th.text_muted[:3] + (0.4,))


class _SheetBackdrop(Widget):
    """Escurece a Home atrás do painel; clique fora fecha (e não clica no que está atrás)."""
    interactive = True

    def __init__(self):
        super().__init__(key="home.sheet.bg")

    def draw(self, f):
        f.renderer.rect(self.rect, (0.0, 0.0, 0.0, 0.5))

    def on_click(self, f, x, y):
        f.state.pop("_sheet", None)


class CharacterSheet(Widget):
    """Painel de opções por cima da Home: variante, cor do corpo, anexos (liga/desliga + cor) e peças sorteadas.
    Importar = actions.import_character com as escolhas. Esc/clique fora fecha (home_host)."""
    PAD = 22.0

    def __init__(self, box_w, body):
        super().__init__(key="home.sheet", children=[_SheetBackdrop(), body])
        self.box_w, self.box = box_w, Rect(0, 0, 0, 0)

    def layout(self, f, rect, clip=None):
        super().layout(f, rect, clip)
        self.children[0].layout(f, rect)
        body = self.children[1]
        h = min(rect.h - 80.0, body.extent(f, self.box_w)[1])
        cx, cy = self.area.x + self.area.w / 2, self.area.y + self.area.h / 2
        self.box = Rect(cx - self.box_w / 2, cy - h / 2, self.box_w, h)
        body.layout(f, self.box)

    def draw(self, f):
        th, r, box = f.theme, f.renderer, self.box
        self.children[0].draw(f)
        r.shadow(box, 4, th.shadow, blur=18, dy=-4)
        r.rect(box, th.canvas[:3] + (0.98,), radius=4, border=th.border)
        r.rect(Rect(box.x + 1, box.top - 2, box.w - 2, 1), GOLD_TITLE[:3] + (0.35,))   # filete do jogo
        self.children[1].draw(f)


def character_sheet(ui, m):
    st = ui.f.state
    data = st.get("_sheet")
    if not data:
        return None
    t, th = ui.t, ui.theme
    opts, choices, colors = data["opts"], data["choices"], data["colors"]
    box_w = min(640.0, m.panel.w - 60.0)
    inner = box_w - 2 * CharacterSheet.PAD - ScrollView.BAR

    def heading_label(text):
        return Label(text.upper(), size=11.5, weight="Title", color=GOLD_TITLE, style=Style(height=18))

    def swatches(slot, set_id, current, on_pick):
        cells = [Swatch("home.sheet.sw.%s.%s" % (slot, gid), color, gid == current,
                        (lambda f, g=gid: on_pick(g)), gid) for gid, color in colors.get(set_id, [])]
        return _wrap(cells, inner, 6.0, Swatch.SIZE)

    def chips(prefix, entries):
        cells = []
        for key, text, selected, run in entries:
            chip = Chip("home.sheet.ch.%s.%s" % (prefix, key), text, selected, run)
            chip.style = Style(width=chip.width(ui.f), height=Chip.H)
            cells.append(chip)
        return _wrap(cells, inner, 6.0, Chip.H)

    def set_grad(slot):
        return lambda gid: choices["grad"].__setitem__(slot, gid)

    sections = []
    # variante (JSONs de cor agrupados no card)
    if len(data["variants"]) > 1:
        def pick_variant(ident):
            def run(f):
                item = next((c for c in characters.items() if c["id"] == data["card"]), None)
                if item is None or ident == data["variant"]:
                    return
                try:
                    new = characters.sheet(item, ident)          # evento: pode ler o zip
                except Exception as error:
                    f.toast(_error_text(t, error), error=True)
                    return
                if new is not None:
                    f.state["_sheet"] = new
            return run
        sections.append(Column([heading_label(t("home.characters.sheet.variant")), chips("var", [
            (v, characters.variant_label(data["card"], v) or t("home.characters.sheet.default_variant"),
             v == data["variant"], pick_variant(v)) for v in data["variants"]])], style=Style(gap=8)))
    # cor do corpo (anexos com o mesmo gradiente seguem)
    if opts["body"]:
        body = opts["body"]

        def set_body(gid):
            choices["body"] = gid
        sections.append(Column([heading_label("%s  ·  %s" % (t("home.characters.sheet.body"), characters.display_name(body["set"]))),
                                swatches("body", body["set"], choices["body"], set_body)], style=Style(gap=8)))
    # anexos padrão: liga/desliga + cor própria
    if opts["defaults"]:
        rows = [heading_label(t("home.characters.sheet.attachments"))]
        for d in opts["defaults"]:
            on = d["index"] not in choices["off"]

            def toggle(f, value, i=d["index"]):
                if value:
                    choices["off"] = [x for x in choices["off"] if x != i]
                elif i not in choices["off"]:
                    choices["off"] = choices["off"] + [i]
            line = [CheckBox("home.sheet.att.%d" % d["index"], on, toggle),
                    Label(characters.display_name(d["name"]), size=12.5, weight="Bold", color=th.text if on else th.text_muted,
                          style=Style(height=26))]
            if d["linked"]:
                line.append(Label(t("home.characters.sheet.linked"), size=11, color=th.text_muted,
                                  style=Style(height=26)))
            rows.append(Row(line, style=Style(gap=8, height=26, align="center")))
            if on and d["set"] and not d["linked"]:
                slot = "d%d" % d["index"]
                rows.append(Row(Spacer(size=30), swatches(slot, d["set"], choices["grad"].get(slot, d["id"]),
                                                          set_grad(slot)), style=Style(gap=0)))
        sections.append(Column(rows, style=Style(gap=6)))
    # peças sorteadas pelo jogo: escolher qual (ou nenhuma) + a cor dela
    for rset in opts["random"]:
        name = rset["name"]
        current = choices["random"].get(name, rset["default"])

        def choose(key, rset=rset):
            def run(f):
                choices["random"][rset["name"]] = key
                picked = next((c for c in rset["choices"] if c["key"] == key), None)
                if picked and picked["set"]:
                    choices["grad"]["r" + rset["name"]] = picked["id"]
                else:
                    choices["grad"].pop("r" + rset["name"], None)
            return run
        entries = [("", t("home.characters.sheet.none"), current == "", choose(""))] + [
            (c["key"], characters.display_name(c["name"]), c["key"] == current, choose(c["key"])) for c in rset["choices"]]
        block = [heading_label("%s  ·  %s" % (t("home.characters.sheet.random"), characters.display_name(name))),
                 chips("rnd." + name, entries)]
        picked = next((c for c in rset["choices"] if c["key"] == current), None)
        if picked and picked["set"]:
            slot = "r" + name
            block.append(swatches(slot, picked["set"], choices["grad"].get(slot, picked["id"]), set_grad(slot)))
        sections.append(Column(block, style=Style(gap=8)))

    variant_name = characters.display_name(data["variant"])

    def do_import(f):
        actions.import_character(f, data["variant"], variant_name, choices=choices)
    header = Row(
        _SheetThumb(data["image"], 56.0),
        Column([_TitleLine(data["name"].upper()),
                Label(variant_name if data["variant"] != data["card"] else t("home.characters.sheet.subtitle"),
                      size=11.5, color=th.text_muted, style=Style(height=18))], style=Style(flex=1, gap=2)),
        ActionButton("home.sheet.import", t("home.characters.sheet.import"), do_import, icon="import",
                     variant="primary", style=Style(width=150, height=38)),
        Button("home.sheet.close", "", lambda f: f.state.pop("_sheet", None), icon="close", variant="ghost",
               tooltip=t("home.characters.sheet.close"), style=Style(width=30, height=30)),
        style=Style(height=58, gap=14, align="center"))
    body = Column([header, Divider(),
                   ScrollView(data["scroll"], Column(sections, style=Style(gap=18, padding=(0, 4, 0, 4))),
                              style=Style(flex=1, min_height=60))],
                  key="home.sheet.box", style=Style(padding=(CharacterSheet.PAD,) * 4, gap=12))
    sheet = CharacterSheet(box_w, body)
    sheet.area = m.panel
    return Placed(sheet, lambda mm: Rect(0, 0, mm.w, mm.h))


def page_learning(ui):
    t, th, m = ui.t, ui.theme, ui.m
    state, _error, fetched_at = videos.status()
    notes = {"loading": t("home.learning.loading"), "offline": t("home.learning.offline"),
             "error": t("home.learning.error")}
    info = notes.get(state, "")
    if not info and fetched_at:
        info = t("home.learning.updated").format(when=data.relative_time(fetched_at, t))
    refresh = Button("home.learn.refresh", "", lambda f: videos.refresh(force=True), icon="refresh",
                     variant="ghost", enabled=state != "loading" and videos.online_allowed(),
                     tooltip=t("home.learning.refresh"), style=Style(width=28, height=28))
    playlist = ActionButton("home.learn.playlist", t("home.learning.playlist"),
                            lambda f: actions.open_url(f, videos.PLAYLIST_URL), icon="external",
                            variant="secondary", style=Style(width=220, height=30))
    content = [Row(Label(info, size=11.5, weight="Medium",
                         color=th.warning if state in ("offline", "error") else th.text_muted,
                         style=Style(flex=1, height=30)),
                   refresh, playlist, style=Style(gap=8, height=30, align="center"))]
    items = videos.videos()
    if not items:
        message = t("home.learning.empty_offline") if state == "offline" else t("home.learning.empty")
        content.append(card(Paragraph(message, size=13, color=th.text_muted)))
        return content
    gap = 18.0
    cols, tile_w = _cols(m.inner_w, 300.0, gap, 1, 4)
    tile_h = (tile_w - 16) * 9 / 16 + VideoCard.TEXT_H + 8

    def chip(video):
        if video.get("duration"):
            return video["duration"]
        return data.relative_time(video["published"], t) if video.get("published") else ""
    cards = [VideoCard("home.video.%s" % video["id"], video, ui.lang, chip(video),
                       (lambda f, u=videos.watch_url(video["id"]): actions.open_url(f, u)),
                       Style(width=tile_w, height=tile_h)) for video in items]
    content.append(_grid(cards, cols, tile_w, tile_h, gap))
    return content


# --- Add-ons (lógica em interface/home/addons.py) ---

ARM_TIME = 4.0          # lixeira: 1º clique arma ("Remover?"), 2º dentro deste tempo desinstala


class AddonIcon(Widget):
    """Quadrado escuro com o ícone do addon (dourado)."""

    def __init__(self, icon, size=46.0):
        super().__init__(style=Style(width=size, height=size))
        self.icon = icon

    def draw(self, f):
        th, r, rect = f.theme, f.renderer, self.rect
        if not skin(f, rect, "inset"):
            r.rect(rect, th.canvas[:3] + (0.8,), radius=3, border=th.border)
        r.rect(Rect(rect.x + 1, rect.top - 2, rect.w - 2, 1), GOLD_TITLE[:3] + (0.35,))     # filete do jogo
        size = rect.w * 0.5
        r.icon(Rect(rect.x + (rect.w - size) / 2, rect.y + (rect.h - size) / 2, size, size), self.icon, GOLD_TITLE)


class ProgressBar(Widget):
    def __init__(self, value):
        super().__init__(style=Style(height=6.0))
        self.value = clamp(value, 0.0, 1.0)

    def draw(self, f):
        th, r, rect = f.theme, f.renderer, self.rect
        r.rect(rect, th.canvas[:3] + (0.8,), radius=3, border=th.border)
        if self.value > 0.0:
            r.rect(Rect(rect.x, rect.y, max(rect.h, rect.w * self.value), rect.h), GOLD_TITLE, radius=3)


def _addon_controls(ui, ident, name, job):
    """[caixinha Ativo] [Instalar|Atualizar|Atualizado] [lixeira] de um addon (o Toolkit só tem o botão)."""
    t, f = ui.t, ui.f
    info, new = addons.installed(ident), addons.latest(ident)
    core = ident == addons.CORE_ID
    online = releases.online_allowed()
    mine = job.get("id") == ident
    busy = bool(job)
    controls = []
    if info is not None and not core:
        on = addons.is_enabled(ident, f.context)
        controls.append(Row(CheckBox("home.addon.on." + ident, on, lambda f, v, i=ident: addons.set_enabled(i, v),
                                     enabled=not busy, tooltip=t("home.addons.tooltip.enable").format(name=name)),
                            CheckLabel("home.addon.on.label." + ident, t("home.addons.enabled"),
                                       style=Style(height=26)),
                            style=Style(gap=2, align="center", height=34, width=96)))
    # botão principal
    tooltip, enabled, variant, icon = None, not busy and online, "primary", "import"
    if mine and job["phase"] == "download":
        text, enabled = t("home.addons.downloading").format(percent=int(job.get("progress", 0) * 100)), False
    elif mine and job["phase"] == "install":
        text, enabled = t("home.addons.installing"), False
    elif mine and job["phase"] == "remove":
        text, enabled = t("home.addons.removing"), False
    elif new is None:
        text, enabled, variant, icon = t("home.addons.unavailable"), False, "secondary", None
        tooltip = t("home.addons.no_release")
    elif info is None:
        text = t("home.addons.install")
        tooltip = t("home.addons.tooltip.install").format(name=name, version=new["version"])
    elif addons.has_update(ident):
        text, icon = t("home.addons.update"), "refresh"
        tooltip = t("home.addons.tooltip.update_core" if core else "home.addons.tooltip.update").format(
            version=new["version"], installed=info["version"])
    else:
        text, enabled, variant, icon = t("home.addons.up_to_date"), False, "secondary", "check"
    # Instalar/Atualizar travado: diz por quê (outro trabalho rodando / sem Acesso Online)
    if not mine and new is not None and (info is None or addons.has_update(ident)):
        if busy:
            tooltip = t("home.addons.tooltip.busy")
        elif not online:
            tooltip = t("home.addons.tooltip.offline")
    controls.append(ActionButton("home.addon.main." + ident, text, lambda f, i=ident: addons.install(i),
                                 icon=icon, variant=variant, enabled=enabled, tooltip=tooltip,
                                 style=Style(width=170, height=34)))
    # lixeira (vermelha); 1º clique arma, 2º desinstala
    if info is not None and not core:
        armed = f.state.get("home.addons.arm")
        armed = armed is not None and armed[0] == ident and f.now - armed[1] < ARM_TIME
        if armed:
            f.wake_at(f.state["home.addons.arm"][1] + ARM_TIME)

        def trash(f, i=ident):
            mark = f.state.get("home.addons.arm")
            if mark is not None and mark[0] == i and f.now - mark[1] < ARM_TIME:
                f.state.pop("home.addons.arm", None)
                addons.uninstall(i)
            else:
                f.state["home.addons.arm"] = (i, f.now)
        controls.append(Button("home.addon.trash." + ident, t("home.addons.confirm_remove") if armed else "", trash,
                               icon="trash", variant="danger" if armed else "ghost",
                               icon_color=None if armed else HARDCORE_RED, enabled=not busy,
                               tooltip=t("home.addons.tooltip.remove").format(name=name),
                               style=Style(width=120 if armed else 34, height=34)))
    return controls


def _addon_card(ui, row, job, narrow):
    t, th = ui.t, ui.theme
    _prefix, ident, name, icon, desc_key = row
    info, new = addons.installed(ident), addons.latest(ident)
    title = [Label(name.upper(), size=16, weight="Title", color=th.text, style=Style(height=24))]
    if ident == addons.CORE_ID:
        title.append(Pill(t("home.addons.core_badge"), GOLD_TITLE))
    if addons.has_update(ident):
        title.append(Pill(t("home.addons.update_badge"), th.success))
    versions = [t("home.addons.installed").format(version=info["version"]) if info else t("home.addons.not_installed")]
    if new is not None:
        versions.append(t("home.addons.available").format(version=new["version"]))
    text = [Row(title, style=Style(gap=10, height=24, align="center")),
            Label("  ·  ".join(versions), size=11.5, weight="Bold", color=GOLD_TITLE if info else th.text_muted,
                  style=Style(height=18)),
            Paragraph(t(desc_key), size=12, color=th.text_muted)]
    if job.get("id") == ident and job.get("phase") == "download":
        text.append(ProgressBar(job.get("progress", 0.0)))
    controls = _addon_controls(ui, ident, name, job)
    if narrow:                       # botões numa linha própria, à direita
        body = Column([Row(AddonIcon(icon), Column(text, style=Style(flex=1, gap=4)), style=Style(gap=14, align="start")),
                       Row([Spacer()] + controls, style=Style(gap=8, height=34, align="center"))],
                      style=Style(gap=10))
    else:
        width = sum((c.style.width or 0) for c in controls) + 8 * (len(controls) - 1)
        body = Row(AddonIcon(icon), Column(text, style=Style(flex=1, gap=4)),
                   Row(controls, style=Style(gap=8, height=34, align="center", width=width)),
                   style=Style(gap=14, align="center"))
    return card(body, key="home.addon.card." + ident)


def page_addons(ui):
    t, th, m = ui.t, ui.theme, ui.m
    state, _error, fetched_at = releases.status()
    notes = {"loading": t("home.addons.loading"), "offline": t("home.addons.offline"),
             "error": t("home.addons.error")}
    info = notes.get(state, "")
    if not info and fetched_at:
        info = t("home.addons.updated").format(when=data.relative_time(fetched_at, t))
    refresh = Button("home.addons.refresh", "", lambda f: releases.refresh(force=True), icon="refresh",
                     variant="ghost", enabled=state != "loading" and releases.online_allowed(),
                     tooltip=t("home.addons.refresh"), style=Style(width=28, height=28))
    github = ActionButton("home.addons.github", t("home.addons.github"),
                          lambda f: actions.open_url(f, releases.PAGE_URL), icon="external",
                          variant="secondary", style=Style(width=200, height=30))
    content = [Row(Label(info, size=11.5, weight="Medium",
                         color=th.warning if state in ("offline", "error") else th.text_muted,
                         style=Style(flex=1, height=30)),
                   refresh, github, style=Style(gap=8, height=30, align="center"))]
    job = addons.state()
    narrow = m.inner_w < 640
    content += [_addon_card(ui, row, job, narrow) for row in addons.CATALOG]
    return content


_MONTHS = {"EN": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
           "PT_BR": ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")}
_PARSED = {}            # (tag, corpo) -> blocos do markdown (build roda a cada redesenho)


def _release_date(iso, lang):
    """"2026-09-30T12:00:00Z" -> "Sep 30, 2026" / "30 set 2026"."""
    try:
        year, month, day = int(iso[0:4]), int(iso[5:7]), int(iso[8:10])
    except (TypeError, ValueError):
        return ""
    names = _MONTHS.get(lang, _MONTHS["EN"])
    return ("%d %s %d" % (day, names[month - 1], year)) if lang == "PT_BR" else (
        "%s %d, %d" % (names[month - 1], day, year))


def _blocks(release):
    key = (release.get("tag_name"), release.get("body"))
    if key not in _PARSED:
        if len(_PARSED) > 64:
            _PARSED.clear()
        _PARSED[key] = markdown.parse(release.get("body") or "")
    return _PARSED[key]


def _changelog_filter(ui):
    """Abas Todos / Toolkit / Anim / Character Creator / Prefabs (nomes de releases.TAG_PREFIXES)."""
    def pick(f, value):
        if value != _session["changelog"]:
            _session["changelog"] = value
            forget(f.state, "home.page.enter")        # a lista nova entra com o mesmo fade da página
    short = ui.m.inner_w < 720                        # estreito: "Character Creator" não cabe na aba
    options = [("ALL", ui.t("home.changelog.filter_all"))] + [
        (ident, "CC" if short and ident == "cc" else name) for ident, name in releases.TAG_PREFIXES.items()]
    return Segmented("home.log.filter", options, _session["changelog"], pick, style=Style(height=34))


class ScrollTabs(Segmented):
    """Segmented que, sem espaço pra todos os rótulos, vira uma faixa que se arrasta pros lados (as abas começam
    da esquerda). Cabendo com abas iguais, é o Segmented; cabendo só com larguras diferentes, cada aba ganha a
    largura do rótulo + a sobra repartida (sem arrasto). Clique sem arrastar escolhe a aba; clique
    na borda com a seta anda a faixa. Estado: <key>.off (deslocamento em px)."""
    PAD = 30.0          # folga do rótulo dentro da aba
    MIN_TAB = 78.0
    EDGE = 26.0         # borda com a seta/degradê
    SLOP = 4.0          # px que separam clique de arrasto

    def __init__(self, key, options, value, on_change, style=None):
        super().__init__(key, options, value, on_change, style)
        self._cells = None          # [(x relativo, largura)] calculado no draw; None = cabe (Segmented)
        self._max_off = 0.0

    def _natural(self, f):
        th, r = f.theme, f.renderer
        size = 10.5 if th.heading_upper else 12
        out = []
        for option in self.options:
            text, weight, tracking = heading(th, option[1])
            out.append(max(self.MIN_TAB, r.text_width(text, size, weight, tracking) + self.PAD))
        return out

    def _offset(self, f):
        target = min(self._max_off, max(0.0, f.state.get(self.key + ".off", 0.0)))
        f.state[self.key + ".off"] = target
        return min(self._max_off, max(0.0, f.animate(self.key + ".off.anim", target, 0.22)))

    def draw(self, f):
        inner = self.rect.inset(2, 2, 2, 2)
        widths = self._natural(f)
        if max(widths) * len(widths) <= inner.w + 0.5:      # abas iguais cabem: Segmented puro
            self._cells, self._max_off = None, 0.0
            super().draw(f)
            return
        extra = max(0.0, inner.w - sum(widths)) / len(widths)   # cabe com larguras diferentes: reparte a sobra
        cells, x = [], 0.0
        for w in widths:
            w += extra
            cells.append((x, w))
            x += w
        self._cells, self._max_off = cells, x - inner.w
        th, r = f.theme, f.renderer
        skinned = skin(f, self.rect, "inset")
        if not skinned:
            r.rect(self.rect, th.surface, radius=8 * th.radius_scale, border=th.border)
        off = self._offset(f)
        ids = [o[0] for o in self.options]
        index = ids.index(self.value) if self.value in ids else 0
        sel_x = f.animate(self.key + ".selx", cells[index][0] + cells[index][1] / 2, 0.28)
        f.track_mouse(self.rect)
        mx, my = f.mouse
        dragging = f.state.get("_drag", {}).get("key") == self.key
        r.push_clip(inner if self.clip is None else self.clip.intersect(inner))
        try:
            if skinned:
                for cx, _w in cells[1:]:
                    skin(f, Rect(inner.x - off + cx - 1, inner.y + 5, 2, inner.h - 10), "tab_separator")
                marker = Rect(inner.x - off + sel_x - 16, inner.y - 1, 32, 9)
                if not skin(f, marker, "tab_marker"):
                    r.rect(Rect(marker.x + 6, inner.y, 20, 2), th.accent, radius=1)
            else:
                sel = cells[index]
                r.rect(Rect(inner.x - off + sel_x - sel[1] / 2, inner.y, sel[1], inner.h), th.surface_hover,
                       radius=6 * th.radius_scale)
            on_arrow = (off > 0.5 and mx < inner.x + self.EDGE) or \
                (off < self._max_off - 0.5 and mx > inner.right - self.EDGE)
            for i, (option, (cx, cw)) in enumerate(zip(self.options, cells)):
                cell = Rect(inner.x - off + cx, inner.y, cw, inner.h)
                if cell.right < inner.x or cell.x > inner.right:
                    continue
                near = 1.0 if i == index else 0.0
                hot = f.hover == self.key and not dragging and cell.contains(mx, my) and not on_arrow
                hov = f.animate(f"{self.key}.hover{i}", 1.0 if hot else 0.0, 0.12)
                color = mix(th.text_muted, th.text, max(near, hov * 0.7))
                if skinned:
                    color = mix(color, th.accent, near)
                text, weight, tracking = heading(th, option[1])
                size = 10.5 if th.heading_upper else 12
                r.text(cell.inset(4, 0, 4, 0), text, color, size=size, weight=weight, align="CENTER",
                       tracking=tracking)
            # bordas: degradê da cor de fundo + seta (tem mais pra esse lado)
            for side, show in (("left", off > 0.5), ("right", off < self._max_off - 0.5)):
                a = f.animate(f"{self.key}.edge.{side}", 1.0 if show else 0.0, 0.15)
                if a <= 0.01:
                    continue
                edge = Rect(inner.x if side == "left" else inner.right - self.EDGE * 1.6, inner.y,
                            self.EDGE * 1.6, inner.h)
                solid, clear = th.canvas[:3] + (0.92 * a,), th.canvas[:3] + (0.0,)
                r.gradient(edge, solid if side == "left" else clear, clear if side == "left" else solid,
                           power=1.4, horizontal=True)
                ix = inner.x + 5 if side == "left" else inner.right - 5 - 13
                over = Rect(ix - 5, inner.y, self.EDGE, inner.h).contains(mx, my) and f.hover == self.key
                r.icon(Rect(ix, inner.y + (inner.h - 13) / 2, 13, 13), "chevron_" + side,
                       mix(th.text_muted, GOLD_TITLE, 1.0 if over else 0.0)[:3] + (a,))
        finally:
            r.pop_clip()

    def _edge_at(self, x):
        inner = self.rect.inset(2, 2, 2, 2)
        if x <= inner.x + self.EDGE:
            return -1
        if x >= inner.right - self.EDGE:
            return 1
        return 0

    def begin_drag(self, f, x, y):
        if self._cells is None:
            return None              # cabe: clique normal do Segmented
        return {"x": x, "y": y, "start": f.state.get(self.key + ".off", 0.0), "moved": False}

    def drag(self, f, x, y, data):
        if abs(x - data["x"]) > self.SLOP:
            data["moved"] = True
        if data["moved"]:
            f.state[self.key + ".off"] = min(self._max_off, max(0.0, data["start"] + (data["x"] - x)))
            forget(f.state, self.key + ".off.anim")       # arrasto é direto, sem mola

    def end_drag(self, f, data, cancelled):
        if cancelled or data["moved"] or self._cells is None:
            return
        x = data["x"]
        off_key = self.key + ".off"
        edge = self._edge_at(x)
        current = f.state.get(off_key, 0.0)
        if edge < 0 and current > 0.5 or edge > 0 and current < self._max_off - 0.5:
            step = self.rect.w * 0.6 * edge
            f.state[off_key] = min(self._max_off, max(0.0, current + step))
            return
        rel = x - (self.rect.x + 2) + current
        view = self.rect.w - 4
        for option, (cx, cw) in zip(self.options, self._cells):
            if cx <= rel < cx + cw:
                # aba meio escondida (sob a seta): a faixa anda até ela aparecer inteira
                left = cx - (self.EDGE if cx > 0 else 0)
                right = cx + cw + (self.EDGE if cx + cw < self._max_off + view else 0)
                if left < current:
                    f.state[off_key] = max(0.0, left)
                elif right > current + view:
                    f.state[off_key] = min(self._max_off, right - view)
                self.callback(f, option[0])
                return

    def on_click(self, f, x, y):
        if self._cells is None:
            super().on_click(f, x, y)


def page_changelog(ui):
    t, th = ui.t, ui.theme
    current = _session["changelog"] if _session["changelog"] in releases.TAG_PREFIXES else "ALL"
    items = [r for r in releases.releases()
             if current == "ALL" or releases.split_tag(r.get("tag_name"))[0] == current]
    items = items[:30]                         # a busca traz 50 (a aba Add-ons precisa de folga); a lista, 30
    state, error, fetched_at = releases.status()
    content = []

    # linha de status: o que aconteceu com o GitHub + atualizar + todas as versões
    notes = {"loading": t("home.changelog.loading"), "offline": t("home.changelog.offline"),
             "error": t("home.changelog.error")}
    info = notes.get(state, "")
    if not info and fetched_at:
        info = t("home.changelog.updated").format(when=data.relative_time(fetched_at, t))
    refresh = Button("home.log.refresh", "", lambda f: releases.refresh(force=True), icon="refresh",
                     variant="ghost", enabled=state != "loading" and releases.online_allowed(),
                     tooltip=t("home.changelog.refresh"), style=Style(width=28, height=28))
    all_versions = ActionButton("home.log.all", t("home.changelog.all"),
                                lambda f: actions.open_url(f, releases.PAGE_URL), icon="external",
                                variant="secondary", style=Style(width=200, height=30))
    content.append(Row(Label(info, size=11.5, weight="Medium",
                             color=th.warning if state in ("offline", "error") else th.text_muted,
                             style=Style(flex=1, height=30)),
                       refresh, all_versions, style=Style(gap=8, height=30, align="center")))
    content.append(_changelog_filter(ui))

    if not items:
        message = t("home.changelog.empty_offline") if state == "offline" else t("home.changelog.empty")
        if current != "ALL" and releases.releases():       # tem notas, só não deste addon
            message = t("home.changelog.empty_filter").format(name=releases.TAG_PREFIXES[current])
        content.append(card(Paragraph(message, size=13, color=th.text_muted)))
        return content

    # "Mais recente" por addon (tags "<addon>-v<versão>", ver releases.split_tag).
    latest = set()
    seen = set()
    for release in items:
        ident = releases.split_tag(release.get("tag_name"))[0]
        if not release.get("prerelease") and ident not in seen:
            seen.add(ident)
            latest.add(id(release))
    many_addons = len({releases.split_tag(r.get("tag_name"))[0] for r in items}) > 1
    for i, release in enumerate(items):
        tag = release.get("tag_name") or "?"
        _ident, addon, version = releases.split_tag(tag)
        title = (release.get("name") or "").strip()
        left = [VersionLabel(version)]
        if many_addons:
            left.append(Label(addon.upper(), size=11, weight="Bold", color=GOLD_TITLE, style=Style(height=16)))
        if title and title.lower() not in (tag.lower(), version.lower(), version.lower().lstrip("v")):
            left.append(Paragraph(title, size=12, weight="Bold", color=th.text))
        date = _release_date(release.get("published_at"), ui.lang)
        if date:
            left.append(Label(date.upper(), size=11, weight="Bold", color=th.text_muted, style=Style(height=16)))
        if id(release) in latest:
            left.append(Pill(t("home.changelog.latest"), GOLD_TITLE))
        if release.get("prerelease"):
            left.append(Pill(t("home.changelog.prerelease"), th.warning))
        blocks = _blocks(release)
        body = RichText("home.log.text.%d" % i, blocks, on_link=actions.open_url,
                        cache_key=(release.get("tag_name"), release.get("body"))) if blocks else \
            Label(t("home.changelog.no_notes"), size=12, color=th.text_muted, style=Style(height=20))
        right = Column([body, Row(
            Spacer(),
            ActionButton("home.log.%d" % i, t("home.changelog.github"),
                         lambda f, u=release.get("html_url") or releases.PAGE_URL: actions.open_url(f, u),
                         icon="external", variant="secondary", style=Style(width=190, height=34)),
            style=Style(height=34))], style=Style(flex=1, gap=10))
        content.append(card(Row(Column(left, style=Style(width=170, gap=6)), right,
                                style=Style(gap=18, align="start")), key="home.log.card.%d" % i))
    return content


_PAGES = {"RECENT": ("home.nav.recent", "home.recent.title", "home.recent.subtitle", page_recent),
          "CHARACTERS": ("home.nav.characters", "home.characters.title", "home.characters.subtitle",
                         page_characters),
          "LEARNING": ("home.nav.learning", "home.learning.title", "home.learning.subtitle", page_learning),
          "ADDONS": ("home.nav.addons", "home.addons.title", "home.addons.subtitle", page_addons),
          "CHANGELOG": ("home.nav.changelog", "home.changelog.title", "home.changelog.subtitle", page_changelog)}


# --- build ---

class _UI:
    def __init__(self, f, m):
        self.f, self.m, self.theme = f, m, f.theme
        self.lang = home_pkg.language(f.context)

    def t(self, key):
        return home_pkg.t(key, self.lang)


def toast(f, m):
    data_ = f.state.get("_toast")
    if not data_:
        return None
    text, born, error = data_
    age = f.now - born
    if age > 2.8:
        f.state.pop("_toast", None)
        return None
    if age < 0.2 or age > 2.4:
        f.state["_motion_active"] = True
    else:
        f.wake_at(born + 2.4)
    alpha = max(0.0, min(1.0, age / 0.15, (2.8 - age) / 0.4))
    return Placed(_Toast(text, error, alpha), lambda mm: Rect(mm.panel.x + mm.panel.w / 2 - 220,
                                                              mm.panel.y + 30, 440, 34))


class _Toast(Widget):
    def __init__(self, text, error, alpha):
        super().__init__()
        self.text, self.error, self.alpha = text, error, alpha

    def draw(self, f):
        th, r, rect = f.theme, f.renderer, self.rect
        old, r.opacity = r.opacity, r.opacity * self.alpha
        r.shadow(rect, 4, th.shadow, blur=10, dy=-2)
        if not skin(f, rect, "inset_light"):
            r.rect(rect, th.surface_raised, radius=4, border=th.border)
        r.rect(rect, th.canvas[:3] + (0.6,), radius=3)
        color = th.danger if self.error else GOLD_TITLE
        r.icon(Rect(rect.x + 12, rect.y + (rect.h - 14) / 2, 14, 14), "error" if self.error else "info", color)
        r.text(Rect(rect.x + 34, rect.y, rect.w - 44, rect.h), self.text, color, size=12, weight="Bold")
        r.opacity = old


def _left_column(ui, m, page, go, nav_size):
    """Logo, NOVO/ABRIR, menu, secundários e "Mostrar ao abrir". `nav_size`
    menor = tudo mais compacto (o build reduz até caber na altura da tela)."""
    t = ui.t
    k = nav_size / clamp(m.h * 0.027, 21.0, 30.0)          # 1 = tamanho normal; < 1 = tela baixa
    column_w = m.left_w - m.left_pad - 28
    logo = Logo(m.left_w - m.left_pad, t("home.subtitle"), "v%s" % addon_version())
    logo_w = logo.fit(ui.f, column_w)
    button_w = min(300.0, logo_w * 0.82, column_w)
    offset = max(0.0, (logo_w - button_w) / 2)              # NOVO/ABRIR centralizados embaixo do HYBLEND
    nav_h = nav_size * 2.0
    button_h = clamp(42 * k, 32.0, 42.0)

    def centered(widget):
        return Row(Spacer(size=offset), widget, style=Style(height=button_h, gap=0))
    return Column([
        Spacer(size=m.h * 0.07 * k),
        logo,
        Spacer(size=26 * k),
        centered(ActionButton("home.new", t("home.new"), actions.new_file, icon="plus", variant="primary",
                              tooltip=t("home.tooltip.new"), style=Style(width=button_w, height=button_h))),
        centered(ActionButton("home.open", t("home.open"), actions.open_dialog, icon="folder",
                              variant="secondary", tooltip=t("home.tooltip.open"),
                              style=Style(width=button_w, height=button_h))),
        Spacer(size=m.h * 0.055 * k),
    ] + [MenuItem("home.nav." + ident, t(_PAGES[ident][0]), go(ident), active=(ident == page),
                  size=nav_size, height=nav_h, enabled=ident not in COMING_SOON,
                  tooltip=t("home.tooltip.soon") if ident in COMING_SOON else None) for ident in PAGES] + [
        Spacer(),
        MenuItem("home.nav.prefs", t("home.nav.preferences"), actions.preferences, size=nav_size * 0.72,
                 height=nav_h * 0.72, tooltip=t("home.tooltip.preferences")),
        MenuItem("home.nav.close", t("home.nav.close"), lambda f: host.close_home(), size=nav_size * 0.72,
                 height=nav_h * 0.72, tooltip=t("home.tooltip.close")),
        Spacer(size=14 * k),
        Row(CheckBox("home.startup", home_pkg.show_on_startup(), lambda f, v: home_pkg.set_show_on_startup(v),
                     tooltip=t("home.tooltip.show_on_startup")),
            CheckLabel("home.startup.label", t("home.show_on_startup"), style=Style(height=26)),   # só a caixinha clica
            style=Style(gap=2, align="center", height=28)),
        Spacer(size=30),                                  # espaço da assinatura TRUPE FORGE
    ], style=Style(gap=6 * k))


def build(f):
    game.sync()
    screen = f.host.screen
    m = Metrics(screen.w, screen.h)
    ui = _UI(f, m)
    t, th, st = ui.t, f.theme, f.state

    page = st.get("home.page") or _session["page"]
    if page not in PAGES or page in COMING_SOON:
        page = "RECENT"
    if st.get("home.page.last") != page:
        st["home.page.last"] = page
        forget(st, "home.page.enter")
    enter = f.animate("home.page.enter", 1.0, 0.3, initial=0.0)

    def go(ident):
        def run(f):
            f.state["home.page"] = _session["page"] = ident
            if ident == "ADDONS":
                addons.scan()             # clique (evento), não desenho: pode ler o disco
            elif ident == "CHARACTERS":
                characters.refresh()      # timer (a pasta do jogo pode ter mudado)
        return run

    # ---- coluna da esquerda (encolhe o menu/espaços até caber na altura)
    left_w = m.left_w - m.left_pad - 28
    avail_h = m.h - 2 * m.margin
    nav_size = clamp(m.h * 0.027, 21.0, 30.0)
    for _ in range(8):
        left = _left_column(ui, m, page, go, nav_size)
        if left.extent(f, left_w)[1] <= avail_h or nav_size <= 13.0:
            break
        nav_size *= 0.88

    # ---- painel da direita
    title_key, sub_key, builder = _PAGES[page][1], _PAGES[page][2], _PAGES[page][3]
    try:
        content = builder(ui)
    except Exception as error:                       # página quebrada não derruba a Home
        import traceback
        traceback.print_exc()
        content = [Label("%s %s" % (t("home.error_prefix"), error), color=th.danger, size=12)]
    page_column = Column([c for c in content if c is not None], style=Style(gap=16, padding=(0, 4, 0, 12)))
    # rolagem própria por filtro do Changelog/Personagens (trocar de aba não herda a posição da outra)
    scroll_key = "home.scroll." + page + {"CHANGELOG": _session["changelog"],
                                          "CHARACTERS": _session["characters"]}.get(page, "")
    body = PanelBody([
        Row(PageTitle(t(title_key), t(sub_key)), style=Style(height=62)),
        Divider(),
        ScrollView(scroll_key, Fade(page_column, alpha=enter, dy=-10.0 * (1.0 - enter)),
                   style=Style(flex=1, min_height=80)),
    ], key="home.body", style=Style(padding=m.body_pad, gap=10, flex=1,
                                    frame=game.frame_style("frame"), frame_base=th.canvas,
                                    background=th.canvas, border=th.border, radius=4, shadow=True))
    panel = PanelFrame([Ornament(game.art("ornament")[0], base=th.canvas), body,
                        Ornament(game.art("ornament_bottom")[0], bottom=True, base=th.canvas)],
                       key="home.panel", style=Style(gap=0))

    # ---- soltos: fechar, selo WIP, dica do Esc, assinatura
    close = Placed(Button("home.close", "", lambda f: host.close_home(), icon="close", variant="ghost",
                          tooltip=t("home.tooltip.close"), style=Style(width=30, height=30)),
                   lambda mm: Rect(mm.w - mm.margin - 30, mm.h - mm.margin / 2 - 15, 30, 30))
    wip = Placed(WipBadge(t("home.tooltip.wip")),
                 lambda mm: Rect(mm.panel.right - 54, mm.panel.y - 20, 72, 72))
    hint = Placed(FreeText(t("home.hint_esc"), 11.0, th.text_muted[:3] + (0.75,), tracking=0.9),
                  lambda mm: Rect(mm.panel.x + 6, (mm.margin - 14) / 2, 400, 14))
    signature = Placed(FreeText("TRUPE FORGE", 17.0, (1, 1, 1, 0.16), tracking=1.4),
                       lambda mm: Rect(16, 12, 300, 18))
    sheet = character_sheet(ui, m) if page == "CHARACTERS" else None
    return HomeScreen(m, Background(), left, panel, [close, hint, signature, wip, sheet, toast(f, m),
                                                     context_menu(f)])
