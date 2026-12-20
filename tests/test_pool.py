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
        iniciados = []
        encerrados = []

        def itens():
            yield "a"
            yield "b"
            raise RuntimeError("iterador quebrou")

        async def worker(indice, item):
            iniciados.append(item)
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                encerrados.append(item)
                raise
            return item

        # workers=1/fila=1: "a" está em voo e "b" na fila quando o
        # iterável quebra; "a" é cancelado e "b" nem começa.
        with pytest.raises(RuntimeError, match="iterador quebrou"):
            await asyncio.wait_for(
                run_pool(itens(), worker, workers=1, queue_size=1), timeout=5
            )
        assert iniciados == ["a"]
        assert encerrados == ["a"]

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
        iniciados = []
        encerrados = []

        def itens():
            yield "a"
            yield "b"
            raise RuntimeError("iterador quebrou")

        async def worker(indice, item):
            iniciados.append(item)
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                encerrados.append(item)
                raise
            return item

        # RuntimeError puro nos dois: nada de ExceptionGroup vazando do
        # caminho TaskGroup. workers=1/fila=1 põe "a" em voo e "b" na
        # fila; "b" não começa depois do erro do produtor.
        with pytest.raises(RuntimeError, match="iterador quebrou"):
            await asyncio.wait_for(
                run_pool(itens(), worker, workers=1, queue_size=1), timeout=5
            )
        assert iniciados == ["a"]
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


# --- Regressões 0.9.1: fatal/cancelamento nos dois caminhos ---
#
# Cada caso roda no TaskGroup (3.11+) e no manual forçado (3.10): lote
# travado com fila cheia, item novo puxado/começado após fatal ou
# cancelamento, limpeza interrompida por segundo cancelamento,
# cancelamento externo perdido na limpeza, autocancelamento virando
# KeyError e Ctrl+C (KeyboardInterrupt) genérico/derrubando a principal.


async def _com_timeout(aguardavel, timeout=5):
    """Aguarda com teto, na task atual, sem usar wait_for.

    O wait_for anterior ao Python 3.12 roda o pool numa task filha, e
    KeyboardInterrupt/SystemExit levantado em task filha escapa pelo
    callback do loop, fora do pytest.raises. Aqui o pool roda na task
    do teste e um timer cancela só se travar, em todas as versões.
    """
    atual = asyncio.current_task()
    estourou = False

    def _estourar():
        nonlocal estourou
        estourou = True
        atual.cancel()

    timer = asyncio.get_running_loop().call_later(timeout, _estourar)
    try:
        return await aguardavel
    except asyncio.CancelledError:
        if estourou:
            raise AssertionError(f"pool travou por mais de {timeout}s") from None
        raise
    finally:
        timer.cancel()


def _sem_orfas():
    pendentes = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    assert pendentes == []


def test_091_autocancelamento_fila_cheia_nao_trava(caminho):
    async def fluxo():
        produzidos = []
        iniciados = []

        def itens():
            for item in range(10):
                produzidos.append(item)
                yield item

        async def worker(indice, item):
            iniciados.append(item)
            asyncio.current_task().cancel()
            await asyncio.sleep(60)
            return item

        # workers=1/fila=1: no 0.9.0 o manual travava (wait não acorda
        # com task cancelada, produtor bloqueado no put) e o TaskGroup
        # também, sem consumidor para esvaziar a fila.
        with pytest.raises(asyncio.CancelledError):
            await _com_timeout(
                run_pool(itens(), worker, workers=1, queue_size=1)
            )
        assert iniciados == [0]
        # No máximo 1 em voo + 1 na fila + 1 na mão do produtor; nada
        # novo é puxado depois que o autocancelamento é registrado.
        assert len(produzidos) <= 3
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_autocancelamento_retornando_valor_nao_vira_keyerror(caminho):
    async def fluxo():
        iniciados = []
        encerrados = []

        async def worker(indice, item):
            iniciados.append(item)
            if item == 0:
                # Autocancela e retorna sem aguardar depois disso: no
                # 0.9.0 o TaskGroup engolia e o resultado faltante
                # virava KeyError; o item da fila também não começa.
                await asyncio.sleep(0.02)
                asyncio.current_task().cancel()
                return item
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                encerrados.append(item)
                raise
            return item

        with pytest.raises(asyncio.CancelledError):
            await _com_timeout(
                run_pool(range(6), worker, workers=2, queue_size=2)
            )
        assert iniciados == [0, 1]
        assert encerrados == [1]
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_cancelled_espontaneo_fila_cheia_nao_trava(caminho):
    async def fluxo():
        iniciados = []

        async def worker(indice, item):
            iniciados.append(item)
            raise asyncio.CancelledError

        with pytest.raises(asyncio.CancelledError):
            await _com_timeout(
                run_pool(range(10), worker, workers=1, queue_size=1)
            )
        assert iniciados == [0]
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_autocancelamento_do_produtor(caminho):
    async def fluxo():
        iniciados = []
        encerrados = []

        def itens():
            yield "a"
            yield "b"
            # O iterável cancela a task do produtor e ainda entrega
            # item: ele não entra na fila nem começa.
            asyncio.current_task().cancel()
            yield "c"

        async def worker(indice, item):
            iniciados.append(item)
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                encerrados.append(item)
                raise
            return item

        with pytest.raises(asyncio.CancelledError):
            await _com_timeout(
                run_pool(itens(), worker, workers=1, queue_size=1)
            )
        assert iniciados == ["a"]
        assert encerrados == ["a"]
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_autocancelamento_worker_com_sentinela_na_fila(caminho):
    async def fluxo():
        iniciados = []
        encerrados = []
        segundo_comecou = asyncio.Event()

        async def worker(indice, item):
            iniciados.append(item)
            if item == 0:
                # Espera o outro worker começar, autocancela e retorna
                # sem aguardar: com os 2 itens e as sentinelas já na
                # fila, ele pega a sentinela sem suspender e o
                # CancelledError nunca é entregue. Sem a checagem no
                # fim da filha, o lote ficava esperando o outro worker
                # terminar sozinho em vez de cancelá-lo.
                await segundo_comecou.wait()
                asyncio.current_task().cancel()
                return item
            segundo_comecou.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                encerrados.append(item)
                raise
            return item

        with pytest.raises(asyncio.CancelledError):
            await _com_timeout(
                run_pool([0, 1], worker, workers=2, queue_size=4)
            )
        assert iniciados == [0, 1]
        assert encerrados == [1]
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_autocancelamento_iterador_ao_esgotar_com_sentinela_na_fila(caminho):
    async def fluxo():
        iniciados = []
        encerrados = []

        def itens():
            yield 0
            yield 1
            # O iterador se autocancela e se esgota: StopIteration com
            # o cancelamento ainda pendente e as sentinelas cabendo na
            # fila, então nenhum put suspende e o produtor retornaria
            # sem registrar nada, deixando os workers rodando.
            asyncio.current_task().cancel()

        async def worker(indice, item):
            iniciados.append(item)
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                encerrados.append(item)
                raise
            return item

        with pytest.raises(asyncio.CancelledError):
            await _com_timeout(
                run_pool(itens(), worker, workers=2, queue_size=4)
            )
        # O produtor nunca suspende (tudo cabe na fila), então o fatal
        # é registrado antes de qualquer worker começar e item que
        # estava na fila não começa; quem tiver começado é cancelado.
        # Antes da correção o lote travava esperando os workers.
        assert set(iniciados) <= {0, 1}
        assert sorted(encerrados) == sorted(iniciados)
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_keyboard_interrupt_worker_propaga_como_ele_mesmo(caminho):
    async def fluxo():
        produzidos = []
        iniciados = []
        encerrados = []

        def itens():
            for item in range(20):
                produzidos.append(item)
                yield item

        async def worker(indice, item):
            iniciados.append(item)
            if item == 0:
                await asyncio.sleep(0.02)
                raise KeyboardInterrupt
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                await asyncio.sleep(0.01)  # limpeza completa
                encerrados.append(item)
                raise
            return item

        # KeyboardInterrupt puro nos dois caminhos: nada de
        # CancelledError genérico, ExceptionGroup ou task principal
        # derrubada com órfãs (o TaskGroup cru fazia isso).
        with pytest.raises(KeyboardInterrupt):
            await _com_timeout(
                run_pool(itens(), worker, workers=2, queue_size=2)
            )
        # Só os em voo começaram; fila não começou e produtor parou de
        # puxar (2 em voo + 2 na fila + 1 na mão do produtor).
        assert iniciados == [0, 1]
        assert encerrados == [1]
        assert len(produzidos) <= 5
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_keyboard_interrupt_produtor_e_system_exit_worker(caminho):
    async def fluxo():
        iniciados = []
        encerrados = []

        def itens():
            yield "a"
            yield "b"
            raise KeyboardInterrupt

        async def worker(indice, item):
            iniciados.append(item)
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                encerrados.append(item)
                raise
            return item

        with pytest.raises(KeyboardInterrupt):
            await _com_timeout(
                run_pool(itens(), worker, workers=1, queue_size=1)
            )
        assert iniciados == ["a"]
        assert encerrados == ["a"]

        async def worker_saida(indice, item):
            if item == 0:
                raise SystemExit(3)
            await asyncio.sleep(60)
            return item

        with pytest.raises(SystemExit) as excinfo:
            await _com_timeout(
                run_pool(range(6), worker_saida, workers=2, queue_size=2)
            )
        assert excinfo.value.code == 3
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_primeiro_fatal_manda(caminho):
    async def fluxo():
        async def worker(indice, item):
            if item == 0:
                await asyncio.sleep(0.01)
                raise KeyboardInterrupt
            if item == 1:
                await asyncio.sleep(0.03)
                raise SystemExit(3)
            await asyncio.sleep(60)
            return item

        with pytest.raises(KeyboardInterrupt):
            await _com_timeout(
                run_pool(range(6), worker, workers=2, queue_size=2)
            )
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_is_fatal_encerra_lote_e_sem_predicado_e_por_item(caminho):
    class ErroDeDisco(Exception):
        pass

    async def fluxo():
        iniciados = []
        encerrados = []

        async def worker(indice, item):
            iniciados.append(item)
            if item == 0:
                await asyncio.sleep(0.02)
                raise ErroDeDisco("disco cheio")
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                encerrados.append(item)
                raise
            return item

        with pytest.raises(ErroDeDisco, match="disco cheio"):
            await _com_timeout(
                run_pool(
                    range(10),
                    worker,
                    workers=2,
                    queue_size=2,
                    is_fatal=lambda exc: isinstance(exc, ErroDeDisco),
                ),
                timeout=5,
            )
        assert iniciados == [0, 1]
        assert encerrados == [1]

        # Sem predicado (ou predicado falso), a mesma Exception é só
        # falha do item e o lote segue até o fim, na ordem.
        async def worker_falha(indice, item):
            if item == 1:
                raise ErroDeDisco("disco cheio")
            return item * 10

        resultado = await run_pool(range(3), worker_falha, workers=2)
        assert resultado[0] == 0
        assert isinstance(resultado[1], ErroDeDisco)
        assert resultado[2] == 20
        resultado = await run_pool(
            range(3), worker_falha, workers=2, is_fatal=lambda exc: False
        )
        assert isinstance(resultado[1], ErroDeDisco)
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_is_fatal_predicado_que_levanta_e_base_exception(caminho):
    async def fluxo():
        async def worker(indice, item):
            if item == 0:
                raise ValueError("item 0")
            await asyncio.sleep(60)
            return item

        def predicado_quebrado(exc):
            raise RuntimeError("predicado quebrou")

        with pytest.raises(RuntimeError, match="predicado quebrou"):
            await _com_timeout(
                run_pool(range(6), worker, workers=2, is_fatal=predicado_quebrado),
                timeout=5,
            )

        # BaseException é fatal mesmo com predicado dizendo que não.
        async def worker_ctrl_c(indice, item):
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            await _com_timeout(
                run_pool(
                    range(3),
                    worker_ctrl_c,
                    workers=1,
                    queue_size=1,
                    is_fatal=lambda exc: False,
                ),
                timeout=5,
            )
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_is_fatal_invalido(caminho):
    async def worker(indice, item):
        return item

    with pytest.raises(TypeError, match="is_fatal deve ser None ou chamável"):
        asyncio.run(run_pool([1], worker, is_fatal="sim"))


def test_091_segundo_cancelamento_nao_interrompe_limpeza(caminho):
    async def fluxo():
        limpezas = []

        async def worker(indice, item):
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                await asyncio.sleep(0.2)  # limpeza assíncrona
                limpezas.append(item)
                raise
            return item

        tarefa = asyncio.create_task(
            run_pool(range(10), worker, workers=2, queue_size=2)
        )
        await asyncio.sleep(0.05)
        tarefa.cancel()
        await asyncio.sleep(0.05)
        tarefa.cancel()  # segundo: não pode interromper a limpeza
        with pytest.raises(asyncio.CancelledError):
            await _com_timeout(tarefa)
        assert sorted(limpezas) == [0, 1]
        assert tarefa.cancelled()
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_cancelamento_externo_na_limpeza_pos_fatal_nao_se_perde(caminho):
    async def fluxo():
        limpezas = []

        async def worker(indice, item):
            if item == 0:
                await asyncio.sleep(0.02)
                raise KeyboardInterrupt
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                await asyncio.sleep(0.2)
                limpezas.append(item)
                raise
            return item

        tarefa = asyncio.create_task(
            run_pool(range(10), worker, workers=2, queue_size=2)
        )
        # Fatal já registrado e limpeza do irmão em curso: o
        # cancelamento externo chega agora e é ele que propaga.
        await asyncio.sleep(0.08)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await _com_timeout(tarefa)
        assert limpezas == [1]
        assert tarefa.cancelled()
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_cancelamento_externo_fila_cheia_nao_comeca_fila(caminho):
    async def fluxo():
        produzidos = []
        iniciados = []
        encerrados = []

        def itens():
            for item in range(20):
                produzidos.append(item)
                yield item

        async def worker(indice, item):
            iniciados.append(item)
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                encerrados.append(item)
                raise
            return item

        tarefa = asyncio.create_task(
            run_pool(itens(), worker, workers=2, queue_size=2)
        )
        await asyncio.sleep(0.05)
        assert iniciados == [0, 1]
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await _com_timeout(tarefa)
        # Item da fila não começou após o cancelamento e o produtor
        # (bloqueado no put com a fila cheia) não puxou item novo.
        assert iniciados == [0, 1]
        assert sorted(encerrados) == [0, 1]
        assert len(produzidos) <= 5
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_worker_que_engole_cancelamento_nao_salva_o_lote(caminho):
    async def fluxo():
        iniciados = []

        async def worker(indice, item):
            iniciados.append(item)
            if item == 0:
                await asyncio.sleep(0.02)
                raise KeyboardInterrupt
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                await asyncio.sleep(0.01)
                return item  # engole e "grava": resultado é descartado
            return item

        with pytest.raises(KeyboardInterrupt):
            await _com_timeout(
                run_pool(range(10), worker, workers=2, queue_size=2)
            )
        assert iniciados == [0, 1]
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_fatal_na_limpeza_nao_substitui_o_primeiro(caminho):
    async def fluxo():
        async def worker(indice, item):
            if item == 0:
                await asyncio.sleep(0.02)
                raise ValueError("fatal primeiro")
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                await asyncio.sleep(0.01)
                raise KeyboardInterrupt from None
            return item

        with pytest.raises(ValueError, match="fatal primeiro"):
            await _com_timeout(
                run_pool(
                    range(6),
                    worker,
                    workers=2,
                    queue_size=2,
                    is_fatal=lambda exc: isinstance(exc, ValueError),
                ),
                timeout=5,
            )
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_gerador_fechado_uma_vez_sem_puxar_novo(caminho):
    async def fluxo():
        fechamentos = []
        produzidos = []

        def itens():
            try:
                for item in range(20):
                    produzidos.append(item)
                    yield item
            finally:
                fechamentos.append(1)

        async def worker_fatal(indice, item):
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            await _com_timeout(
                run_pool(itens(), worker_fatal, workers=1, queue_size=1)
            )
        assert fechamentos == [1]
        assert len(produzidos) <= 2

        fechamentos.clear()
        produzidos.clear()

        async def worker_lento(indice, item):
            await asyncio.sleep(60)
            return item

        tarefa = asyncio.create_task(
            run_pool(itens(), worker_lento, workers=1, queue_size=1)
        )
        await asyncio.sleep(0.05)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await _com_timeout(tarefa)
        assert fechamentos == [1]
        _sem_orfas()

    asyncio.run(fluxo())


def test_091_timeout_aguarda_limpeza_completa(caminho):
    async def fluxo():
        limpezas = []

        async def worker(indice, item):
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                await asyncio.sleep(0.1)
                limpezas.append(item)
                raise
            return item

        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(
                run_pool(range(5), worker, workers=1, queue_size=1), timeout=0.05
            )
        # O timeout só propaga depois de a limpeza terminar.
        assert limpezas == [0]
        _sem_orfas()

    asyncio.run(fluxo())
