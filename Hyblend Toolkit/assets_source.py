"""assets_source.py -- le os arquivos do Assets.zip do jogo DIRETO, sem
extrair tudo de uma vez. O caminho do zip vem da pasta Hytale
configurada nas Preferences (ver hytale_install.py). Pasta Assets ja
extraida nao e mais suportada: o usuario aponta sempre a pasta Hytale.

Mora SÓ no Hyblend Toolkit (antes era uma cópia idêntica no CC e no Prefabs);
os addons pegam pela api.ZipAssetsSource. A pasta de cache vem de quem cria a
fonte (Documentos/Hyblend/<addon>/assets_cache).

Confirmado: o Assets.zip que o jogo instala e um .zip de verdade, com a
MESMA estrutura da pasta "Assets" que a gente ja mapeou inteira (nao um
formato proprietario que precisaria engenharia reversa) -- por isso da
pra ler com o modulo `zipfile` da biblioteca padrao do Python, sem
dependencia nova nenhuma.

bpy.data.images.load() e json.load() precisam de um caminho REAL no
disco (nao da pra "abrir direto de dentro do zip" sem passar por algum
arquivo intermediario) -- por isso ZipAssetsSource extrai sob demanda,
so o arquivo que for realmente pedido, pra uma pasta de cache, e
reaproveita se ja tiver extraido antes. Isso
significa que a PRIMEIRA vez que um item e usado tem um custo pequeno de
descompactar aquele arquivo especifico; da segunda vez em diante e
leitura direta do cache, sem tocar no .zip de novo.
"""

from __future__ import annotations

import json
import os
import zipfile
import zlib
from pathlib import Path
from typing import Optional


class AssetsSource:
    """Interface da fonte de Assets (hoje so ZipAssetsSource implementa;
    mantida separada pra quem usa nao depender do formato)."""

    def resolve_common(self, *parts: str) -> Path:
        """Caminho pra UM ARQUIVO relativo a Assets/Common/ (onde moram
        os .blockymodel/texturas de verdade)."""
        raise NotImplementedError

    def resolve_root(self, *parts: str) -> Path:
        """Caminho pra UM ARQUIVO relativo a Assets/ DIRETO."""
        raise NotImplementedError

    def resolve_root_dir(self, *parts: str) -> Path:
        """Caminho pra uma PASTA INTEIRA relativa a Assets/ DIRETO (ex:
        Cosmetics/CharacterCreator/, que o manifest_parser precisa
        listar com glob("*.json")) -- diferente de resolve_root, que so
        serve pra um arquivo especifico."""
        raise NotImplementedError

    def resolve_common_dir(self, *parts: str) -> Path:
        """Idem, mas relativo a Assets/Common/ (ex: Languages/, que
        precisa ser listada recursivamente pra achar os .lang de cada
        idioma)."""
        raise NotImplementedError

    def list_files(self, *parts: str) -> list:
        """Caminhos (relativos a Assets/, com "/") dos arquivos dentro de uma pasta e subpastas, SEM extrair."""
        raise NotImplementedError

    def read_text(self, posix_relative: str) -> Optional[str]:
        """Conteúdo de um arquivo de texto relativo a Assets/ (sem extrair), ou None se não existir."""
        raise NotImplementedError

    def close(self) -> None:
        """Libera recursos (ex: fecha o .zip aberto). Chamar quando a
        fonte nao for mais usada (ex: usuario trocou de pasta/zip nas
        Preferences, ou o addon foi desabilitado)."""


def _zip_stamp(zip_path):
    """(tamanho, data em ns) do Assets.zip, ou None se não der pra ler."""
    try:
        st = os.stat(zip_path)
        return (st.st_size, st.st_mtime_ns)
    except OSError:
        return None


def _crc32(path) -> int:
    crc = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            crc = zlib.crc32(chunk, crc)
    return crc & 0xFFFFFFFF


class ZipAssetsSource(AssetsSource):
    """Le direto de um Assets.zip -- extrai sob demanda (arquivo a
    arquivo, ou pasta inteira quando precisa listar conteudo) pra uma
    pasta de cache espelhando a mesma estrutura interna do zip.

    Detecta uma vez, na construcao, se as entradas do zip tem um prefixo
    de pasta raiz (ex. "Assets/Common/..." em vez de so "Common/...") --
    evita ter que testar isso toda vez que algo e resolvido."""

    def __init__(self, zip_path: Path, cache_dir: Path, refresh: bool = False):
        self.zip_path = zip_path
        self.cache_dir = cache_dir
        # refresh=True: arquivo já extraído com tamanho diferente do zip é extraído de novo (o jogo atualizou e o
        # cache é o mesmo). Padrão False = comportamento de sempre (CC/Prefabs).
        self._refresh = refresh
        self._zf = zipfile.ZipFile(zip_path, "r")
        self._stamp = _zip_stamp(zip_path)
        # Dict (nao lista) de proposito -- _find_entry e chamado MUITO
        # (inclusive de dentro de callbacks de EnumProperty, que o
        # Blender re-executa a cada redraw da UI). Um dict e O(1) por
        # busca; a versao anterior usava list.index(), O(n) -- pouco
        # importa num .zip de teste pequeno, mas um Assets.zip de
        # verdade pode ter milhares de entradas.
        entries = [n for n in self._zf.namelist() if not n.endswith("/")]
        self._entries_by_lower: dict = {n.lower(): n for n in entries}
        self._root_prefix = self._detect_root_prefix()
        # Pastas ja extraidas por completo (ver resolve_root_dir/
        # resolve_common_dir) -- sem isso, cada redraw do dropdown de
        # Categoria reescaneia TODAS as entradas do zip de novo (mesmo
        # que nenhum arquivo novo precise ser escrito, o loop de
        # comparacao de prefixo sozinho ja e desperdicio repetido).
        self._extracted_dirs: set = set()

    def _detect_root_prefix(self) -> str:
        """Devolve "" se as entradas ja comecam direto com "common/"/
        "cosmetics/", ou "algumprefixo/" se tiverem esse prefixo extra
        por cima (confirmado: o Assets.zip real tem "Assets/" como
        prefixo) -- escrito de um jeito que aceita qualquer nome de
        prefixo de 1 nivel, nao so "assets" literal."""
        for lower_name in self._entries_by_lower:
            if lower_name.startswith("common/") or lower_name.startswith("cosmetics/"):
                return ""
        for lower_name in self._entries_by_lower:
            parts = lower_name.split("/", 2)
            if len(parts) >= 2 and parts[1] in ("common", "cosmetics"):
                return parts[0] + "/"
        return ""

    def _find_entry(self, posix_relative: str) -> Optional[str]:
        needle = (self._root_prefix + posix_relative).lower()
        return self._entries_by_lower.get(needle)

    def _extract(self, entry_name: str, dest_relative: str) -> Path:
        dest = self.cache_dir / dest_relative
        stale = False
        if self._refresh and dest.is_file():
            try:
                stale = dest.stat().st_size != self._zf.getinfo(entry_name).file_size
            except (OSError, KeyError):
                stale = False
        if stale or not dest.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            with self._zf.open(entry_name) as src, dest.open("wb") as out:
                out.write(src.read())
        return dest

    def resolve_common(self, *parts: str) -> Path:
        posix_relative = "Common/" + "/".join(parts)
        entry = self._find_entry(posix_relative)
        if entry is None:
            # Path que nao existe de verdade -- quem chama ja confere
            # is_file() antes de usar (mesmo contrato de sempre), entao
            # isso se comporta identico ao caso "pasta solta, arquivo
            # faltando" (ver conversa sobre a Royal Emissary Cape).
            return self.cache_dir / posix_relative
        return self._extract(entry, posix_relative)

    def resolve_root(self, *parts: str) -> Path:
        posix_relative = "/".join(parts)
        entry = self._find_entry(posix_relative)
        if entry is None:
            return self.cache_dir / posix_relative
        return self._extract(entry, posix_relative)

    def resolve_root_dir(self, *parts: str) -> Path:
        """Extrai TODOS os arquivos daquela pasta (dentro do zip) pra
        cache_dir/<pasta>/, e devolve o caminho da pasta de destino --
        necessario pra qualquer coisa que precise listar conteudo (ex.
        manifest_parser.parse_character_creator_folder faz glob("*.json")
        num Path real, nao da pra fingir isso com um arquivo so)."""
        return self._extract_dir("/".join(parts))

    def resolve_common_dir(self, *parts: str) -> Path:
        return self._extract_dir("Common/" + "/".join(parts))

    def _extract_dir(self, posix_dir: str) -> Path:
        dest_dir = self.cache_dir / posix_dir
        if posix_dir in self._extracted_dirs:
            return dest_dir

        full_prefix = (self._root_prefix + posix_dir + "/").lower()
        for lower_name, real_name in self._entries_by_lower.items():
            if lower_name.startswith(full_prefix):
                rel = real_name[len(full_prefix):]
                self._extract(real_name, f"{posix_dir}/{rel}")
        dest_dir.mkdir(parents=True, exist_ok=True)  # garante que existe mesmo se a pasta no zip estiver vazia
        self._extracted_dirs.add(posix_dir)
        return dest_dir

    def list_files(self, *parts: str) -> list:
        prefix = (self._root_prefix + "/".join(parts) + "/").lower()
        cut = len(self._root_prefix)
        return sorted(real[cut:] for low, real in self._entries_by_lower.items() if low.startswith(prefix))

    def read_text(self, posix_relative: str) -> Optional[str]:
        entry = self._find_entry(posix_relative)
        if entry is None:
            return None
        with self._zf.open(entry) as f:
            return f.read().decode("utf-8-sig")

    def close(self) -> None:
        self._zf.close()

    # --- Jogo atualizado (Toolkit 0.9.7+; dependente confere com getattr, o 0.9.6 não tem) ---
    # Marca gravada no cache = (tamanho, data) do Assets.zip da última verificação. Diferente = o jogo atualizou
    # desde então (ou cache de uma versão antiga do addon, sem marca): sync_cache() acerta o que já foi extraído.

    STAMP_FILE = ".assets_zip_stamp.json"

    def zip_changed(self) -> bool:
        """O Assets.zip foi trocado depois que este objeto o abriu (jogo atualizou com o Blender aberto)? Barato."""
        return _zip_stamp(self.zip_path) != self._stamp

    def cache_outdated(self) -> bool:
        """O cache foi preenchido por outro Assets.zip (ou não tem marca)? Barato: lê um JSON pequeno."""
        try:
            with (self.cache_dir / self.STAMP_FILE).open(encoding="utf-8") as f:
                saved = json.load(f)
        except (OSError, ValueError):
            return True
        return saved != {"zip": str(self.zip_path), "stamp": list(self._stamp or ())}

    def sync_cache(self) -> list:
        """Confere TODO arquivo já extraído contra o zip (tamanho + CRC) e extrai de novo o que mudou; grava a
        marca. Devolve os caminhos (relativos ao cache, com "/") re-extraídos. Pesado (lê o cache): só em timer,
        e só quando cache_outdated()."""
        changed = []
        if self.cache_dir.is_dir():
            for path in self.cache_dir.rglob("*"):
                if not path.is_file() or path.name == self.STAMP_FILE:
                    continue
                rel = path.relative_to(self.cache_dir).as_posix()
                entry = self._find_entry(rel)
                if entry is None:
                    continue                     # saiu do jogo: fica (pode estar em uso num .blend)
                info = self._zf.getinfo(entry)
                try:
                    same = path.stat().st_size == info.file_size and _crc32(path) == info.CRC
                except OSError:
                    same = False
                if not same:
                    try:
                        with self._zf.open(entry) as src, path.open("wb") as out:
                            out.write(src.read())
                        changed.append(rel)
                    except OSError:
                        pass                     # travado (outro programa): fica o antigo
        self._extracted_dirs.clear()             # pasta inteira (resolve_*_dir) pode ter arquivo novo no zip
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            with (self.cache_dir / self.STAMP_FILE).open("w", encoding="utf-8") as f:
                json.dump({"zip": str(self.zip_path), "stamp": list(self._stamp or ())}, f)
        except OSError:
            pass
        return changed
