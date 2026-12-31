"""Programas irmãos: localizar o executável e chamar como subprocesso.

Ordem de resolução, por programa: configuração
(``executavel_qobuz``/``executavel_tidal``/``executavel_deezer``) ->
ambiente (``ULTRA_DL_QOBUZ_CMD``/``ULTRA_DL_TIDAL_CMD``/
``ULTRA_DL_DEEZER_CMD``) -> comando curto/longo no PATH
(``qdl``/``qobuz-dl``, ``tdl``/``tidal-dl``, ``dzdl``/``deezer-dl``)
-> módulo Python instalado (``python -m qobuz_dl``/``tidal_dl``/
``deezer_dl``), que é o caminho do a-Shell quando o script de
entrada não está no PATH -> clone validado irmão do ultra-core ou
em ``~/<programa>-dl-ultra`` (ver ``clone.py``), último recurso
igual para os três: no a-Shell eles vivem como clones editáveis
lado a lado, sem PATH nem módulo registrado. Explícito, PATH e
módulo instalado continuam vencendo o clone.
"""

from __future__ import annotations

import contextlib
import glob
import importlib.machinery
import importlib.util
import ntpath
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from ultra_core import _partida
from ultra_core.demora import vigia_padrao, vigiar
from ultra_core.orquestrador.clone import ambiente_clone, clone_programa, comando_clone
from ultra_core.orquestrador.config import Config
from ultra_core.orquestrador.exceptions import ProgramaAusente, ProgramaQuebrado
from ultra_core.orquestrador.referencia import DEEZER, QOBUZ, TIDAL
from ultra_core.plataforma import (
    citar_argumento,
    detectar_dispositivo,
    dividir_comando,
    eh_windows,
    expandir_caminho,
    resolver_executavel,
    rotulo_dispositivo,
    sinais_encerramento,
)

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
    DEEZER: {
        "nome": "deezer-dl-ultra",
        "comandos": ("dzdl", "deezer-dl"),
        "modulo": "deezer_dl",
        "env": "ULTRA_DL_DEEZER_CMD",
        "pacote": "deezer-dl-ultra",
    },
}


def info(programa: str) -> dict[str, str | tuple[str, ...]]:
    return _INFO[programa]


@dataclass(frozen=True)
class Resolucao:
    """Como o programa irmão foi encontrado (argv + origem).

    ``origem``: ``configurado`` (config/ambiente), ``path`` (comando
    no PATH), ``modulo`` (módulo instalado neste interpretador,
    editável registrado inclusive) ou ``clone`` (clone validado
    irmão/casa, último recurso igual para os três). Na rota clone,
    ``clone`` é a pasta do clone e o filho precisa do
    ``PYTHONPATH`` de :meth:`ambiente` na sonda e na execução --
    sem ele, ``python -m <modulo>`` não acha o pacote do clone.
    """

    comando: list[str]
    origem: str
    clone: str = ""

    def ambiente(self, base: Mapping[str, str] | None = None) -> dict[str, str]:
        """Variáveis extras do filho (só a rota clone tem alguma)."""
        return ambiente_clone(self.clone, base) if self.clone else {}


def _spec_modulo(modulo: str) -> importlib.machinery.ModuleSpec | None:
    """``find_spec`` sem levantar: módulo com ``__spec__`` None em
    ``sys.modules`` (ou pai sem ``__path__``) levanta ``ValueError``/
    ``ModuleNotFoundError`` -- para o orquestrador isso é "não
    instalado", não um traceback na cara do usuário."""
    try:
        return importlib.util.find_spec(modulo)
    except (ImportError, ValueError):
        return None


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
    interpretador atual, sem ``--user``. O Deezer ainda não está no
    PyPI: nenhum comando de pip o instala, então a lista é vazia e o
    aviso dele aponta o clone (ver :func:`aviso_ausente`).
    """
    if programa == DEEZER:
        return []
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
            citado = citar_argumento(executavel, windows=True)
            return [
                f"CMD: {citado} -m pip install -U {pacote}",
                f"PowerShell: & {citado} -m pip install -U {pacote}",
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
    if programa == DEEZER:
        # Sem PyPI não há pip que resolva: o caminho real é o clone
        # ao lado do ultra-core (descoberto sozinho) ou o executável
        # apontado na config.
        return "\n".join(
            [
                f"{dados['nome']} não foi encontrado neste dispositivo "
                f"({rotulo_dispositivo(aparelho)}): ele ainda não está no PyPI, "
                "então não há comando de pip para instalá-lo.",
                "Deixe o clone dele ao lado do clone do ultra-core "
                "(~/deezer-dl-ultra ao lado de ~/ultra-core) que o udl o "
                "reconhece sozinho, ou aponte o executável com: "
                "udl config set executavel_deezer <caminho>",
                "Depois confira com: udl doctor",
            ]
        )
    venv = _em_venv() if em_venv is None else em_venv
    linhas = [
        f"{dados['nome']} não está instalado neste dispositivo ({rotulo_dispositivo(aparelho)}).",
        "Para baixar e instalar, rode:",
        *(
            f"  {comando}"
            for comando in comandos_instalacao(programa, aparelho, em_venv=venv, interpretador=interpretador)
        ),
    ]
    if aparelho == "linux" and not venv:
        linhas.append(f"Se a distribuição bloquear o pip, use: pipx install {dados['pacote']}")
    linhas.append("Depois confira com: udl doctor")
    linhas.append(
        f"Se ele já estiver instalado fora do PATH, aponte com: "
        f"udl config set executavel_{programa} <caminho>"
    )
    linhas.append(
        f"Clone editável ao lado do ultra-core ou em ~/{dados['nome']} também é reconhecido sozinho."
    )
    return "\n".join(linhas)


def configurado(programa: str, config: Config) -> str:
    """Executável explícito (config ou ambiente), vazio se não houver."""
    dados = _INFO[programa]
    return (config[f"executavel_{programa}"] or os.environ.get(str(dados["env"]), "")).strip()


def diagnostico_ausente(programa: str, config: Config, dispositivo: str | None = None) -> str:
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
        if nome_perfil:
            nome_perfil = citar_argumento(
                nome_perfil, windows=(dispositivo or detectar_dispositivo()) == "windows"
            )
        perfil = f" --perfil {nome_perfil}" if config.perfil else ""
        correcao = f'Corrija o caminho ou limpe com: udl config set{perfil} executavel_{programa} ""'
    else:
        correcao = f"Corrija ou remova a variável {dados['env']} do ambiente, que é de onde esse caminho vem."
    return (
        f"O executável configurado para o {dados['nome']} não foi "
        f"encontrado: {explicito}\n{correcao}\n"
        f"Se ele não estiver disponível neste dispositivo:\n{aviso}"
    )


def motivo_ausente(programa: str, config: Config) -> str:
    """Motivo curto de ausência para gravar no ``.falhou`` da fila.

    O diagnóstico completo vai para o stderr na hora; o que fica
    gravado no item precisa caber no motivo e ainda dizer o próximo
    passo (instalar/corrigir e rodar ``udl retry``), sem truncar a
    instrução no meio.
    """
    dados = _INFO[programa]
    explicito = configurado(programa, config)
    if programa == DEEZER:
        # Sem PyPI: o próximo passo gravado é o clone ao lado do
        # ultra-core (reconhecido sozinho), nunca pip impossível.
        if explicito:
            caminho = explicito if len(explicito) <= 80 else explicito[:39] + "…" + explicito[-40:]
            return (
                f"{dados['nome']}: executável configurado não encontrado ({caminho}): "
                f"corrija ou limpe executavel_{programa} p/ reconhecer o clone; "
                f"depois `udl retry`"
            )
        return f"{dados['nome']} não encontrado (sem PyPI): clone em ~/deezer-dl-ultra; depois `udl retry`"
    comandos = comandos_instalacao(programa)
    # Termux tem duas etapas (pkg + pip): a que instala o programa
    # é a do pip; sem ela a instrução gravada não resolve.
    instalacao = " e depois ".join(comandos) if comandos[0].startswith("pkg ") else comandos[0]
    if explicito:
        caminho = explicito if len(explicito) <= 80 else explicito[:39] + "…" + explicito[-40:]
        return (
            f"executável configurado do {dados['nome']} não encontrado ({caminho}): "
            f"corrija o caminho ou limpe executavel_{programa}; se não estiver "
            f"instalado, rode `{instalacao}`; depois `udl retry`"
        )
    return f"{dados['nome']} não instalado: rode `{instalacao}` e depois `udl retry`"


def resolver_detalhado(programa: str, config: Config) -> Resolucao | None:
    """Argv + origem do programa irmão, ou ``None`` se não encontrado.

    Executável explícito (config/ambiente) é dividido na regra do
    sistema -- caminho entre aspas com espaço e ``%USERPROFILE%``/``~``
    funcionam, e ``qdl`` pelado acha o ``qdl.exe``/``.bat``/``.cmd``
    pelo ``PATHEXT``. Explícito que não resolve não cai para as
    outras rotas (nem para o clone): o caminho configurado é a
    escolha do usuário e o erro precisa nomeá-lo. Sem explícito,
    PATH vence módulo instalado (editável registrado inclusive), que
    vence o clone validado irmão/casa -- último recurso igual
    para qobuz, tidal e deezer.
    """
    dados = _INFO[programa]
    explicito = configurado(programa, config)
    if explicito:
        try:
            partes = dividir_comando(explicito)
        except ValueError:
            return None
        if not partes:
            return None
        achado = resolver_executavel(partes[0])
        if achado:
            return Resolucao([achado, *partes[1:]], "configurado")
        expandido = expandir_caminho(partes[0])
        if os.path.isfile(expandido):
            return Resolucao([expandido, *partes[1:]], "configurado")
        return None
    comandos = dados["comandos"]
    assert isinstance(comandos, tuple)
    for comando in comandos:
        caminho = resolver_executavel(str(comando)) or shutil.which(str(comando))
        if caminho:
            return Resolucao([caminho], "path")
    if _spec_modulo(str(dados["modulo"])) is not None:
        return Resolucao([sys.executable, "-m", str(dados["modulo"])], "modulo")
    clone = clone_programa(programa)
    if clone:
        return Resolucao(comando_clone(str(dados["modulo"])), "clone", clone)
    return None


def resolver(programa: str, config: Config) -> list[str] | None:
    """Argv do programa irmão, ou ``None`` (ver :func:`resolver_detalhado`).

    Quem executa o filho usa a forma detalhada: na rota clone o
    argv sozinho não basta, o ``PYTHONPATH`` da
    :class:`Resolucao` precisa ir junto na sonda e na execução.
    """
    resolucao = resolver_detalhado(programa, config)
    return resolucao.comando if resolucao else None


def exigir_detalhado(programa: str, config: Config) -> Resolucao:
    resolucao = resolver_detalhado(programa, config)
    if resolucao is None:
        raise ProgramaAusente(diagnostico_ausente(programa, config))
    return resolucao


def exigir(programa: str, config: Config) -> list[str]:
    return exigir_detalhado(programa, config).comando


# Cache da sonda de importação, pela vida do processo: chave ->
# linha de versão que a sonda viu. A chave é caminho canônico +
# mtime/tamanho/inode do lançador e do ambiente dele (venv e núcleo),
# então grafias do mesmo lançador (``./tdl`` x caminho absoluto)
# reaproveitam uma sonda só, mas arquivo trocado ou ambiente
# atualizado sondam de novo -- cache nunca esconde dessincronia nova.
_IMPORT_OK: dict[tuple[object, ...], str] = {}


def _caminho_executavel(arg: str) -> str:
    """Caminho do executável nomeado: relativo vira absoluto na pasta
    atual, nome pelado resolve pelo PATH (como a execução real)."""
    expandido = os.path.expanduser(arg)
    if os.path.sep in expandido or (os.path.altsep and os.path.altsep in expandido):
        return os.path.abspath(expandido)
    if os.path.isfile(expandido):
        return os.path.abspath(expandido)
    return shutil.which(expandido) or expandido


def _raiz_venv(caminho: str) -> str:
    """Raiz do venv a que o caminho pertence; "" se não for de venv.

    O sinal é o ``pyvenv.cfg`` na pasta do executável ou na mãe dela
    (``bin/``/``Scripts/``) -- vale com o venv ativado ou não, que é
    justamente quando o Python do orquestrador não é o do irmão.
    """
    expandido = os.path.expanduser(caminho)
    if not os.path.isabs(expandido):
        return ""
    pasta = os.path.dirname(os.path.abspath(expandido))
    for raiz in (pasta, os.path.dirname(pasta)):
        if os.path.isfile(os.path.join(raiz, "pyvenv.cfg")):
            return raiz
    return ""


def _assinatura_arquivo(caminho: str) -> tuple[object, ...]:
    absoluto = os.path.abspath(os.path.expanduser(caminho))
    try:
        estado = os.stat(absoluto)
    except OSError:
        return (absoluto, None, None, None)
    return (absoluto, estado.st_mtime_ns, estado.st_size, estado.st_ino)


def _assinatura_ambiente(comando: list[str]) -> tuple[tuple[object, ...], ...]:
    """Assinatura do ambiente que a sonda exercita, além do lançador.

    A dessincronia clássica atualiza só o ultra-core dentro do venv
    sem tocar o lançador: mtime do ``site-packages`` (pip mexe nele a
    cada instalação), dos ``.pth`` de editável e dos ``__init__`` dos
    pacotes da família entram na chave, e o ``__init__`` do núcleo do
    orquestrador também. Tudo ``stat`` barato, sem subprocesso.
    """
    nucleo = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "__init__.py")
    partes = [_assinatura_arquivo(nucleo)]
    raiz = _raiz_venv(_caminho_executavel(comando[0])) if comando else ""
    if raiz:
        partes.append(_assinatura_arquivo(os.path.join(raiz, "pyvenv.cfg")))
        for padrao in (
            os.path.join("lib", "python*", "site-packages"),
            os.path.join("lib64", "python*", "site-packages"),
            os.path.join("Lib", "site-packages"),
        ):
            for site in sorted(glob.glob(os.path.join(glob.escape(raiz), padrao))):
                partes.append(_assinatura_arquivo(site))
                for pth in sorted(glob.glob(os.path.join(glob.escape(site), "*.pth"))):
                    partes.append(_assinatura_arquivo(pth))
                for pacote in ("ultra_core", "qobuz_dl", "tidal_dl", "deezer_dl"):
                    inicio = os.path.join(site, pacote, "__init__.py")
                    if os.path.isfile(inicio):
                        partes.append(_assinatura_arquivo(inicio))
    return tuple(partes)


def _chave_sonda(comando: list[str], contexto: str, extra: tuple[object, ...] = ()) -> tuple[object, ...]:
    """Chave do cache: contexto (isolado x pasta atual), ambiente de
    importação herdado e assinatura de cada caminho do comando."""
    partes: list[object] = [
        contexto,
        os.environ.get("PYTHONPATH", ""),
        os.environ.get("PYTHONSAFEPATH", ""),
        extra,
    ]
    for indice, arg in enumerate(comando):
        expandido = os.path.expanduser(arg)
        if indice == 0:
            partes.append(_assinatura_arquivo(_caminho_executavel(arg)))
        elif (
            os.path.sep in expandido
            or (os.path.altsep and os.path.altsep in expandido)
            or os.path.isfile(expandido)
        ):
            partes.append(_assinatura_arquivo(expandido))
        else:
            partes.append(arg)
    partes.append(_assinatura_ambiente(comando))
    return tuple(partes)


def _modulo_do_comando(comando: list[str]) -> str:
    """Módulo de ``python [-P] -m modulo``/bootstrap do clone; "" se não."""
    if len(comando) >= 3 and comando[1] == "-m":
        return comando[2]
    if len(comando) >= 4 and comando[1] == "-P" and comando[2] == "-m":
        return comando[3]
    if len(comando) >= 4 and comando[1] == "-c" and "run_module" in comando[2]:
        return comando[3]
    return ""


def _depende_da_pasta(comando: list[str]) -> bool:
    """O lançador é relativo à pasta atual (ou pode depender dela)?

    Caminho relativo em qualquer parte do comando, arquivo da pasta
    atual como argumento e ``python -m modulo`` com interpretador
    pelado do PATH (módulo pode vir do clone na pasta atual, sem
    instalação) só têm o significado certo rodando na pasta atual.
    """
    modulo = _modulo_do_comando(comando)
    sem_pasta = bool(modulo) and (comando[1] == "-P" or "run_module" in comando[2])
    for indice, arg in enumerate(comando):
        if sem_pasta and arg == modulo:
            continue  # nome do módulo não é arquivo da pasta atual
        expandido = os.path.expanduser(arg)
        if os.path.isabs(expandido):
            continue
        if os.path.sep in expandido or (os.path.altsep and os.path.altsep in expandido):
            return True
        if os.path.isfile(expandido) and (indice > 0 or not shutil.which(expandido)):
            return True
    if _modulo_do_comando(comando) and comando[1] != "-P" and "run_module" not in comando[2]:
        # -P/bootstrap do clone já tiram a pasta atual do sys.path:
        # a sonda isolada e a execução real enxergam o mesmo módulo.
        primeiro = os.path.expanduser(comando[0])
        if not os.path.isabs(primeiro) and os.path.sep not in primeiro:
            return True
    return False


def _com_utf8(ambiente: Mapping[str, str] | None) -> dict[str, str]:
    """Ambiente completo do filho com saída UTF-8 pedida explicitamente.

    A captura decodifica UTF-8 (contrato interno): sem pedir ao filho
    Python, no Windows o pipe sai no encoding do locale (cp1252) e
    acento/emoji/``—`` da linha de versão ou do erro chega corrompido
    ou vira ``�``. Vale mesmo se o pai tiver ``PYTHONIOENCODING``
    apontando para outro encoding -- é o contrato da delegação.
    """
    return {**(os.environ if ambiente is None else ambiente), "PYTHONIOENCODING": "utf-8"}


# Variáveis do banner que a sonda nunca herda: `--version` não é o
# download -- com elas, a partida do dono ligaria na sonda e escreveria
# telas no arquivo do consumidor antes do filho de verdade.
_SEM_PROGRESSO = (
    _partida.ENV_PROGRESSO,
    "ULTRA_DL_FILA_SEM_DONE",
    "ULTRA_DL_FILA_EXECUTADOS",
    "QOBUZ_DL_ATALHO",
    "TIDAL_DL_ATALHO",
    "DEEZER_DL_ATALHO",
)


def _sem_progresso(ambiente: Mapping[str, str]) -> dict[str, str]:
    return {chave: valor for chave, valor in ambiente.items() if chave not in _SEM_PROGRESSO}


@contextlib.contextmanager
def arquivo_progresso(dono: str, *, ativo: bool = True) -> Iterator[dict[str, str]]:
    """Ambiente do banner p/ delegar ao dono: arquivo + flag do Atalho.

    ``ativo=False`` (dry-run/simulação): sem canal, sem
    `SEM_DONE` e sem ligar o Atalho do dono pelo ambiente --
    simulação não emite tela nem andamento, só o resumo.

    Herdado de um consumidor acima, o arquivo é o mesmo (as telas do
    dono sobem até quem é a primeira thread); sem herança, cria um
    temporário desta delegação e apaga no fim. A variável do programa
    (``DEEZER_DL_ATALHO=1`` e irmãs) liga a partida do dono mesmo se a
    flag da linha de comando se perder num repasse.
    """
    if not ativo:
        yield {}
        return
    herdado = os.environ.get(_partida.ENV_PROGRESSO, "").strip()
    caminho = herdado
    temporario = ""
    if not caminho:
        descritor, temporario = tempfile.mkstemp(prefix="udl-progresso-", suffix=".log")
        os.close(descritor)
        caminho = temporario
    try:
        # O pai é dono do banner e fecha só no fim da rodada: o
        # delegado não manda `--done` (canal + SEM_DONE, igual aos
        # consumidores irmãos sem canal de arquivo).
        yield {
            _partida.ENV_PROGRESSO: caminho,
            "ULTRA_DL_FILA_SEM_DONE": "1",
            f"{dono.upper()}_DL_ATALHO": "1",
        }
    finally:
        if temporario:
            with contextlib.suppress(OSError):
                os.remove(temporario)


class _EncaminhadorProgresso:
    """Lê o arquivo de progresso do dono e reemite as telas no banner.

    O filho delegado anexa cada comando ``progress ...`` no arquivo
    (``ULTRA_DL_FILA_PROGRESSO``); o pai drena nos laços de espera, na
    thread principal -- a única que o ios_system registra --, na ordem
    escrita e sem atrasar a tela escalonada (1 s/tela do dono). Linha
    parcial (escrita em andamento) espera o resto; arquivo ausente ou
    ilegível é só heartbeat do pai, nunca erro do download.
    """

    def __init__(self, ambiente: Mapping[str, str] | None) -> None:
        caminho = str((ambiente or {}).get(_partida.ENV_PROGRESSO, "") or "").strip()
        self.caminho = caminho if caminho and _partida.dono_banner() else ""
        self._posicao = 0
        self._resto = ""

    def drenar(self) -> None:
        if not self.caminho:
            return
        try:
            with open(self.caminho, encoding="utf-8", errors="replace") as arquivo:
                arquivo.seek(self._posicao)
                texto = arquivo.read()
                self._posicao = arquivo.tell()
        except OSError:
            return
        if not texto:
            return
        linhas = (self._resto + texto).split("\n")
        self._resto = linhas.pop()
        for linha in linhas:
            if linha.strip():
                _partida.encaminhar(linha)


def _sondar(argv: list[str], pasta: str, ambiente: Mapping[str, str] | None) -> tuple[bool, str, str] | None:
    """Roda a sonda: (importou, linha do erro, linha de versão).

    ``None`` é inconclusivo (não executou ou estourou o tempo): sonda
    inconclusiva nunca bloqueia o programa, como já era. A espera é em
    laço na thread principal renovando o banner do Atalho: a sonda
    importa o programa dono inteiro e, bloqueada num ``subprocess.run``
    mudo, era metade do silêncio até o timeout em 0%.
    """
    try:
        with vigiar("verificando programa", motivo="sonda"):
            processo = subprocess.Popen(
                _argv_executavel(argv),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=pasta,
                env=_com_utf8(_sem_progresso(ambiente) if ambiente is not None else None),
            )
            limite = time.monotonic() + 30
            while True:
                try:
                    saida, erro_texto = processo.communicate(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= limite:
                        with contextlib.suppress(OSError):
                            processo.kill()
                        processo.communicate()
                        return None
                    _partida.renovar()
    except OSError:
        return None
    if processo.returncode == 0 and "Traceback" not in (erro_texto or ""):
        linhas_saida = (saida or "").strip().splitlines()
        return (True, "", linhas_saida[0].strip() if linhas_saida else "")
    linhas = [linha.strip() for linha in (erro_texto or "").splitlines() if linha.strip()]
    for linha in reversed(linhas):
        if "Error" in linha:
            return (False, linha, "")
    return (False, linhas[-1] if linhas else "", "")


def _extra_modulo(modulo: str, ambiente: Mapping[str, str] | None = None) -> tuple[object, ...]:
    """Assinatura da origem do módulo irmão, para a chave do cache.

    Na rota clone o módulo não está instalado: a origem é o
    ``__init__.py`` dentro do primeiro ``PYTHONPATH`` extra que o
    contém, e o próprio ``PYTHONPATH`` entra na chave -- clone
    atualizado ou trocado sonda de novo, cache não esconde.
    """
    pythonpath = (ambiente or {}).get("PYTHONPATH", "")
    if pythonpath:
        for entrada in pythonpath.split(os.pathsep):
            inicio = os.path.join(entrada, modulo, "__init__.py") if entrada else ""
            if inicio and os.path.isfile(inicio):
                return (pythonpath, _assinatura_arquivo(inicio))
        return (pythonpath,)
    especificacao = _spec_modulo(modulo)
    origem = getattr(especificacao, "origin", None) if especificacao else None
    return (_assinatura_arquivo(origem),) if origem else ()


def falha_importacao(
    programa: str,
    comando: list[str] | None = None,
    ambiente: Mapping[str, str] | None = None,
) -> str:
    """Última linha do erro se o programa irmão não importa; "" se importa.

    Pré-verificação capturada do executável que será chamado de
    verdade (``--version`` nele, não import pelo Python do
    orquestrador, que pode ser outro ambiente): sem ela, programa
    dessincronizado do núcleo (editável ou não) despejava o traceback
    cru no terminal. A sonda principal roda fora da pasta atual e com
    PYTHONSAFEPATH, para módulo plantado no cwd não executar nem
    mascarar dessincronia. Lançador relativo que só funciona na pasta
    atual (devin-ai PR #27) não é barrado por essa sonda: falhando
    nela, confirma na pasta atual com o argv original e o ambiente
    herdado -- exatamente como a execução real roda -- e só bloqueia
    se falhar lá também, com o erro de lá. Só a linha do erro é
    mostrada; resultado bom fica em cache por caminho/mtime.
    ``ambiente`` são as variáveis extras do filho de verdade (na rota
    clone, o ``PYTHONPATH`` clone+ultra): a sonda roda com elas, ou
    reprovaria o clone que a execução real importaria.
    """
    extra: tuple[object, ...] = ()
    if comando:
        base = list(comando)
        argv = [*comando, "--version"]
        dependente = _depende_da_pasta(comando)
        modulo_comando = _modulo_do_comando(comando)
        if modulo_comando:
            extra = _extra_modulo(modulo_comando, ambiente)
    else:
        modulo = str(_INFO[programa]["modulo"])
        if _spec_modulo(modulo) is None:
            return ""
        extra = _extra_modulo(modulo)
        base = [sys.executable, "-m", modulo]
        argv = [sys.executable, "-c", f"import {modulo}.cli"]
        dependente = False
    chave_isolada = _chave_sonda(base, "isolado", extra)
    if chave_isolada in _IMPORT_OK:
        return ""
    try:
        pasta_atual = os.getcwd()
    except OSError:
        pasta_atual = ""
    chave_pasta = _chave_sonda(base, pasta_atual, extra) if dependente and pasta_atual else None
    if chave_pasta is not None and chave_pasta in _IMPORT_OK:
        return ""
    # Caminhos relativos do comando valem na pasta atual: absolutiza
    # antes de sondar fora dela. A sonda roda num diretório privado
    # recém-criado (nunca o /tmp compartilhado, onde outro usuário
    # poderia plantar módulo no Python 3.10, sem PYTHONSAFEPATH).
    argv_isolada = [
        os.path.abspath(os.path.expanduser(arg))
        if not arg.startswith("-")
        and os.path.exists(os.path.expanduser(arg))
        and (os.path.sep in arg or (os.path.altsep and os.path.altsep in arg))
        else arg
        for arg in argv
    ]
    ambiente_sonda = {**os.environ, **(ambiente or {}), "PYTHONSAFEPATH": "1"}
    with tempfile.TemporaryDirectory(prefix="udl-sonda-") as sonda:
        resultado = _sondar(argv_isolada, sonda, ambiente_sonda)
    if resultado is None:
        return ""
    importou, detalhe, linha_versao = resultado
    if importou:
        _IMPORT_OK[chave_isolada] = linha_versao
        return ""
    if not detalhe or chave_pasta is None or not comando:
        # Sem linha de erro não bloqueia (como já era); lançador que
        # não depende da pasta atual bloqueia com o erro da sonda
        # isolada, sem executar nada plantado no cwd.
        return detalhe
    confirmacao = _sondar([*comando, "--version"], pasta_atual, {**os.environ, **(ambiente or {})})
    if confirmacao is None:
        return ""
    importou, detalhe_pasta, linha_versao = confirmacao
    if importou:
        _IMPORT_OK[chave_pasta] = linha_versao
        return ""
    return detalhe_pasta or detalhe


def _eh_python(caminho: str) -> bool:
    nome = os.path.basename(caminho).lower()
    return nome in ("py", "py.exe") or nome.startswith("python")


def _python_do_comando(comando: list[str]) -> str:
    """Python do ambiente onde o irmão mora; "" se não der para saber.

    É esse Python que o reparo tem de atualizar -- não o do
    orquestrador: com o irmão num venv não ativado (devin-ai PR #27),
    reparar pelo Python de quem chama conserta o ambiente errado e o
    programa continua quebrado. Sinais, nesta ordem: interpretador
    nomeado na forma ``python -m modulo``/``python script.py``;
    ``python`` ao lado do lançador dentro de um venv (``pyvenv.cfg``
    na raiz); shebang do lançador apontando para o Python de um venv
    (cópia/link fora do ``bin``). Sem sinal, "" e o aviso volta ao
    comando de instalação do dispositivo.
    """
    if not comando:
        return ""
    primeiro = os.path.expanduser(comando[0])
    if (
        _eh_python(primeiro)
        and len(comando) > 1
        and (
            bool(_modulo_do_comando(comando))
            or comando[1].endswith(".py")
            or os.path.isfile(os.path.expanduser(comando[1]))
        )
    ):
        if os.path.sep in primeiro or os.path.isfile(primeiro):
            return os.path.abspath(primeiro)
        return shutil.which(primeiro) or primeiro
    caminho = _caminho_executavel(comando[0])
    raiz = _raiz_venv(caminho)
    if raiz:
        pastas = (
            os.path.dirname(caminho),
            os.path.join(raiz, "bin"),
            os.path.join(raiz, "Scripts"),
        )
        for pasta in pastas:
            for nome in ("python.exe", "python", "python3"):
                candidato = os.path.join(pasta, nome)
                if os.path.isfile(candidato):
                    return candidato
    try:
        with open(caminho, "rb") as arquivo:
            primeira = arquivo.readline(512).decode("utf-8", errors="ignore").strip()
    except OSError:
        return ""
    if not primeira.startswith("#!"):
        return ""
    try:
        partes = shlex.split(primeira[2:].strip())
    except ValueError:
        return ""
    if partes and _eh_python(partes[0]) and os.path.isabs(partes[0]) and _raiz_venv(partes[0]):
        return partes[0]
    if (
        len(partes) > 1
        and os.path.basename(partes[0]) == "env"
        and _eh_python(partes[1])
        and _raiz_venv(partes[0])
    ):
        candidato = os.path.join(os.path.dirname(partes[0]), "python")
        if os.path.isfile(candidato):
            return candidato
    return ""


def _editavel_windows(citado: str) -> str:
    """Editável no Windows nas duas formas: caminho entre aspas no
    PowerShell exige o operador de chamada ``&`` (sem ele, a string
    citada não executa); no CMD o ``&`` quebraria. Um para cada shell,
    como no reparo principal."""
    return (
        f"CMD: {citado} -m pip install -e . --no-deps; PowerShell: & {citado} -m pip install -e . --no-deps"
    )


def _pip_editavel() -> str:
    """Comando editável com o interpretador certo deste dispositivo.

    Espelha :func:`comandos_instalacao`: ``pip`` pelado só onde ele é
    o comando do aparelho (a-Shell e Termux têm ``pip`` próprio);
    nos demais, ``<python> -m pip`` -- ``pip`` solto pode ser de
    outro Python e o reparo instalaria no ambiente errado.
    """
    aparelho = detectar_dispositivo()
    if aparelho in ("ios", "termux"):
        return "pip install -e . --no-deps"
    if _em_venv():
        if aparelho == "windows":
            return _editavel_windows(citar_argumento(sys.executable, windows=True))
        return f"{shlex.quote(sys.executable)} -m pip install -e . --no-deps"
    if aparelho == "windows":
        return "py -m pip install -e . --no-deps"
    if aparelho in ("macos", "linux"):
        return "python3 -m pip install -e . --no-deps"
    return "python -m pip install -e . --no-deps"


def _aviso_quebrado(programa: str, detalhe: str, comando: list[str] | None = None) -> str:
    dados = _INFO[programa]
    if programa == DEEZER:
        # Sem PyPI, pip não repara o Deezer: clone e núcleo se
        # atualizam juntos, no clone/editável de cada um -- com o
        # Python do irmão quando ele é conhecido (venv dele), senão
        # o reparo instalaria no ambiente errado.
        python_irmao = _python_do_comando(comando or [])
        if python_irmao and (detectar_dispositivo() == "windows" or python_irmao.lower().endswith(".exe")):
            comando_editavel = _editavel_windows(citar_argumento(python_irmao, windows=True))
        elif python_irmao:
            comando_editavel = f"{shlex.quote(python_irmao)} -m pip install -e . --no-deps"
        else:
            comando_editavel = _pip_editavel()
        return "\n".join(
            [
                f"{dados['nome']} foi encontrado, mas falhou ao importar: {detalhe}",
                "Provável dessincronia entre o clone do deezer-dl-ultra e o "
                "ultra-core. Atualize os dois clones juntos (ele ainda não "
                "está no PyPI, então pip não o repara).",
                f"Em modo editável: git pull nos dois clones e {comando_editavel} em cada um.",
                "Depois confira com: udl doctor",
            ]
        )
    pacote = str(dados["pacote"])
    python_irmao = _python_do_comando(comando or [])
    if python_irmao:
        # Reparo no Python do irmão (venv ativado ou não), atualizando
        # programa e núcleo juntos naquele ambiente.
        if detectar_dispositivo() == "windows" or python_irmao.lower().endswith(".exe"):
            citado = citar_argumento(python_irmao, windows=True)
            reparo = [
                f"CMD: {citado} -m pip install -U {pacote} ultra-core",
                f"PowerShell: & {citado} -m pip install -U {pacote} ultra-core",
            ]
            comando_editavel = _editavel_windows(citado)
        else:
            citado = shlex.quote(python_irmao)
            reparo = [f"{citado} -m pip install -U {pacote} ultra-core"]
            comando_editavel = f"{citado} -m pip install -e . --no-deps"
        editavel = f"Em modo editável: git pull nos dois clones e {comando_editavel} em cada um."
    else:
        # Sem saber o ambiente do irmão, reparo no mesmo
        # ambiente/dispositivo do aviso de instalação.
        reparo = [
            comando_instalacao.replace(pacote, f"{pacote} ultra-core")
            for comando_instalacao in comandos_instalacao(programa)
        ]
        editavel = f"Em modo editável: git pull nos dois clones e {_pip_editavel()} em cada um."
    linhas = [
        f"{dados['nome']} está instalado, mas falhou ao importar: {detalhe}",
        "Provável dessincronia entre o programa e o ultra-core (editável ou não). Atualize os dois juntos:",
        *(f"  {comando_reparo}" for comando_reparo in reparo),
        editavel,
        "Depois confira com: udl doctor",
    ]
    return "\n".join(linhas)


def _argv_executavel(comando: list[str], *, windows: bool | None = None) -> list[str] | str:
    """Argv pronto para o sistema: ``.bat``/``.cmd`` roda via ``cmd /c``.

    O ``CreateProcess`` do Windows não executa batch direto (WinError
    193); o lançador ``qdl.bat`` precisa do interpretador. Batch vai
    como linha única ``cmd /d /s /c "<lançador> <args>"``: passar a
    lista faria o ``list2cmdline`` escapar as aspas do caminho com
    espaço e o ``cmd`` não acharia o lançador (devin-ai PR #34).
    """
    win = eh_windows() if windows is None else windows
    if win and comando and comando[0].lower().endswith((".bat", ".cmd")):
        from ultra_core.plataforma import juntar_comando

        comando = list(comando)
        if not ntpath.isabs(comando[0]):
            # cmd.exe não aceita "./lancador.bat" (a barra vira opção);
            # no Windows real absolutiza contra a pasta atual, que é
            # onde o lançador relativo tem significado.
            comando[0] = (
                os.path.abspath(comando[0])
                if eh_windows()
                else ntpath.normpath(comando[0].replace("/", "\\"))
            )
        interpretador = os.environ.get("COMSPEC", "cmd.exe")
        return f'{interpretador} /d /s /c "{juntar_comando(comando, windows=True)}"'
    return list(comando)


def _codigo_saida(codigo: int) -> int:
    """Código de saída nunca negativo: filho morto por sinal volta
    ``-N`` do ``wait`` POSIX, e ``SystemExit(-N)`` viraria 256-N no
    shell. A convenção é ``128 + sinal`` (SIGTERM 143, SIGKILL 137),
    a mesma que :func:`executar` já usa para o sinal recebido."""
    return 128 - codigo if codigo < 0 else codigo


# A última chamada de executar() terminou porque o sinal chegou no
# orquestrador (não só no filho)? Filho morto sozinho por SIGTERM
# também entrega 143, mas isso é falha dele: o lote continua e a fila
# repete/registra, em vez de cancelar tudo como se fosse Ctrl+C no udl.
_CANCELADO_POR_SINAL = False


def cancelado_por_sinal() -> bool:
    """``True`` se o último :func:`executar` foi cancelado por sinal
    recebido pelo próprio orquestrador (130/143 de cancelamento, não
    do filho morto sozinho)."""
    return _CANCELADO_POR_SINAL


def _ambiente_extra(ambiente: Mapping[str, str] | None) -> dict[str, str]:
    """Ambiente do filho delegado: herdado, extras por cima, UTF-8.

    ``PYTHONIOENCODING=utf-8`` sempre (mesmo sem variáveis extras e
    mesmo herdando terminal): o programa dono emite UTF-8, e no
    Windows sem isso a saída redirecionada/capturada sai em cp1252.
    """
    return {**os.environ, **(ambiente or {}), "PYTHONIOENCODING": "utf-8"}


def _esperar(
    processo: subprocess.Popen[Any],
    *,
    batimento: Callable[[], None] | None = None,
    intervalo_batimento: float = 5.0,
    timeout: float | None = None,
    encaminhador: _EncaminhadorProgresso | None = None,
) -> int:
    """Espera o filho acordando para o batimento (sem thread nova).

    O consumidor da fila compartilhada renova a marca ``ativo`` por
    aqui enquanto o programa dono baixa: download longo não deixa a
    marca expirar nem outro consumidor entrar no meio. No Atalho, o
    mesmo laço drena as telas do dono do arquivo de progresso e renova
    o banner -- tudo na thread principal, a única registrada.
    """
    limite = None if timeout is None else time.monotonic() + timeout
    ultimo_batimento = time.monotonic()
    while True:
        # Fatia de até 5 s mesmo sem batimento: o vigia de demora
        # ticka aqui, sem thread nova, enquanto o filho roda. Com
        # telas p/ encaminhar, fatia curta p/ não atrasar a tela de
        # 1 s do dono; com banner ligado, no máximo 1 s p/ heartbeat.
        espera = intervalo_batimento if batimento is not None else 5.0
        if encaminhador is not None and encaminhador.caminho:
            espera = min(espera, 0.25)
        elif _partida.ligado():
            espera = min(espera, 1.0)
        if limite is not None:
            restante = limite - time.monotonic()
            if restante <= 0:
                raise subprocess.TimeoutExpired(processo.args, timeout or 0)
            espera = restante if espera is None else min(espera, restante)
        try:
            codigo = processo.wait(timeout=espera)
        except subprocess.TimeoutExpired:
            if limite is not None and time.monotonic() >= limite:
                raise
            vigia_padrao().tick()
            if encaminhador is not None:
                encaminhador.drenar()
            _partida.renovar()
            if batimento is not None and time.monotonic() - ultimo_batimento >= intervalo_batimento:
                ultimo_batimento = time.monotonic()
                batimento()
        else:
            if encaminhador is not None:
                encaminhador.drenar()  # telas finais antes do resumo
            return codigo


def executar(
    comando: list[str],
    programa: str = "",
    base: list[str] | None = None,
    *,
    ambiente: Mapping[str, str] | None = None,
    batimento: Callable[[], None] | None = None,
    intervalo_batimento: float = 5.0,
) -> int:
    """Roda herdando o terminal; Ctrl+C vira 130, SIGTERM vira 143.

    Com ``programa``, pré-verifica a importação: falha vira aviso
    claro (ProgramaQuebrado), nunca traceback cru do irmão. SIGTERM/
    SIGINT são repassados ao filho (``terminate``) em vez de deixar
    download órfão rodando depois que o orquestrador morreu.
    ``ambiente`` acrescenta variáveis ao filho (contrato da fila
    compartilhada) e ``batimento`` é chamado a cada
    ``intervalo_batimento`` segundos enquanto ele roda.
    """
    global _CANCELADO_POR_SINAL
    _CANCELADO_POR_SINAL = False
    if programa:
        detalhe = falha_importacao(programa, base or comando, ambiente)
        if detalhe:
            raise ProgramaQuebrado(_aviso_quebrado(programa, detalhe, base or comando))
    try:
        processo = subprocess.Popen(_argv_executavel(comando), env=_ambiente_extra(ambiente))
    except OSError as erro:
        raise ProgramaAusente(f"não consegui executar {comando[0]!r}: {erro}") from erro
    recebido: list[int] = []

    def _encerrar(numero: int) -> None:
        recebido.append(numero)
        with contextlib.suppress(OSError):
            processo.terminate()

    try:
        with sinais_encerramento(_encerrar):
            codigo = _esperar(
                processo,
                batimento=batimento,
                intervalo_batimento=intervalo_batimento,
                encaminhador=_EncaminhadorProgresso(ambiente),
            )
    except KeyboardInterrupt:
        with contextlib.suppress(OSError):
            processo.terminate()
        processo.wait()
        _CANCELADO_POR_SINAL = True
        return 130
    if recebido:
        _CANCELADO_POR_SINAL = True
        return 128 + recebido[0]
    return _codigo_saida(codigo)


def executar_capturado(
    comando: list[str],
    *,
    timeout: float | None = 60,
    programa: str = "",
    base: list[str] | None = None,
    ambiente: Mapping[str, str] | None = None,
    batimento: Callable[[], None] | None = None,
    intervalo_batimento: float = 5.0,
) -> tuple[int, str, str]:
    """Roda capturando saída; nunca levanta (exceto programa quebrado).

    Doctor ``--json --completo`` e a delegação da fila no modo Atalho
    (capturar a linha ``--atalho-json`` do dono para agregar). Com
    ``programa``, pré-verifica a importação como :func:`executar`.
    Ctrl+C/SIGTERM encerram o filho e devolvem 130/143 com
    :func:`cancelado_por_sinal` ligado, para o consumidor devolver o
    link atual à fila em vez de marcá-lo como falho.
    """
    global _CANCELADO_POR_SINAL
    _CANCELADO_POR_SINAL = False
    if programa:
        detalhe = falha_importacao(programa, base or comando, ambiente)
        if detalhe:
            raise ProgramaQuebrado(_aviso_quebrado(programa, detalhe, base or comando))
    # A saída capturada é decodificada como UTF-8 (contrato do JSON
    # interno): pede UTF-8 ao filho Python, senão no Windows o pipe
    # sai em cp1252 e o nome com "—"/acentos chega corrompido.
    ambiente_filho = _ambiente_extra(ambiente)
    try:
        processo = subprocess.Popen(
            _argv_executavel(comando),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=ambiente_filho,
        )
    except OSError as erro:
        return 1, "", str(erro)
    recebido: list[int] = []

    def _encerrar(numero: int) -> None:
        recebido.append(numero)
        with contextlib.suppress(OSError):
            processo.terminate()

    # communicate em laço (não wait + communicate): saída maior que o
    # pipe travaria o filho esperando leitura. TimeoutExpired permite
    # chamar communicate de novo sem perder o que já saiu. O mesmo
    # laço drena as telas do dono do arquivo de progresso e renova o
    # banner na thread principal: capturar a saída não pode engolir
    # nem atrasar o progresso (fatia de 0,25 s com arquivo, tela do
    # dono é de 1 s; heartbeat a cada 2 s sem tela nova).
    limite = None if timeout is None else time.monotonic() + timeout
    saida = erro_texto = ""
    encaminhador = _EncaminhadorProgresso(ambiente)
    ultimo_batimento = time.monotonic()
    try:
        with sinais_encerramento(_encerrar):
            while True:
                espera = intervalo_batimento if batimento is not None else 5.0
                if encaminhador.caminho:
                    espera = min(espera, 0.25)
                elif _partida.ligado():
                    espera = min(espera, 1.0)
                if limite is not None:
                    restante = limite - time.monotonic()
                    if restante <= 0:
                        raise subprocess.TimeoutExpired(processo.args, timeout or 0)
                    espera = restante if espera is None else min(espera, restante)
                try:
                    saida, erro_texto = processo.communicate(timeout=espera)
                    break
                except subprocess.TimeoutExpired:
                    if limite is not None and time.monotonic() >= limite:
                        raise
                    vigia_padrao().tick()
                    encaminhador.drenar()
                    _partida.renovar()
                    if batimento is not None and time.monotonic() - ultimo_batimento >= intervalo_batimento:
                        ultimo_batimento = time.monotonic()
                        batimento()
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            processo.kill()
        saida, erro_texto = processo.communicate()
        encaminhador.drenar()
        return 124, saida or "", erro_texto or f"tempo esgotado ({timeout:g}s)"
    except KeyboardInterrupt:
        with contextlib.suppress(OSError):
            processo.terminate()
        processo.communicate()
        encaminhador.drenar()
        _CANCELADO_POR_SINAL = True
        return 130, "", ""
    encaminhador.drenar()  # telas finais do dono antes do resumo
    codigo = processo.returncode or 0
    if recebido:
        _CANCELADO_POR_SINAL = True
        return 128 + recebido[0], saida or "", erro_texto or ""
    return _codigo_saida(codigo), saida or "", erro_texto or ""


def versao(comando: list[str], ambiente: Mapping[str, str] | None = None) -> str:
    # A sonda de importação já rodou --version neste comando: a linha
    # dela sai do cache (mesma chave caminho/mtime), sem subprocesso
    # novo. Sem cache, roda como antes e guarda o resultado bom na
    # chave da pasta atual, que é onde esta chamada executa. Na rota
    # clone, ``ambiente`` traz o PYTHONPATH sem o qual o --version
    # nem importa o módulo.
    modulo_comando = _modulo_do_comando(comando)
    extra = _extra_modulo(modulo_comando, ambiente) if modulo_comando and comando[0] == sys.executable else ()
    chave_isolada = _chave_sonda(comando, "isolado", extra)
    if chave_isolada in _IMPORT_OK:
        return _IMPORT_OK[chave_isolada]
    try:
        pasta_atual = os.getcwd()
    except OSError:
        pasta_atual = ""
    chave_pasta = _chave_sonda(comando, pasta_atual, extra) if pasta_atual else None
    if chave_pasta is not None and chave_pasta in _IMPORT_OK:
        return _IMPORT_OK[chave_pasta]
    try:
        with vigiar("verificando programa", motivo="sonda"):
            resultado = subprocess.run(
                _argv_executavel([*comando, "--version"]),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                check=False,
                env=_com_utf8(_sem_progresso({**os.environ, **(ambiente or {})})),
            )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if resultado.returncode != 0 or "Traceback" in (resultado.stderr or ""):
        return ""
    saida = (resultado.stdout or "").strip().splitlines()
    linha = saida[0].strip() if saida else ""
    if chave_pasta is not None:
        _IMPORT_OK[chave_pasta] = linha
    return linha
