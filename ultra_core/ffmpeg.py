"""Descoberta e sonda compartilhadas do FFmpeg/ffprobe (API única).

Antes desta API cada consumidor procurava o executável do seu jeito
(o ReplayGain só fazia ``shutil.which("ffmpeg")``): sem caminho
explícito estilo ``ffmpeg_location`` do yt-dlp, sem ``$APPDIR/bin``
(AppImage), sem sonda de versão/recursos e sem tratar o
``~/Documents/bin/ffmpeg.wasm`` do a-Shell -- que tem prioridade no
shell do aparelho, mas é invisível para o Python (o ``subprocess``
não executa WebAssembly), então "funciona no terminal e não no
programa" ficava sem explicação. Aqui mora a regra única:

- **Ordem de descoberta:** ``ffmpeg_location`` explícito (pasta ou
  arquivo, com ``~``/``$VAR``/``%VAR%`` expandidos) >
  ``ULTRA_CORE_FFMPEG_LOCATION`` > ``$APPDIR/bin`` > ``PATH``.
  Explícito/ambiente inválido é motivo claro e **não** cai para o
  PATH em silêncio (quem configurou quer aquele executável).
- **PATH seguro:** a busca é manual, nunca o cwd implícito do
  Windows (``CreateProcess``/``shutil.which`` acham o executável
  plantado na pasta atual); entradas vazias e ``.`` do PATH são
  ignoradas. No Windows vale o ``PATHEXT`` seguro
  (``.EXE``/``.BAT``/``.CMD``/``.COM``) e batch roda via
  ``cmd /d /s /c`` (:func:`argv_ffmpeg`), argv em lista, sem shell.
- **ffprobe:** ao lado do ffmpeg primeiro, depois ``$APPDIR/bin`` e
  PATH seguro; ausente é aviso, não erro (é opcional).
- **wasm do a-Shell:** ``~/Documents/bin/ffmpeg.wasm`` existente com
  nativo encontrado gera aviso de prioridade (shell usa o wasm, o
  Python usa o nativo em caminho nomeado); só wasm gera motivo
  claro de invisibilidade para o Python.
- **Sonda com cache** (:func:`sondar_ffmpeg`): ``-version``,
  ``-encoders`` e ``-filters`` uma vez por executável (chave com
  caminho+mtime+tamanho), versão e recursos relevantes parseados;
  falha vira motivo/aviso, nunca exceção.
- **Log com teto** (:func:`resumir_log_ffmpeg`): últimas N linhas e
  teto de caracteres, para log por frame não crescer sem limite no
  diagnóstico retido.

Só biblioteca padrão (a-Shell/Termux sem compilar nada); parâmetros
``env``/``windows``/``casa`` simulam a plataforma em teste, como em
:mod:`ultra_core.plataforma`.
"""

from __future__ import annotations

import contextlib
import ntpath
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from os import PathLike
from typing import Any

from ultra_core.plataforma import eh_windows, expandir_caminho, juntar_comando, resolver_executavel

__all__ = [
    "ENV_FFMPEG_LOCATION",
    "LIMITE_LOG_CARACTERES",
    "LIMITE_LOG_LINHAS",
    "DescobertaFFmpeg",
    "SondaFFmpeg",
    "argv_ffmpeg",
    "descobrir_ffmpeg",
    "erro_deterministico_ffmpeg",
    "executar_ffmpeg",
    "limpar_cache_sonda",
    "resumir_log_ffmpeg",
    "sondar_ffmpeg",
]

#: Variável de ambiente com a pasta/arquivo do FFmpeg (fallback do
#: parâmetro ``ffmpeg_location``/da chave de config homônima).
ENV_FFMPEG_LOCATION = "ULTRA_CORE_FFMPEG_LOCATION"

#: Teto padrão do log retido para diagnóstico (últimas linhas/chars).
LIMITE_LOG_LINHAS = 80
LIMITE_LOG_CARACTERES = 16_000

_EXTENSOES_WINDOWS = (".exe", ".bat", ".cmd", ".com")
_RE_VERSAO = re.compile(r"^(?:ffmpeg|ffprobe) version (\S+)", re.MULTILINE)
_RE_ENCODER = re.compile(r"^\s*[VAS.][.A-Z]{5}\s+(\S+)\s", re.MULTILINE)
# Flags de -filters: 2 colunas nas builds atuais, 3 (TSC) no FFmpeg 4.4.
_RE_FILTRO = re.compile(r"^\s*[TSC.]{2,3}\s+(\S+)\s+\S+->\S+", re.MULTILINE)
# Erros que repetir não resolve: recurso ausente na build, opção
# desconhecida, permissão. Decode de arquivo danificado NÃO entra:
# a tentativa tolerante do ReplayGain existe justamente para ele.
_RE_DETERMINISTICO = re.compile(
    r"(no such filter|unknown (?:filter|encoder|decoder|option|format)|"
    r"option .+ not found|error setting option .+ to value|"
    r"(?:encoder|decoder|filter) .+ not found|"
    r"unrecognized option|permission denied|"
    r"requested output format .+ is not a suitable output format)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class DescobertaFFmpeg:
    """Resultado da descoberta: caminhos, origem, avisos e motivo.

    ``ffmpeg``/``ffprobe`` são caminhos absolutos ou relativos como
    encontrados (``None`` quando ausentes); ``origem`` diz de onde o
    ffmpeg veio (``explicito``/``ambiente``/``appdir``/``path``);
    ``motivo`` só vem preenchido quando não há ffmpeg utilizável;
    ``wasm`` é o ``ffmpeg.wasm`` do a-Shell quando ele existe.
    """

    ffmpeg: str | None = None
    ffprobe: str | None = None
    origem: str = ""
    avisos: tuple[str, ...] = ()
    motivo: str = ""
    wasm: str | None = None

    @property
    def encontrado(self) -> bool:
        return self.ffmpeg is not None


@dataclass(frozen=True)
class SondaFFmpeg:
    """Versão e recursos do executável sondado (cache por arquivo).

    ``versao`` é o token cru do ``-version`` (``6.1.1-3ubuntu5``,
    ``n7.1``, ``git-2024-...``) e ``versao_tupla`` os números
    iniciais quando parseáveis (``(6, 1, 1)``; vazia em build git).
    ``encoders``/``filtros`` são os nomes de ``-encoders``/``-filters``
    (conjuntos vazios quando a sonda daquele comando falhou, com o
    porquê em ``avisos``). ``motivo`` preenchido = sem ffmpeg
    utilizável ou ``-version`` falhou.
    """

    caminho: str | None = None
    ffprobe: str | None = None
    versao: str | None = None
    versao_tupla: tuple[int, ...] = ()
    versao_ffprobe: str | None = None
    encoders: frozenset[str] = frozenset()
    filtros: frozenset[str] = frozenset()
    avisos: tuple[str, ...] = ()
    motivo: str = ""

    def tem_encoder(self, nome: str) -> bool:
        return nome in self.encoders

    def tem_filtro(self, nome: str) -> bool:
        return nome in self.filtros


def resumir_log_ffmpeg(
    saida: str | bytes | None,
    *,
    max_linhas: int = LIMITE_LOG_LINHAS,
    max_caracteres: int = LIMITE_LOG_CARACTERES,
) -> str:
    """Log retido com teto: últimas ``max_linhas`` e ``max_caracteres``.

    O que foi cortado é anunciado na primeira linha (``… (N linhas
    omitidas)``), para o diagnóstico não fingir que o log era só
    aquilo. ``bytes`` decodifica UTF-8 com substituição.
    """
    if saida is None:
        return ""
    texto = saida.decode("utf-8", errors="replace") if isinstance(saida, bytes) else str(saida)
    linhas = texto.splitlines()
    omitidas = 0
    if max_linhas > 0 and len(linhas) > max_linhas:
        omitidas = len(linhas) - max_linhas
        linhas = linhas[-max_linhas:]
    resultado = "\n".join(linhas)
    if omitidas:
        resultado = f"… ({omitidas} linhas de log omitidas)\n{resultado}"
    if max_caracteres > 0 and len(resultado) > max_caracteres:
        resultado = "… (log truncado)\n" + resultado[-max_caracteres:]
    return resultado


def erro_deterministico_ffmpeg(texto: str | None) -> bool:
    """``True`` quando repetir a mesma chamada não pode resolver.

    Recurso ausente na build (filtro/encoder/decoder/opção
    desconhecidos) e permissão negada são determinísticos: retry
    tolerante só gastaria o orçamento de tempo de novo. Erro de
    decode/arquivo danificado devolve ``False`` (a tentativa
    tolerante pode recuperar).
    """
    return bool(texto and _RE_DETERMINISTICO.search(texto))


def argv_ffmpeg(
    executavel: str,
    argumentos: Sequence[str] = (),
    *,
    windows: bool | None = None,
    env: Mapping[str, str] | None = None,
) -> list[str] | str:
    """Argv pronto para ``subprocess``: lista, sem shell.

    Exceção única: ``.bat``/``.cmd`` no Windows, que o
    ``CreateProcess`` não executa direto -- vai como linha única
    ``cmd /d /s /c "<lançador> <args>"`` (mesma regra do
    orquestrador; lista faria o ``list2cmdline`` escapar as aspas do
    caminho com espaço e o ``cmd`` não acharia o lançador).
    """
    win = eh_windows() if windows is None else windows
    comando = [str(executavel), *[str(arg) for arg in argumentos]]
    if win and comando[0].lower().endswith((".bat", ".cmd")):
        if not ntpath.isabs(comando[0]):
            comando[0] = (
                os.path.abspath(comando[0])
                if eh_windows()
                else ntpath.normpath(comando[0].replace("/", "\\"))
            )
        interpretador = (os.environ if env is None else env).get("COMSPEC", "cmd.exe")
        return f'{interpretador} /d /s /c "{juntar_comando(comando, windows=True)}"'
    return comando


# ---------------------------------------------------------------------------
# Descoberta
# ---------------------------------------------------------------------------


def _casa(env: Mapping[str, str], casa: str | None) -> str:
    if casa is not None:
        return casa
    return env.get("HOME") or env.get("USERPROFILE") or os.path.expanduser("~")


def _caminho_wasm(env: Mapping[str, str], casa: str | None) -> str | None:
    candidato = os.path.join(_casa(env, casa), "Documents", "bin", "ffmpeg.wasm")
    return candidato if os.path.isfile(candidato) else None


def _path_seguro(env: Mapping[str, str], windows: bool) -> str:
    """PATH sem cwd implícito: entradas vazias e ``.`` fora."""
    separador = ";" if windows else os.pathsep
    entradas = [
        entrada
        for entrada in env.get("PATH", "").split(separador)
        if entrada.strip() and entrada.strip() not in (".", "./", ".\\")
    ]
    return separador.join(entradas)


def _validar_arquivo(caminho: str, windows: bool) -> str:
    """Motivo de o arquivo não servir como executável (``""`` = serve)."""
    if caminho.lower().endswith(".wasm"):
        return (
            f"{caminho} é WebAssembly do a-Shell: tem prioridade no shell do "
            "aparelho, mas é invisível para o Python (subprocess não executa "
            ".wasm); aponte ffmpeg_location para o executável nativo"
        )
    if windows:
        extensao = os.path.splitext(caminho)[1].lower()
        if extensao not in _EXTENSOES_WINDOWS:
            return (
                f"{caminho} não é executável no Windows (extensão fora do PATHEXT seguro .exe/.bat/.cmd/.com)"
            )
    elif not os.access(caminho, os.X_OK):
        return f"{caminho} existe, mas não tem permissão de execução"
    return ""


def _buscar_em_pasta(
    pasta: str,
    nome: str,
    *,
    env: Mapping[str, str],
    windows: bool,
    casa: str | None,
) -> tuple[str | None, str]:
    """``(caminho, motivo)`` de ``nome`` dentro de ``pasta``."""
    candidato = os.path.join(pasta, nome)
    achado = resolver_executavel(candidato, env=env, windows=windows, casa=casa)
    if achado is None:
        # Arquivo presente mas sem extensão do PATHEXT/sem +x: o
        # resolver não casa, mas o motivo precisa nomear o arquivo.
        if os.path.isfile(candidato):
            return None, _validar_arquivo(candidato, windows) or f"{candidato} não é executável"
        return None, ""
    motivo = _validar_arquivo(achado, windows)
    return (None, motivo) if motivo else (achado, "")


def _buscar_path(
    nome: str,
    *,
    env: Mapping[str, str],
    windows: bool,
    casa: str | None,
) -> str | None:
    ambiente = dict(env)
    ambiente["PATH"] = _path_seguro(env, windows)
    achado = resolver_executavel(nome, env=ambiente, windows=windows, casa=casa)
    if achado is None or _validar_arquivo(achado, windows):
        return None
    return achado


def _pasta_appdir(env: Mapping[str, str], casa: str | None) -> str | None:
    appdir = env.get("APPDIR", "").strip()
    if not appdir:
        return None
    return os.path.join(expandir_caminho(appdir, env=env, casa=casa), "bin")


def _explicito(
    valor: str,
    *,
    env: Mapping[str, str],
    windows: bool,
    casa: str | None,
) -> tuple[str | None, str]:
    """``(caminho, motivo)`` do ``ffmpeg_location`` informado."""
    expandido = expandir_caminho(valor.strip().strip('"'), env=env, casa=casa)
    if expandido and (os.path.sep in expandido or "/" in expandido or "\\" in expandido):
        expandido = os.path.normpath(expandido)
    if not expandido:
        return None, "ffmpeg_location vazio"
    if expandido.lower().endswith(".wasm"):
        return None, _validar_arquivo(expandido, windows)
    if os.path.isdir(expandido):
        achado, motivo = _buscar_em_pasta(expandido, "ffmpeg", env=env, windows=windows, casa=casa)
        if achado:
            return achado, ""
        if motivo:
            return None, motivo
        wasm_na_pasta = os.path.join(expandido, "ffmpeg.wasm")
        if os.path.isfile(wasm_na_pasta):
            return None, _validar_arquivo(wasm_na_pasta, windows)
        return None, f"ffmpeg_location={valor!r}: não há ffmpeg executável em {expandido}"
    if os.path.isfile(expandido):
        motivo = _validar_arquivo(expandido, windows)
        return (None, motivo) if motivo else (expandido, "")
    tem_separador = os.path.sep in expandido or (windows and ("\\" in expandido or "/" in expandido))
    if tem_separador:
        # Caminho sem extensão no Windows ainda pode casar via PATHEXT.
        achado = resolver_executavel(expandido, env=env, windows=windows, casa=casa)
        if achado and not _validar_arquivo(achado, windows):
            return achado, ""
        return None, f"ffmpeg_location={valor!r}: {expandido} não existe"
    # Nome pelado ("ffmpeg", "meu-ffmpeg"): procura no PATH seguro.
    achado = _buscar_path(expandido, env=env, windows=windows, casa=casa)
    if achado:
        return achado, ""
    return None, f"ffmpeg_location={valor!r}: {expandido} não encontrado no PATH"


def _absolutizar(caminho: str | None, windows: bool) -> str | None:
    """Caminho absoluto do achado (nome pelado local não relê o PATH).

    Na simulação Windows rodando em POSIX, ``abspath`` colaria a
    pasta atual do host num caminho ``C:\\...``; aí fica como veio.
    """
    if not caminho or (windows and not eh_windows()):
        return caminho
    return os.path.abspath(caminho)


def descobrir_ffmpeg(
    ffmpeg_location: str | PathLike[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    windows: bool | None = None,
    casa: str | None = None,
) -> DescobertaFFmpeg:
    """Descobre ffmpeg/ffprobe na ordem documentada do módulo.

    ``ffmpeg_location`` é pasta ou arquivo (estilo yt-dlp), com
    ``~``/``$VAR``/``%VAR%`` expandidos; vazio/``None`` cai para
    ``ULTRA_CORE_FFMPEG_LOCATION``, ``$APPDIR/bin`` e PATH seguro.
    Nunca levanta: ausência/invalidade volta em ``motivo`` e o wasm
    do a-Shell em ``wasm``/``avisos``.
    """
    ambiente: Mapping[str, str] = os.environ if env is None else env
    win = eh_windows() if windows is None else windows
    wasm = _caminho_wasm(ambiente, casa)

    ffmpeg: str | None = None
    origem = ""
    motivo = ""
    explicito = str(ffmpeg_location).strip() if ffmpeg_location else ""
    do_ambiente = ambiente.get(ENV_FFMPEG_LOCATION, "").strip()
    if explicito:
        ffmpeg, motivo = _explicito(explicito, env=ambiente, windows=win, casa=casa)
        origem = "explicito" if ffmpeg else ""
    elif do_ambiente:
        ffmpeg, motivo = _explicito(do_ambiente, env=ambiente, windows=win, casa=casa)
        origem = "ambiente" if ffmpeg else ""
        if motivo:
            motivo = f"{ENV_FFMPEG_LOCATION}: {motivo}"
    else:
        pasta_appdir = _pasta_appdir(ambiente, casa)
        if pasta_appdir:
            ffmpeg, _motivo_appdir = _buscar_em_pasta(
                pasta_appdir, "ffmpeg", env=ambiente, windows=win, casa=casa
            )
            origem = "appdir" if ffmpeg else ""
        if not ffmpeg:
            ffmpeg = _buscar_path("ffmpeg", env=ambiente, windows=win, casa=casa)
            origem = "path" if ffmpeg else ""
        if not ffmpeg:
            if wasm:
                motivo = (
                    f"só há o ffmpeg.wasm do a-Shell em {wasm}: ele tem prioridade "
                    "no shell do aparelho, mas é invisível para o Python "
                    "(subprocess não executa .wasm); instale o FFmpeg nativo ou "
                    "aponte ffmpeg_location para ele"
                )
            else:
                motivo = (
                    "FFmpeg não encontrado (procurei em $APPDIR/bin e no PATH, "
                    "sem a pasta atual); instale o FFmpeg ou defina "
                    f"ffmpeg_location/{ENV_FFMPEG_LOCATION} com a pasta ou o arquivo"
                )

    avisos: list[str] = []
    ffprobe: str | None = None
    # Absolutiza antes de procurar o ffprobe vizinho: nome pelado
    # local ("ffmpeg" na pasta atual) não tem diretório p/ vizinhança
    # e, devolvido pelado, a execução releria o PATH.
    ffmpeg = _absolutizar(ffmpeg, win)
    if ffmpeg:
        if wasm:
            avisos.append(
                f"há um ffmpeg.wasm em {wasm} com prioridade no shell do "
                f"a-Shell, mas o Python usa o FFmpeg nativo em {ffmpeg}"
            )
        pasta_ffmpeg = os.path.dirname(ffmpeg)
        if pasta_ffmpeg:
            ffprobe, _ = _buscar_em_pasta(pasta_ffmpeg, "ffprobe", env=ambiente, windows=win, casa=casa)
        if not ffprobe:
            pasta_appdir = _pasta_appdir(ambiente, casa)
            if pasta_appdir:
                ffprobe, _ = _buscar_em_pasta(pasta_appdir, "ffprobe", env=ambiente, windows=win, casa=casa)
        if not ffprobe:
            ffprobe = _buscar_path("ffprobe", env=ambiente, windows=win, casa=casa)
        if not ffprobe:
            avisos.append("ffprobe não encontrado ao lado do ffmpeg nem no PATH (opcional)")
    return DescobertaFFmpeg(
        ffmpeg=ffmpeg,
        ffprobe=_absolutizar(ffprobe, win),
        origem=origem,
        avisos=tuple(avisos),
        motivo=motivo,
        wasm=wasm,
    )


# ---------------------------------------------------------------------------
# Sonda (versão/recursos) com cache
# ---------------------------------------------------------------------------

_CACHE_SONDA: dict[tuple[Any, ...], SondaFFmpeg] = {}
_TRAVA_CACHE = threading.Lock()

#: Executor injetável da sonda: recebe argv pronto e timeout (s) e
#: devolve objeto com ``returncode``/``stdout``/``stderr``.
ExecutorSonda = Callable[[list[str] | str, float], Any]


def limpar_cache_sonda() -> None:
    """Esquece as sondas cacheadas (ex.: após instalar outra build)."""
    with _TRAVA_CACHE:
        _CACHE_SONDA.clear()


def _caminho_taskkill(env: Mapping[str, str] | None = None) -> str:
    """``taskkill.exe`` do sistema, caminho absoluto (nunca pelo PATH/cwd).

    Procurar ``taskkill`` pelo nome no Windows pode selecionar um
    executável plantado na pasta de trabalho; o utilitário mora em
    ``%SystemRoot%\\System32``.
    """
    ambiente = os.environ if env is None else env
    raiz = ambiente.get("SystemRoot") or ambiente.get("windir") or r"C:\Windows"
    return os.path.join(raiz, "System32", "taskkill.exe")


def _encerrar_arvore(processo: subprocess.Popen[str], *, windows: bool) -> None:
    """Encerra o processo e os descendentes (batch não deixa órfão).

    No Windows, matar só o ``cmd.exe`` do lançador ``.bat``/``.cmd``
    deixa o ffmpeg filho segurando stdout/stderr e a captura espera
    além do prazo: ``taskkill /T`` (caminho absoluto do sistema)
    derruba a árvore; se ele falhar/for bloqueado, cai para matar
    pelo handle do ``Popen`` -- nunca propaga erro de limpeza. No
    POSIX o filho nasce em sessão nova e o grupo inteiro recebe
    SIGKILL, com o mesmo fallback pelo handle.
    """
    if windows:
        try:
            resultado = subprocess.run(
                [_caminho_taskkill(), "/PID", str(processo.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=10,
                check=False,
            )
            if resultado.returncode == 0:
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
        with contextlib.suppress(OSError):
            processo.kill()
        return
    try:
        os.killpg(os.getpgid(processo.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        with contextlib.suppress(OSError):
            processo.kill()


def _coletar_apos_encerrar(processo: subprocess.Popen[str]) -> tuple[str, str]:
    """Fecha a captura com teto: descendente teimoso não bloqueia."""
    try:
        return processo.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        for fluxo in (processo.stdout, processo.stderr):
            if fluxo is not None:
                with contextlib.suppress(OSError):
                    fluxo.close()
        with contextlib.suppress(subprocess.TimeoutExpired):
            processo.wait(timeout=5)
        return "", ""


def executar_ffmpeg(comando: list[str] | str, *, timeout: float) -> subprocess.CompletedProcess[str]:
    """Executa o argv pronto com teto de tempo de verdade.

    Como ``subprocess.run(capture_output=True, timeout=...)``, mas
    no estouro encerra a **árvore** de processos antes de fechar a
    captura -- com lançador batch no Windows, o ``subprocess.run``
    matava só o ``cmd.exe`` e esperava o ffmpeg filho até ele
    sair, furando o prazo. Levanta ``subprocess.TimeoutExpired``
    com a saída parcial, como o ``run``. ``Ctrl+C``
    (``KeyboardInterrupt``) também encerra a árvore antes de
    relançar: o filho em sessão/grupo próprio não recebe o sinal
    do terminal e ficaria rodando em segundo plano.
    """
    windows = sys.platform.startswith("win")
    opcoes: dict[str, Any] = {}
    if windows:
        opcoes["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    else:
        opcoes["start_new_session"] = True
    processo = subprocess.Popen(
        comando,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        **opcoes,
    )
    try:
        stdout, stderr = processo.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _encerrar_arvore(processo, windows=windows)
        stdout, stderr = _coletar_apos_encerrar(processo)
        raise subprocess.TimeoutExpired(comando, timeout, output=stdout, stderr=stderr) from None
    except BaseException:
        _encerrar_arvore(processo, windows=windows)
        _coletar_apos_encerrar(processo)
        raise
    return subprocess.CompletedProcess(comando, processo.returncode, stdout, stderr)


def _executar_padrao(comando: list[str] | str, timeout: float) -> Any:
    return executar_ffmpeg(comando, timeout=timeout)


def _versao_de(saida: str) -> tuple[str | None, tuple[int, ...]]:
    achado = _RE_VERSAO.search(saida)
    if not achado:
        return None, ()
    token = achado.group(1)
    numerico = re.match(r"n?(\d+(?:\.\d+)*)", token)
    tupla = tuple(int(parte) for parte in numerico.group(1).split(".")) if numerico else ()
    return token, tupla


def _chave_cache(descoberta: DescobertaFFmpeg, executor: ExecutorSonda | None) -> tuple[Any, ...]:
    assert descoberta.ffmpeg is not None
    try:
        stat = os.stat(descoberta.ffmpeg)
        identidade: tuple[Any, ...] = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        identidade = (0, 0)
    return (
        os.path.abspath(descoberta.ffmpeg),
        *identidade,
        descoberta.ffprobe or "",
        id(executor) if executor is not None else 0,
    )


def sondar_ffmpeg(
    alvo: str | PathLike[str] | DescobertaFFmpeg | None = None,
    *,
    ffmpeg_location: str | PathLike[str] | None = None,
    timeout: float = 10.0,
    env: Mapping[str, str] | None = None,
    windows: bool | None = None,
    casa: str | None = None,
    executor: ExecutorSonda | None = None,
    usar_cache: bool = True,
) -> SondaFFmpeg:
    """Sonda versão/encoders/filtros do FFmpeg, com cache por arquivo.

    ``alvo`` pode ser uma :class:`DescobertaFFmpeg`, um caminho
    (pasta/arquivo, como ``ffmpeg_location``) ou ``None`` para
    descobrir. ``timeout`` é o orçamento total da sonda (os comandos
    dividem o restante). Nunca levanta: falha volta em
    ``motivo``/``avisos`` com o log já resumido com teto.
    """
    ambiente: Mapping[str, str] = os.environ if env is None else env
    win = eh_windows() if windows is None else windows
    if isinstance(alvo, DescobertaFFmpeg):
        descoberta = alvo
    elif alvo is not None:
        descoberta = descobrir_ffmpeg(alvo, env=ambiente, windows=win, casa=casa)
    else:
        descoberta = descobrir_ffmpeg(ffmpeg_location, env=ambiente, windows=win, casa=casa)
    if not descoberta.ffmpeg:
        return SondaFFmpeg(avisos=descoberta.avisos, motivo=descoberta.motivo)
    if timeout <= 0:
        return SondaFFmpeg(
            caminho=descoberta.ffmpeg,
            ffprobe=descoberta.ffprobe,
            avisos=descoberta.avisos,
            motivo="o limite de tempo da sonda precisa ser maior que zero",
        )

    chave = _chave_cache(descoberta, executor)
    if usar_cache:
        with _TRAVA_CACHE:
            cacheada = _CACHE_SONDA.get(chave)
        if cacheada is not None:
            return cacheada

    executar = executor or _executar_padrao
    prazo = time.monotonic() + timeout
    avisos = list(descoberta.avisos)
    completa = [True]  # só sonda sem falha entra no cache

    def rodar(executavel: str, argumentos: list[str]) -> tuple[Any | None, str]:
        restante = prazo - time.monotonic()
        if restante <= 0:
            completa[0] = False
            return None, f"sonda do FFmpeg excedeu o limite de {timeout:g} s"
        comando = argv_ffmpeg(executavel, argumentos, windows=win, env=ambiente)
        try:
            resultado = executar(comando, restante)
        except subprocess.TimeoutExpired:
            completa[0] = False
            return None, f"sonda do FFmpeg excedeu o limite de {timeout:g} s"
        except (OSError, ValueError) as exc:
            completa[0] = False
            return None, f"não foi possível executar {executavel}: {exc}"
        saida = f"{getattr(resultado, 'stdout', '') or ''}\n{getattr(resultado, 'stderr', '') or ''}"
        if resultado.returncode != 0:
            completa[0] = False
            detalhe = resumir_log_ffmpeg(saida, max_linhas=5, max_caracteres=500).strip()
            motivo = f"{executavel} {' '.join(argumentos)} terminou com código {resultado.returncode}"
            return None, f"{motivo}: {detalhe}" if detalhe else motivo
        return resultado, saida

    resultado_versao, saida_versao = rodar(descoberta.ffmpeg, ["-hide_banner", "-version"])
    if resultado_versao is None:
        sonda = SondaFFmpeg(
            caminho=descoberta.ffmpeg,
            ffprobe=descoberta.ffprobe,
            avisos=tuple(avisos),
            motivo=saida_versao,
        )
    else:
        versao, tupla = _versao_de(saida_versao)
        if versao is None:
            avisos.append("não reconheci a versão na saída do ffmpeg -version")
        encoders: frozenset[str] = frozenset()
        resultado_enc, saida_enc = rodar(descoberta.ffmpeg, ["-hide_banner", "-encoders"])
        if resultado_enc is None:
            avisos.append(saida_enc)
        else:
            encoders = frozenset(_RE_ENCODER.findall(saida_enc))
        filtros: frozenset[str] = frozenset()
        resultado_filtros, saida_filtros = rodar(descoberta.ffmpeg, ["-hide_banner", "-filters"])
        if resultado_filtros is None:
            avisos.append(saida_filtros)
        else:
            filtros = frozenset(_RE_FILTRO.findall(saida_filtros))
        versao_ffprobe: str | None = None
        if descoberta.ffprobe:
            resultado_probe, saida_probe = rodar(descoberta.ffprobe, ["-hide_banner", "-version"])
            if resultado_probe is None:
                avisos.append(saida_probe)
            else:
                versao_ffprobe, _ = _versao_de(saida_probe)
        sonda = SondaFFmpeg(
            caminho=descoberta.ffmpeg,
            ffprobe=descoberta.ffprobe,
            versao=versao,
            versao_tupla=tupla,
            versao_ffprobe=versao_ffprobe,
            encoders=encoders,
            filtros=filtros,
            avisos=tuple(avisos),
        )
    if usar_cache and completa[0]:
        # Falha/timeout não congela no cache: chamada seguinte com
        # prazo maior (ou build consertada) sonda de novo.
        with _TRAVA_CACHE:
            _CACHE_SONDA[chave] = sonda
    return sonda
