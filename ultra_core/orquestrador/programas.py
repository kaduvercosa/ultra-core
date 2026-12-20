"""Programas irmãos: localizar o executável e chamar como subprocesso.

Ordem de resolução, por programa: configuração
(``executavel_qobuz``/``executavel_tidal``) -> ambiente
(``ULTRA_DL_QOBUZ_CMD``/``ULTRA_DL_TIDAL_CMD``) -> comando curto/longo
no PATH (``qdl``/``qobuz-dl``, ``tdl``/``tidal-dl``) -> módulo Python
instalado (``python -m qobuz_dl``/``tidal_dl``), que é o caminho do
a-Shell quando o script de entrada não está no PATH.
"""

from __future__ import annotations

import importlib.util
import os
import shlex
import shutil
import subprocess
import sys

from ultra_core.orquestrador.config import Config
from ultra_core.orquestrador.exceptions import ProgramaAusente
from ultra_core.orquestrador.referencia import QOBUZ, TIDAL

_INFO: dict[str, dict[str, str | tuple[str, ...]]] = {
    QOBUZ: {
        "nome": "qobuz-dl-ultra",
        "comandos": ("qdl", "qobuz-dl"),
        "modulo": "qobuz_dl",
        "env": "ULTRA_DL_QOBUZ_CMD",
        "pacote": "qobuz-dl-ultra",
    },
    TIDAL: {
        "nome": "tidal-dl-ultra",
        "comandos": ("tdl", "tidal-dl"),
        "modulo": "tidal_dl",
        "env": "ULTRA_DL_TIDAL_CMD",
        "pacote": "tidal-dl-ultra",
    },
}


def info(programa: str) -> dict[str, str | tuple[str, ...]]:
    return _INFO[programa]


def resolver(programa: str, config: Config) -> list[str] | None:
    dados = _INFO[programa]
    configurado = config[f"executavel_{programa}"] or os.environ.get(str(dados["env"]), "")
    if configurado.strip():
        partes = shlex.split(configurado)
        if partes and shutil.which(partes[0]):
            return partes
        if partes and os.path.isfile(os.path.expanduser(partes[0])):
            return [os.path.expanduser(partes[0]), *partes[1:]]
        return None
    comandos = dados["comandos"]
    assert isinstance(comandos, tuple)
    for comando in comandos:
        caminho = shutil.which(str(comando))
        if caminho:
            return [caminho]
    if importlib.util.find_spec(str(dados["modulo"])) is not None:
        return [sys.executable, "-m", str(dados["modulo"])]
    return None


def exigir(programa: str, config: Config) -> list[str]:
    comando = resolver(programa, config)
    if comando is None:
        dados = _INFO[programa]
        raise ProgramaAusente(
            f"{dados['nome']} não encontrado: instale com "
            f"`pip install {dados['pacote']}` ou aponte o executável com "
            f"`udl config set executavel_{programa} <caminho>`"
        )
    return comando


def executar(comando: list[str]) -> int:
    """Roda herdando o terminal; Ctrl+C vira 130, como nos irmãos."""
    try:
        return subprocess.run(comando, check=False).returncode
    except KeyboardInterrupt:
        return 130
    except OSError as erro:
        raise ProgramaAusente(f"não consegui executar {comando[0]!r}: {erro}") from erro


def versao(comando: list[str]) -> str:
    try:
        resultado = subprocess.run(
            [*comando, "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    saida = (resultado.stdout or resultado.stderr).strip().splitlines()
    return saida[0].strip() if saida else ""
