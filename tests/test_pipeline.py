"""Pipeline compartilhado (ultra_core.pipeline); testes offline."""

from __future__ import annotations

import asyncio
import contextlib
import threading

import pytest

from ultra_core.letras.engine import LyricsEngine
from ultra_core.letras.provedores import (
    ORDEM_PROVEDORES_LETRA,
    PROVEDORES_DE_LETRA,
    ordem_provedores_de_letra,
)
from ultra_core.pipeline import (
    ETAPA_ATALHO,
    ETAPAS_PIPELINE,
    GanchosPipeline,
    ItemPlano,
    decisao_existente,
    executar_pipeline,
    resumir_pipeline,
    selecionar_retry,
    texto_resumo_pipeline,
)


def rodar(coro):
    return asyncio.run(coro)


def test_ordem_provedores_nativa_primeiro_externas_fixas():
    assert ORDEM_PROVEDORES_LETRA == (
        "nativa",
        "lrcred",
        "betterlyrics",
        "binilyrics",
        "musixmatch",
        "unison",
        "lyricsplus",
        "simpmusic",
        "lrclib",
        "kugou",
        "megalobiz",
    )
    # Instância publicada (nativa qobuz) e motor seguem a mesma ordem.
    assert ordem_provedores_de_letra() == PROVEDORES_DE_LETRA
    assert ordem_provedores_de_letra("tidal")[0] == "tidal"
    assert ordem_provedores_de_letra("deezer")[1:] == PROVEDORES_DE_LETRA[1:]
    assert tuple(p.removeprefix("_provider_") for p in LyricsEngine.PROVIDERS) == (PROVEDORES_DE_LETRA)
    with pytest.raises(ValueError):
        ordem_provedores_de_letra("lrclib")
    with pytest.raises(ValueError):
        ordem_provedores_de_letra("")


def test_decisao_existente_e_force():
    assert decisao_existente(ItemPlano(1, existente="completo")) == "pular"
    assert decisao_existente(ItemPlano(1, existente="incompleto")) == "completar"
    assert decisao_existente(ItemPlano(1)) == "baixar"
    assert decisao_existente(ItemPlano(1, existente="completo", forcar=True)) == "baixar"
    with pytest.raises(ValueError):
        ItemPlano(1, existente="quase")


def test_etapas_canonicas_tem_chave_atalho():
    assert set(ETAPAS_PIPELINE) == set(ETAPA_ATALHO)
    assert ETAPAS_PIPELINE[0] == "plano" and ETAPAS_PIPELINE[-1] == "resumo"


def test_pre_busca_paralela_ao_download_e_entrega_depois():
    ordem: list[str] = []

    async def pre_capa(item):
        ordem.append("pre_capa:inicio")
        await asyncio.sleep(0.01)
        ordem.append("pre_capa:fim")
        return b"capa"

    async def pre_letra(item):
        ordem.append("pre_letra:inicio")
        await asyncio.sleep(0.01)
        return {"provedor": "LrcRed", "sincronizada": True}

    async def baixar(item):
        ordem.append("download:inicio")
        await asyncio.sleep(0.05)
        ordem.append("download:fim")

    async def entregar_capa(item, capa):
        ordem.append(f"entrega_capa:{capa!r}")

    async def entregar_letra(item, letra):
        ordem.append("entrega_letra")

    async def tags(item):
        ordem.append("tags")

    async def organizar(item):
        ordem.append("organizar")

    ganchos = GanchosPipeline(
        pre_capa=pre_capa,
        pre_letra=pre_letra,
        baixar=baixar,
        entregar_capa=entregar_capa,
        entregar_letra=entregar_letra,
        tags=tags,
        organizar=organizar,
    )
    [resultado] = rodar(executar_pipeline([ItemPlano(1, "A — B")], ganchos))
    assert resultado.estado == "pronta"
    assert resultado.provedor_letra == "LrcRed" and resultado.sincronizada is True
    # Pré-busca sobrepôs o download e terminou antes dele; entrega só depois.
    assert ordem.index("pre_capa:fim") < ordem.index("download:fim")
    assert ordem.index("download:fim") < ordem.index("entrega_capa:b'capa'")
    assert ordem[-3:] == ["entrega_letra", "tags", "organizar"]


def test_existente_completo_pula_sem_ganchos_e_incompleto_completa():
    chamadas: list[str] = []

    async def baixar(item):
        chamadas.append(f"baixar{item.indice}")

    async def pre_letra(item):
        chamadas.append(f"letra{item.indice}")
        return {"provedor": "LRCLIB", "sincronizada": True}

    ganchos = GanchosPipeline(baixar=baixar, pre_letra=pre_letra)
    itens = [
        ItemPlano(1, existente="completo"),
        ItemPlano(2, existente="incompleto"),
        ItemPlano(3, existente="completo", forcar=True),
    ]
    resultados = rodar(executar_pipeline(itens, ganchos))
    assert [r.estado for r in resultados] == ["ja_existia", "pronta", "pronta"]
    assert chamadas == ["letra2", "letra3", "baixar3"]


def test_falha_download_isolada_e_falha_pos_vira_parcial():
    async def baixar(item):
        if item.indice == 2:
            raise RuntimeError("rede caiu")

    async def tags(item):
        if item.indice == 3:
            raise RuntimeError("tags somente leitura")

    eventos: list[tuple[int, str, str]] = []
    ganchos = GanchosPipeline(
        baixar=baixar,
        tags=tags,
        ao_evento=lambda i, e, d: eventos.append((i, e, d)),
    )
    resultados = rodar(executar_pipeline([ItemPlano(i) for i in (1, 2, 3)], ganchos, workers=3))
    assert [r.estado for r in resultados] == ["pronta", "falha", "parcial"]
    assert resultados[1].erro == "rede caiu"
    assert "tags" in (resultados[2].erro or "")
    assert selecionar_retry(resultados) == [2, 3]
    assert resumir_pipeline(resultados) == {
        "total": 3,
        "pronta": 1,
        "ja_existia": 0,
        "parcial": 1,
        "falha": 1,
    }
    assert "3 item(ns)" in texto_resumo_pipeline(resultados)
    assert (2, "resumo", "falha") in eventos


def test_capa_album_uma_busca_reaproveitada():
    buscas: list[int] = []
    entregas: list[tuple[int, object]] = []

    async def pre_capa(item):
        buscas.append(item.indice)
        await asyncio.sleep(0.01)
        return b"capa-album"

    async def entregar_capa(item, capa):
        entregas.append((item.indice, capa))

    itens = [ItemPlano(i, grupo_capa="album-1") for i in (1, 2, 3)]
    resultados = rodar(
        executar_pipeline(itens, GanchosPipeline(pre_capa=pre_capa, entregar_capa=entregar_capa), workers=3)
    )
    assert buscas == [1]  # uma busca só, reaproveitada nas três faixas
    assert [r.capa for r in resultados] == [b"capa-album"] * 3
    assert entregas == [(1, b"capa-album"), (2, b"capa-album"), (3, b"capa-album")]
    assert all("pre_capa" in r.etapas for r in resultados)


def test_capa_playlist_agrupa_por_album_intercalada_e_parcial():
    buscas: list[object] = []

    async def pre_capa(item):
        buscas.append(item.grupo_capa)
        return f"capa-{item.grupo_capa}".encode()

    # Playlist intercalada A/B/A/B e parcial (só parte de cada álbum):
    # agrupa pelo álbum da faixa, não pela posição na playlist.
    itens = [
        ItemPlano(1, grupo_capa="album-a"),
        ItemPlano(2, grupo_capa="album-b"),
        ItemPlano(3, grupo_capa="album-a"),
        ItemPlano(4, grupo_capa="album-b"),
        ItemPlano(5, grupo_capa="album-a"),
    ]
    resultados = rodar(executar_pipeline(itens, GanchosPipeline(pre_capa=pre_capa), workers=2))
    assert sorted(buscas) == ["album-a", "album-b"]
    assert [r.capa for r in resultados] == [
        b"capa-album-a",
        b"capa-album-b",
        b"capa-album-a",
        b"capa-album-b",
        b"capa-album-a",
    ]


def test_capa_avulsa_busca_so_a_dela_e_pulado_nao_dispara_grupo():
    buscas: list[int] = []

    async def pre_capa(item):
        buscas.append(item.indice)
        return b"capa"

    itens = [
        ItemPlano(1),  # avulsa: busca própria
        ItemPlano(2),  # avulsa: outra busca, sem grupo para reaproveitar
        ItemPlano(3, existente="completo", grupo_capa="album-1"),  # pulado
        ItemPlano(4, grupo_capa="album-1"),
        ItemPlano(5, grupo_capa="album-1"),
    ]
    resultados = rodar(executar_pipeline(itens, GanchosPipeline(pre_capa=pre_capa)))
    assert buscas == [1, 2, 4]  # pulado não dispara; grupo busca no 1º que precisa
    assert resultados[2].estado == "ja_existia" and resultados[2].capa is None
    with pytest.raises(ValueError):
        ItemPlano(6, grupo_capa=["album"])  # grupo precisa ser hashável


def test_capa_grupo_falha_aviso_unico_e_falha_item_nao_rebusca():
    buscas: list[int] = []

    async def pre_capa(item):
        buscas.append(item.indice)
        await asyncio.sleep(0.02)
        raise RuntimeError("Apple fora do ar")

    async def baixar(item):
        if item.indice == 1:
            raise RuntimeError("rede caiu")  # falha antes da capa voltar

    itens = [ItemPlano(i, grupo_capa="album-1") for i in (1, 2, 3)]
    resultados = rodar(executar_pipeline(itens, GanchosPipeline(pre_capa=pre_capa, baixar=baixar)))
    assert buscas == [1]  # nem a falha do item nem a da capa rebuscam
    assert [r.estado for r in resultados] == ["falha", "pronta", "pronta"]
    avisos = [aviso for r in resultados for aviso in r.avisos if "pre_capa" in aviso]
    assert len(avisos) == 1  # aviso único, sem repetir por faixa
    assert all(r.capa is None for r in resultados)


def test_capa_grupo_cancelamento_sem_orfa():
    canceladas: list[str] = []

    async def pre_capa(item):
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            canceladas.append("capa")
            raise

    async def baixar(item):
        await asyncio.sleep(60)

    async def cenario():
        tarefa = asyncio.ensure_future(
            executar_pipeline(
                [ItemPlano(i, grupo_capa="album-1") for i in (1, 2, 3)],
                GanchosPipeline(pre_capa=pre_capa, baixar=baixar),
                workers=2,
            )
        )
        await asyncio.sleep(0.05)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        pendentes = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        assert pendentes == []

    rodar(cenario())
    assert canceladas == ["capa"]  # uma busca, cancelada uma vez


def test_falha_pre_busca_e_aviso_nao_erro():
    async def pre_capa(item):
        raise RuntimeError("Apple fora do ar")

    async def baixar(item):
        return None

    [resultado] = rodar(executar_pipeline([ItemPlano(1)], GanchosPipeline(pre_capa=pre_capa, baixar=baixar)))
    assert resultado.estado == "pronta"
    assert resultado.capa is None
    assert any("pre_capa" in aviso for aviso in resultado.avisos)


def test_paralelo_preserva_ordem_e_teto_download():
    em_voo = 0
    teto = 0

    async def baixar(item):
        nonlocal em_voo, teto
        em_voo += 1
        teto = max(teto, em_voo)
        await asyncio.sleep(0.02 * (5 - item.indice))
        em_voo -= 1

    resultados = rodar(
        executar_pipeline(
            [ItemPlano(i) for i in range(1, 6)],
            GanchosPipeline(baixar=baixar),
            workers=2,
        )
    )
    assert [r.indice for r in resultados] == [1, 2, 3, 4, 5]
    assert teto == 2
    assert all(r.estado == "pronta" for r in resultados)


def test_sequencial_sem_sobreposicao():
    ordem: list[str] = []

    async def baixar(item):
        ordem.append(f"download{item.indice}")

    async def tags(item):
        ordem.append(f"tags{item.indice}")

    rodar(
        executar_pipeline(
            [ItemPlano(1), ItemPlano(2)],
            GanchosPipeline(baixar=baixar, tags=tags),
            workers=1,
        )
    )
    assert ordem == ["download1", "tags1", "download2", "tags2"]


def test_pos_libera_vaga_download():
    # Item 1 preso nas tags não pode segurar o download do item 2.
    liberou_tags = asyncio.Event()
    baixou_2 = asyncio.Event()

    async def baixar(item):
        if item.indice == 2:
            baixou_2.set()

    async def tags(item):
        if item.indice == 1:
            await liberou_tags.wait()

    async def cenario():
        tarefa = asyncio.ensure_future(
            executar_pipeline(
                [ItemPlano(1), ItemPlano(2)],
                GanchosPipeline(baixar=baixar, tags=tags),
                workers=2,
                vagas_pos=1,
            )
        )
        await asyncio.wait_for(baixou_2.wait(), timeout=1)
        liberou_tags.set()
        return await tarefa

    resultados = rodar(cenario())
    assert [r.estado for r in resultados] == ["pronta", "pronta"]


def test_cancelamento_cancela_pre_busca_sem_orfa():
    canceladas: list[str] = []

    async def pre_letra(item):
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            canceladas.append("letra")
            raise

    async def baixar(item):
        await asyncio.sleep(60)

    async def cenario():
        tarefa = asyncio.ensure_future(
            executar_pipeline(
                [ItemPlano(1)],
                GanchosPipeline(pre_letra=pre_letra, baixar=baixar),
            )
        )
        await asyncio.sleep(0.05)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        pendentes = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        assert pendentes == []

    rodar(cenario())
    assert canceladas == ["letra"]


def test_fatal_propaga_e_vazio_e_validacao():
    async def baixar(item):
        raise RuntimeError("disco cheio")

    with pytest.raises(RuntimeError, match="disco cheio"):
        rodar(
            executar_pipeline(
                [ItemPlano(1)],
                GanchosPipeline(baixar=baixar),
                is_fatal=lambda e: "disco" in str(e),
            )
        )
    assert rodar(executar_pipeline([], GanchosPipeline())) == []
    with pytest.raises(ValueError):
        rodar(executar_pipeline([ItemPlano(1)], GanchosPipeline(), workers=0))


def test_fatal_no_pos_encerra_lote():
    baixados: list[int] = []

    async def baixar(item):
        baixados.append(item.indice)

    async def tags(item):
        raise OSError("disco cheio")

    with pytest.raises(OSError, match="disco cheio"):
        rodar(
            executar_pipeline(
                [ItemPlano(1), ItemPlano(2)],
                GanchosPipeline(baixar=baixar, tags=tags),
                is_fatal=lambda e: isinstance(e, OSError),
            )
        )
    assert baixados == [1]


def test_base_exception_cancela_pre_busca_sem_orfa():
    canceladas: list[str] = []

    async def pre_letra(item):
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            canceladas.append("letra")
            raise

    async def baixar(item):
        raise KeyboardInterrupt

    async def cenario():
        try:
            await executar_pipeline(
                [ItemPlano(1)],
                GanchosPipeline(pre_letra=pre_letra, baixar=baixar),
            )
        except KeyboardInterrupt:
            pass
        else:
            raise AssertionError("KeyboardInterrupt não propagou")
        pendentes = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        assert pendentes == []

    def alvo() -> None:
        with contextlib.suppress(KeyboardInterrupt):
            rodar(cenario())

    fio = threading.Thread(target=alvo)
    fio.start()
    fio.join(timeout=10)
    assert not fio.is_alive()
    assert canceladas == ["letra"]


def test_classificador_que_levanta_e_fatal():
    async def baixar(item):
        raise RuntimeError("rede caiu")

    def classificador(erro):
        raise ValueError("classificador quebrado")

    with pytest.raises(ValueError, match="classificador quebrado"):
        rodar(
            executar_pipeline(
                [ItemPlano(1), ItemPlano(2)],
                GanchosPipeline(baixar=baixar),
                is_fatal=classificador,
            )
        )


def test_fatal_preserva_contexto_original():
    async def baixar(item):
        try:
            raise OSError("origem")
        except OSError:
            raise RuntimeError("fatal")  # noqa: B904 - contexto é o teste

    async def cenario():
        with pytest.raises(RuntimeError, match="fatal") as info:
            await executar_pipeline(
                [ItemPlano(1)],
                GanchosPipeline(baixar=baixar),
                is_fatal=lambda e: isinstance(e, RuntimeError),
            )
        assert isinstance(info.value.__context__, OSError)
        assert info.value.__cause__ is None
        assert info.value.__suppress_context__ is False

    rodar(cenario())


def test_interrupcao_nao_comeca_download_novo_durante_limpeza():
    baixados: list[int] = []
    limpeza_comecou = asyncio.Event()
    liberar_limpeza = asyncio.Event()

    async def pre_letra(item):
        if item.indice != 1:
            await asyncio.sleep(60)
            return
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            limpeza_comecou.set()
            await liberar_limpeza.wait()
            raise

    async def baixar(item):
        baixados.append(item.indice)
        if item.indice == 1:
            raise KeyboardInterrupt
        await asyncio.sleep(0.05)

    async def cenario():
        tarefa = asyncio.ensure_future(
            executar_pipeline(
                [ItemPlano(i) for i in (1, 2, 3)],
                GanchosPipeline(pre_letra=pre_letra, baixar=baixar),
                workers=2,
            )
        )
        await asyncio.wait_for(limpeza_comecou.wait(), timeout=1)
        await asyncio.sleep(0.05)
        liberar_limpeza.set()
        try:
            await tarefa
        except KeyboardInterrupt:
            pendentes = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            return "interrompido" if not pendentes else f"órfãs: {pendentes}"
        return "sem interrupção"

    # KeyboardInterrupt fora da thread principal: no runner do
    # pytest ele abortaria a suíte inteira em vez de ser o desfecho.
    desfecho: list[str] = []

    def alvo() -> None:
        try:
            desfecho.append(rodar(cenario()))
        except KeyboardInterrupt:
            desfecho.append("interrompido")

    fio = threading.Thread(target=alvo)
    fio.start()
    fio.join(timeout=10)
    assert desfecho == ["interrompido"]
    assert 3 not in baixados


def test_capa_dois_grupos_cancelamento_na_limpeza_sem_orfa():
    # Cancelar de novo durante a limpeza dos dois grupos não pode
    # propagar na primeira busca e deixar a segunda órfã.
    limpeza: dict[str, asyncio.Event] = {}
    liberar: dict[str, asyncio.Event] = {}

    async def pre_capa(item):
        grupo = str(item.grupo_capa)
        limpeza.setdefault(grupo, asyncio.Event())
        liberar.setdefault(grupo, asyncio.Event())
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            limpeza[grupo].set()
            await liberar[grupo].wait()
            raise

    async def baixar(item):
        await asyncio.sleep(60)

    async def cenario():
        tarefa = asyncio.ensure_future(
            executar_pipeline(
                [
                    ItemPlano(1, grupo_capa="album-a"),
                    ItemPlano(2, grupo_capa="album-b"),
                    ItemPlano(3, grupo_capa="album-a"),
                    ItemPlano(4, grupo_capa="album-b"),
                ],
                GanchosPipeline(pre_capa=pre_capa, baixar=baixar),
                workers=2,
            )
        )
        await asyncio.sleep(0.05)
        tarefa.cancel()
        await asyncio.wait_for(
            asyncio.gather(*(limpeza[g].wait() for g in ("album-a", "album-b"))), timeout=1
        )
        tarefa.cancel()  # segundo cancelamento, já na limpeza
        liberar["album-a"].set()
        await asyncio.sleep(0.05)
        assert not tarefa.done()  # album-b ainda limpando: não propaga
        liberar["album-b"].set()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        pendentes = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        assert pendentes == []

    rodar(cenario())


def test_capa_primeiro_antes_do_audio_e_letra_paralela():
    ordem = []

    async def pre_capa(item):
        await asyncio.sleep(0.03)
        ordem.append("capa")
        return b"capa"

    async def pre_letra(item):
        ordem.append("letra-inicio")
        await asyncio.sleep(0.01)
        ordem.append("letra")
        return {"provedor": "LRCLIB", "sincronizada": True}

    async def baixar(item):
        ordem.append("audio")

    [resultado] = rodar(
        executar_pipeline(
            [ItemPlano(1)],
            GanchosPipeline(pre_capa=pre_capa, pre_letra=pre_letra, baixar=baixar),
        )
    )
    assert resultado.estado == "pronta"
    # Capa conclui antes do primeiro byte; letra não serializa atrás dela.
    assert ordem.index("capa") < ordem.index("audio")
    assert ordem.index("letra") < ordem.index("capa")


def test_capa_demorada_prazo_libera_audio_e_avisa():
    ordem = []

    async def pre_capa(item):
        await asyncio.sleep(0.3)
        ordem.append("capa")
        return b"capa"

    async def baixar(item):
        ordem.append("audio")

    [resultado] = rodar(
        executar_pipeline(
            [ItemPlano(1)],
            GanchosPipeline(pre_capa=pre_capa, baixar=baixar),
            prazo_capa_s=0.05,
        )
    )
    assert resultado.estado == "pronta"
    assert ordem[0] == "audio"  # prazo nomeado: lote não trava
    assert any("áudio começou sem esperar" in a for a in resultado.avisos)
    assert resultado.capa == b"capa"  # busca seguiu e entregou no pós


def test_existente_completo_nao_busca_capa_nem_baixa():
    chamadas = []

    async def pre_capa(item):
        chamadas.append("capa")
        return b"capa"

    async def baixar(item):
        chamadas.append("audio")

    [resultado] = rodar(
        executar_pipeline(
            [ItemPlano(1, existente="completo")],
            GanchosPipeline(pre_capa=pre_capa, baixar=baixar),
        )
    )
    assert resultado.estado == "ja_existia"
    assert chamadas == []


def test_capa_grupo_prazo_aviso_unico():
    buscas: list[int] = []

    async def pre_capa(item):
        buscas.append(item.indice)
        await asyncio.sleep(0.2)
        return b"capa"

    itens = [ItemPlano(i, grupo_capa="album-1") for i in (1, 2, 3)]
    resultados = rodar(
        executar_pipeline(itens, GanchosPipeline(pre_capa=pre_capa), workers=3, prazo_capa_s=0.01)
    )
    assert buscas == [1]
    avisos = [a for r in resultados for a in r.avisos if "demorou" in a]
    assert len(avisos) == 1
    assert [r.capa for r in resultados] == [b"capa"] * 3


def test_gancho_que_devolve_erro_sem_levantar_e_parcial_nunca_pronta():
    # Erro de letras devolvido no resultado (sem exceção) não pode
    # sair como pronta/concluída: parcial p/ resumo e retry.
    async def cenario():
        async def baixar(item):
            return None

        async def pre_letra(item):
            return {"provedor": "Musixmatch", "sincronizada": True}

        async def entregar_letra(item, letra):
            return {
                "success": False,
                "error": "_deliver: unexpected keyword argument",
                "incompleto": True,
                "parcial": True,
            }

        plano = [ItemPlano(indice=0, nome="Faixa")]
        resultados = await executar_pipeline(
            plano,
            GanchosPipeline(baixar=baixar, pre_letra=pre_letra, entregar_letra=entregar_letra),
            workers=1,
        )
        assert resultados[0].estado == "parcial"
        assert resultados[0].tentavel_retry
        assert "unexpected keyword" in (resultados[0].erro or "")
        assert resumir_pipeline(resultados)["parcial"] == 1

    asyncio.run(cenario())
