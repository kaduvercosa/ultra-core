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
import tempfile
from collections.abc import Mapping

from ultra_core.orquestrador.config import Config
from ultra_core.orquestrador.exceptions import ProgramaAusente, ProgramaQuebrado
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


_ROTULOS_DISPOSITIVO = {
    "ios": "iOS/a-Shell",
    "termux": "Android/Termux",
    "windows": "Windows",
    "macos": "macOS",
    "linux": "Linux",
    "outro": "este dispositivo",
}


def detectar_dispositivo(
    env: Mapping[str, str] | None = None,
    sistema: str | None = None,
    casa: str | None = None,
) -> str:
    """Dispositivo em uso, para o aviso de instalação falar a língua dele.

    Sinais, nesta ordem: iOS/a-Shell (plataforma ``ios`` ou o container
    do app no ``HOME``, mesmo sinal do ``eh_ios``), Android/Termux
    (``TERMUX_VERSION``/``PREFIX`` do Termux ou plataforma ``android``),
    Windows, macOS e Linux pelo ``sys.platform``. Parâmetros existem
    para teste com plataforma simulada; sem eles, lê o ambiente real.
    """
    ambiente = os.environ if env is None else env
    plataforma = sys.platform if sistema is None else sistema
    lar = os.path.expanduser("~") if casa is None else casa
    if plataforma == "ios" or (plataforma == "darwin" and "/Containers/Data/Application/" in lar):
        return "ios"
    prefixo = ambiente.get("PREFIX", "")
    if (
        plataforma == "android"
        or ambiente.get("TERMUX_VERSION")
        or "com.termux" in prefixo
        or "com.termux" in lar
    ):
        return "termux"
    if plataforma.startswith("win"):
        return "windows"
    if plataforma == "darwin":
        return "macos"
    if plataforma.startswith("linux"):
        return "linux"
    return "outro"


def rotulo_dispositivo(dispositivo: str) -> str:
    return _ROTULOS_DISPOSITIVO.get(dispositivo, _ROTULOS_DISPOSITIVO["outro"])


def _em_venv() -> bool:
    return sys.prefix != sys.base_prefix


def comandos_instalacao(
    programa: str,
    dispositivo: str | None = None,
    *,
    em_venv: bool | None = None,
    interpretador: str | None = None,
) -> list[str]:
    """Comandos literais, um por linha, para instalar neste dispositivo.

    Dentro de um ambiente virtual, o pip recusa ``--user`` e o programa
    precisa nascer no mesmo ambiente do orquestrador: o comando usa o
    interpretador atual, sem ``--user``.
    """
    pacote = str(_INFO[programa]["pacote"])
    aparelho = dispositivo or detectar_dispositivo()
    if aparelho == "ios":
        return [f"pip install -U {pacote}"]
    if aparelho == "termux":
        return ["pkg install python", f"pip install -U {pacote}"]
    if _em_venv() if em_venv is None else em_venv:
        executavel = interpretador or sys.executable
        if aparelho == "windows":
            # Aspa simples é POSIX: no CMD não executa e no PowerShell
            # falta o operador de chamada. Um comando para cada shell.
            return [
                f'CMD: "{executavel}" -m pip install -U {pacote}',
                f'PowerShell: & "{executavel}" -m pip install -U {pacote}',
            ]
        return [f"{shlex.quote(executavel)} -m pip install -U {pacote}"]
    if aparelho == "windows":
        return [f"py -m pip install -U {pacote}"]
    if aparelho == "macos":
        return [f"python3 -m pip install -U {pacote}"]
    if aparelho == "linux":
        return [f"python3 -m pip install --user -U {pacote}"]
    return [f"python -m pip install -U {pacote}"]


def aviso_ausente(
    programa: str,
    dispositivo: str | None = None,
    *,
    em_venv: bool | None = None,
    interpretador: str | None = None,
) -> str:
    """Aviso completo: o que falta, onde, e o comando exato para baixar."""
    dados = _INFO[programa]
    aparelho = dispositivo or detectar_dispositivo()
    venv = _em_venv() if em_venv is None else em_venv
    linhas = [
        f"{dados['nome']} não está instalado neste dispositivo ({rotulo_dispositivo(aparelho)}).",
        "Para baixar e instalar, rode:",
        *(
            f"  {comando}"
            for comando in comandos_instalacao(
                programa, aparelho, em_venv=venv, interpretador=interpretador
            )
        ),
    ]
    if aparelho == "linux" and not venv:
        linhas.append(f"Se a distribuição bloquear o pip, use: pipx install {dados['pacote']}")
    linhas.append("Depois confira com: udl doctor")
    linhas.append(
        f"Se ele já estiver instalado fora do PATH, aponte com: "
        f"udl config set executavel_{programa} <caminho>"
    )
    return "\n".join(linhas)


def configurado(programa: str, config: Config) -> str:
    """Executável explícito (config ou ambiente), vazio se não houver."""
    dados = _INFO[programa]
    return (config[f"executavel_{programa}"] or os.environ.get(str(dados["env"]), "")).strip()


def diagnostico_ausente(
    programa: str, config: Config, dispositivo: str | None = None
) -> str:
    """Ausência de verdade x caminho configurado que sumiu.

    Com executável explícito configurado, o resolvedor só tenta ele:
    reinstalar não conserta caminho antigo, então o aviso nomeia o
    caminho e manda corrigir ou limpar a configuração antes.
    """
    explicito = configurado(programa, config)
    aviso = aviso_ausente(programa, dispositivo)
    if not explicito:
        return aviso
    dados = _INFO[programa]
    if config[f"executavel_{programa}"].strip():
        # A instrução mira a seção que vale: com perfil selecionado,
        # limpar nele sobrescreve o valor herdado do geral.
        nome_perfil = config.perfil
        if nome_perfil and (dispositivo or detectar_dispositivo()) == "windows":
            nome_perfil = f'"{nome_perfil}"'
        elif nome_perfil:
            nome_perfil = shlex.quote(nome_perfil)
        perfil = f" --perfil {nome_perfil}" if config.perfil else ""
        correcao = (
            f"Corrija o caminho ou limpe com: "
            f"udl config set{perfil} executavel_{programa} \"\""
        )
    else:
        correcao = (
            f"Corrija ou remova a variável {dados['env']} do ambiente, "
            "que é de onde esse caminho vem."
        )
    return (
        f"O executável configurado para o {dados['nome']} não foi "
        f"encontrado: {explicito}\n{correcao}\n"
        f"Se ele não estiver instalado, o caminho de instalação é:\n{aviso}"
    )


def resolver(programa: str, config: Config) -> list[str] | None:
    dados = _INFO[programa]
    explicito = configurado(programa, config)
    if explicito:
        try:
            partes = shlex.split(explicito)
        except ValueError:
            # Aspa sem par no caminho configurado: ausência diagnosticável,
            # nunca traceback (a fila já gravou o item quando avisa).
            return None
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
        raise ProgramaAusente(diagnostico_ausente(programa, config))
    return comando


_IMPORT_OK: set[tuple[str, ...]] = set()


def falha_importacao(programa: str, comando: list[str] | None = None) -> str:
    """Última linha do erro se o programa irmão não importa; "" se importa.

    Pré-verificação capturada do executável que será chamado de
    verdade (``--version`` nele, não import pelo Python do
    orquestrador, que pode ser outro ambiente): sem ela, programa
    dessincronizado do núcleo (editável ou não) despejava o traceback
    cru no terminal. Roda fora da pasta atual e com PYTHONSAFEPATH,
    para módulo plantado no cwd não executar. Só a linha do erro é
    mostrada; resultado bom fica em cache pelo processo.
    """
    alvo = tuple(comando) if comando else (str(_INFO[programa]["modulo"]),)
    if alvo in _IMPORT_OK:
        return ""
    if comando:
        argv = [*comando, "--version"]
    else:
        modulo = str(_INFO[programa]["modulo"])
        if importlib.util.find_spec(modulo) is None:
            return ""
        argv = [sys.executable, "-c", f"import {modulo}.cli"]
    # Caminhos relativos do comando valem na pasta atual: absolutiza
    # antes de sondar fora dela. A sonda roda num diretório privado
    # recém-criado (nunca o /tmp compartilhado, onde outro usuário
    # poderia plantar módulo no Python 3.10, sem PYTHONSAFEPATH).
    argv = [
        os.path.abspath(arg) if os.path.sep in arg and os.path.exists(arg) else arg
        for arg in argv
    ]
    ambiente = {**os.environ, "PYTHONSAFEPATH": "1"}
    try:
        with tempfile.TemporaryDirectory(prefix="udl-sonda-") as sonda:
            resultado = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                cwd=sonda,
                env=ambiente,
            )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if resultado.returncode == 0 and "Traceback" not in (resultado.stderr or ""):
        _IMPORT_OK.add(alvo)
        return ""
    linhas = [linha.strip() for linha in (resultado.stderr or "").splitlines() if linha.strip()]
    for linha in reversed(linhas):
        if "Error" in linha:
            return linha
    return linhas[-1] if linhas else ""


def _aviso_quebrado(programa: str, detalhe: str) -> str:
    dados = _INFO[programa]
    pacote = str(dados["pacote"])
    # Reparo no mesmo ambiente/dispositivo do aviso de instalação,
    # atualizando programa e núcleo juntos.
    reparo = [
        comando.replace(pacote, f"{pacote} ultra-core")
        for comando in comandos_instalacao(programa)
    ]
    linhas = [
        f"{dados['nome']} está instalado, mas falhou ao importar: {detalhe}",
        "Provável dessincronia entre o programa e o ultra-core "
        "(editável ou não). Atualize os dois juntos:",
        *(f"  {comando}" for comando in reparo),
        "Em modo editável: git pull nos dois clones e "
        "pip install -e . --no-deps em cada um.",
        "Depois confira com: udl doctor",
    ]
    return "\n".join(linhas)


def executar(comando: list[str], programa: str = "", base: list[str] | None = None) -> int:
    """Roda herdando o terminal; Ctrl+C vira 130, como nos irmãos.

    Com ``programa``, pré-verifica a importação: falha vira aviso
    claro (ProgramaQuebrado), nunca traceback cru do irmão.
    """
    if programa:
        detalhe = falha_importacao(programa, base or comando)
        if detalhe:
            raise ProgramaQuebrado(_aviso_quebrado(programa, detalhe))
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
    if resultado.returncode != 0 or "Traceback" in (resultado.stderr or ""):
        return ""
    saida = (resultado.stdout or "").strip().splitlines()
    return saida[0].strip() if saida else ""
