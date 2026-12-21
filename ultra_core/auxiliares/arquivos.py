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

from ultra_core.plataforma import aplicar_permissao_privada

logger = logging.getLogger(__name__)

PathLike = Union[str, "os.PathLike[str]"]
_ATOMIC_TMP_SUFFIX = ".atomic.tmp"

__all__ = [
    "anexar_texto",
    "atomic_copy",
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
    privada: bool = False,
) -> Iterator[Any]:
    """Abre um arquivo temporário e só o promove a ``dest`` se tudo deu certo.

    Uso::

        with atomic_writer("pasta/cover.jpg") as fh:
            fh.write(dados)

    Se o bloco levantar qualquer exceção (inclusive KeyboardInterrupt), o
    temporário é apagado e ``dest`` fica exatamente como estava antes.
    ``mode`` aceita apenas "wb" (padrão) ou "w". No modo texto as quebras de
    linha são sempre "\\n" (sem conversão para CRLF no Windows).
    ``privada=True`` restringe o arquivo ao dono (0600 POSIX/ACL no
    Windows quando viável) -- config com credencial usa; arquivo de
    álbum, não (o usuário abre em outro app/usuário).
    """
    if mode not in ("wb", "w"):
        raise ValueError(f"mode deve ser 'wb' ou 'w', recebido {mode!r}")

    dest = os.fspath(dest)
    directory = os.path.dirname(os.path.abspath(dest))
    os.makedirs(directory, exist_ok=True)
    tmp = _unique_tmp(directory)

    open_kwargs: dict[str, Any] = {} if mode == "wb" else {"encoding": encoding, "newline": "\n"}
    try:
        with contextlib.ExitStack() as pilha:
            if privada and os.name == "posix":
                # 0600 já na criação: credencial nunca fica legível na
                # janela entre gravar e restringir (devin-ai PR #34).
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                fh = pilha.enter_context(os.fdopen(fd, "x" + mode[1:], **open_kwargs))
            else:
                fh = pilha.enter_context(open(tmp, "x" + mode[1:], **open_kwargs))
            yield fh
            fh.flush()
            if fsync:
                os.fsync(fh.fileno())
        if privada:
            aplicar_permissao_privada(tmp)
        replace_atomic(tmp, dest)
    except BaseException:
        safe_remove(tmp)
        raise
    if privada:
        aplicar_permissao_privada(dest)
    if fsync:
        fsync_dir(directory)


def atomic_write_bytes(
    dest: PathLike, data: bytes, *, fsync: bool = True, privada: bool = False
) -> None:
    """Grava ``data`` em ``dest`` de forma atômica."""
    with atomic_writer(dest, "wb", fsync=fsync, privada=privada) as fh:
        fh.write(data)


def atomic_write_text(
    dest: PathLike,
    text: str,
    *,
    encoding: str = "utf-8",
    fsync: bool = True,
    privada: bool = False,
) -> None:
    """Grava ``text`` em ``dest`` de forma atômica (quebras de linha LF)."""
    with atomic_writer(dest, "w", encoding=encoding, fsync=fsync, privada=privada) as fh:
        fh.write(text)


def atomic_copy(origem: PathLike, dest: PathLike, *, fsync: bool = True) -> None:
    """Cópia atômica de ``origem`` para ``dest`` (backup de banco etc.)."""
    with open(origem, "rb") as entrada, atomic_writer(dest, "wb", fsync=fsync) as saida:
        while True:
            bloco = entrada.read(1024 * 1024)
            if not bloco:
                break
            saida.write(bloco)


def anexar_texto(dest: PathLike, text: str, *, encoding: str = "utf-8", fsync: bool = True) -> None:
    """Acrescenta ``text`` a um diário (JSONL/log) com flush+fsync.

    Diário é append por natureza (reescrever o índice inteiro a cada
    álbum não escala); o que dá para garantir é a linha inteira sair
    numa escrita só, em LF, e estar no disco ao voltar.
    """
    dest = os.fspath(dest)
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    with open(dest, "a", encoding=encoding, newline="\n") as fh:
        fh.write(text)
        fh.flush()
        if fsync:
            os.fsync(fh.fileno())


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
    privada: bool = False,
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
    atomic_write_text(dest, text + "\n", fsync=fsync, privada=privada)
