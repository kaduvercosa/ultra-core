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
    # A atualização foi para o diário (append), não reescreveu o
    # snapshot: a leitura mesclada vê a faixa concluída.
    assert Path(pasta, ".report.json.journal").is_file()
    dados = relatorio.ler_relatorio(pasta)
    assert dados["faixas"][0]["download"]["situacao"] == "concluido"
    # Finalizar compacta: snapshot compacto (uma linha) e sem diário.
    asyncio.run(relatorio.finalize_report(pasta, completo=True))
    texto = Path(pasta, ".report.json").read_text(encoding="utf-8")
    assert texto.count("\n") == 1
    assert not Path(pasta, ".report.json.journal").exists()
    dados = json.loads(texto)
    assert dados["faixas"][0]["download"]["situacao"] == "concluido"

    # Relatório antigo indentado continua sendo lido e atualizado.
    Path(pasta, ".report.json").write_text(json.dumps(dados, indent=2), encoding="utf-8")

    async def fluxo2():
        await relatorio.update_track_status(
            pasta, numero=2, item_id=2, titulo="Two", status="concluido", artista="Artist X"
        )

    asyncio.run(fluxo2())
    dados = relatorio.ler_relatorio(pasta)
    assert [faixa["id"] for faixa in dados["faixas"]] == ["1", "2"]


def test_relatorio_cancelamento_registra_faixa_e_propaga(tmp_path, monkeypatch):
    pasta = str(tmp_path / "album")
    Path(pasta).mkdir()
    import threading
    import time

    comecou = threading.Event()
    original = relatorio._atualizar_faixas_sync

    def lento(*args, **kwargs):
        comecou.set()
        time.sleep(0.05)
        return original(*args, **kwargs)

    monkeypatch.setattr(relatorio, "_atualizar_faixas_sync", lento)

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
    dados = relatorio.ler_relatorio(pasta)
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

    monkeypatch.setattr(relatorio, "_atualizar_faixas_sync", falhando)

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
    # Sentinela e áudios vêm do inventário da descoberta (sem stat).
    item = scan.InventarioPasta(pasta, (pasta / "01.flac",), tem_sentinela=True)
    monkeypatch.setattr(
        scan,
        "read_folder_metadata",
        lambda folder, vocabulario, audios=None: pytest.fail("não devia ler metadados"),
    )
    assert scan._ler_pasta(item, None, rescan=False) == (True, None)
    # Com rescan, a sentinela não pula.
    monkeypatch.setattr(
        scan, "read_folder_metadata", lambda folder, vocabulario, audios=None: "meta"
    )
    assert scan._ler_pasta(item, None, rescan=True) == (False, "meta")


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


def test_relatorio_concorrente_coalesce_numa_gravacao(tmp_path, monkeypatch):
    pasta = str(tmp_path / "playlist")
    Path(pasta).mkdir()
    gravacoes = []
    original = relatorio._save_report

    def contando(*args, **kwargs):
        gravacoes.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(relatorio, "_save_report", contando)

    async def fluxo():
        await relatorio.init_report(
            pasta,
            tipo="playlist",
            titulo="P",
            faixas_previstas=[
                {"numero": i, "id": i, "titulo": f"F{i}"} for i in range(1, 51)
            ],
        )
        gravacoes.clear()
        await asyncio.gather(
            *[
                relatorio.update_track_status(
                    pasta, numero=i, item_id=i, titulo=f"F{i}", status="concluido", artista="A"
                )
                for i in range(1, 51)
            ]
        )

    asyncio.run(fluxo())
    # As 50 faixas paralelas viraram um lote só: uma linha de diário
    # com fsync, nenhuma reescrita do snapshot inteiro.
    assert len(gravacoes) == 0
    linhas = Path(pasta, ".report.json.journal").read_text(encoding="utf-8").splitlines()
    assert len(linhas) == 1
    dados = relatorio.ler_relatorio(pasta)
    assert dados["progresso"]["resumo"] == {
        "total": 50,
        "concluidas": 50,
        "puladas": 0,
        "falhas": 0,
        "pendentes": 0,
    }


def test_relatorio_cache_respeita_escrita_externa_e_falha(tmp_path, monkeypatch):
    pasta = str(tmp_path / "album")
    Path(pasta).mkdir()

    async def fluxo():
        await relatorio.init_report(pasta, tipo="album", titulo="Debut", artista="Artist X")
        await relatorio.update_track_status(
            pasta, numero=1, item_id=1, titulo="Love Me", status="concluido", artista="Artist X"
        )
        # Outro processo regrava o arquivo (troca atômica): o cache
        # tem de perceber pela assinatura e preservar o que ele pôs.
        caminho = Path(pasta, ".report.json")
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        dados["identificacao"]["titulo"] = "Título externo"
        temporario = Path(pasta, ".externo.tmp")
        temporario.write_text(json.dumps(dados), encoding="utf-8")
        temporario.replace(caminho)
        await relatorio.update_track_status(
            pasta, numero=2, item_id=2, titulo="Two", status="concluido", artista="Artist X"
        )
        dados = relatorio.ler_relatorio(pasta)
        assert dados["identificacao"]["titulo"] == "Título externo"
        assert [f["id"] for f in dados["faixas"]] == ["1", "2"]

        # Falha de gravação não deixa estado fantasma no cache: a
        # faixa que falhou não aparece, e a tentativa seguinte grava.
        original = relatorio._anexar_journal
        monkeypatch.setattr(
            relatorio, "_anexar_journal", lambda *a, **k: (_ for _ in ()).throw(OSError("disco"))
        )
        with pytest.raises(OSError, match="disco"):
            await relatorio.update_track_status(
                pasta, numero=3, item_id=3, titulo="Three", status="concluido", artista="Artist X"
            )
        monkeypatch.setattr(relatorio, "_anexar_journal", original)
        dados = relatorio.ler_relatorio(pasta)
        assert [f["id"] for f in dados["faixas"]] == ["1", "2"]
        await relatorio.update_track_status(
            pasta, numero=3, item_id=3, titulo="Three", status="concluido", artista="Artist X"
        )
        dados = relatorio.ler_relatorio(pasta)
        assert [f["id"] for f in dados["faixas"]] == ["1", "2", "3"]

    asyncio.run(fluxo())


def test_relatorio_cancelamento_na_fila_e_do_lider(tmp_path, monkeypatch):
    pasta = str(tmp_path / "album")
    Path(pasta).mkdir()
    import threading

    comecou = threading.Event()
    liberar = threading.Event()
    original = relatorio._atualizar_faixas_sync
    chamadas = []

    def lento(path, pedidos):
        chamadas.append(len(pedidos))
        if len(chamadas) == 1:
            comecou.set()
            liberar.wait(5)
        return original(path, pedidos)

    monkeypatch.setattr(relatorio, "_atualizar_faixas_sync", lento)

    async def fluxo():
        await relatorio.init_report(pasta, tipo="album", titulo="Debut", artista="Artist X")
        lider = asyncio.create_task(
            relatorio.update_track_status(
                pasta, numero=1, item_id=1, titulo="Um", status="concluido", artista="Artist X"
            )
        )
        await asyncio.to_thread(comecou.wait)
        seguidor = asyncio.create_task(
            relatorio.update_track_status(
                pasta, numero=2, item_id=2, titulo="Dois", status="concluido", artista="Artist X"
            )
        )
        terceiro = asyncio.create_task(
            relatorio.update_track_status(
                pasta, numero=3, item_id=3, titulo="Três", status="concluido", artista="Artist X"
            )
        )
        await asyncio.sleep(0.05)
        # Seguidor cancelado ainda na fila: não é registrado.
        seguidor.cancel()
        with pytest.raises(asyncio.CancelledError):
            await seguidor
        # Líder cancelado com o lote gravando: o lote termina, o
        # terceiro (na fila) é processado e só então o cancelamento
        # do líder propaga.
        lider.cancel()
        liberar.set()
        with pytest.raises(asyncio.CancelledError):
            await lider
        await terceiro

    asyncio.run(fluxo())
    dados = relatorio.ler_relatorio(pasta)
    assert [f["id"] for f in dados["faixas"]] == ["1", "3"]


def test_ratio_acima_equivale_ao_ratio():
    pares = [
        ("album titulo", "album titulo!"),
        ("album titulo", "outro nome qualquer"),
        ("a", "abcdefghijklmnopqrstuvwxyz"),
        ("mesmo", "mesmo"),
        ("", "algo"),
        ("titulo comprido de album", "titulo comprido de albun"),
    ]
    for a, b in pares:
        for limiar in (0.0, 0.5, 0.85, 0.99, 1.0):
            esperado = scan._ratio(a, b)
            obtido = scan._ratio_acima(a, b, limiar)
            if esperado >= limiar:
                assert obtido == esperado
            else:
                assert obtido is None


def test_serializar_organizado_identico_ao_dumps():
    report = {
        "tipo": "playlist",
        "identificacao": {"titulo": "Álbum 🎵", "artista": "A"},
        "progresso": {"resumo": {"total": 2, "concluidas": 1}},
        "extra": {"taxa": 96.0, "aninhado": {"x": [1, 2.5, None, True]}},
        "faixas": [
            {"numero": 1, "id": "1", "identificacao": {"titulo": "Um"}},
            {"numero": 2, "id": "2", "identificacao": {"titulo": "Dois"}},
        ],
        "resumo": {"total": 2, "baixadas": 1},
    }
    fragmentos = {}
    esperado = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
    assert relatorio._serializar_organizado(report, fragmentos) == esperado
    assert len(fragmentos) == 2
    # Reuso: segunda serialização idêntica sem reserializar faixas.
    assert relatorio._serializar_organizado(report, fragmentos) == esperado
