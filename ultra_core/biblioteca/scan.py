"""Scan único da biblioteca: casa pastas do disco com o catálogo.

ORIGEM DA IDEIA
---------------
Portado do ``backend/services/scan.py`` do libsync (normalização, classificação
auto/revisar/sem-match, sentinela e primitivas *mark/unmark*), com melhorias
pensadas para a realidade dos dois programas (o scan dos dois já
 era praticamente o mesmo código; aqui ele é um só, parametrizado):

  * **Match por ID de tag primeiro.** Arquivos baixados por este projeto trazem
    ``<SERVIÇO>ALBUMID``/``BARCODE``. Se a tag existe, o match é *certo* (não
    depende de nome). O libsync só tinha match por nome.
  * **Match por UPC** (``BARCODE``) contra o catálogo.
  * **Fuzzy de verdade** (rapidfuzz se houver, difflib se não -- ver
    ``_ratio``): candidatos "quase iguais" vão para *revisão*, nunca
    são auto-marcados.
  * **Estados do downloader**: pastas ``[INCOMPLETE]``/``[IN PROGRESS]`` nunca
    viram "completas" -- viram status ``incomplete``.
  * **Multi-disco**: ``Álbum/CD 01`` + ``Álbum/CD 02`` é UM álbum (o libsync
    gerava um candidato por disco).
  * **Adoção**: pasta com tag de ID que não está nos favoritos entra no
    catálogo como álbum "fora dos favoritos" (evita re-baixar o que você já
    tem mas não favoritou).

Regras de segurança herdadas: nunca auto-marca quando há mais de um candidato,
quando o profundidade de bits diverge ou quando a contagem de faixas diverge
(pasta com faixas faltando é download interrompido; marcar como completo
impediria baixar o resto).

O específico de cada serviço entra como ``VocabularioBiblioteca``
(``source`` + ``chaves_id_album``): o scan só lê as chaves de ID do
próprio serviço, então a mesma árvore produz o mesmo catálogo nos dois
programas (só muda o ``source`` das linhas). Sem vocabulário, lê as
chaves históricas dos dois (incl. a legada ``QDL_ALBUM_ID``).

O módulo lê tags com ``mutagen`` de forma *lazy* (função ``_read_tags``),
então a lógica de matching pode ser testada sem mutagen instalado.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import re
import unicodedata
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ultra_core.biblioteca.catalogo import STATUS_INCOMPLETE, LibraryDB
from ultra_core.biblioteca.modelo import VocabularioBiblioteca
from ultra_core.biblioteca.sentinela import (
    AUDIO_EXTENSIONS,
    _eh_dir_sem_seguir,
    _eh_juncao,
    _eh_symlink,
    build_payload,
    remove_sentinel,
    write_sentinel,
)
from ultra_core.executores import rodar

# Chaves de ID de álbum lidas sem vocabulário (históricas dos dois).
CHAVES_ID_ALBUM_PADRAO = ("QDL_ALBUM_ID", "QOBUZALBUMID", "TIDALALBUMID")


# Resolução do rapidfuzz cacheada: sem o pacote (a-Shell), o import
# falho a cada chamada custava ~46 µs dos ~66 µs de cada _ratio
# medidos -- mais que o próprio difflib. Resolve uma vez e lembra.
_fuzz_rapidfuzz: Any = None
_fuzz_resolvido = False


def _ratio_resolver() -> None:
    global _fuzz_rapidfuzz, _fuzz_resolvido
    if not _fuzz_resolvido:
        try:
            from rapidfuzz import fuzz

            _fuzz_rapidfuzz = fuzz
        except ImportError:
            _fuzz_rapidfuzz = None
        _fuzz_resolvido = True


def _ratio(a: str, b: str) -> float:
    """Similaridade 0..1: rapidfuzz se instalado, senão difflib.

    O rapidfuzz é opcional de propósito (não é dependência do núcleo --
    no a-Shell ele pode não existir); os dois programas já caíam para
    difflib do mesmo jeito.
    """
    _ratio_resolver()
    if _fuzz_rapidfuzz is not None:
        return _fuzz_rapidfuzz.ratio(a, b) / 100.0
    import difflib

    return difflib.SequenceMatcher(None, a, b).ratio()


def _ratio_acima(a: str, b: str, limiar: float) -> float | None:
    """``_ratio(a, b)`` se ela alcança ``limiar``, senão None.

    No caminho difflib (a-Shell sem rapidfuzz), os limites superiores
    baratos do SequenceMatcher (comprimento e contagem de caracteres)
    podam a maioria dos candidatos sem calcular a razão completa --
    o resultado devolvido, quando devolvido, é a razão exata de
    sempre, e None só sai quando a razão exata ficaria abaixo do
    limiar.
    """
    if a == b:
        return 1.0 if limiar <= 1.0 else None
    _ratio_resolver()
    if _fuzz_rapidfuzz is not None:
        r = _fuzz_rapidfuzz.ratio(a, b) / 100.0
        return r if r >= limiar else None
    import difflib

    matcher = difflib.SequenceMatcher(None, a, b)
    if matcher.real_quick_ratio() < limiar or matcher.quick_ratio() < limiar:
        return None
    r = matcher.ratio()
    return r if r >= limiar else None


logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Normalização
# ---------------------------------------------------------------------------

_PAREN_SUFFIX_RE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]\s*$")
_LEADING_THE_RE = re.compile(r"^the\s+", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")
# Marcadores de estado que o downloader coloca no NOME da pasta.
_STATE_PREFIX_RE = re.compile(r"^\s*\[(IN PROGRESS|INCOMPLETE)\]\s*", re.IGNORECASE)
# "CD 01", "Disc 2", "Disco 3", "Disk 1", "DVD 1"
_DISC_DIR_RE = re.compile(r"^(?:cd|dis[ck]o?|dvd)[\s._-]*\d+\b", re.IGNORECASE)


@functools.lru_cache(maxsize=16384)
def normalize(value: str | None) -> str:
    """Dobra um nome de artista/álbum numa chave estável de comparação.

    casefold, remove marcador de estado do downloader, remove sufixos
    ``(…)``/``[…]`` repetidamente ("X (Deluxe) [FLAC 24]" → "x"), NFKD sem
    diacríticos, remove um "The " inicial e colapsa espaços.

    Cacheada (limitada): artista/título se repetem entre pastas,
    candidatos do fuzzy e reconstruções do índice, e a normalização
    é função pura do texto.
    """
    if not value:
        return ""
    s = _STATE_PREFIX_RE.sub("", value).casefold()
    while True:
        stripped = _PAREN_SUFFIX_RE.sub("", s)
        if stripped == s:
            break
        s = stripped
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = _LEADING_THE_RE.sub("", s, count=1)
    return _WHITESPACE_RE.sub(" ", s).strip()


def folder_state(name: str) -> str:
    """``"in_progress"`` | ``"incomplete"`` | ``"ok"`` a partir do nome da pasta."""
    m = _STATE_PREFIX_RE.match(name or "")
    if not m:
        return "ok"
    return "in_progress" if m.group(1).upper() == "IN PROGRESS" else "incomplete"


def is_disc_folder(name: str) -> bool:
    return bool(_DISC_DIR_RE.match(name or ""))


# ---------------------------------------------------------------------------
# Leitura de pasta
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FolderMeta:
    """Metadados extraídos de uma pasta de álbum."""

    folder: Path
    artist: str
    album: str
    bit_depth: int | None
    sample_rate: float | None
    track_count: int
    source: str  # "tags" | "folder_name"
    state: str = "ok"  # "ok" | "incomplete" | "in_progress"
    service_album_id: str | None = None  # ID do álbum no serviço (tag)
    upc: str | None = None  # BARCODE


def _is_audio(p: Path) -> bool:
    return p.is_file() and not p.is_symlink() and p.suffix.lower() in AUDIO_EXTENSIONS


def _entrada_audio(entry: os.DirEntry) -> bool:
    """``_is_audio`` sobre DirEntry: o tipo vem do scandir, sem stat.

    ``is_file(follow_symlinks=False)`` já exclui symlink (o tipo da
    entrada é o link, não o alvo), igual ao par is_file+is_symlink.
    """
    try:
        eh_arquivo = entry.is_file(follow_symlinks=False)
    except OSError:
        return False  # entrada inacessível não aborta a varredura
    return eh_arquivo and Path(entry.name).suffix.lower() in AUDIO_EXTENSIONS


def _audios_de(folder: Path) -> list[Path]:
    with os.scandir(folder) as entradas:
        return sorted(folder / e.name for e in entradas if _entrada_audio(e))


def audio_files(folder: Path) -> list[Path]:
    """Áudios da pasta; se ela só tem subpastas ``CD N``, junta os dos discos."""
    direct = _audios_de(folder)
    if direct:
        return direct
    out: list[Path] = []
    with os.scandir(folder) as entradas:
        discos = sorted(
            (folder / e.name for e in entradas if _eh_dir_sem_seguir(e) and not _eh_juncao(e)),
            key=lambda p: p.name,
        )
    for d in discos:
        if is_disc_folder(d.name):
            out.extend(_audios_de(d))
    return out


def _first(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if value is None:
        return None
    text = getattr(value, "text", None)  # frames ID3
    if text:
        value = text[0]
    value = str(value).strip()
    return value or None


def _read_tags(path: Path, chaves_id_album: tuple[str, ...] = CHAVES_ID_ALBUM_PADRAO) -> dict:
    """Lê artista/álbum/bit-depth/sample-rate + IDs de serviço de UM arquivo.

    Devolve ``{}`` se o mutagen não estiver instalado ou o arquivo for ilegível.
    Isolado numa função para os testes poderem substituí-la.

    FLAC/MP3/M4A abrem uma vez só (``SessaoArquivo``): antes eram o
    objeto "easy" mais um segundo parse (ID3/MP4) para os IDs de
    serviço. Outros formatos seguem no ``mutagen.File(easy=True)``.
    """
    if path.suffix.lower() in (".flac", ".mp3", ".m4a", ".mp4"):
        try:
            from ultra_core.tags.escrita import SessaoArquivo

            leitura = SessaoArquivo(path).leitura()
        except Exception:
            logger.debug("Sem tags legíveis em %s", path, exc_info=True)
            return {}
        tags = leitura.tags
        out: dict[str, Any] = {
            "artist": _first(tags.get("ALBUMARTIST")) or _first(tags.get("ARTIST")),
            "album": _first(tags.get("ALBUM")),
        }
        if leitura.bits_amostra:
            out["bit_depth"] = leitura.bits_amostra
        if leitura.taxa_amostragem_hz:
            out["sample_rate"] = round(leitura.taxa_amostragem_hz / 1000, 1)
        # M4A: ID/UPC só do namespace com.apple.iTunes (como a
        # leitura antiga fazia átomo a átomo); freeform homônima de
        # outro namespace não vincula a pasta ao álbum errado.
        fonte_ids = leitura.freeforms_itunes if leitura.freeforms_itunes is not None else tags
        for chave in chaves_id_album:
            out["service_album_id"] = _first(fonte_ids.get(chave.upper()))
            if out["service_album_id"]:
                break
        out["upc"] = _first(fonte_ids.get("BARCODE") or fonte_ids.get("UPC"))
        return out
    try:
        import mutagen
    except ImportError:  # pragma: no cover - mutagen é dependência do projeto
        return {}
    out = {}
    try:
        easy = mutagen.File(str(path), easy=True)
    except Exception:
        easy = None
    if easy is not None:
        tags_easy = getattr(easy, "tags", None)
        if tags_easy is not None:
            out["artist"] = _first(tags_easy.get("albumartist")) or _first(tags_easy.get("artist"))
            out["album"] = _first(tags_easy.get("album"))
        info = getattr(easy, "info", None)
        if info is not None:
            bps = getattr(info, "bits_per_sample", None)
            if isinstance(bps, int) and bps > 0:
                out["bit_depth"] = bps
            sr = getattr(info, "sample_rate", None)
            if isinstance(sr, (int, float)) and sr > 0:
                out["sample_rate"] = round(sr / 1000, 1)
    return out


def _parse_folder_name(name: str) -> tuple[str | None, str]:
    """``"Artista - Álbum (2019) [FLAC 24]"`` → ``("Artista", "Álbum (2019) [FLAC 24]")``."""
    name = _STATE_PREFIX_RE.sub("", name).strip()
    if " - " in name:
        artist, album = name.split(" - ", 1)
        return artist.strip(), album.strip()
    return None, name


def read_folder_metadata(
    folder: Path,
    vocabulario: VocabularioBiblioteca | None = None,
    *,
    audios: list[Path] | tuple[Path, ...] | None = None,
) -> FolderMeta | None:
    """Extrai metadados de uma pasta. None se não houver áudio.

    Com ``vocabulario``, só as chaves de ID daquele serviço são lidas.
    ``audios`` é a lista já descoberta pelo inventário
    (:func:`inventario_album_folders`): sem ela, a pasta é
    re-escaneada aqui -- era a segunda varredura de cada pasta.
    """
    files = list(audios) if audios is not None else audio_files(folder)
    if not files:
        return None
    chaves = (
        vocabulario.chaves_id_album if vocabulario and vocabulario.chaves_id_album else CHAVES_ID_ALBUM_PADRAO
    )
    tags = _read_tags(files[0], chaves)
    artist = tags.get("artist")
    album = tags.get("album")
    source = "tags" if (artist and album) else "folder_name"
    if not album:
        p_artist, p_album = _parse_folder_name(folder.name)
        album = p_album
        artist = artist or p_artist
    if not album:
        return None
    return FolderMeta(
        folder=folder,
        artist=artist or "",
        album=album,
        bit_depth=tags.get("bit_depth"),
        sample_rate=tags.get("sample_rate"),
        track_count=len(files),
        source=source,
        state=folder_state(folder.name),
        service_album_id=tags.get("service_album_id"),
        upc=tags.get("upc"),
    )


# ---------------------------------------------------------------------------
# Índice e classificação
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    album_id: int
    source: str
    artist: str
    title: str
    score: float
    reason: str


@dataclass(frozen=True)
class MatchResult:
    kind: str  # "auto_match" | "review" | "unmatched"
    album_id: int | None = None
    reason: str = ""
    candidates: tuple[Candidate, ...] = ()


@dataclass
class LibraryIndex:
    by_full_key: dict[tuple[str, str], list[dict]] = field(default_factory=dict)
    by_album_only: dict[str, list[dict]] = field(default_factory=dict)
    by_artist: dict[str, list[dict]] = field(default_factory=dict)
    by_source_id: dict[tuple[str, str], dict] = field(default_factory=dict)
    by_upc: dict[str, list[dict]] = field(default_factory=dict)
    # (artista, título) normalizados por id do álbum: o fuzzy
    # renormalizava o candidato a cada pasta classificada.
    normalizados: dict[int, tuple[str, str]] = field(default_factory=dict)


def build_library_index(albums: list[dict]) -> LibraryIndex:
    full: dict[tuple[str, str], list[dict]] = defaultdict(list)
    by_album: dict[str, list[dict]] = defaultdict(list)
    by_artist: dict[str, list[dict]] = defaultdict(list)
    by_id: dict[tuple[str, str], dict] = {}
    by_upc: dict[str, list[dict]] = defaultdict(list)
    normalizados: dict[int, tuple[str, str]] = {}
    for a in albums:
        na, nt = normalize(a["artist"]), normalize(a["title"])
        full[(na, nt)].append(a)
        by_album[nt].append(a)
        by_artist[na].append(a)
        by_id[(a["source"], str(a["source_album_id"]))] = a
        normalizados[a["id"]] = (na, nt)
        upc = (a.get("upc") or "").strip().lstrip("0")
        if upc:
            by_upc[upc].append(a)
    return LibraryIndex(dict(full), dict(by_album), dict(by_artist), by_id, dict(by_upc), normalizados)


def _bit_depth_matches(local: int | None, library: int | None) -> bool:
    """Desconhecido de um dos lados é tratado como 'compatível'."""
    if local is None or library is None:
        return True
    return local == library


def _track_count_matches(local: int | None, library: int | None) -> bool:
    """Contagem desconhecida (None/0) é 'compatível'.

    Pasta com número de faixas diferente do álbum quase sempre é download
    interrompido; auto-marcar impediria baixar as faltantes -- vai p/ revisão.
    """
    if not local or not library:
        return True
    return local == library


def _compat(meta: FolderMeta, album: dict) -> list[str]:
    reasons = []
    if not _bit_depth_matches(meta.bit_depth, album.get("bit_depth")):
        reasons.append(f"bit_depth_mismatch: local={meta.bit_depth} catalogo={album.get('bit_depth')}")
    if not _track_count_matches(meta.track_count, album.get("track_count")):
        reasons.append(f"track_count_mismatch: local={meta.track_count} catalogo={album.get('track_count')}")
    return reasons


def _cand(album: dict, score: float, reason: str) -> Candidate:
    return Candidate(album["id"], album["source"], album["artist"], album["title"], score, reason)


def classify(
    meta: FolderMeta,
    index: LibraryIndex,
    *,
    source: str,
    fuzzy_threshold: float = 0.85,
) -> MatchResult:
    """Classifica UMA pasta contra o catálogo.

    Ordem: ID de tag → UPC → nome exato normalizado → fuzzy (só revisão).
    Pasta ``[INCOMPLETE]``/``[IN PROGRESS]`` nunca é ``auto_match``.
    """
    can_auto = meta.state == "ok"

    # 1) ID de serviço gravado na tag: identidade certa.
    if meta.service_album_id:
        album = index.by_source_id.get((source, str(meta.service_album_id)))
        if album is not None:
            reasons = _compat(meta, album)
            if not reasons and can_auto:
                return MatchResult("auto_match", album["id"], "tag_id")
            if not can_auto:
                reasons.append(f"pasta_{meta.state}")
            return MatchResult(
                "review",
                candidates=(_cand(album, 0.99, "; ".join(reasons) or "tag_id"),),
            )

    # 2) UPC (BARCODE).
    if meta.upc:
        hits = index.by_upc.get(meta.upc.strip().lstrip("0"), [])
        hits = [h for h in hits if h["source"] == source] or hits
        if len(hits) == 1:
            album = hits[0]
            reasons = _compat(meta, album)
            if not reasons and can_auto:
                return MatchResult("auto_match", album["id"], "upc")
            if not can_auto:
                reasons.append(f"pasta_{meta.state}")
            return MatchResult("review", candidates=(_cand(album, 0.97, "; ".join(reasons) or "upc"),))

    # 3) Nome exato normalizado.
    na, nt = normalize(meta.artist), normalize(meta.album)
    candidates = index.by_full_key.get((na, nt), []) if na else index.by_album_only.get(nt, [])

    if candidates:
        compatible = [a for a in candidates if not _compat(meta, a)]
        # Só auto-marca com UM candidato no total, UM compatível, artista
        # confiável e pasta em estado normal.
        if len(candidates) == 1 and len(compatible) == 1 and na and can_auto:
            return MatchResult("auto_match", compatible[0]["id"], "exact")
        out = []
        for album in candidates:
            reasons = []
            if not na:
                reasons.append("missing_artist")
            reasons.extend(_compat(meta, album))
            if not can_auto:
                reasons.append(f"pasta_{meta.state}")
            if len(candidates) > 1 and not reasons:
                reasons.append("multiple_candidates")
            if not reasons:
                reasons.append("ambiguous")
            out.append(_cand(album, 0.9 if na else 0.6, "; ".join(reasons)))
        return MatchResult("review", candidates=tuple(out))

    # 4) Fuzzy (sempre revisão).
    fuzzy_hits: dict[int, Candidate] = {}
    if na:
        for album in index.by_artist.get(na, []):
            normalizado = index.normalizados.get(album["id"])
            titulo_norm = normalizado[1] if normalizado else normalize(album["title"])
            r = _ratio_acima(nt, titulo_norm, fuzzy_threshold)
            if r is not None:
                fuzzy_hits[album["id"]] = _cand(album, round(r, 3), f"fuzzy: titulo={r:.2f}")
    for album in index.by_album_only.get(nt, []):
        if not na:
            # Sem artista local a razão é 0 (só entra com limiar <= 0,
            # como sempre foi).
            r = 0.0 if fuzzy_threshold <= 0 else None
        else:
            normalizado = index.normalizados.get(album["id"])
            artista_norm = normalizado[0] if normalizado else normalize(album["artist"])
            r = _ratio_acima(na, artista_norm, fuzzy_threshold)
        if r is not None and album["id"] not in fuzzy_hits:
            fuzzy_hits[album["id"]] = _cand(album, round(r, 3), f"fuzzy: artista={r:.2f}")
    if fuzzy_hits:
        ranked = sorted(fuzzy_hits.values(), key=lambda c: c.score, reverse=True)[:5]
        return MatchResult("review", candidates=tuple(ranked))

    return MatchResult("unmatched")


# ---------------------------------------------------------------------------
# Descoberta de pastas
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InventarioPasta:
    """Uma pasta de álbum já descoberta, com o que a descoberta viu.

    ``audios`` na mesma ordem de :func:`audio_files` e
    ``tem_sentinela`` do mesmo ``scandir``: quem lê os metadados
    depois não re-escaneia a pasta nem faz stat da sentinela.
    """

    folder: Path
    audios: tuple[Path, ...]
    tem_sentinela: bool = False


def inventario_album_folders(root: Path, max_depth: int = 4) -> tuple[list[InventarioPasta], list[str]]:
    """Descoberta única: pastas de álbum + áudios + sentinela, num walk só.

    Mesmas regras de :func:`find_album_folders` (pasta com áudio
    direto é álbum e não é aprofundada; multi-disco vira UM álbum;
    symlinks e pastas ocultas ignorados; ilegível vai para
    ``skipped``), devolvendo junto o que cada pasta tinha -- a
    leitura de metadados consome daqui em vez de re-escanear.
    """
    results: list[InventarioPasta] = []
    skipped: list[str] = []

    def walk(folder: Path, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            with os.scandir(folder) as entradas:
                children = sorted(entradas, key=lambda e: e.name)
        except OSError as exc:
            logger.warning("scan: pulando pasta ilegível %s: %s", folder, exc)
            skipped.append(str(folder))
            return
        # DirEntry traz o tipo do scandir: is_file/is_dir/is_symlink
        # não viram um stat por filho, como viravam com Path.iterdir.
        audios = tuple(sorted(folder / e.name for e in children if _entrada_audio(e)))

        def _tem_sentinela() -> bool:
            for e in children:
                if e.name != ".streamrip.json":
                    continue
                try:
                    return e.is_file()
                except OSError:
                    return False
            return False

        tem_sentinela = _tem_sentinela()
        if audios:
            results.append(InventarioPasta(folder, audios, tem_sentinela))
            return
        subdirs = []
        for entry in children:
            # Symlink e junção do Windows: ignorados (nunca
            # atravessar para fora da raiz escolhida).
            if _eh_symlink(entry) or _eh_juncao(entry):
                skipped.append(str(folder / entry.name))
                continue
            if _eh_dir_sem_seguir(entry) and not entry.name.startswith("."):
                subdirs.append(folder / entry.name)
        discs = [d for d in subdirs if is_disc_folder(d.name)]
        if discs and len(discs) == len(subdirs):
            try:
                audios_discos: list[Path] = []
                for disco in discs:
                    audios_discos.extend(_audios_de(disco))
            except OSError:
                skipped.append(str(folder))
                return
            if audios_discos:
                results.append(InventarioPasta(folder, tuple(audios_discos), tem_sentinela))
                return
        for child in subdirs:
            walk(child, depth + 1)

    walk(root, 0)
    results.sort(key=lambda item: item.folder)
    return results, skipped


def find_album_folders(root: Path, max_depth: int = 4) -> tuple[list[Path], list[str]]:
    """Acha pastas que parecem álbuns (têm áudio direto ou só ``CD N`` com áudio).

    Uma pasta com áudio direto é álbum e NÃO é aprofundada. Multi-disco vira
    UM álbum (a pasta-pai). Symlinks e pastas ocultas são ignorados; diretório
    ilegível vai para ``skipped`` sem abortar a varredura.
    """
    inventario, skipped = inventario_album_folders(root, max_depth)
    return [item.folder for item in inventario], skipped


# ---------------------------------------------------------------------------
# Primitivas mark / unmark
# ---------------------------------------------------------------------------


def mark_album_downloaded(
    lib: LibraryDB,
    album_id: int,
    *,
    folder: str | os.PathLike,
    sentinel_enabled: bool = True,
    downloaded_at: str | None = None,
    tracks: list[dict] | None = None,
) -> dict:
    """Marca o álbum como completo no catálogo (+ sentinela best-effort).

    Idempotente. Devolve a linha atualizada.
    """
    lib.set_download_state(
        album_id,
        downloaded=True,
        downloaded_at=downloaded_at,
        local_folder_path=str(folder),
    )
    album = lib.get_album(album_id)
    assert album is not None
    if sentinel_enabled:
        write_sentinel(
            folder,
            build_payload(
                album["source"],
                album["source_album_id"],
                album["title"],
                album["artist"],
                album.get("track_count"),
                tracks,
                release_date=album.get("release_date"),
                downloaded_at=album.get("downloaded_at"),
            ),
        )
    return album


def unmark_album_downloaded(lib: LibraryDB, album_id: int, *, remove_files: bool = True) -> dict:
    """Desmarca o álbum e remove a sentinela da pasta (se houver)."""
    old = lib.set_download_state(album_id, downloaded=False)
    if remove_files:
        remove_sentinel(old.get("local_folder_path"))
    return old


# ---------------------------------------------------------------------------
# Orquestração
# ---------------------------------------------------------------------------

DedupWriter = Callable[[dict, Path, FolderMeta], Awaitable[None]]
ProgressCb = Callable[[int, int, Path], None]


def _review_item(meta: FolderMeta, result: MatchResult) -> dict:
    return {
        "folder": str(meta.folder),
        "local_artist": meta.artist,
        "local_album": meta.album,
        "local_bit_depth": meta.bit_depth,
        "local_sample_rate": meta.sample_rate,
        "local_track_count": meta.track_count,
        "candidates": [
            {
                "album_id": c.album_id,
                "source": c.source,
                "artist": c.artist,
                "title": c.title,
                "score": c.score,
                "reason": c.reason,
            }
            for c in result.candidates
        ],
    }


def _ler_pasta(
    item: InventarioPasta,
    vocabulario: VocabularioBiblioteca | None,
    rescan: bool,
) -> tuple[bool, FolderMeta | None]:
    """(pulada por sentinela?, metadados) de uma pasta, síncrono.

    Roda inteiro numa thread do ``run_scan``: sentinela presente sem
    ``rescan`` pula a pasta sem ler tag nenhuma. Sentinela e áudios
    vêm do inventário da descoberta -- sem stat nem re-scan aqui.
    """
    if not rescan and item.tem_sentinela:
        return True, None
    return False, read_folder_metadata(item.folder, vocabulario, audios=item.audios)


def _ler_e_classificar_pasta(
    item: InventarioPasta,
    vocabulario: VocabularioBiblioteca | None,
    rescan: bool,
    index: LibraryIndex,
    source: str,
    fuzzy_threshold: float,
) -> tuple[bool, FolderMeta | None, MatchResult | None]:
    """Leitura + classificação da pasta no mesmo hop de thread.

    A classificação (normalização + fuzzy) rodava no event loop a
    cada pasta; aqui ela acompanha a leitura de tags na thread, e o
    loop só aplica o resultado.
    """
    pulada, meta = _ler_pasta(item, vocabulario, rescan)
    if pulada or meta is None:
        return pulada, meta, None
    return False, meta, classify(meta, index, source=source, fuzzy_threshold=fuzzy_threshold)


# Janela de leitura do run_scan: o executor "disco" tem 4 threads;
# mais que isso em voo só materializa metadados esperando aplicação.
_JANELA_SCAN = 4


async def run_scan(
    lib: LibraryDB,
    root: str | os.PathLike,
    *,
    source: str | None = None,
    vocabulario: VocabularioBiblioteca | None = None,
    apply: bool = True,
    sentinel_enabled: bool = True,
    adopt_unknown: bool = True,
    rescan: bool = False,
    max_depth: int = 4,
    fuzzy_threshold: float = 0.85,
    dedup_writer: DedupWriter | None = None,
    progress: ProgressCb | None = None,
    stop_event: asyncio.Event | None = None,
) -> dict:
    """Varre ``root``, classifica cada pasta e (se ``apply``) marca os matches certos.

    ``apply=False`` é o *dry-run*: classifica e reporta, não grava nada.
    Trabalho de disco/mutagen roda em thread para não travar o event loop.
    O ``source`` vem do argumento ou do ``vocabulario`` (que também diz
    quais chaves de ID de tag ler); sem nenhum dos dois, é erro.
    """
    if source is None and vocabulario is not None:
        source = vocabulario.source
    if not source:
        raise ValueError("run_scan precisa de source ou de VocabularioBiblioteca")
    report: dict[str, Any] = {
        "status": "complete",
        "root": str(root),
        "scanned": 0,
        "sentinel_skipped": 0,
        "skipped_dirs": [],
        "auto_matched": [],
        "adopted": [],
        "incomplete": [],
        "review": [],
        "unmatched": [],
        "failed": [],
        "dry_run": not apply,
    }
    root_path = Path(root)
    if not await rodar("disco", root_path.is_dir):
        report["status"] = "root_not_found"
        return report

    # Consulta do catálogo + montagem do índice fora do event loop
    # (eram síncronos aqui: um catálogo grande travava a UI do scan).
    index = await rodar("sqlite", lambda: build_library_index(lib.get_all_albums_for_index()))
    inventario, skipped = await rodar("disco", inventario_album_folders, root_path, max_depth)
    report["skipped_dirs"] = skipped
    total = len(inventario)

    # Janela limitada de leituras no executor de disco: até
    # _JANELA_SCAN pastas lendo/classificando ao mesmo tempo (antes
    # era uma de cada vez, com as outras threads de disco paradas),
    # sem materializar os metadados da biblioteca inteira. A
    # APLICAÇÃO continua na ordem da descoberta, uma a uma: ordem do
    # relatório, progresso e escrita no catálogo são os de sempre.
    from collections import deque

    pendentes: deque = deque()
    proxima = 0

    def _encher_janela() -> None:
        nonlocal proxima
        while len(pendentes) < _JANELA_SCAN and proxima < total:
            if stop_event is not None and stop_event.is_set():
                return
            item = inventario[proxima]
            proxima += 1
            tarefa = asyncio.ensure_future(
                rodar(
                    "disco",
                    _ler_e_classificar_pasta,
                    item,
                    vocabulario,
                    rescan,
                    index,
                    source,
                    fuzzy_threshold,
                )
            )
            pendentes.append((proxima, item, tarefa))

    try:
        _encher_janela()
        while pendentes:
            if stop_event is not None and stop_event.is_set():
                report["status"] = "interrupted"
                break
            i, item, tarefa = pendentes.popleft()
            folder = item.folder
            report["scanned"] = i
            if progress:
                progress(i, total, folder)
            pulada_por_sentinela, meta, result = await tarefa
            _encher_janela()
            if pulada_por_sentinela:
                report["sentinel_skipped"] += 1
                continue
            if meta is None or result is None:
                continue

            try:
                if result.kind == "auto_match" and result.album_id is not None:
                    entry = {
                        "album_id": result.album_id,
                        "folder": str(folder),
                        "reason": result.reason,
                    }
                    if apply:
                        album = await rodar(
                            "sqlite",
                            mark_album_downloaded,
                            lib,
                            result.album_id,
                            folder=folder,
                            sentinel_enabled=sentinel_enabled,
                        )
                        if dedup_writer is not None:
                            await dedup_writer(album, folder, meta)
                    report["auto_matched"].append(entry)

                elif result.kind == "review":
                    # Pasta interrompida com match por ID certo: registra o estado.
                    if meta.state != "ok" and len(result.candidates) == 1:
                        cand = result.candidates[0]
                        report["incomplete"].append(
                            {
                                "album_id": cand.album_id,
                                "folder": str(folder),
                                "state": meta.state,
                                "title": cand.title,
                                "artist": cand.artist,
                            }
                        )
                        if apply:
                            await rodar("sqlite", lib.update_status, cand.album_id, STATUS_INCOMPLETE)
                            await rodar("sqlite", lib.set_local_folder, cand.album_id, str(folder))
                    else:
                        report["review"].append(_review_item(meta, result))

                else:  # unmatched
                    if adopt_unknown and meta.service_album_id and meta.state == "ok":
                        entry = {
                            "source": source,
                            "source_album_id": meta.service_album_id,
                            "folder": str(folder),
                            "title": meta.album,
                            "artist": meta.artist,
                        }
                        if apply:
                            new_id = await rodar(
                                "sqlite",
                                lib.upsert_album,
                                source,
                                meta.service_album_id,
                                meta.album,
                                meta.artist,
                                track_count=meta.track_count,
                                bit_depth=meta.bit_depth,
                                sample_rate=meta.sample_rate,
                                upc=meta.upc,
                            )
                            album = await rodar(
                                "sqlite",
                                mark_album_downloaded,
                                lib,
                                new_id,
                                folder=folder,
                                sentinel_enabled=sentinel_enabled,
                            )
                            if dedup_writer is not None:
                                await dedup_writer(album, folder, meta)
                        report["adopted"].append(entry)
                    else:
                        report["unmatched"].append(str(folder))
            except Exception as exc:  # uma pasta ruim não derruba o scan inteiro
                logger.exception("scan: falha ao processar %s", folder)
                report["failed"].append({"folder": str(folder), "error": str(exc)})
    finally:
        for _i, _item, tarefa in pendentes:
            tarefa.cancel()

    return report


def apply_review_choice(
    lib: LibraryDB,
    item: dict,
    album_id: int,
    *,
    sentinel_enabled: bool = True,
) -> dict:
    """Aplica a escolha manual do usuário para um item de revisão."""
    return mark_album_downloaded(lib, album_id, folder=item["folder"], sentinel_enabled=sentinel_enabled)


# ---------------------------------------------------------------------------
# Reconciliação de sentinelas (disco ⇄ catálogo)
# ---------------------------------------------------------------------------


def reconcile_sentinels(
    lib: LibraryDB,
    root: str | os.PathLike,
    *,
    apply: bool = True,
    fix_missing: bool = False,
    max_depth: int = 4,
) -> dict:
    """Confronta as sentinelas do disco com o catálogo.

    * sentinela válida + pasta consistente → álbum marcado ``complete``
      (criado no catálogo se ainda não existir);
    * sentinela com problema (faixas faltando, JSON ruim…) → ``invalid``;
    * catálogo diz ``complete`` mas a pasta sumiu → ``missing_on_disk``
      (com ``fix_missing`` o álbum volta a ``not_downloaded``).
    """
    from ultra_core.biblioteca.sentinela import (
        SentinelValidationError,
        discover_sentinels,
        sentinel_downloaded_at,
        sentinel_identity,
        validate_folder,
    )

    records, failures, scanned = discover_sentinels(root, max_depth=max_depth)
    report: dict[str, Any] = {
        "scanned": scanned,
        "reconciled": [],
        "invalid": list(failures),
        "missing_on_disk": [],
        "dry_run": not apply,
    }
    seen: set[tuple[str, str]] = set()
    for rec in records:
        try:
            source, sid = sentinel_identity(rec.payload)
            problemas = validate_folder(rec.folder, rec.payload, audios=rec.audios)
            if problemas:
                report["invalid"].append(
                    {
                        "folder": str(rec.folder),
                        "source": source,
                        "album_id": sid,
                        "error": "; ".join(problemas),
                    }
                )
                continue
            seen.add((source, sid))
            if apply:
                title = str(rec.payload.get("title") or "").strip() or "Unknown"
                artist = str(rec.payload.get("artist") or "").strip() or "Unknown"
                count = rec.payload.get("tracks_count")
                album_id = lib.upsert_album(
                    source,
                    sid,
                    title,
                    artist,
                    track_count=int(count) if isinstance(count, int) and count > 0 else None,
                    release_date=rec.payload.get("release_date"),
                )
                lib.set_download_state(
                    album_id,
                    downloaded=True,
                    downloaded_at=sentinel_downloaded_at(rec.payload),
                    local_folder_path=str(rec.folder),
                )
            report["reconciled"].append({"source": source, "album_id": sid, "folder": str(rec.folder)})
        except (SentinelValidationError, ValueError) as exc:
            report["invalid"].append({"folder": str(rec.folder), "error": str(exc)})

    for a in lib.get_albums(status="complete"):
        folder = a.get("local_folder_path")
        if folder and os.path.isdir(folder):
            continue
        if (a["source"], str(a["source_album_id"])) in seen:
            continue
        report["missing_on_disk"].append(
            {
                "album_id": a["id"],
                "source": a["source"],
                "artist": a["artist"],
                "title": a["title"],
                "folder": folder or None,
            }
        )
        if apply and fix_missing:
            lib.set_download_state(a["id"], downloaded=False)
    return report
