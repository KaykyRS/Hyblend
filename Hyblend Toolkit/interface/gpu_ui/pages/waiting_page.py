"""Tela do núcleo sem addon com tela (o Anim): o Toolkit é só a base, as ferramentas ficam nos addons + a aba Info."""

from ..widgets import Paragraph, card
from . import info_page


def build(ui):
    t = ui.t
    notice = card(
        Paragraph(t("panel.core_waiting_body"), size=11),
        # UI por GPU = Blender 5.x: abre a aba Add-ons da Home (instala/atualiza por lá)
        ui.op("waiting.get", "hyblend.home", t("panel.core_waiting_button"), icon="plus", props={"page": "ADDONS"},
              tooltip=t("panel.core_waiting_tooltip")),
        title=t("panel.core_waiting_title"), icon="info",
    )
    return [notice] + info_page.build(ui)
