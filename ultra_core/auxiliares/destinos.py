"""Preparação genérica de diretórios de destino para downloads.

O core valida diretórios já resolvidos pelo programa consumidor. Não escolhe
nomes padrão, não lê configurações e não conhece provedores ou plataformas.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from dataclasses import dataclass

PathLike = str | os.PathLike[str]


@dataclass(frozen=True)
class DownloadDirectory:
    """Destino validado e informação sobre um eventual fallback."""

    path: str
    fallback_used: bool = False
    reason: str | None = None


class DownloadDirectoryUnavailableError(OSError):
    """Nem o destino preferido nem o fallback puderam ser preparados."""

    def __init__(
        self,
        preferred: str,
        fallback: str,
        preferred_error: Exception,
        fallback_error: Exception,
    ) -> None:
        self.preferred = preferred
        self.fallback = fallback
        self.preferred_error = preferred_error
        self.fallback_error = fallback_error
        super().__init__(
            f"não foi possível preparar o destino preferido {preferred} "
            f"({preferred_error}); o fallback {fallback} também falhou "
            f"({fallback_error})"
        )


def _absolute_path(path: PathLike) -> str:
    value = os.path.expanduser(os.fspath(path).strip())
    if not value:
        raise ValueError("o caminho do diretório de download está vazio")
    return os.path.abspath(value)


def ensure_writable_directory(path: PathLike) -> str:
    """Cria ``path`` se necessário e comprova que é possível gravar e remover.

    O teste usa um arquivo temporário exclusivo dentro do diretório para que
    permissões, ACLs e armazenamento montado sejam efetivamente exercitados;
    não depende de ``os.access`` nem deixa um nome de teste compartilhado.
    Devolve o caminho absoluto validado.
    """
    directory = _absolute_path(path)
    # Ancestral que é arquivo: no Windows makedirs levanta outro
    # OSError (WinError), não NotADirectoryError; normaliza aqui.
    ancestral = directory
    while True:
        if os.path.exists(ancestral):
            if not os.path.isdir(ancestral):
                raise NotADirectoryError(
                    f"{directory} já existe e não é um diretório"
                )
            break
        pai = os.path.dirname(ancestral)
        if pai == ancestral:
            break
        ancestral = pai

    os.makedirs(directory, exist_ok=True)
    fd, probe = tempfile.mkstemp(prefix=".ultra-core-write-probe-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(b"ultra-core write probe\n")
            handle.flush()
    except BaseException:
        # fdopen fecha o descritor quando a exceção ocorre dentro do bloco.
        with contextlib.suppress(OSError):
            os.close(fd)
        raise
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(probe)
    return directory


def prepare_download_directory(
    preferred: PathLike | None,
    fallback: PathLike,
    *,
    preferred_error: Exception | None = None,
) -> DownloadDirectory:
    """Valida o destino preferido e, se necessário, o fallback fornecido.

    ``preferred`` e ``fallback`` devem estar resolvidos pelo consumidor: esta
    função não conhece defaults, variáveis de ambiente, iCloud ou política de
    cada programa. ``preferred_error`` permite encaminhar uma falha de
    resolução ocorrida antes de existir um caminho gravável (por exemplo, um
    atalho de armazenamento que não pôde ser expandido).

    Uma pasta ausente que possa ser criada é aceita. Se nenhum dos destinos
    puder ser preparado, levanta ``DownloadDirectoryUnavailableError`` com as
    duas causas. Se preferido e fallback forem o mesmo caminho, ele é testado
    uma única vez.
    """
    fallback_path = _absolute_path(fallback)
    erro_gerado = False
    preferred_path = "<não resolvido>"
    if preferred is not None:
        try:
            preferred_path = _absolute_path(preferred)
        except (OSError, ValueError) as error:
            preferred_path = os.fspath(preferred)
            if preferred_error is None:
                preferred_error = error
                erro_gerado = True

    if preferred_error is None:
        if preferred is None:
            raise ValueError("preferred é obrigatório quando preferred_error não foi informado")
        try:
            return DownloadDirectory(path=ensure_writable_directory(preferred_path))
        except (OSError, ValueError) as error:
            preferred_error = error
            erro_gerado = True

    same_path = preferred is not None and os.path.normcase(preferred_path) == os.path.normcase(fallback_path)
    if same_path:
        raise DownloadDirectoryUnavailableError(
            preferred_path,
            fallback_path,
            preferred_error,
            preferred_error,
        ) from preferred_error

    try:
        effective = ensure_writable_directory(fallback_path)
    except (OSError, ValueError) as fallback_error:
        raise DownloadDirectoryUnavailableError(
            preferred_path,
            fallback_path,
            preferred_error,
            fallback_error,
        ) from fallback_error

    return DownloadDirectory(
        path=effective,
        fallback_used=True,
        reason=(
            f"{preferred_path}: {preferred_error}" if erro_gerado else str(preferred_error)
        ),
    )


__all__ = [
    "DownloadDirectory",
    "DownloadDirectoryUnavailableError",
    "ensure_writable_directory",
    "prepare_download_directory",
]
