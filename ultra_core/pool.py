"""Pool de workers fixos com backpressure sobre ``asyncio.Queue``.

Desenho (o mesmo para os dois programas ultra):

- ``workers`` consumidores fixos são criados uma vez e consomem uma
  ``asyncio.Queue(maxsize=queue_size)``; o produtor só avança quando há
  espaço na fila (backpressure). Nunca se cria uma task/coroutine por
  item: entra a lista (ou qualquer iterável) de itens + a função
  ``worker``, e o pool chama ``worker(indice, item)`` sob demanda.
  Um lote de 10 mil faixas não materializa 10 mil coroutines nem
  10 mil resultados pendentes de uma vez -- em voo há no máximo
  ``workers`` itens em execução, ``queue_size`` na fila e 1 na mão do
  produtor (o próximo a enfileirar, já puxado do iterável).
- ``queue_size=None`` vira ``workers * 2``.
- O resultado volta na ordem original dos itens, mesmo com tempos de
  execução variados: cada resultado é guardado pelo índice.
- Exceção de um item (``Exception`` levantada pelo ``worker``) vira o
  próprio item do resultado, sem cancelar o lote: quem chama decide o
  que fazer com cada falha. ``asyncio.CancelledError`` nunca é
  capturado como resultado.
- Cancelamento externo propaga: produtor e consumidores são
  cancelados e aguardados antes de o ``CancelledError`` subir, sem
  deixar task órfã. Erro do produtor (o iterável levanta no meio)
  cancela os consumidores, aguarda o encerramento deles e propaga o
  erro original -- resultado parcial não é devolvido como se fosse o
  lote inteiro.
- Fim do lote: o produtor enfileira uma sentinela de parada por
  worker, depois do último item.

Compatibilidade: só biblioteca padrão. Python 3.11+ (inclui o a-Shell,
3.13) orquestra produtor/consumidores com ``asyncio.TaskGroup``;
Python 3.10, que não tem ``TaskGroup``, cai para a orquestração manual
(tasks + ``asyncio.wait``/``gather`` com cancelamento explícito e
único: cancelar duas vezes interromperia a limpeza assíncrona --
``await`` num ``finally``/``except CancelledError`` -- de um worker
que já está encerrando). O contrato acima é o mesmo nos dois caminhos,
inclusive os detalhes em que o ``TaskGroup`` sozinho divergiria: erro
do produtor volta desembrulhado do ``ExceptionGroup`` e
``CancelledError`` espontâneo do worker/iterável (que o ``TaskGroup``
engoliria) propaga como cancelamento.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, TypeVar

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


class _CancelamentoEspontaneo(Exception):
    """Worker/iterável levantou ``CancelledError`` sem cancelamento pedido.

    Só existe no caminho ``TaskGroup``: lá, um ``CancelledError``
    espontâneo de uma task filha é engolido pelo grupo, então ele é
    convertido nesta exceção interna para o grupo encerrar os irmãos e
    ``run_pool`` relançar ``CancelledError``, como no caminho manual.
    """


def _cancelamentos_pedidos(tarefa: asyncio.Task | None) -> int:
    """Quantos cancelamentos foram pedidos à task (``Task.cancelling``).

    O método só existe do Python 3.11 em diante -- justamente o caminho
    ``TaskGroup`` --, então o acesso é via ``getattr`` para o módulo
    continuar válido no 3.10.
    """
    metodo = getattr(tarefa, "cancelling", None)
    return int(metodo()) if metodo is not None else 0


async def _rodar_com_taskgroup(
    produtor: Callable[[], Awaitable[int]],
    consumidor: Callable[[], Awaitable[None]],
    workers: int,
) -> int:
    """Orquestra produtor/consumidores com ``asyncio.TaskGroup`` (3.11+).

    Devolve o total de itens produzidos. Erro do produtor, cancelamento
    externo e ``CancelledError`` espontâneo propagam com a mesma cara
    do caminho manual do 3.10 (sem ``ExceptionGroup`` vazando).
    """
    cancelamentos_iniciais = _cancelamentos_pedidos(asyncio.current_task())

    async def protegido(coro: Awaitable[Any]) -> Any:
        try:
            return await coro
        except asyncio.CancelledError:
            if _cancelamentos_pedidos(asyncio.current_task()) == 0:
                # Ninguém pediu cancelamento: o worker/iterável levantou
                # CancelledError por conta própria. Sem a conversão, o
                # TaskGroup engoliria e o lote seguiria como se nada
                # tivesse acontecido.
                raise _CancelamentoEspontaneo from None
            raise

    tarefa_produtor: asyncio.Task | None = None
    try:
        async with _TaskGroup() as grupo:
            tarefa_produtor = grupo.create_task(protegido(produtor()))
            for _ in range(workers):
                grupo.create_task(protegido(consumidor()))
    except BaseException as erro:
        if isinstance(erro, asyncio.CancelledError):
            # Cancelamento externo sem outro erro dos filhos: o
            # TaskGroup já encerrou todos e relança o cancelamento.
            raise
        excecoes = getattr(erro, "exceptions", None)
        if not excecoes:
            raise
        # Quando um filho falha, o TaskGroup cancela a task pai para
        # interromper o corpo do async with e deixa esse cancelamento
        # registrado nela (cancelling() incrementado). Desfaz o
        # registro ao converter o grupo no erro original, para não
        # poluir quem chamou (um timeout externo, por exemplo, lê
        # essa contagem). Cancelamento externo de verdade, se também
        # tiver acontecido, continua registrado à parte.
        atual = asyncio.current_task()
        if _cancelamentos_pedidos(atual) > cancelamentos_iniciais:
            desfazer = getattr(atual, "uncancel", None)
            if desfazer is not None:
                desfazer()
        # ExceptionGroup do TaskGroup: desembrulha para o erro original.
        # O do produtor manda (como no caminho manual); depois, o
        # cancelamento espontâneo; um erro só volta como ele mesmo.
        escolhida: BaseException | None = None
        if (
            tarefa_produtor is not None
            and tarefa_produtor.done()
            and not tarefa_produtor.cancelled()
        ):
            excecao_produtor = tarefa_produtor.exception()
            if excecao_produtor is not None and not isinstance(
                excecao_produtor, _CancelamentoEspontaneo
            ):
                escolhida = excecao_produtor
        if escolhida is None and any(
            isinstance(exc, _CancelamentoEspontaneo) for exc in excecoes
        ):
            raise asyncio.CancelledError from None
        if escolhida is None and len(excecoes) == 1:
            escolhida = excecoes[0]
        if escolhida is not None:
            raise escolhida from None
        raise
    assert tarefa_produtor is not None  # criado dentro do TaskGroup
    return int(tarefa_produtor.result())


async def run_pool(
    items: Iterable[T],
    worker: Callable[[int, T], Awaitable[R]],
    *,
    workers: int = 8,
    queue_size: int | None = None,
) -> list[R | Exception]:
    """Executa ``worker(indice, item)`` com ``workers`` consumidores fixos.

    ``items`` pode ser qualquer iterável (lista, gerador...): o produtor
    puxa um item por vez e bloqueia em ``queue.put`` quando a fila
    enche, então um gerador preguiçoso também sofre backpressure.
    ``queue_size=None`` usa ``workers * 2``.

    Devolve a lista de resultados na ordem original; a posição de um
    item que falhou traz a ``Exception`` levantada pelo ``worker``
    (o lote não é cancelado por falha de item). Cancelamento externo
    e erro do iterável propagam, cancelando produtor/consumidores.
    """
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ValueError(f"workers deve ser um inteiro >= 1, recebido: {workers!r}")
    if queue_size is not None and (
        isinstance(queue_size, bool) or not isinstance(queue_size, int) or queue_size < 1
    ):
        raise ValueError(
            f"queue_size deve ser None ou um inteiro >= 1, recebido: {queue_size!r}"
        )
    tamanho_fila = workers * 2 if queue_size is None else queue_size

    fila: asyncio.Queue[tuple[int, T] | object] = asyncio.Queue(maxsize=tamanho_fila)
    resultados: dict[int, R | Exception] = {}

    async def produtor() -> int:
        total = 0
        for indice, item in enumerate(items):
            await fila.put((indice, item))
            total = indice + 1
        for _ in range(workers):
            await fila.put(_PARAR)
        return total

    async def consumidor() -> None:
        while True:
            entrada = await fila.get()
            try:
                if entrada is _PARAR:
                    return
                indice, item = entrada  # type: ignore[misc]
                try:
                    resultados[indice] = await worker(indice, item)
                except asyncio.CancelledError:
                    # Cancelamento nunca vira resultado: propaga (externo
                    # ou levantado pelo próprio worker).
                    raise
                except Exception as exc:  # falha do item, não do lote
                    resultados[indice] = exc
            finally:
                fila.task_done()

    if _TaskGroup is not None:
        # Python 3.11+ (a-Shell inclusive): TaskGroup orquestra e
        # encerra produtor/consumidores em qualquer saída.
        total = await _rodar_com_taskgroup(produtor, consumidor, workers)
        return [resultados[indice] for indice in range(total)]

    # Python 3.10: sem TaskGroup, orquestração manual com o mesmo
    # contrato (ver o docstring do módulo).
    consumidores: list[asyncio.Task] = [
        asyncio.create_task(consumidor()) for _ in range(workers)
    ]
    tarefa_produtor = asyncio.create_task(produtor())
    tarefas = [tarefa_produtor, *consumidores]

    async def cancelar_e_aguardar() -> None:
        # Cancelamento único por task: um segundo cancel() interromperia
        # a limpeza assíncrona de quem já está encerrando. gather com
        # return_exceptions só coleta o fim das tasks; o erro que sobe é
        # sempre o original, relançado por quem chamou.
        for tarefa in tarefas:
            if not tarefa.done():
                tarefa.cancel()
        await asyncio.gather(*tarefas, return_exceptions=True)

    try:
        # wait (não gather): se esta coroutine for cancelada, os filhos
        # NÃO são cancelados automaticamente -- quem cancela, uma vez
        # cada, é o except abaixo. FIRST_EXCEPTION acorda no erro do
        # produtor ou num BaseException/CancelledError de consumidor,
        # sem esperar o resto do lote.
        concluidas, _pendentes = await asyncio.wait(
            tarefas, return_when=asyncio.FIRST_EXCEPTION
        )
    except BaseException:
        # Cancelamento externo (ou BaseException ao aguardar): encerra
        # produtor e consumidores e só então propaga.
        await cancelar_e_aguardar()
        raise

    erro: BaseException | None = None
    for tarefa in tarefas:  # produtor primeiro: erro dele manda
        if tarefa not in concluidas:
            continue
        if tarefa.cancelled():
            # CancelledError espontâneo (worker/iterador): nunca vira
            # resultado, propaga como cancelamento.
            erro = asyncio.CancelledError()
            break
        excecao = tarefa.exception()
        if excecao is not None:
            erro = excecao
            break
    if erro is not None:
        await cancelar_e_aguardar()
        raise erro
    total = tarefa_produtor.result()
    return [resultados[indice] for indice in range(total)]
