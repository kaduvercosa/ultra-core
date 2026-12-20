"""Pool com backpressure (ultra_core.pool); testes offline, sem rede."""

import asyncio

import pytest

from ultra_core import pool as pool_module
from ultra_core.pool import run_pool

pytestmark = pytest.mark.unit


@pytest.fixture(params=["taskgroup", "manual"])
def caminho(request, monkeypatch):
    """Força cada orquestração: TaskGroup (3.11+) e fallback manual (3.10).

    O caminho manual é forçado trocando ``pool._TaskGroup`` por None,
    do mesmo jeito que ele nasce no Python 3.10.
    """
    if request.param == "manual":
        monkeypatch.setattr(pool_module, "_TaskGroup", None)
    elif pool_module._TaskGroup is None:
        pytest.skip("asyncio.TaskGroup só existe do Python 3.11 em diante")
    return request.param


def test_ordem_preservada_com_tempos_variados_e_indice():
    async def fluxo():
        vistos = []

        async def worker(indice, item):
            vistos.append((indice, item))
            # Quem entra primeiro demora mais: a ordem de término inverte,
            # mas o resultado tem de voltar na ordem original.
            await asyncio.sleep((10 - item) * 0.005)
            return item * 10

        resultado = await run_pool(range(10), worker, workers=4)
        assert resultado == [item * 10 for item in range(10)]
        assert sorted(vistos) == [(item, item) for item in range(10)]

    asyncio.run(fluxo())


def test_backpressure_produtor_bloqueia_com_fila_cheia():
    async def fluxo():
        produzidos = 0
        consumidos = 0
        liberar = asyncio.Event()

        def itens():
            nonlocal produzidos
            for item in range(50):
                produzidos += 1
                yield item

        async def worker(indice, item):
            nonlocal consumidos
            consumidos += 1
            await liberar.wait()
            return item

        tarefa = asyncio.create_task(
            run_pool(itens(), worker, workers=2, queue_size=3)
        )
        # Dá tempo de o produtor encher a fila e bloquear no put.
        await asyncio.sleep(0.1)
        # Em voo: 2 em execução + 3 na fila + 1 na mão do produtor.
        assert consumidos == 2
        assert produzidos <= 2 + 3 + 1
        assert produzidos < 50
        # E continua bloqueado: nada avança enquanto o worker não libera.
        antes = produzidos
        await asyncio.sleep(0.05)
        assert produzidos == antes
        assert not tarefa.done()

        liberar.set()
        assert await tarefa == list(range(50))
        assert produzidos == 50

    asyncio.run(fluxo())


def test_backpressure_fila_padrao_e_workers_vezes_dois():
    async def fluxo():
        produzidos = 0
        liberar = asyncio.Event()

        def itens():
            nonlocal produzidos
            for item in range(50):
                produzidos += 1
                yield item

        async def worker(indice, item):
            await liberar.wait()
            return item

        tarefa = asyncio.create_task(run_pool(itens(), worker, workers=3))
        await asyncio.sleep(0.1)
        # queue_size=None -> 3*2 na fila; + 3 em execução + 1 no produtor.
        assert produzidos <= 3 + 6 + 1
        liberar.set()
        assert await tarefa == list(range(50))

    asyncio.run(fluxo())


def test_limite_de_concorrencia_respeita_workers():
    async def fluxo():
        ativos = 0
        maximo = 0

        async def worker(indice, item):
            nonlocal ativos, maximo
            ativos += 1
            maximo = max(maximo, ativos)
            await asyncio.sleep(0.01)
            ativos -= 1
            return item

        assert await run_pool(range(20), worker, workers=3) == list(range(20))
        assert maximo == 3

    asyncio.run(fluxo())


def test_excecao_por_item_nao_cancela_o_lote():
    async def fluxo():
        async def worker(indice, item):
            await asyncio.sleep(0.001)
            if item % 2:
                raise ValueError(f"item ímpar: {item}")
            return item * 2

        resultado = await run_pool(range(6), worker, workers=2)
        assert resultado[0] == 0
        assert isinstance(resultado[1], ValueError)
        assert str(resultado[1]) == "item ímpar: 1"
        assert resultado[2] == 4
        assert isinstance(resultado[3], ValueError)
        assert resultado[4] == 8
        assert isinstance(resultado[5], ValueError)

    asyncio.run(fluxo())


def test_cancelamento_externo_propaga_e_encerra_todos():
    async def fluxo():
        iniciados = []
        encerrados = []

        async def worker(indice, item):
            iniciados.append(item)
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                # Limpeza assíncrona tem de terminar antes de propagar.
                await asyncio.sleep(0.01)
                encerrados.append(item)
                raise
            return item

        tarefa = asyncio.create_task(
            run_pool(range(50), worker, workers=2, queue_size=2)
        )
        await asyncio.sleep(0.05)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        # Os 2 em execução foram cancelados e limparam; nada ficou órfão
        # rodando (o produtor estava bloqueado na fila cheia).
        assert len(iniciados) == 2
        assert sorted(encerrados) == sorted(iniciados)
        pendentes = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        assert pendentes == []

    asyncio.run(fluxo())


def test_erro_do_produtor_cancela_consumidores_e_propaga():
    async def fluxo():
        encerrados = []

        def itens():
            yield "a"
            yield "b"
            raise RuntimeError("iterador quebrou")

        async def worker(indice, item):
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                encerrados.append(item)
                raise
            return item

        with pytest.raises(RuntimeError, match="iterador quebrou"):
            await asyncio.wait_for(run_pool(itens(), worker, workers=2), timeout=5)
        assert sorted(encerrados) == ["a", "b"]

    asyncio.run(fluxo())


def test_cancelled_error_do_worker_nunca_vira_resultado():
    async def fluxo():
        async def worker(indice, item):
            if item == 1:
                raise asyncio.CancelledError
            await asyncio.sleep(0.05)
            return item

        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(run_pool(range(4), worker, workers=2), timeout=5)

    asyncio.run(fluxo())


def test_workers_um_processa_em_ordem():
    async def fluxo():
        ordem = []

        async def worker(indice, item):
            ordem.append(item)
            await asyncio.sleep(0.001)
            return item + 100

        assert await run_pool(range(5), worker, workers=1, queue_size=1) == [
            100,
            101,
            102,
            103,
            104,
        ]
        assert ordem == [0, 1, 2, 3, 4]

    asyncio.run(fluxo())


def test_lote_vazio_e_mais_workers_que_itens():
    async def fluxo():
        async def worker(indice, item):
            return item

        assert await run_pool([], worker) == []
        assert await run_pool(iter([]), worker, workers=1, queue_size=1) == []
        assert await run_pool(["x"], worker, workers=8, queue_size=1) == ["x"]

    asyncio.run(fluxo())


@pytest.mark.parametrize("workers", [0, -1, 2.5, "8", True, None])
def test_workers_invalido(workers):
    async def worker(indice, item):
        return item

    with pytest.raises(ValueError, match="workers deve ser um inteiro >= 1"):
        asyncio.run(run_pool([1], worker, workers=workers))


@pytest.mark.parametrize("queue_size", [0, -3, 1.5, "4", False])
def test_queue_size_invalido(queue_size):
    async def worker(indice, item):
        return item

    with pytest.raises(ValueError, match="queue_size deve ser None ou um inteiro >= 1"):
        asyncio.run(run_pool([1], worker, queue_size=queue_size))


# --- Mesmo contrato nos dois caminhos (TaskGroup 3.11+ x manual 3.10) ---


def test_dois_caminhos_ordem_excecao_por_item_e_vazio(caminho):
    async def fluxo():
        async def worker(indice, item):
            await asyncio.sleep((5 - item) * 0.002)
            if item == 2:
                raise ValueError("item 2")
            return item * 10

        resultado = await run_pool(range(5), worker, workers=2)
        assert resultado[:2] == [0, 10]
        assert isinstance(resultado[2], ValueError)
        assert resultado[3:] == [30, 40]
        assert await run_pool([], worker, workers=1, queue_size=1) == []
        assert await run_pool([7], worker, workers=1, queue_size=1) == [70]

    asyncio.run(fluxo())


def test_dois_caminhos_backpressure(caminho):
    async def fluxo():
        produzidos = 0
        liberar = asyncio.Event()

        def itens():
            nonlocal produzidos
            for item in range(30):
                produzidos += 1
                yield item

        async def worker(indice, item):
            await liberar.wait()
            return item

        tarefa = asyncio.create_task(
            run_pool(itens(), worker, workers=2, queue_size=2)
        )
        await asyncio.sleep(0.05)
        # 2 em execução + 2 na fila + 1 na mão do produtor, nos dois.
        assert produzidos <= 2 + 2 + 1
        liberar.set()
        assert await tarefa == list(range(30))

    asyncio.run(fluxo())


def test_dois_caminhos_cancelamento_externo_sem_orfa(caminho):
    async def fluxo():
        encerrados = []

        async def worker(indice, item):
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                await asyncio.sleep(0.01)  # limpeza assíncrona completa
                encerrados.append(item)
                raise
            return item

        tarefa = asyncio.create_task(
            run_pool(range(20), worker, workers=2, queue_size=2)
        )
        await asyncio.sleep(0.05)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        assert len(encerrados) == 2
        pendentes = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        assert pendentes == []

    asyncio.run(fluxo())


def test_dois_caminhos_erro_do_produtor_desembrulhado(caminho):
    async def fluxo():
        encerrados = []

        def itens():
            yield "a"
            raise RuntimeError("iterador quebrou")

        async def worker(indice, item):
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                encerrados.append(item)
                raise
            return item

        # RuntimeError puro nos dois: nada de ExceptionGroup vazando do
        # caminho TaskGroup.
        with pytest.raises(RuntimeError, match="iterador quebrou"):
            await asyncio.wait_for(run_pool(itens(), worker, workers=2), timeout=5)
        assert encerrados == ["a"]

    asyncio.run(fluxo())


def test_dois_caminhos_cancelled_espontaneo_do_worker_propaga(caminho):
    async def fluxo():
        async def worker(indice, item):
            if item == 1:
                # Sem ninguém pedir cancelamento: o TaskGroup engoliria
                # isto se o pool não convertesse; o manual já propagava.
                raise asyncio.CancelledError
            await asyncio.sleep(0.05)
            return item

        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(run_pool(range(4), worker, workers=2), timeout=5)

    asyncio.run(fluxo())


@pytest.mark.skipif(
    pool_module._TaskGroup is None, reason="TaskGroup só existe do Python 3.11 em diante"
)
def test_taskgroup_e_usado_quando_disponivel(monkeypatch):
    usos = []
    original = pool_module._TaskGroup

    def espiao():
        usos.append(1)
        return original()

    monkeypatch.setattr(pool_module, "_TaskGroup", espiao)

    async def fluxo():
        async def worker(indice, item):
            return item

        assert await run_pool([1, 2], worker, workers=1) == [1, 2]

    asyncio.run(fluxo())
    assert usos == [1]
