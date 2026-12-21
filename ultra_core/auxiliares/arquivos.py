"""Escrita atômica dos arquivos auxiliares (relatório, diário de capas).

Extraído do ``fileio.py`` do qobuz-dl-ultra (só a parte que os módulos
compartilhados usam): o nome final só passa a existir quando o conteúdo
está completo e forçado ao disco (fsync) -- processo morto no meio nunca
deixa arquivo parcial com o nome final. Só biblioteca padrão (a-Shell).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import time
import uuid
from collections.abc import Iterator
from typing import Any, Union

logger = logging.getLogger(__name__)

PathLike = Union[str, "os.PathLike[str]"]
_ATOMIC_TMP_SUFFIX = ".atomic.tmp"

__all__ = [
    "atomic_write_bytes",
    "atomic_write_json",
    "atomic_write_text",
    "atomic_writer",
    "fsync_dir",
    "replace_atomic",
    "safe_remove",
]


def safe_remove(path: PathLike) -> bool:
    """Remove ``path`` sem levantar erro. Devolve True se removeu algo."""
    try:
        os.remove(path)
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.debug("Não foi possível remover %s: %s", path, exc)
        return False


def fsync_dir(directory: PathLike) -> None:
    """fsync best-effort do diretório, para o rename sobreviver a uma queda.

    Não faz nada no Windows (não é possível abrir diretórios com os.open).
    """
    if os.name == "nt":
        return
    try:
        fd = os.open(os.fspath(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        # fsync não existe em todo armazenamento; só reforça a durabilidade.
        pass
    finally:
        os.close(fd)


def replace_atomic(src: PathLike, dest: PathLike, *, retries: int = 5, delay: float = 0.05) -> None:
    """``os.replace`` com algumas tentativas no Windows.

    No Windows o destino pode estar momentaneamente travado por antivírus ou
    indexador (PermissionError). Em POSIX o erro é propagado de imediato.
    """
    for attempt in range(retries):
        try:
            os.replace(src, dest)
            return
        except PermissionError:
            if os.name != "nt" or attempt == retries - 1:
                raise
            time.sleep(delay * (attempt + 1))


def _unique_tmp(directory: str) -> str:
    # Nome curto e sem relação com o destino: evita estourar o limite de 255
    # bytes do nome do arquivo e colisão entre processos/threads.
    return os.path.join(directory, f".{os.getpid()}-{uuid.uuid4().hex}{_ATOMIC_TMP_SUFFIX}")


# ----------------------------------------------------------------------------
# Escrita atômica
# ----------------------------------------------------------------------------


@contextlib.contextmanager
def atomic_writer(
    dest: PathLike,
    mode: str = "wb",
    *,
    encoding: str = "utf-8",
    fsync: bool = True,
) -> Iterator[Any]:
    """Abre um arquivo temporário e só o promove a ``dest`` se tudo deu certo.

    Uso::

        with atomic_writer("pasta/cover.jpg") as fh:
            fh.write(dados)

    Se o bloco levantar qualquer exceção (inclusive KeyboardInterrupt), o
    temporário é apagado e ``dest`` fica exatamente como estava antes.
    ``mode`` aceita apenas "wb" (padrão) ou "w". No modo texto as quebras de
    linha são sempre "\\n" (sem conversão para CRLF no Windows).
    """
    if mode not in ("wb", "w"):
        raise ValueError(f"mode deve ser 'wb' ou 'w', recebido {mode!r}")

    dest = os.fspath(dest)
    directory = os.path.dirname(os.path.abspath(dest))
    os.makedirs(directory, exist_ok=True)
    tmp = _unique_tmp(directory)

    open_kwargs: dict[str, Any] = {} if mode == "wb" else {"encoding": encoding, "newline": "\n"}
    try:
        with open(tmp, "x" + mode[1:], **open_kwargs) as fh:
            yield fh
            fh.flush()
            if fsync:
                os.fsync(fh.fileno())
        replace_atomic(tmp, dest)
    except BaseException:
        safe_remove(tmp)
        raise
    if fsync:
        fsync_dir(directory)


def atomic_write_bytes(dest: PathLike, data: bytes, *, fsync: bool = True) -> None:
    """Grava ``data`` em ``dest`` de forma atômica."""
    with atomic_writer(dest, "wb", fsync=fsync) as fh:
        fh.write(data)


def atomic_write_text(dest: PathLike, text: str, *, encoding: str = "utf-8", fsync: bool = True) -> None:
    """Grava ``text`` em ``dest`` de forma atômica (quebras de linha LF)."""
    with atomic_writer(dest, "w", encoding=encoding, fsync=fsync) as fh:
        fh.write(text)


def atomic_write_json(
    dest: PathLike,
    data: Any,
    *,
    indent: int | None = 2,
    ensure_ascii: bool = False,
    sort_keys: bool = False,
    separators: tuple[str, str] | None = None,
    default: Any = None,
    fsync: bool = True,
) -> None:
    """Serializa ``data`` e grava em ``dest`` de forma atômica.

    A serialização acontece ANTES de qualquer arquivo ser tocado: um objeto
    não serializável levanta TypeError sem deixar rastro em disco.

    ``indent=None`` + ``separators=(",", ":")`` grava compacto e, de
    quebra, usa o encoder C do ``json``: com ``indent`` o CPython cai
    no encoder Python puro, várias vezes mais lento em documento
    grande reescrito com frequência (o ``.report.json`` por faixa).
    """
    text = json.dumps(
        data,
        ensure_ascii=ensure_ascii,
        indent=indent,
        sort_keys=sort_keys,
        separators=separators,
        default=default,
    )
    atomic_write_text(dest, text + "\n", fsync=fsync)
