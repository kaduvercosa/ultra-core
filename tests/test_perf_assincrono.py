"""Otimizações assíncronas: mesmo comportamento, menos overhead.

Cobre os atalhos que a fatia de desempenho introduziu: lote de
tamanho conhecido no pool, .report.json compacto com atualização
inteira em thread (cancelamento não perde a faixa nem libera o lock
com gravação em andamento) e caches de import opcional.
"""

import asyncio
import json
from pathlib import Path

import pytest

from ultra_core.apple import certeza
from ultra_core.auxiliares import relatorio
from ultra_core.biblioteca import scan
from ultra_core.pool import run_pool

pytestmark = pytest.mark.unit


def test_pool_lote_conhecido_vazio_e_menor_que_workers():
    async def fluxo():
        chamadas = []

        async def worker(indice, item):
            chamadas.append((indice, item))
            return item * 2

        assert await run_pool([], worker, workers=8) == []
        assert await run_pool((), worker, workers=8) == []
        assert await run_pool(range(0), worker, workers=8) == []
        assert chamadas == []
        # Menos itens que workers: ordem e índices iguais ao desenho cheio.
        assert await run_pool([10, 20], worker, workers=8) == [20, 40]
        assert await run_pool(range(3), worker, workers=32) == [0, 2, 4]

    asyncio.run(fluxo())


def test_pool_lote_conhecido_excecao_por_item_e_fatal():
    async def fluxo():
        async def worker(indice, item):
            if item == 2:
                raise ValueError("falha do item")
            return item

        resultado = await run_pool([1, 2, 3], worker, workers=8)
        assert resultado[0] == 1
        assert isinstance(resultado[1], ValueError)
        assert resultado[2] == 3

        with pytest.raises(ValueError, match="falha do item"):
            await run_pool([1, 2, 3], worker, workers=8, is_fatal=lambda exc: True)

    asyncio.run(fluxo())


def test_relatorio_compacto_mesmos_dados_e_legado_legivel(tmp_path):
    pasta = str(tmp_path / "album")
    Path(pasta).mkdir()

    async def fluxo():
        await relatorio.init_report(pasta, tipo="album", titulo="Debut", artista="Artist X")
        await relatorio.update_track_status(
            pasta, numero=1, item_id=1, titulo="Love Me", status="concluido", artista="Artist X"
        )

    asyncio.run(fluxo())
    texto = Path(pasta, ".report.json").read_text(encoding="utf-8")
    # Compacto: uma linha só (mais a quebra final), dados íntegros.
    assert texto.count("\n") == 1
    dados = json.loads(texto)
    assert dados["faixas"][0]["download"]["situacao"] == "concluido"

    # Relatório antigo indentado continua sendo lido e atualizado.
    Path(pasta, ".report.json").write_text(json.dumps(dados, indent=2), encoding="utf-8")

    async def fluxo2():
        await relatorio.update_track_status(
            pasta, numero=2, item_id=2, titulo="Two", status="concluido", artista="Artist X"
        )

    asyncio.run(fluxo2())
    dados = json.loads(Path(pasta, ".report.json").read_text(encoding="utf-8"))
    assert [faixa["id"] for faixa in dados["faixas"]] == ["1", "2"]


def test_relatorio_cancelamento_registra_faixa_e_propaga(tmp_path, monkeypatch):
    pasta = str(tmp_path / "album")
    Path(pasta).mkdir()
    import threading
    import time

    comecou = threading.Event()
    original = relatorio._atualizar_faixa_sync

    def lento(*args, **kwargs):
        comecou.set()
        time.sleep(0.05)
        return original(*args, **kwargs)

    monkeypatch.setattr(relatorio, "_atualizar_faixa_sync", lento)

    async def fluxo():
        await relatorio.init_report(pasta, tipo="album", titulo="Debut", artista="Artist X")
        tarefa = asyncio.create_task(
            relatorio.update_track_status(
                pasta, numero=1, item_id=1, titulo="Love Me", status="concluido", artista="Artist X"
            )
        )
        # Cancela com a atualização já rodando na thread: ela termina
        # inteira (thread + lock) e só então o cancelamento propaga.
        await asyncio.to_thread(comecou.wait)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        # A próxima atualização lê o relatório íntegro, sem perda.
        await relatorio.update_track_status(
            pasta, numero=2, item_id=2, titulo="Two", status="concluido", artista="Artist X"
        )

    asyncio.run(fluxo())
    dados = json.loads(Path(pasta, ".report.json").read_text(encoding="utf-8"))
    assert [faixa["id"] for faixa in dados["faixas"]] == ["1", "2"]
    assert all(faixa["download"]["situacao"] == "concluido" for faixa in dados["faixas"])


def test_relatorio_falha_apos_cancelamento_nao_encobre_cancelado(tmp_path, monkeypatch):
    pasta = str(tmp_path / "album")
    Path(pasta).mkdir()
    import threading
    import time

    comecou = threading.Event()

    def falhando(*args, **kwargs):
        comecou.set()
        time.sleep(0.05)
        raise OSError("disco cheio")

    monkeypatch.setattr(relatorio, "_atualizar_faixa_sync", falhando)

    async def fluxo():
        await relatorio.init_report(pasta, tipo="album", titulo="Debut", artista="Artist X")
        tarefa = asyncio.create_task(
            relatorio.update_track_status(
                pasta, numero=1, item_id=1, titulo="Love Me", status="concluido", artista="Artist X"
            )
        )
        await asyncio.to_thread(comecou.wait)
        tarefa.cancel()
        # O cancelamento já recebido manda: a falha de disco posterior
        # não o substitui por OSError.
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        # Sem cancelamento, a falha de gravação propaga como ela mesma.
        with pytest.raises(OSError, match="disco cheio"):
            await relatorio.update_track_status(
                pasta, numero=1, item_id=1, titulo="Love Me", status="concluido", artista="Artist X"
            )

    asyncio.run(fluxo())


def test_scan_ler_pasta_sentinela_curto_circuita(tmp_path, monkeypatch):
    pasta = tmp_path / "album"
    pasta.mkdir()
    monkeypatch.setattr(scan, "has_sentinel", lambda folder: True)
    monkeypatch.setattr(
        scan,
        "read_folder_metadata",
        lambda folder, vocabulario: pytest.fail("não devia ler metadados"),
    )
    assert scan._ler_pasta(pasta, None, rescan=False) == (True, None)
    # Com rescan, a sentinela não pula.
    monkeypatch.setattr(scan, "read_folder_metadata", lambda folder, vocabulario: "meta")
    assert scan._ler_pasta(pasta, None, rescan=True) == (False, "meta")


def test_ratio_e_pillow_resolvem_uma_vez(monkeypatch):
    # Sem rapidfuzz/Pillow ou com eles, o resultado é estável e a
    # resolução fica cacheada (sem import falho repetido por chamada).
    assert scan._ratio("album", "album") == 1.0
    assert scan._fuzz_resolvido is True
    primeiro = scan._ratio("album titulo", "album titulo!")
    assert scan._ratio("album titulo", "album titulo!") == primeiro

    certeza._pillow()
    assert certeza._pillow_resolvido is True
    assert certeza._pillow() is certeza._pillow_cache
