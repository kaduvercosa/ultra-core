"""Sentinela única por álbum (``.streamrip.json``): dedup pelo disco.

ORIGEM DA IDEIA
---------------
Portado do libsync (``backend/services/sentinels.py`` + ``scan.py``): cada pasta
de álbum baixado com sucesso recebe um pequeno JSON dizendo *qual* álbum de
*qual* serviço ela contém. Isso resolve três problemas que o banco SQLite
sozinho não resolve:

  1. Reconstruir o estado depois de ``--purge``/perda do banco (a verdade está
     no disco, junto dos arquivos).
  2. Detectar pasta movida/apagada (banco diz "baixado", disco não tem nada).
  3. Interoperar com outras ferramentas (o nome e o formato são os mesmos do
     libsync, então uma biblioteca escaneada por um serve para o outro; o
     campo ``source`` diferencia Qobuz de Tidal).

O nome do arquivo (``.streamrip.json``) é herdado do libsync de propósito --
NÃO renomeie sem renomear lá também. Escrita é atômica (tmp + ``os.replace``)
e *best-effort*: um NAS somente-leitura nunca derruba um download.

PAYLOAD ÚNICO (Fase 3, ultra-core 0.3.0)
---------------------------------------
Os dois programas já gravavam quase o mesmo payload; divergiam em dois
pontos (auditoria 1.3): o qobuz gravava ``tracks[].success`` sempre
``true`` e sem ``path``, com ``quality={format, bit_depth,
sampling_rate}``; o tidal gravava ``success`` real + ``path``, com
``quality={tier, format, bit_depth}``. O payload único fica com o melhor
dos dois: ``success`` REAL e ``path`` quando houver, e ``quality`` com os
quatro campos unificados e opcionais (``format``/``bit_depth``/
``sampling_rate``/``tier`` -- cada programa preenche os que a sua API
fornece). A LEITURA continua aceitando os payloads antigos dos dois (e os
sem ``source``, do libsync/streamrip): ``read_sentinel`` e
``discover_sentinels`` devolvem o payload já normalizado por
``normalizar_payload``, sem perder chaves desconhecidas.

Este módulo é puro (só biblioteca padrão): não importa mutagen nem rede,
então roda em qualquer ambiente, inclusive a-Shell/iOS.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ultra_core.auxiliares.arquivos import atomic_write_json

logger = logging.getLogger(__name__)

SENTINEL_FILENAME = ".streamrip.json"
SUPPORTED_SOURCES = {"qobuz", "tidal"}

AUDIO_EXTENSIONS = {
    ".aif",
    ".aiff",
    ".alac",
    ".ape",
    ".flac",
    ".m4a",
    ".mp3",
    ".ogg",
    ".opus",
    ".wav",
}


class SentinelValidationError(ValueError):
    """A sentinela (ou a pasta dela) é insegura, inválida ou incompleta."""


@dataclass(frozen=True)
class SentinelRecord:
    """Uma sentinela válida (JSON objeto) + a pasta real onde ela mora.

    ``audios`` é a contagem de áudios da pasta (mesma regra de
    :func:`count_audio_files`) colhida na própria descoberta, quando
    a subárvore foi varrida inteira; ``None`` quando a profundidade
    da descoberta não alcançou os netos -- aí quem valida conta.
    """

    folder: Path
    payload: dict
    audios: int | None = None


def utc_now_iso() -> str:
    """Timestamp ISO-8601 em UTC (com offset), estável para comparar/ordenar."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Escrita / leitura / remoção
# ---------------------------------------------------------------------------


# Campos unificados de ``quality`` (todos opcionais; ver docstring do módulo).
CAMPOS_QUALIDADE = ("format", "bit_depth", "sampling_rate", "tier")


def montar_qualidade(
    format: Any = None,
    bit_depth: Any = None,
    sampling_rate: Any = None,
    tier: Any = None,
    **extras: Any,
) -> dict:
    """``quality`` da sentinela: só os campos presentes (None/"" somem)."""
    qualidade: dict[str, Any] = {}
    for chave, valor in (
        ("format", format),
        ("bit_depth", bit_depth),
        ("sampling_rate", sampling_rate),
        ("tier", tier),
    ):
        if valor is not None and valor != "":
            qualidade[chave] = valor
    for chave, valor in extras.items():
        if valor is not None and valor != "":
            qualidade[chave] = valor
    return qualidade


def _normalizar_qualidade(quality: Any) -> dict | None:
    if not isinstance(quality, dict) or not quality:
        return None
    normalizada = montar_qualidade(
        format=quality.get("format"),
        bit_depth=quality.get("bit_depth"),
        sampling_rate=quality.get("sampling_rate"),
        tier=quality.get("tier"),
        **{k: v for k, v in quality.items() if k not in CAMPOS_QUALIDADE},
    )
    return normalizada or None


def _normalizar_faixa(track: Any) -> Any:
    if not isinstance(track, dict):
        return track
    faixa = dict(track)
    if "id" in faixa and faixa["id"] is not None:
        faixa["id"] = str(faixa["id"])
    if "success" in faixa:
        faixa["success"] = faixa["success"] is True
    if faixa.get("path") is None:
        faixa.pop("path", None)
    return faixa


def normalizar_payload(payload: dict) -> dict:
    """Payload antigo (de qualquer programa) na forma única, sem perda.

    ``quality`` fica só com os campos presentes; ``tracks[].success``
    vira bool de verdade e ``path`` nulo some; chaves desconhecidas são
    preservadas (compatibilidade futura). Não inventa ``success`` onde
    não havia: payload legado sem o campo continua sem ele na leitura
    (quem grava pelo ``build_payload`` sempre escreve o valor real).
    """
    normalizado = dict(payload)
    if "source" in normalizado and isinstance(normalizado["source"], str):
        normalizado["source"] = normalizado["source"].strip().lower()
    if "album_id" in normalizado and normalizado["album_id"] is not None:
        normalizado["album_id"] = str(normalizado["album_id"]).strip()
    qualidade = _normalizar_qualidade(normalizado.get("quality"))
    if qualidade is None:
        normalizado.pop("quality", None)
    else:
        normalizado["quality"] = qualidade
    tracks = normalizado.get("tracks")
    if isinstance(tracks, list):
        normalizado["tracks"] = [_normalizar_faixa(t) for t in tracks]
    return normalizado


def extrair_qualidade(payload: dict) -> dict:
    """``quality`` normalizada do payload (``{}`` se não houver)."""
    return _normalizar_qualidade(payload.get("quality")) or {}


def build_payload(
    source: str,
    album_id: Any,
    title: str,
    artist: str,
    tracks_count: int | None = None,
    tracks: Iterable[dict] | None = None,
    *,
    release_date: str | None = None,
    quality: dict | None = None,
    downloaded_at: str | None = None,
) -> dict:
    """Monta o payload da sentinela (mesmas chaves do libsync).

    ``tracks`` (opcional) é uma lista de ``{"id", "title", "success",
    "path"}`` com ``success`` REAL (quem falhou entra ``False``; omitido
    também vira ``False`` -- nunca o ``true`` inventado do qobuz antigo)
    e ``path`` (nome do arquivo) quando houver. ``quality`` aceita o dict
    já montado ou os campos unificados; só os presentes são gravados.
    Quando ``tracks`` está presente, ``tracks_downloaded`` é derivado
    dela -- é isso que permite ao ``validate_folder`` detectar um álbum
    parcial.
    """
    payload: dict[str, Any] = {
        "source": str(source).strip().lower(),
        "album_id": str(album_id).strip(),
        "title": title or "",
        "artist": artist or "",
        "tracks_count": int(tracks_count) if tracks_count else None,
        "downloaded_at": downloaded_at or utc_now_iso(),
    }
    if release_date:
        payload["release_date"] = str(release_date)
    qualidade = _normalizar_qualidade(quality)
    if qualidade:
        payload["quality"] = qualidade
    if tracks is not None:
        lista = []
        for t in tracks:
            faixa = _normalizar_faixa(dict(t))
            # Escrita nova sempre registra o sucesso real da faixa.
            faixa["success"] = faixa.get("success") is True
            lista.append(faixa)
        payload["tracks"] = lista
        payload["tracks_downloaded"] = sum(1 for t in lista if t.get("success") is True)
    return payload


def write_sentinel(folder: str | os.PathLike, payload: dict) -> bool:
    """Grava a sentinela de forma atômica. Retorna True se gravou.

    Nunca levanta: falha de permissão/FS somente-leitura só vira log, porque a
    sentinela é um *bônus* de robustez, não requisito para o download.
    """
    target = os.path.join(os.fspath(folder), SENTINEL_FILENAME)
    try:
        atomic_write_json(target, payload)
        return True
    except OSError as exc:
        logger.warning("sentinela: não foi possível gravar em %s: %s", folder, exc)
        return False


def read_sentinel(folder: str | os.PathLike) -> dict | None:
    """Lê a sentinela de ``folder``, já normalizada (payloads antigos ok).

    None se ausente, ilegível ou não-objeto.
    """
    path = os.path.join(os.fspath(folder), SENTINEL_FILENAME)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return normalizar_payload(data) if isinstance(data, dict) else None


def has_sentinel(folder: str | os.PathLike) -> bool:
    return os.path.isfile(os.path.join(os.fspath(folder), SENTINEL_FILENAME))


def remove_sentinel(folder: str | os.PathLike | None) -> bool:
    """Remove a sentinela (idempotente). True se removeu algo."""
    if not folder:
        return False
    try:
        os.remove(os.path.join(os.fspath(folder), SENTINEL_FILENAME))
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("sentinela: não foi possível remover em %s: %s", folder, exc)
        return False


# ---------------------------------------------------------------------------
# Identidade
# ---------------------------------------------------------------------------


def sentinel_identity(
    payload: dict,
    *,
    fontes_suportadas: Iterable[str] | None = None,
    fonte_padrao: str = "qobuz",
) -> tuple[str, str]:
    """Valida e normaliza ``(source, album_id)`` de um payload.

    Sentinelas antigas sem ``source`` são tratadas como ``fonte_padrao``
    (``"qobuz"`` por compatibilidade com o libsync/streamrip originais).
    ``fontes_suportadas`` parametriza o vocabulário aceito; o padrão é o
    conjunto histórico ``{"qobuz", "tidal"}``.
    """
    suportadas = (
        {str(f).strip().lower() for f in fontes_suportadas}
        if fontes_suportadas is not None
        else SUPPORTED_SOURCES
    )
    if "source" not in payload:
        source = fonte_padrao.strip().lower()
    else:
        raw = payload["source"]
        if not isinstance(raw, str):
            raise SentinelValidationError("Fonte da sentinela inválida")
        source = raw.strip().lower()
    if source not in suportadas:
        raise SentinelValidationError(f"Fonte não suportada: {source or '?'}")

    raw_id = payload.get("album_id")
    if isinstance(raw_id, bool) or not isinstance(raw_id, (str, int)):
        raise SentinelValidationError("album_id ausente ou inválido")
    album_id = str(raw_id).strip()
    if not album_id:
        raise SentinelValidationError("album_id ausente ou inválido")
    return source, album_id


def sentinel_downloaded_at(payload: dict) -> str:
    """Preserva timestamp válido da sentinela; senão usa 'agora' (UTC)."""
    raw = payload.get("downloaded_at")
    if isinstance(raw, str):
        value = raw.strip()
        try:
            datetime.fromisoformat(value)
        except ValueError:
            # Timestamp inválido: cai para 'agora'.
            pass
        else:
            return value
    return utc_now_iso()


# ---------------------------------------------------------------------------
# Descoberta segura
# ---------------------------------------------------------------------------


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


# FILE_ATTRIBUTE_REPARSE_POINT + IO_REPARSE_TAG_MOUNT_POINT: só a
# junção (mount point) redireciona a travessia. Outros pontos de
# nova análise -- arquivo sincronizado do OneDrive, por exemplo,
# com tag de nuvem -- NÃO são junção e não podem ser ignorados.
_ATRIBUTO_REPARSE = 0x400
_TAG_MOUNT_POINT = 0xA0000003


def _eh_juncao(entry: os.DirEntry) -> bool:
    """Junção/ponto de nova análise de diretório do Windows?

    Junção NÃO é symlink para ``DirEntry.is_symlink()`` e
    ``is_dir(follow_symlinks=False)`` a trata como pasta comum: sem
    esta conferência a varredura atravessava a junção e reconciliava
    álbuns de fora da raiz como se fossem da biblioteca. Python
    3.12+ tem ``os.path.isjunction``; 3.10/3.11 conferem atributo
    de reparse E tag de mount point do ``stat`` sem seguir o link
    (atributo sozinho também marca arquivo de nuvem do OneDrive).
    Fora do Windows, nunca.
    """
    if os.name != "nt":
        return False
    isjunction = getattr(os.path, "isjunction", None)
    if callable(isjunction):
        try:
            return bool(isjunction(entry.path))
        except OSError:
            return False
    try:
        # st_file_attributes/st_reparse_tag só existem no Windows
        # (mypy no Linux não conhece os atributos).
        resultado = entry.stat(follow_symlinks=False)
        atributos = getattr(resultado, "st_file_attributes", 0)
        tag = getattr(resultado, "st_reparse_tag", 0)
    except OSError:
        return False
    return bool(atributos & _ATRIBUTO_REPARSE) and tag == _TAG_MOUNT_POINT


def _eh_dir_seguindo(entry: os.DirEntry) -> bool:
    """``is_dir()`` seguindo link, sem deixar OSError escapar.

    Link para subpasta de diretório sem permissão de travessia faz
    ``is_dir()`` lançar ``PermissionError``; o ``os.walk`` antigo
    classificava a entrada como não-diretório e seguia -- uma
    entrada inacessível não pode abortar a reconciliação inteira.
    """
    try:
        return entry.is_dir()
    except OSError:
        return False


def _eh_dir_sem_seguir(entry: os.DirEntry) -> bool:
    """``is_dir(follow_symlinks=False)`` sem deixar OSError escapar."""
    try:
        return entry.is_dir(follow_symlinks=False)
    except OSError:
        return False


def _eh_symlink(entry: os.DirEntry) -> bool:
    """``is_symlink()`` sem deixar OSError escapar."""
    try:
        return entry.is_symlink()
    except OSError:
        return False


def discover_sentinels(
    download_root: str | os.PathLike, *, max_depth: int = 4
) -> tuple[list[SentinelRecord], list[dict], int]:
    """Varre ``download_root`` e devolve ``(registros, falhas, total_visto)``.

    Segurança (mesmas garantias do libsync):
      * nunca segue symlink de diretório;
      * recusa symlink que aponte para FORA da raiz;
      * recusa sentinela que seja symlink;
      * JSON inválido/malformado vira uma *falha* individual -- uma pasta ruim
        não aborta o resto da varredura.
    """
    try:
        root = Path(download_root).resolve(strict=True)
    except FileNotFoundError:
        return [], [], 0
    except OSError as exc:
        return [], [{"folder": str(download_root), "error": str(exc)}], 0
    if not root.is_dir():
        return [], [], 0

    records: list[SentinelRecord] = []
    failures: list[dict] = []
    scanned = 0

    # Pilha explícita em pré-ordem (mesma ordem do os.walk topdown),
    # com a profundidade rastreada: nenhum resolve() por pasta. A
    # raiz já veio resolvida e nenhum diretório symlink é atravessado,
    # então o caminho lexical sob a raiz É o caminho real da pasta.
    # O tipo de cada entrada vem do scandir (DirEntry), sem stat por
    # filho na maioria dos sistemas de arquivos.
    pilha: list[tuple[Path, int]] = [(root, 0)]
    audios_diretos: dict[Path, int] = {}
    filhos: dict[Path, list[Path]] = {}
    profundidades: dict[Path, int] = {}
    registros_brutos: list[tuple[Path, dict]] = []
    while pilha:
        folder, depth = pilha.pop()
        try:
            with os.scandir(folder) as entradas:
                children = list(entradas)
        except OSError as exc:
            failures.append({"folder": str(folder), "error": str(exc)})
            continue

        subpastas: list[Path] = []
        sentinela: os.DirEntry | None = None
        audios_diretos[folder] = 0
        profundidades[folder] = depth
        for entry in children:
            # Symlink de diretório e junção do Windows: mesma regra
            # (nunca atravessar; fora da raiz vira falha contada).
            # Classificação com OSError vira "não é diretório".
            if _eh_symlink(entry) or _eh_juncao(entry):
                # Só link para DIRETÓRIO entra na regra (o os.walk
                # punha symlink de arquivo/quebrado nos arquivos, sem
                # falha); a sentinela symlink é recusada abaixo.
                if entry.name == SENTINEL_FILENAME and not _eh_dir_seguindo(entry):
                    sentinela = entry
                    continue
                if not _eh_dir_seguindo(entry):
                    continue
                candidate = folder / entry.name
                try:
                    target = candidate.resolve(strict=True)
                except OSError as exc:
                    failures.append({"folder": str(candidate), "error": str(exc)})
                    scanned += 1
                    continue
                if not _inside(target, root):
                    failures.append(
                        {
                            "folder": str(candidate),
                            "error": "Symlink aponta para fora da raiz; ignorado",
                        }
                    )
                    scanned += 1
                continue
            if _eh_dir_sem_seguir(entry):
                subpastas.append(folder / entry.name)
            elif entry.name == SENTINEL_FILENAME:
                sentinela = entry
            elif Path(entry.name).suffix.lower() in AUDIO_EXTENSIONS:
                # Mesma regra do count_audio_files: não-symlink
                # (symlink já foi tratado no ramo acima).
                audios_diretos[folder] += 1

        filhos[folder] = subpastas
        if depth < max_depth:
            # Reverso na pilha = ordem original ao desempilhar.
            pilha.extend((sub, depth + 1) for sub in reversed(subpastas))

        if sentinela is None:
            continue
        scanned += 1
        if _eh_symlink(sentinela):
            failures.append({"folder": str(folder), "error": "Sentinela é um symlink; recusada"})
            continue
        try:
            with open(folder / SENTINEL_FILENAME, encoding="utf-8") as fh:
                payload = json.load(fh)
            if not isinstance(payload, dict):
                raise SentinelValidationError("O JSON da sentinela deve ser um objeto")
        except (
            OSError,
            UnicodeError,
            json.JSONDecodeError,
            SentinelValidationError,
        ) as exc:
            failures.append({"folder": str(folder), "error": f"Sentinela inválida: {exc}"})
            continue
        registros_brutos.append((folder, normalizar_payload(payload)))

    # Contagem de áudios por sentinela a partir do que a descoberta
    # já viu (pasta + filhos + netos, a regra do count_audio_files
    # com max_depth=2), sem re-varrer cada pasta na validação. Só
    # vale quando filhos e netos foram visitados de verdade.
    for folder, payload in registros_brutos:
        audios: int | None = None
        depth = profundidades.get(folder, 0)
        netos_visitados = depth + 2 <= max_depth or all(
            not filhos.get(filho) for filho in filhos.get(folder, [])
        )
        if depth + 1 <= max_depth and netos_visitados:
            audios = audios_diretos.get(folder, 0)
            for filho in filhos.get(folder, []):
                audios += audios_diretos.get(filho, 0)
                for neto in filhos.get(filho, []):
                    audios += audios_diretos.get(neto, 0)
        records.append(SentinelRecord(folder=folder, payload=payload, audios=audios))

    return records, failures, scanned


# ---------------------------------------------------------------------------
# Validação da pasta contra a sentinela
# ---------------------------------------------------------------------------


def count_audio_files(folder: str | os.PathLike, *, max_depth: int = 2) -> int:
    """Conta arquivos de áudio (não-symlink) na pasta e em ``Disc N/`` abaixo."""
    root = Path(folder)
    total = 0
    # Profundidade rastreada na pilha e tipo vindo do scandir: sem
    # relative_to/is_symlink (stat) por entrada como no os.walk.
    pilha: list[tuple[Path, int]] = [(root, 0)]
    while pilha:
        cur, depth = pilha.pop()
        try:
            with os.scandir(cur) as entradas:
                children = list(entradas)
        except OSError:
            continue  # pasta ilegível/ausente: o os.walk também pulava
        for entry in children:
            if _eh_juncao(entry):
                continue  # junção nunca é atravessada nem contada
            if _eh_dir_sem_seguir(entry):
                if depth < max_depth:
                    pilha.append((cur / entry.name, depth + 1))
            elif (
                Path(entry.name).suffix.lower() in AUDIO_EXTENSIONS
                and not _eh_symlink(entry)
            ):
                total += 1
    return total


def _positive_int(payload: dict, key: str) -> int | None:
    if key not in payload or payload[key] is None:
        return None
    raw = payload[key]
    if isinstance(raw, bool):
        raise SentinelValidationError(f"{key} inválido")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise SentinelValidationError(f"{key} inválido") from None
    if value <= 0:
        raise SentinelValidationError(f"{key} inválido")
    return value


def validate_folder(
    folder: str | os.PathLike, payload: dict, *, audios: int | None = None
) -> list[str]:
    """Confere se a pasta bate com a sentinela. Retorna a lista de problemas.

    Lista vazia == pasta consistente. Os problemas são textos prontos para
    exibir no terminal (usados por ``library reconcile`` e ``doctor``).
    """
    problemas: list[str] = []
    try:
        expected = _positive_int(payload, "tracks_count")
        downloaded = _positive_int(payload, "tracks_downloaded")
    except SentinelValidationError as exc:
        return [str(exc)]

    # ``audios`` é a contagem já colhida na descoberta
    # (SentinelRecord.audios): sem ela, conta varrendo a pasta.
    found = audios if audios is not None else count_audio_files(folder)
    if expected is not None and found != expected:
        problemas.append(f"esperava {expected} arquivos de áudio, achou {found}")
    if expected is not None and downloaded is not None and downloaded != expected:
        problemas.append(f"sentinela registra {downloaded}/{expected} faixas baixadas (parcial)")
    tracks = payload.get("tracks")
    if tracks is not None:
        if not isinstance(tracks, list):
            problemas.append("campo 'tracks' não é uma lista")
        else:
            ok_ids = [
                str(t.get("id")).strip() for t in tracks if isinstance(t, dict) and t.get("success") is True
            ]
            if len(set(ok_ids)) != len(ok_ids):
                problemas.append("IDs de faixa duplicados na sentinela")
            if expected is not None and len(ok_ids) != expected:
                problemas.append(f"só {len(ok_ids)} de {expected} faixas marcadas como sucesso")
    return problemas
