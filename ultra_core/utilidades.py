"""Utilidades puras compartilhadas: limitador, trava e largura de texto.

As três primitivas que os dois programas precisam e que antes cada um
resolvia do seu jeito (o qobuz com a ponte ``auxiliares/utilidades.py``
esperando esta fatia do núcleo):

- **limitador assíncrono** (``aiolimiter``): balde de fichas para não
  martelar API com limite de taxa -- o uso real no núcleo é o
  MusicBrainz (1 req/s), e os programas usam o mesmo para as APIs
  deles;
- **trava de arquivo entre processos** (``filelock``): o uso real no
  núcleo é o ``.report.json`` por pasta
  (``ultra_core.auxiliares.relatorio``), e os programas usam a mesma
  para caches/filas gravados por mais de um processo;
- **largura de texto em células** (``wcwidth``): a medida que painéis,
  árvore de downloads e resumo (``ultra_core.ui.texto``) usam para não
  desalinhar caixa com emoji/CJK.

Os três pacotes são Python puro (instalam no a-Shell sem compilar --
a documentação do a-Shell, holzschu/a-shell, só permite pacote puro
via ``pip``) e viraram dependência declarada do núcleo. Mesmo assim
cada primitiva degrada para uma reserva só com a biblioteca padrão
quando o pacote não está instalado ou não importa (instalação
``--no-deps``, aparelho antigo): o programa continua funcionando, sem
traceback, e a reserva é equivalente no contrato -- não é um caminho
morto, é o que segura o a-Shell enquanto ele não atualiza.

Nada pesado é importado na importação deste módulo além das sondagens
preguiçosas e cacheadas dos três pacotes.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import functools
import importlib
import inspect
import logging
import os
import re
import threading
import time
import unicodedata
from collections.abc import Iterator
from types import TracebackType
from typing import Any

from ultra_core.demora import vigia_padrao, vigiar

logger = logging.getLogger(__name__)

__all__ = [
    "AsyncLimiter",
    "FileLock",
    "LimitadorAssincrono",
    "TravaArquivo",
    "criar_limitador",
    "criar_trava",
    "largura_caractere",
    "largura_celulas",
    "largura_texto",
    "origem_largura",
    "origem_limitador",
    "origem_trava",
    "trava_de_arquivo",
    "wcswidth",
]

# Sondagem cacheada: None = ainda não sondou; False = sondou e não há.
_sondado: dict[str, Any] = {}

_ESCAPES_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")


def _pacote(nome: str) -> Any:
    """Módulo avulso instalado (aiolimiter/filelock/wcwidth), ou None."""
    if nome not in _sondado:
        try:
            _sondado[nome] = importlib.import_module(nome)
        except Exception:
            _sondado[nome] = False
    return _sondado[nome] or None


# ---------------------------------------------------------------------------
# Limitador assíncrono (aiolimiter)
# ---------------------------------------------------------------------------


class LimitadorAssincrono:
    """Reserva local do ``AsyncLimiter`` do aiolimiter (balde de fichas).

    Mesma assinatura e mesmo uso: ``LimitadorAssincrono(taxa, periodo)``
    como gerenciador de contexto assíncrono -- entrar espera uma ficha,
    as fichas voltam na taxa ``taxa/periodo`` por segundo e a rajada
    inicial é de ``taxa`` fichas, como no aiolimiter.
    """

    def __init__(self, taxa: float, periodo: float = 1.0) -> None:
        self.taxa = max(1.0, float(taxa))
        self.periodo = max(0.1, float(periodo))
        self._fichas = self.taxa
        self._ultimo = time.monotonic()
        self._trava: asyncio.Lock | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _trava_do_loop(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._trava is None or self._loop is not loop:
            self._trava = asyncio.Lock()
            self._loop = loop
        return self._trava

    async def acquire(self) -> None:
        """Espera uma ficha (equivalente a entrar no contexto)."""
        async with self._trava_do_loop():
            agora = time.monotonic()
            reposicao = (agora - self._ultimo) * (self.taxa / self.periodo)
            self._fichas = min(self.taxa, self._fichas + reposicao)
            self._ultimo = agora
            if self._fichas >= 1.0:
                self._fichas -= 1.0
                espera = 0.0
            else:
                espera = (1.0 - self._fichas) * (self.periodo / self.taxa)
                # A ficha já fica reservada: quem chega depois espera a
                # vez atrás desta, sem furar a fila.
                self._fichas = 0.0
                self._ultimo = agora + espera
        if espera > 0:
            async with vigia_padrao().vigiar_async(
                "aguardando vaga", motivo="aguardando_vaga", espera_conhecida=espera
            ):
                await vigia_padrao().dormir_async(espera)

    async def __aenter__(self) -> LimitadorAssincrono:
        await self.acquire()
        return self

    async def __aexit__(
        self,
        _tipo: type[BaseException] | None,
        _valor: BaseException | None,
        _rastro: TracebackType | None,
    ) -> None:
        return None


def origem_limitador() -> str:
    """De onde vem o limitador: ``aiolimiter`` ou ``local`` (reserva)."""
    pacote = _pacote("aiolimiter")
    if pacote is not None and getattr(pacote, "AsyncLimiter", None) is not None:
        return "aiolimiter"
    return "local"


def criar_limitador(taxa: float, periodo: float = 1.0) -> Any:
    """Limitador assíncrono (aiolimiter quando instalado, senão reserva)."""
    pacote = _pacote("aiolimiter")
    if pacote is not None and getattr(pacote, "AsyncLimiter", None) is not None:
        return pacote.AsyncLimiter(max(1.0, float(taxa)), max(0.1, float(periodo)))
    return LimitadorAssincrono(taxa, periodo)


# O nome que a ponte do qobuz procura primeiro no núcleo. É a classe do
# aiolimiter quando ele existe; sem ele, a reserva equivalente.
_pacote_aiolimiter = _pacote("aiolimiter")
AsyncLimiter: Any = (
    _pacote_aiolimiter.AsyncLimiter
    if _pacote_aiolimiter is not None and getattr(_pacote_aiolimiter, "AsyncLimiter", None) is not None
    else LimitadorAssincrono
)


# ---------------------------------------------------------------------------
# Trava de arquivo entre processos (filelock)
# ---------------------------------------------------------------------------

# Travas só de thread, para a degradação quando nem filelock nem o
# flock/msvcrt do sistema estão disponíveis (sistema de arquivos sem
# trava, pasta somente leitura): dentro do processo a exclusão vale;
# entre processos, avisa no log em vez de derrubar o programa.
_travas_thread: dict[str, threading.Lock] = {}
_travas_thread_guard = threading.Lock()


def _trava_thread(caminho: str) -> threading.Lock:
    with _travas_thread_guard:
        trava = _travas_thread.get(caminho)
        if trava is None:
            trava = threading.Lock()
            _travas_thread[caminho] = trava
        return trava


class TravaArquivo:
    """Trava exclusiva entre processos sobre um arquivo ``.lock``.

    O caminho é literal: quem chama decide o arquivo da trava (a forma
    curta ``trava_de_arquivo(alvo)`` acrescenta o ``.lock`` ao lado do
    alvo -- a trava nunca mora no arquivo de dados, que o filelock
    abriria/truncaria). ``timeout`` em segundos: negativo espera para
    sempre, ``0`` tenta uma vez só e o estouro levanta
    ``TimeoutError`` em qualquer origem (a exceção própria do filelock
    não é ``OSError`` e não vaza para quem chama).

    Lock órfão não trava ninguém: o arquivo ``.lock`` pode ficar no
    disco para sempre (processo morto, queda de energia) que a trava
    do sistema operacional morre com o processo -- o próximo adquire
    normalmente, sem apagar arquivo nem heurística de idade. Por isso
    o arquivo também não é apagado ao liberar: apagar criaria a
    corrida clássica de dois processos travando arquivos diferentes
    com o mesmo nome.

    Degradação: sem o pacote ``filelock`` usa ``fcntl.flock`` (POSIX)
    ou ``msvcrt.locking`` (Windows) direto; se nem isso o sistema de
    arquivos aceitar, cai para trava de thread do próprio processo,
    com aviso no log -- nunca traceback para quem só queria gravar.
    """

    def __init__(self, caminho: str | os.PathLike[str], timeout: float = -1.0) -> None:
        self.caminho = os.fspath(caminho)
        self.timeout = float(timeout)
        self._filelock: Any = None
        self._arquivo: Any = None
        self._thread: threading.Lock | None = None

    @property
    def is_locked(self) -> bool:
        """Se esta instância está segurando a trava agora."""
        if self._filelock is not None:
            return bool(self._filelock.is_locked)
        return self._arquivo is not None or self._thread is not None

    def acquire(self, timeout: float | None = None) -> TravaArquivo:
        """Adquire a trava (esperando até ``timeout``, se dado)."""
        if self.is_locked:
            return self
        espera = self.timeout if timeout is None else float(timeout)
        pacote = _pacote("filelock")
        with vigiar("aguardando trava", motivo="trava"):
            if pacote is not None and getattr(pacote, "FileLock", None) is not None:
                return self._adquirir_filelock(pacote, espera)
            return self._adquirir_local(espera)

    def _adquirir_filelock(self, pacote: Any, espera: float) -> TravaArquivo:
        pasta = os.path.dirname(os.path.abspath(self.caminho))
        try:
            os.makedirs(pasta, exist_ok=True)
        except OSError as exc:
            return self._degradar(espera, exc)
        opcoes: dict[str, Any] = {}
        parametros = inspect.signature(pacote.FileLock.__init__).parameters
        # thread_local=False: quem adquire numa thread de executor pode
        # liberar em outra (é o caso do relatório por pasta).
        if "thread_local" in parametros:
            opcoes["thread_local"] = False
        # Sem apagar o .lock ao liberar (corrida do órfão, ver docstring)
        # e sem trava "mole" por existência de arquivo, que um órfão
        # bloquearia para sempre: sem trava do SO, degrada com aviso.
        if "preserve_lock_file" in parametros:
            opcoes["preserve_lock_file"] = True
        if "fallback_to_soft" in parametros:
            opcoes["fallback_to_soft"] = False
        limite = None if espera < 0 else time.monotonic() + espera
        while True:
            trava = pacote.FileLock(self.caminho, timeout=espera, **opcoes)
            try:
                trava.acquire(timeout=espera)
                break
            except Exception as exc:
                if exc.__class__.__name__ == "Timeout":
                    raise TimeoutError(f"trava de arquivo ocupada: {self.caminho}") from exc
                if isinstance(exc, OSError) and exc.errno in (
                    errno.EAGAIN,
                    errno.EACCES,
                    errno.EDEADLK,
                    errno.EPERM,
                ):
                    # Contenção: no Windows o filelock pode entregar
                    # PermissionError em vez da exceção Timeout dele
                    # quando outro processo (ou outra instância)
                    # segura a trava. Isso não é indisponibilidade --
                    # degradar aqui quebraria a exclusão. Espera até
                    # o timeout, como a reserva local faz.
                    if limite is not None and time.monotonic() >= limite:
                        raise TimeoutError(f"trava de arquivo ocupada: {self.caminho}") from exc
                    time.sleep(0.05)
                    continue
                if isinstance(exc, OSError):
                    return self._degradar(espera, exc)
                raise
        self._filelock = trava
        return self

    def _adquirir_local(self, espera: float) -> TravaArquivo:
        """Reserva sem filelock: flock/msvcrt direto, com timeout."""
        pasta = os.path.dirname(os.path.abspath(self.caminho))
        try:
            os.makedirs(pasta, exist_ok=True)
            arquivo = open(self.caminho, "a+b")  # noqa: SIM115 - fecha no release
        except OSError as exc:
            return self._degradar(espera, exc)
        limite = None if espera < 0 else time.monotonic() + espera
        try:
            while True:
                try:
                    self._travar_sistema(arquivo)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EDEADLK):
                        arquivo.close()
                        return self._degradar(espera, exc)
                    if limite is not None and time.monotonic() >= limite:
                        raise TimeoutError(f"trava de arquivo ocupada: {self.caminho}") from None
                    time.sleep(0.05)
        except BaseException:
            arquivo.close()
            raise
        self._arquivo = arquivo
        return self

    @staticmethod
    def _travar_sistema(arquivo: Any) -> None:
        if os.name == "nt":
            msvcrt: Any = importlib.import_module("msvcrt")

            arquivo.seek(0, os.SEEK_END)
            if arquivo.tell() == 0:
                arquivo.write(b"\0")
                arquivo.flush()
            arquivo.seek(0)
            msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(arquivo.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _degradar(self, espera: float, causa: OSError) -> TravaArquivo:
        """Sem trava entre processos: exclusão só dentro do processo."""
        logger.warning(
            "Trava entre processos indisponível em %s (%s); usando trava local do processo.",
            self.caminho,
            causa,
        )
        trava = _trava_thread(os.path.abspath(self.caminho))
        if espera < 0:
            trava.acquire()
        elif not trava.acquire(timeout=espera):
            raise TimeoutError(f"trava de arquivo ocupada: {self.caminho}") from causa
        self._thread = trava
        return self

    def release(self) -> None:
        """Libera a trava (sem efeito se não estiver segurando)."""
        trava, self._filelock = self._filelock, None
        if trava is not None:
            with contextlib.suppress(Exception):
                trava.release()
        arquivo, self._arquivo = self._arquivo, None
        if arquivo is not None:
            try:
                if os.name == "nt":
                    msvcrt: Any = importlib.import_module("msvcrt")

                    arquivo.seek(0)
                    with contextlib.suppress(OSError):
                        msvcrt.locking(arquivo.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    with contextlib.suppress(OSError):
                        fcntl.flock(arquivo.fileno(), fcntl.LOCK_UN)
            finally:
                arquivo.close()
        thread, self._thread = self._thread, None
        if thread is not None:
            with contextlib.suppress(RuntimeError):
                thread.release()

    def __enter__(self) -> TravaArquivo:
        return self.acquire()

    def __exit__(
        self,
        _tipo: type[BaseException] | None,
        _valor: BaseException | None,
        _rastro: TracebackType | None,
    ) -> None:
        self.release()


# O nome que a ponte do qobuz procura primeiro no núcleo: mesma classe,
# caminho literal e TimeoutError no estouro, com ou sem o pacote.
FileLock = TravaArquivo


def origem_trava() -> str:
    """De onde vem a trava: ``filelock`` ou ``local`` (reserva)."""
    pacote = _pacote("filelock")
    if pacote is not None and getattr(pacote, "FileLock", None) is not None:
        return "filelock"
    return "local"


def criar_trava(caminho: str, timeout: float = -1.0) -> TravaArquivo:
    """Trava sobre ``<caminho>.lock`` (acrescenta o sufixo se faltar)."""
    caminho_trava = caminho if caminho.endswith(".lock") else caminho + ".lock"
    return TravaArquivo(caminho_trava, timeout=timeout)


@contextlib.contextmanager
def trava_de_arquivo(caminho: str, timeout: float = -1.0) -> Iterator[None]:
    """``with trava_de_arquivo(caminho):`` -- forma curta de ``criar_trava``."""
    with criar_trava(caminho, timeout=timeout):
        yield


# ---------------------------------------------------------------------------
# Largura de texto no terminal (wcwidth)
# ---------------------------------------------------------------------------


def origem_largura() -> str:
    """De onde vem a largura: ``wcwidth`` ou ``local`` (reserva)."""
    pacote = _pacote("wcwidth")
    if pacote is not None and getattr(pacote, "wcwidth", None) is not None:
        return "wcwidth"
    return "local"


@functools.lru_cache(maxsize=4096)
def largura_caractere(char: str) -> int:
    """Células de um caractere no terminal (0, 1 ou 2).

    A base é o ``wcwidth`` quando instalado; sem ele, ``unicodedata``.
    Duas regras do desenho aprovado mandam por cima dos dois, para a
    tela não mudar debaixo dos pés ao trocar a fonte da medida:
    combinantes/ZWJ/variation selector valem 0 e os símbolos que os
    painéis/árvore/resumo usam (✔ ✖ ♪ e pictogramas) valem 2, mesmo
    onde o wcwidth conta 1 -- é a largura que as caixas sempre tiveram.
    Caractere de controle (wcwidth devolve -1) conta 1, como sempre.
    """
    if unicodedata.combining(char) or char in "\u200d\ufe0f":
        return 0
    codigo = ord(char)
    if (
        0x1F300 <= codigo <= 0x1FAFF  # emoticons, pictogramas, símbolos
        or 0x2600 <= codigo <= 0x27BF  # símbolos diversos e dingbats (✔ ✖ ♪)
        or codigo in (0x2B50, 0x2B55)
    ):
        return 2
    pacote = _pacote("wcwidth")
    if pacote is not None and getattr(pacote, "wcwidth", None) is not None:
        largura = int(pacote.wcwidth(char))
        return largura if largura >= 0 else 1
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def largura_celulas(texto: Any) -> int:
    """Largura visível em células, ignorando sequências ANSI/OSC 8.

    Sequência conta como o terminal exibe: ``❤️``/``⬇️`` (base +
    VS16) valem 2 células, sequência ZWJ vale um pictograma (2) e
    combinante vale 0 -- contar caractere a caractere quebrava a
    linha no terminal e a limpeza da viva deixava resíduo.
    """
    texto = str(texto)
    if "\x1b" not in texto and texto.isascii():
        return len(texto)
    limpo = _ESCAPES_ANSI.sub("", texto)
    total = 0
    indice = 0
    while indice < len(limpo):
        caractere = limpo[indice]
        if caractere == "\u200d":
            # ZWJ cola o próximo pictograma no anterior: a sequência
            # inteira segue valendo as 2 células já contadas.
            indice += 2
            while indice < len(limpo) and (
                unicodedata.combining(limpo[indice]) or limpo[indice] in "\ufe0e\ufe0f"
            ):
                indice += 1
            continue
        largura = largura_caractere(caractere)
        indice += 1
        while indice < len(limpo) and (
            unicodedata.combining(limpo[indice]) or limpo[indice] in "\ufe0e\ufe0f"
        ):
            if limpo[indice] == "\ufe0f" and largura == 1:
                largura = 2  # apresentação emoji promove a 2 células
            indice += 1
        total += largura
    return total


# Apelidos que a ponte do qobuz e quem vem do wcwidth procuram.
largura_texto = largura_celulas
wcswidth = largura_celulas
