"""Pool de workers fixos com backpressure sobre fila limitada interna.

Desenho (o mesmo para os dois programas ultra):

- ``workers`` consumidores fixos são criados uma vez e consomem uma
  fila limitada interna (``collections.deque`` + futures de espera,
  capacidade ``queue_size``); o produtor só avança quando há espaço
  na fila (backpressure). A fila é própria, e não ``asyncio.Queue``,
  porque o caminho quente medido (benchmarks/bench_assincrono.py)
  pagava por item a coroutine e as checagens de ``put``/``get``/
  ``task_done`` da fila genérica -- ninguém aqui usa ``join()``. O
  comportamento observável é o mesmo: produtor bloqueia com a fila
  cheia, consumidor bloqueia com a fila vazia, ordem FIFO e os
  pontos em que cancelamento é entregue não mudam (esperar vaga/item
  é o único ``await`` do transporte; com vaga/item disponível nada
  suspende, igual ao ``put``/``get`` sem bloqueio). Nunca se cria
  uma task/coroutine por item: entra a lista (ou qualquer iterável)
  de itens + a função
  ``worker``, e o pool chama ``worker(indice, item)`` sob demanda.
  Um lote de 10 mil faixas não materializa 10 mil coroutines nem
  10 mil resultados pendentes de uma vez -- em voo há no máximo
  ``workers`` itens em execução, ``queue_size`` na fila e 1 na mão do
  produtor (o próximo a enfileirar, já puxado do iterável).
- ``queue_size=None`` vira ``workers * 2``.
- O resultado volta na ordem original dos itens, mesmo com tempos de
  execução variados: cada resultado é guardado pelo índice.
- Exceção comum de um item (``Exception`` levantada pelo ``worker``)
  vira o próprio item do resultado, sem cancelar o lote: quem chama
  decide o que fazer com cada falha.

Contrato de erro fatal e cancelamento (0.9.1):

- É **fatal** -- encerra o lote inteiro e propaga como ele mesmo, sem
  virar resultado, sem ``ExceptionGroup`` e sem ``KeyError`` -- tudo
  que não é ``Exception`` comum de item: ``KeyboardInterrupt`` (o
  Ctrl+C que cai dentro de um worker ou do iterável),
  ``SystemExit``, qualquer outro ``BaseException``, erro do iterável
  produtor e ``CancelledError`` espontâneo ou de autocancelamento do
  worker/produtor (``task.cancel()`` na própria task sem recuperação).
  Uma ``Exception`` de item também é fatal quando o predicado
  opcional ``is_fatal(excecao)`` devolve verdadeiro para ela; sem
  predicado, nenhuma ``Exception`` de item é fatal. Se o predicado
  levantar, a exceção dele é a fatal.
- O **primeiro** erro fatal manda: ao registrá-lo, o pool para de
  puxar itens novos do iterável, não começa item que ainda estava na
  fila, cancela produtor e consumidores em voo **uma única vez cada**
  e aguarda a limpeza assíncrona deles terminar antes de propagar.
  Erros fatais seguintes, durante a limpeza, não substituem o
  primeiro. Resultado parcial nunca é devolvido como lote inteiro.
- **Cancelamento externo** (quem chamou é cancelado, inclusive o
  Ctrl+C que o ``asyncio.run`` traduz em cancelamento da task
  principal) propaga como ``CancelledError`` depois da mesma limpeza
  -- e não se perde se chegar durante a limpeza de um erro fatal:
  nesse caso o cancelamento externo é o que propaga. Cancelamentos
  repetidos durante a limpeza **não** são repassados aos workers:
  a limpeza assíncrona de cada um (``await`` em ``finally``/``except
  CancelledError``) completa uma vez, sem segundo cancelamento
  interrompendo no meio. Em troca, a propagação espera a limpeza
  terminar: worker que ignora o cancelamento para sempre (ou bloqueia
  de forma síncrona) segura o lote -- o pool não abandona task órfã
  nem mata task à força. Quem grava arquivo deve tratar
  ``CancelledError`` sem concluir a gravação e relançá-lo; engolir o
  cancelamento e devolver valor não salva o lote (o resultado é
  descartado) e ``asyncio.shield`` em volta da gravação a deixaria
  rodando por fora do pool.
- ``KeyboardInterrupt``/``SystemExit`` que caem em quem chamou
  enquanto o pool limpa também só propagam depois da limpeza, como
  eles mesmos -- nunca como ``CancelledError`` genérico. O Ctrl+C do
  terminal sob ``asyncio.run`` chega a quem chamou como
  ``CancelledError`` (é assim que o runner cancela a task principal)
  e vira ``KeyboardInterrupt`` no topo do runner: quem chama não deve
  capturar esse ``CancelledError`` como falha comum, e sim relançá-lo.
  ``KeyboardInterrupt``/``SystemExit`` fatais são relançados na task
  que chamou o pool; se ela for uma task filha, o próprio asyncio
  relança essas exceções no loop ao encerrar a filha (semântica da
  biblioteca padrão), então quem quer capturá-las roda o pool na task
  principal.
- Ao encerrar antes de esgotar o iterável, o pool fecha o iterador
  (``close()``, se houver) uma vez, sem puxar item novo; erro dessa
  limpeza síncrona é secundário e não substitui o erro do lote.

Compatibilidade: só biblioteca padrão. Python 3.11+ (inclui o a-Shell,
3.13) orquestra produtor/consumidores com ``asyncio.TaskGroup``;
Python 3.10, que não tem ``TaskGroup``, cai para a orquestração manual
(tasks + ``gather``). O contrato acima é o mesmo nos dois caminhos
porque nenhum erro de filho é entregue ao orquestrador: produtor e
consumidores registram o primeiro erro fatal num estado compartilhado,
cancelam os irmãos uma vez e retornam; quem relança o erro original é
``run_pool``, depois de todos encerrarem. Isso evita os desvios do
``TaskGroup`` cru (engolir ``CancelledError`` espontâneo, transformar
autocancelamento em resultado faltante, derrubar a task principal com
``KeyboardInterrupt`` de filho e deixar órfãs) e os do caminho manual
cru (``asyncio.wait(FIRST_EXCEPTION)`` não acordar com task cancelada
e travar com a fila cheia esperando sentinela de consumidor morto).
A supervisão roda numa task própria sob ``asyncio.shield`` para o
cancelamento externo não interromper a limpeza nem ser repassado aos
workers uma segunda vez.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Sized
from typing import Any, TypeVar, cast

__all__ = ["run_pool"]

T = TypeVar("T")
R = TypeVar("R")

# Sentinela de parada: um por worker, enfileirado após o último item.
_PARAR = object()

# asyncio.TaskGroup existe do Python 3.11 em diante. getattr (em vez de
# acesso direto) mantém o módulo importável e tipável no 3.10, onde o
# atributo não existe; None seleciona o caminho manual. Os testes
# forçam o fallback trocando este nome por None.
_TaskGroup: Any = getattr(asyncio, "TaskGroup", None)

# Task.cancelling/uncancel existem do Python 3.11 em diante; resolver
# uma vez na importação evita getattr por item no caminho quente.
_TEM_CANCELLING = hasattr(asyncio.Task, "cancelling")


def _desfazer_cancelamento(tarefa: asyncio.Task | None) -> None:
    """Desfaz um cancelamento já entregue à task (``Task.uncancel``).

    Só existe do Python 3.11 em diante; no 3.10 a task que se
    autocancelou simplesmente termina cancelada, o que o supervisor
    também detecta. Usado quando o filho registra o próprio
    autocancelamento como erro fatal e retorna de forma controlada,
    para a task não ficar marcada como cancelada por fora.
    """
    metodo = getattr(tarefa, "uncancel", None)
    if metodo is not None:
        metodo()


def _autocancelamento_pendente(tarefa: asyncio.Task | None = None) -> bool:
    """A task pediu o próprio cancelamento e ele não caiu ainda.

    Acontece quando o worker/iterável chama ``task.cancel()`` na
    própria task e retorna sem aguardar nada: a espera por vaga/item
    com espaço/item disponível não suspende, então sem esta checagem
    o pool começaria o próximo item antes de o ``CancelledError``
    ser entregue. ``Task.cancelling`` é 3.11+; no 3.10 o sinal
    equivalente é o atributo privado ``_must_cancel``. Quem chama no
    caminho quente passa a própria task (capturada uma vez), sem
    pagar ``current_task()`` + ``getattr`` por item.
    """
    if tarefa is None:
        tarefa = asyncio.current_task()
        if tarefa is None:
            return False
    if _TEM_CANCELLING:
        return bool(tarefa.cancelling())  # type: ignore[attr-defined]
    return bool(getattr(tarefa, "_must_cancel", False))


async def run_pool(
    items: Iterable[T],
    worker: Callable[[int, T], Awaitable[R]],
    *,
    workers: int = 8,
    queue_size: int | None = None,
    is_fatal: Callable[[BaseException], bool] | None = None,
) -> list[R | Exception]:
    """Executa ``worker(indice, item)`` com ``workers`` consumidores fixos.

    ``items`` pode ser qualquer iterável (lista, gerador...): o produtor
    puxa um item por vez e bloqueia esperando vaga quando a fila
    enche, então um gerador preguiçoso também sofre backpressure.
    ``queue_size=None`` usa ``workers * 2``.

    Devolve a lista de resultados na ordem original; a posição de um
    item que falhou com ``Exception`` comum traz a exceção levantada
    pelo ``worker`` (o lote não é cancelado por falha de item).
    ``is_fatal(excecao)`` opcional marca quais ``Exception`` de item
    são fatais para o lote (ex.: disco cheio, autenticação expirada):
    a primeira fatal para de puxar/começar itens, cancela os em voo
    uma vez, aguarda a limpeza e propaga como ela mesma.
    ``KeyboardInterrupt``, ``SystemExit``, outro ``BaseException``,
    erro do iterável e ``CancelledError`` espontâneo/autocancelamento
    são sempre fatais, com ou sem predicado. Cancelamento externo
    propaga como ``CancelledError`` após a limpeza, mesmo se chegar
    durante a limpeza de um erro fatal; cancelamentos repetidos não
    interrompem a limpeza assíncrona dos workers (ver o docstring do
    módulo para o contrato completo).
    """
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ValueError(f"workers deve ser um inteiro >= 1, recebido: {workers!r}")
    if queue_size is not None and (
        isinstance(queue_size, bool) or not isinstance(queue_size, int) or queue_size < 1
    ):
        raise ValueError(
            f"queue_size deve ser None ou um inteiro >= 1, recebido: {queue_size!r}"
        )
    if is_fatal is not None and not callable(is_fatal):
        raise TypeError(f"is_fatal deve ser None ou chamável, recebido: {is_fatal!r}")
    tamanho_fila = workers * 2 if queue_size is None else queue_size

    # Lote de tamanho conhecido (list/tuple/range exatos, sem subclasse
    # com __iter__ próprio): vazio volta sem criar task nenhuma, e
    # consumidores além do número de itens nunca receberiam trabalho,
    # então não são criados. Para qualquer outro iterável (gerador
    # preguiçoso inclusive) o desenho é o cheio, como sempre.
    conhecido = len(cast(Sized, items)) if type(items) in (list, tuple, range) else None
    if conhecido == 0:
        return []
    consumidores = workers if conhecido is None else min(workers, conhecido)

    # Fila limitada interna: deque de entradas + futures de espera.
    # Só o produtor espera vaga (uma future por vez) e só consumidores
    # esperam item (uma future por consumidor esperando). Quem acorda
    # um esperante pula futures já canceladas: consumidor cancelado
    # esperando item não consome o despertar do próximo, e o item
    # continua na fila para quem estiver vivo. Consumidor que acorda
    # e não acha item (um irmão pegou antes) volta a esperar.
    entradas: deque = deque()
    esperando_item: deque = deque()
    esperando_vaga: asyncio.Future | None = None
    criar_future = asyncio.get_running_loop().create_future
    resultados: dict[int, R | Exception] = {}
    filhas: list[asyncio.Task] = []
    canceladas_pelo_pool: set[int] = set()
    # Estado compartilhado do encerramento: `encerrando` fecha a porta
    # para item novo (puxar do iterável ou começar da fila) no instante
    # em que o primeiro erro fatal/cancelamento externo é registrado,
    # antes de qualquer await -- é o que impede gravação nova começar
    # enquanto o cancelamento dos irmãos ainda está a caminho.
    encerrando = False
    erro_fatal: BaseException | None = None
    total = 0

    def encerrar(exceto: asyncio.Task | None = None) -> None:
        """Fecha o lote e cancela cada filha uma única vez.

        Cancelar uma segunda vez interromperia a limpeza assíncrona de
        quem já está encerrando, então cada task entra no conjunto e
        nunca é cancelada de novo pelo pool, chegue quantos
        cancelamentos externos chegarem durante a limpeza.
        """
        nonlocal encerrando
        encerrando = True
        for tarefa in filhas:
            if tarefa is exceto or tarefa.done() or id(tarefa) in canceladas_pelo_pool:
                continue
            canceladas_pelo_pool.add(id(tarefa))
            tarefa.cancel()

    def registrar_fatal(erro: BaseException) -> None:
        """Registra o primeiro erro fatal e encerra o lote (síncrono)."""
        nonlocal erro_fatal
        if erro_fatal is None:
            erro_fatal = erro
        encerrar(exceto=asyncio.current_task())

    def excecao_eh_fatal(erro: BaseException) -> bool:
        if not isinstance(erro, Exception):
            return True
        if is_fatal is None:
            return False
        # Se o predicado levantar, a exceção dele sobe daqui e vira a
        # fatal do lote: predicado quebrado não pode virar falha de
        # item silenciosa nem travar o encerramento.
        return bool(is_fatal(erro))

    def acordar_consumidor() -> None:
        while esperando_item:
            espera = esperando_item.popleft()
            if not espera.done():
                espera.set_result(None)
                return

    async def produtor() -> None:
        nonlocal esperando_vaga, total
        minha_tarefa = asyncio.current_task()
        iterador = iter(items)
        esgotado = False
        indice = 0
        try:
            while not encerrando:
                if _autocancelamento_pendente(minha_tarefa):
                    raise asyncio.CancelledError
                try:
                    item = next(iterador)
                except StopIteration:
                    esgotado = True
                    break
                if _autocancelamento_pendente(minha_tarefa):
                    raise asyncio.CancelledError
                if encerrando:
                    # Cancelamento/fatal chegou enquanto o iterável
                    # produzia este item de forma síncrona: ele não
                    # entra na fila e nenhum outro é puxado.
                    break
                # Backpressure: fila cheia espera vaga. O item já
                # puxado fica na mão do produtor (o "+1 em voo" do
                # desenho); se o lote encerrar durante a espera, ele
                # é descartado sem entrar na fila, como no put
                # cancelado da fila genérica.
                while len(entradas) >= tamanho_fila:
                    if encerrando:
                        break
                    espera = criar_future()
                    esperando_vaga = espera
                    try:
                        await espera
                    finally:
                        if esperando_vaga is espera:
                            esperando_vaga = None
                if encerrando:
                    break
                entradas.append((indice, item))
                indice += 1
                if esperando_item:
                    acordar_consumidor()
            if esgotado:
                total = indice
                if not encerrando:
                    for _ in range(consumidores):
                        while len(entradas) >= tamanho_fila:
                            if encerrando:
                                break
                            espera = criar_future()
                            esperando_vaga = espera
                            try:
                                await espera
                            finally:
                                if esperando_vaga is espera:
                                    esperando_vaga = None
                        if encerrando:
                            break
                        entradas.append(_PARAR)
                        if esperando_item:
                            acordar_consumidor()
        finally:
            if not esgotado:
                # Lote encerrado antes do fim: fecha o gerador uma vez
                # (finally dele roda) sem puxar item novo. Erro dessa
                # limpeza é secundário e não substitui o erro do lote.
                fechar = getattr(iterador, "close", None)
                if callable(fechar):
                    with contextlib.suppress(BaseException):
                        fechar()

    async def consumidor() -> None:
        nonlocal esperando_vaga
        minha_tarefa = asyncio.current_task()
        while not encerrando:
            while not entradas:
                espera = criar_future()
                esperando_item.append(espera)
                await espera
            entrada = entradas.popleft()
            if esperando_vaga is not None and len(entradas) < tamanho_fila:
                espera_vaga = esperando_vaga
                esperando_vaga = None
                if not espera_vaga.done():
                    espera_vaga.set_result(None)
            if entrada is _PARAR or encerrando:
                # Sentinela, ou lote encerrando: item que estava
                # na fila não começa depois de fatal/cancelamento.
                return
            if _autocancelamento_pendente(minha_tarefa):
                raise asyncio.CancelledError
            indice, item = entrada
            try:
                resultados[indice] = await worker(indice, item)
            except asyncio.CancelledError:
                # Cancelamento nunca vira resultado: quem decide se
                # é encerramento do pool ou autocancelamento fatal
                # é a filha() que envolve esta coroutine.
                raise
            except BaseException as exc:
                if excecao_eh_fatal(exc):
                    raise
                # Não fatal só pode ser Exception comum de item.
                assert isinstance(exc, Exception)
                resultados[indice] = exc  # falha do item, não do lote

    async def filha(fabrica: Callable[[], Awaitable[None]]) -> None:
        """Envolve produtor/consumidor: nenhum erro escapa p/ o grupo.

        Erro fatal é registrado (primeiro manda) e os irmãos são
        cancelados uma vez; ``CancelledError`` com o lote já encerrando
        é o cancelamento do próprio pool e só encerra esta filha;
        ``CancelledError`` sem encerramento é espontâneo ou
        autocancelamento e vira o erro fatal do lote.
        """
        # A coroutine interna só nasce aqui dentro: filha cancelada
        # antes do primeiro passo não deixa coroutine não aguardada.
        coro = fabrica()
        try:
            await coro
            if not encerrando and _autocancelamento_pendente():
                # Autocancelamento no fim da fila: o worker retornou
                # depois de cancelar a própria task e pegou a sentinela
                # sem suspender (ou o iterador se autocancelou ao se
                # esgotar e as sentinelas couberam na fila), então o
                # CancelledError nunca foi entregue e a filha terminaria
                # "cancelada" sem registrar nada, deixando os irmãos
                # rodando até terminarem sozinhos. Levantar aqui faz o
                # tratamento abaixo registrar o fatal e cancelar os
                # demais uma vez, como nos outros autocancelamentos.
                raise asyncio.CancelledError
        except asyncio.CancelledError as exc:
            if encerrando:
                return
            _desfazer_cancelamento(asyncio.current_task())
            registrar_fatal(exc)
        except BaseException as exc:
            registrar_fatal(exc)
        finally:
            # Filha cancelada antes do primeiro passo nunca aguardou a
            # coroutine interna; fechá-la evita RuntimeWarning de
            # coroutine não aguardada. Já encerrada, close() é inócuo.
            fechar = getattr(coro, "close", None)
            if callable(fechar):
                fechar()

    def conferir_filhas() -> None:
        """Detecta filha que terminou cancelada/com erro sem registrar.

        Cobre o autocancelamento sem await depois (a coroutine retorna
        ou levanta antes de o cancelamento ser entregue e a filha()
        nunca vê o ``CancelledError``) e qualquer erro inesperado do
        orquestrador: sem isto, o lote devolveria resultado faltante
        (``KeyError``) ou seguiria como se nada tivesse acontecido.
        """
        if erro_fatal is not None or encerrando:
            return
        for tarefa in filhas:
            if tarefa.cancelled():
                registrar_fatal(asyncio.CancelledError())
                return
            erro = tarefa.exception()
            if erro is not None:
                registrar_fatal(erro)
                return

    async def supervisionar() -> None:
        """Cria produtor/consumidores e aguarda todos encerrarem.

        Roda em task própria sob shield: cancelamento externo não
        chega aqui dentro, então a limpeza dos workers nunca é
        interrompida por um segundo cancelamento.
        """
        if _TaskGroup is not None:
            # Python 3.11+ (a-Shell inclusive): TaskGroup orquestra.
            # Como filha() não levanta, o grupo não engole cancelamento
            # espontâneo, não derruba a task principal com
            # KeyboardInterrupt de filho nem deixa ExceptionGroup.
            try:
                async with _TaskGroup() as grupo:
                    filhas.append(grupo.create_task(filha(produtor)))
                    for _ in range(consumidores):
                        filhas.append(grupo.create_task(filha(consumidor)))
            except BaseException as exc:
                # Só erro inesperado do próprio orquestrador chega aqui
                # (filha() captura os do lote); registra o primeiro.
                excecoes = getattr(exc, "exceptions", None)
                registrar_fatal(excecoes[0] if excecoes else exc)
        else:
            # Python 3.10: sem TaskGroup, tasks + gather com o mesmo
            # contrato. gather(return_exceptions=True) só coleta o fim;
            # quem decide o erro do lote é o estado compartilhado.
            filhas.append(asyncio.create_task(filha(produtor)))
            for _ in range(consumidores):
                filhas.append(asyncio.create_task(filha(consumidor)))
            await asyncio.gather(*filhas, return_exceptions=True)
        conferir_filhas()

    tarefa_supervisor = asyncio.create_task(supervisionar())
    interrupcao_externa: BaseException | None = None
    while True:
        try:
            await asyncio.shield(tarefa_supervisor)
            break
        except GeneratorExit:
            # A coroutine de quem chamou está sendo fechada: não dá
            # para aguardar limpeza. Encerra as filhas e propaga.
            encerrar()
            raise
        except BaseException as exc:
            if tarefa_supervisor.done() and not isinstance(
                exc, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)
            ):
                # Erro inesperado da própria supervisão, já encerrada.
                raise
            # Cancelamento externo ou Ctrl+C/SystemExit em quem chamou,
            # inclusive durante a limpeza de um erro fatal: registra,
            # encerra as filhas uma vez e continua aguardando a
            # limpeza sob shield. Repetir o cancelamento não repassa
            # nada aos workers; a interrupção propaga no fim, sem se
            # perder e sem virar erro genérico.
            if interrupcao_externa is None or isinstance(
                exc, (KeyboardInterrupt, SystemExit)
            ):
                interrupcao_externa = exc
            encerrar()
            if tarefa_supervisor.done():
                break

    if interrupcao_externa is not None:
        raise interrupcao_externa
    if erro_fatal is not None:
        raise erro_fatal
    # Índices são únicos e contíguos (0..total-1, um por item que o
    # produtor enfileirou) e cada um grava no máximo um resultado:
    # len == total só acontece com todos presentes.
    if len(resultados) != total:
        # Defensivo: com o registro de erro fatal isto não acontece;
        # se acontecer, é bug do pool, não KeyError para quem chamou.
        raise RuntimeError(
            "pool encerrou sem resultado para todos os itens "
            f"({len(resultados)} de {total}); isto é um bug do ultra-core"
        )
    return [resultados[indice] for indice in range(total)]
