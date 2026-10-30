"""userdata.py -- pasta UserData do Hytale (dados do jogador), pros addons Hyblend. Sem bpy.

CachedPlayerSkins/<id>.json = skin atual do jogador (um arquivo por conta). É CÓPIA LOCAL: a skin de verdade
fica na conta (log do jogo: "Updating player skin to services"). Ler é seguro; gravar ali não é suportado
(o jogo deve sobrescrever ao baixar da conta -- hipótese, teste pendente nas notas do CC).
Formato: 20 chaves fixas ("bodyCharacteristic", "haircut", ...) -> "Item.Cor[.Variante]" ou null."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .interface.gpu_ui import hytale_install

PLAYER_SKINS = "player_skins:"


def player_skins(hytale_dir) -> list:
    """Skins do jogador em CachedPlayerSkins, a mais recente primeiro (lista de Path; vazia se não houver)."""
    if not hytale_dir:
        return []
    folder = hytale_install.resolve(hytale_dir, PLAYER_SKINS)
    found = []
    try:
        for path in folder.glob("*.json"):
            try:
                found.append((path.stat().st_mtime, path))
            except OSError:          # sumiu entre o glob e o stat
                pass
    except OSError:
        return []
    return [path for _mtime, path in sorted(found, reverse=True)]


def read_json(path) -> dict:
    """Lê um JSON do jogo (UTF-8, aceita BOM). Levanta OSError/ValueError; quem chama reporta."""
    with open(path, "r", encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return data


def write_json(path, data) -> Path:
    """Grava JSON (indentado como o jogo, UTF-8) de forma atômica: arquivo temporário na mesma pasta + replace.
    Uma falha no meio nunca deixa um arquivo pela metade."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path
