"""Progresso escalonado do Atalho no papel do ultra-core (2026-12-25).

Desenho aprovado por Eduardo: no Atalho, progresso escalonado igual
ao terminal -- ``[01/10] Blue Moon - Download/Capa/Letra/
LRCRED - sincronizada/Tags/Pronta ✓`` (provedor + sincronia numa
tela só, nunca fonte e sync separados), nome da música no lugar de
``Faixa 01``, nome longo cortado com ``…`` e etapa sempre inteira,
tudo em até 32 caracteres. Paralelo: buffer ordenado por item --
etapas completas de uma faixa/vídeo antes das do próximo, na ordem
total (numeração geral no misto), 1 s por tela, sem intercalar e
sem descartar/coalescer etapa; Pronta/Falha na ordem do item.
``%`` só no anel.

Quem emite o banner é o programa dono (qobuz/tidal), inclusive
delegado em sessão externa. O ultra-core, como orquestrador, prova
aqui que: passa sessão/posição/modo/base do anel sem zerar, não
sobrescreve o andamento durante a delegação, preserva a tela
escalonada no andamento compartilhado sem mutilar a etapa, não
vaza heartbeat/progresso no terminal e fecha com o resumo final
único em texto puro (``Artista — Título``, contagem uma vez só) no
direto misto Qobuz+Tidal, na fila e no retry.
"""

from __future__ import annotations

import json

import pytest

from ultra_core.atalho import (
    FilaTelasEtapa,
    etapa_escalonada,
    etapa_letra,
    tela_etapa_escalonada,
    titulo_andamento,
)
from ultra_core.fila import ENV_ANEL, ENV_MODO, ENV_POSICAO, ENV_SESSAO, FilaCompartilhada
from ultra_core.orquestrador import consumo, retry
from ultra_core.orquestrador.config import ler_config
from ultra_core.orquestrador.consumo import baixar_fila

pytestmark = pytest.mark.unit


def test_tela_escalonada_exemplos_do_desenho():
    etapas = ["Download", "Capa", "Letra", "Tags", "Pronta ✓"]
    telas = [tela_etapa_escalonada(1, 10, "Blue Moon", etapa) for etapa in etapas]
    assert telas == [f"[01/10] Blue Moon - {etapa}" for etapa in etapas]
    # Letra: provedor + sincronia numa tela só; nome corta p/ caber.
    tela_letra = tela_etapa_escalonada(1, 10, "Blue Moon", etapa_letra("LRCRED", sincronizada=True))
    assert tela_letra.endswith(" - LRCRED - sincronizada")
    assert "…" in tela_letra
    assert all(len(tela) <= 32 for tela in [*telas, tela_letra])


def test_tela_escalonada_fases_e_fonte_livre():
    assert etapa_escalonada("baixando") == "Download"
    assert etapa_escalonada("capa") == "Capa"
    assert etapa_escalonada("sync") == "Letra - sincronizada"
    assert etapa_escalonada("letra", "LRCRED - sincronizada") == "LRCRED - sincronizada"
    assert etapa_escalonada("desconhecida") == ""
    assert tela_etapa_escalonada(2, 10, "Segunda", fase="tags") == "[02/10] Segunda - Tags"
    # Sem etapa conhecida não há tela escalonada: vale a rotação.
    assert tela_etapa_escalonada(2, 10, "Segunda", fase="???") == ""


def test_etapa_letra_provedor_e_sincronia_numa_tela_so():
    # Correção Eduardo 2026-12-25: provedor + sincronizada juntos,
    # nunca telas separadas de fonte e sync.
    assert etapa_letra("LRCRED", sincronizada=True) == "LRCRED - sincronizada"
    assert etapa_letra("LrcRed", sincronizada=False) == "LrcRed - não sincronizada"
    assert etapa_letra("Musixmatch", sincronizada=True) == "Musixmatch - sincronizada"
    assert etapa_letra(sem_letra=True) == "Sem letra"
    assert etapa_letra("LRCRED", sincronizada=True, traducao=True) == "LRCRED - sync + tradução"
    assert etapa_letra(traducao=True) == "Tradução"
    # Nome longo encurta com …, etapa (provedor + sincronia) inteira.
    for provedor, sincronizada in (("LRCRED", True), ("LrcRed", False), ("Musixmatch", True)):
        etapa = etapa_letra(provedor, sincronizada=sincronizada)
        tela = tela_etapa_escalonada(1, 10, "Um Nome de Música Extremamente Longo", etapa)
        assert len(tela) <= 32
        assert tela.endswith(f" - {etapa}")
        assert "…" in tela
    # Andamento compartilhado preserva provedor + sincronia.
    gravado = titulo_andamento("[01/10] Blue Moon - LRCRED - sincronizada")
    assert len(gravado) <= 32
    assert gravado.endswith(" - LRCRED - sincronizada")
    assert "Blue" in gravado
    # Provedor longo: faixa continua identificada no paralelo.
    fila = FilaTelasEtapa()
    fila.enfileirar("a|1", numero=1, total=10, nome="Blue Moon", provedor="BetterLyrics", sincronizada=True)
    fila.enfileirar("a|2", numero=2, total=10, nome="Outra", provedor="BetterLyrics", sincronizada=True)
    assert fila.tela(0.0) == "[01] BetterLyrics - sincronizada"
    # Buffer ordenado: a 2 espera o terminal da 1 (sem intercalar).
    assert fila.tela(2.0) == "[01] BetterLyrics - sincronizada"
    fila.enfileirar("a|1", numero=1, total=10, nome="Blue Moon", etapa="Pronta ✓", terminal=True)
    assert fila.tela(3.0) == "[01/10] Blue Moon - Pronta ✓"
    assert fila.tela(4.0) == "[02] BetterLyrics - sincronizada"
    # Multidisco: disco.faixa preservado, nunca só o disco.
    assert (
        tela_etapa_escalonada("02.01", 0, "Blue Moon", "BetterLyrics - sincronizada")
        == "[02.01] BetterLyrics - sync"
    )
    assert (
        tela_etapa_escalonada("02.02", 0, "Outra", "BetterLyrics - sincronizada")
        == "[02.02] BetterLyrics - sync"
    )
    tela_trad = tela_etapa_escalonada(
        1, 10, "Blue Moon", etapa_letra("Musixmatch", sincronizada=True, traducao=True)
    )
    assert len(tela_trad) <= 32
    assert ("Musixmatch" in tela_trad and "tradução" in tela_trad) or "trad." in tela_trad
    # Andamento reconhece as abreviações e não apaga o provedor.
    for titulo in (
        "Fila 2/5 · Blue Moon - LRCRED - sync + tradução",
        "Fila 2/5 · Blue Moon - LRCRED - sem sync + tradução",
        "[01/10] Blue Moon - BetterLyrics - sincronizada",
    ):
        gravado = titulo_andamento(titulo)
        assert len(gravado) <= 32
        assert "LRCRED" in gravado or "BetterLyrics" in gravado


def test_tela_escalonada_nome_longo_corta_com_etapa_inteira():
    nome = "Um Nome de Música Extremamente Longo Que Não Cabe"
    for etapa in ("Download", "LRCRED - sincronizada", "Pronta ✓", "Falha"):
        tela = tela_etapa_escalonada(1, 10, nome, etapa)
        assert len(tela) <= 32
        # Etapa curta mantém [01/10]; etapa longa da letra degrada o
        # cabeçalho antes de perder o nome -- etapa inteira, sempre.
        if etapa != "LRCRED - sincronizada":
            assert tela.startswith("[01/10] ")
        assert tela.endswith(f" - {etapa}")
        assert "…" in tela  # quem corta é o nome


def test_tela_escalonada_prefixo_e_percentual_no_orcamento():
    # Percentual da faixa ativa (sequencial) entra no orçamento.
    tela = tela_etapa_escalonada(1, 1, "Solta", "Download", percentual=62)
    assert tela == "[01/1] Solta - Download 62%"
    # Prefixo de fila também: nome corta, etapa inteira, <= 32.
    tela = tela_etapa_escalonada(1, 10, "Blue Moon", "Tags", prefixo="Fila 2/5")
    assert len(tela) <= 32
    assert tela.startswith("Fila 2/5 · [01/10] ")
    assert tela.endswith(" - Tags")


def test_prefixo_de_lote_nao_come_identificacao_da_faixa():
    # Apontamento devin PR #76: prefixo de lote não pode esconder
    # qual faixa terminou -- degrada p/ só a posição, nome fica.
    casos = [
        ("Download 1/2 · [01/10] Blue Moon - Pronta ✓", "Pronta ✓"),
        ("Fila 1/2 · [01/10] Blue Moon - Download", "Download"),
        ("Retry 1/2 · [01/10] Blue Moon - Falha", "Falha"),
    ]
    for titulo, etapa in casos:
        gravado = titulo_andamento(titulo)
        assert len(gravado) <= 32
        assert gravado.endswith(f" - {etapa}")
        assert "Bl" in gravado  # abreviação do nome sobrevive
        assert "[01/10]" in gravado


def test_buffer_ordenado_paralelo_sem_intercalar():
    fila = FilaTelasEtapa()
    eventos = [
        ("album|1", 1, "Um", "Download", False),
        ("album|2", 2, "Dois", "Download", False),
        ("album|1", 1, "Um", "LRCRED - sincronizada", False),
        ("album|2", 2, "Dois", "Capa", False),
        ("album|1", 1, "Um", "Pronta ✓", True),
        ("album|2", 2, "Dois", "Tags", False),
        ("album|2", 2, "Dois", "Pronta ✓", True),
    ]
    for indice, (chave, numero, nome, etapa, terminal) in enumerate(eventos):
        assert fila.enfileirar(
            chave, numero=numero, total=10, nome=nome, etapa=etapa, terminal=terminal, agora=indice * 0.1
        )
    # Eventos chegaram intercalados (1,2,1,2,1,2,2), mas o banner
    # mostra o bloco completo da faixa 1, depois o da 2: 1 s/tela.
    telas = [fila.tela(agora) for agora in (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0)]
    assert telas == [
        "[01/10] Um - Download",
        "Um - LRCRED - sincronizada",
        "[01/10] Um - Pronta ✓",
        "[02/10] Dois - Download",
        "[02/10] Dois - Capa",
        "[02/10] Dois - Tags",
        "[02/10] Dois - Pronta ✓",
    ]
    assert all(len(tela) <= 32 for tela in telas)


def test_buffer_ordenado_segura_posterior_ate_anterior_terminar():
    fila = FilaTelasEtapa()
    fila.enfileirar("a|1", numero=1, total=3, nome="Um", etapa="Download", agora=0.0)
    fila.enfileirar("a|2", numero=2, total=3, nome="Dois", etapa="Download", agora=0.1)
    fila.enfileirar("a|2", numero=2, total=3, nome="Dois", etapa="Pronta ✓", terminal=True, agora=0.2)
    assert fila.tela(0.0) == "[01/3] Um - Download"
    # Faixa 2 já terminou em paralelo, mas espera a 1: banner fica
    # na última etapa da 1, sem intercalar (anel segue à frente).
    assert fila.bloqueada
    assert fila.tela(1.0) == "[01/3] Um - Download"
    assert fila.tela(5.0) == "[01/3] Um - Download"
    fila.enfileirar("a|1", numero=1, total=3, nome="Um", etapa="Falha", terminal=True, agora=5.0)
    assert not fila.bloqueada
    # Falha na ordem do item, depois o bloco completo da 2.
    assert fila.tela(6.0) == "[01/3] Um - Falha"
    assert fila.tela(7.0) == "[02/3] Dois - Download"
    assert fila.tela(8.0) == "[02/3] Dois - Pronta ✓"


def test_buffer_ordenado_registrado_sem_etapa_segura_posterior():
    fila = FilaTelasEtapa()
    # Ordem dos selecionados antes do pool: faixa 1 preparando (sem
    # etapa ainda) já segura o vídeo/faixa seguinte.
    fila.registrar_itens([("a|1", 1), {"chave": "a|2", "numero": 2}])
    fila.enfileirar("a|2", numero=2, total=3, nome="Dois", etapa="Download", agora=0.0)
    fila.enfileirar("a|2", numero=2, total=3, nome="Dois", etapa="Pronta ✓", terminal=True, agora=0.1)
    assert fila.tela(0.0) == ""  # sem tela liberada: espera, sem anunciar a 2
    fila.enfileirar("a|1", numero=1, total=3, nome="Um", etapa="Capa", agora=0.2)
    assert fila.tela(1.0) == "[01/3] Um - Capa"
    assert fila.tela(2.0) == "[01/3] Um - Capa"  # 1 ainda incompleta
    fila.enfileirar("a|1", numero=1, total=3, nome="Um", etapa="Pronta ✓", terminal=True, agora=2.0)
    assert fila.tela(3.0) == "[01/3] Um - Pronta ✓"
    assert fila.tela(4.0) == "[02/3] Dois - Download"
    # Registro tardio de item já encerrado não volta a segurar.
    fila.registrar_item("a|1", numero=1)
    assert fila.tela(5.0) == "[02/3] Dois - Pronta ✓"


def test_buffer_atrasado_mantem_etapas_completas_sem_coalescer():
    fila = FilaTelasEtapa()
    etapas = ["Download", "Capa", "Letra", "LRCRED - sincronizada", "Tags", "Pronta ✓"]
    for indice, etapa in enumerate(etapas):
        fila.enfileirar(
            "a|1",
            numero=1,
            total=3,
            nome="Um",
            etapa=etapa,
            terminal=etapa == "Pronta ✓",
            agora=indice * 0.1,
        )
    assert fila.tela(0.0) == "[01/3] Um - Download"
    # Buffer atrasou 60 s (paralelo rápido): nenhuma etapa some,
    # passo a passo completo, uma por chamada mesmo com salto.
    telas = [fila.tela(agora) for agora in (60.0, 61.0, 62.0, 63.0, 64.0)]
    assert [tela.rsplit(" - ", 1)[-1] for tela in telas] == [
        "Capa",
        "Letra",
        "sincronizada",
        "Tags",
        "Pronta ✓",
    ]


def test_buffer_backlog_paralelo_completo_na_ordem_dos_itens():
    fila = FilaTelasEtapa()
    etapas = ["Download", "Capa", "Letra", "Tags", "Pronta ✓"]
    # Backlog intercalado: todas as faixas em paralelo, fora de ordem.
    for etapa in etapas:
        for numero in range(15, 0, -1):
            fila.enfileirar(
                f"a|{numero}",
                numero=numero,
                total=30,
                nome=f"Musica {numero}",
                etapa=etapa,
                terminal=etapa == "Pronta ✓",
            )
    assert fila.pendentes == 15 * len(etapas)  # nada coalescido/descartado
    telas = [fila.tela(float(indice)) for indice in range(15 * len(etapas))]
    numeros = [tela.split("]")[0] + "]" for tela in telas]
    assert numeros == [f"[{n:02d}/30]" for n in range(1, 16) for _ in etapas]
    assert sum(tela.endswith("Pronta ✓") for tela in telas) == 15
    assert all(len(tela) <= 32 for tela in telas)


def test_buffer_misto_numeracao_geral_faixa_e_video():
    fila = FilaTelasEtapa()
    # Misto: faixa 22 e vídeo 26 do mesmo total 27 (numeração geral
    # manda, mesmo o vídeo terminando antes em paralelo).
    fila.enfileirar("a|v4", numero="26/27", nome="Clipe", etapa="Download")
    fila.enfileirar("a|v4", numero="26/27", nome="Clipe", etapa="Pronta ✓", terminal=True)
    fila.enfileirar("a|t22", numero="22/27", nome="Faixa", etapa="Tags")
    assert fila.tela(0.0) == "[22/27] Faixa - Tags"
    assert fila.tela(1.0) == "[22/27] Faixa - Tags"  # vídeo espera a faixa
    fila.enfileirar("a|t22", numero="22/27", nome="Faixa", etapa="Pronta ✓", terminal=True)
    assert fila.tela(2.0) == "[22/27] Faixa - Pronta ✓"
    assert fila.tela(3.0) == "[26/27] Clipe - Download"
    assert fila.tela(4.0) == "[26/27] Clipe - Pronta ✓"
    # Multidisco ordena disco.faixa; ordem explícita desempata.
    fila2 = FilaTelasEtapa()
    fila2.enfileirar("a|2", numero="02.01", nome="Dois", etapa="Download")
    fila2.enfileirar("a|1", numero="01.02", nome="Um", etapa="Download")
    fila2.enfileirar("a|1", numero="01.02", nome="Um", etapa="Pronta ✓", terminal=True)
    assert fila2.tela(0.0).startswith("[01.02]")
    assert fila2.tela(1.0).endswith("Pronta ✓")
    assert fila2.tela(2.0).startswith("[02.01]")
    # Ordem explícita (geral da rodada) manda sobre o número local.
    fila3 = FilaTelasEtapa()
    fila3.enfileirar("b|1", numero=1, nome="Beta", etapa="Download", ordem=2)
    fila3.enfileirar("a|9", numero=9, nome="Alfa", etapa="Download", ordem=(0, 1))
    fila3.enfileirar("a|9", numero=9, nome="Alfa", etapa="Pronta ✓", terminal=True, ordem=(0, 1))
    assert fila3.tela(0.0).endswith("Alfa - Download")
    assert fila3.tela(1.0).endswith("Alfa - Pronta ✓")
    assert fila3.tela(2.0).endswith("Beta - Download")


def test_buffer_duplicata_consecutiva_enriquece_e_repetida_volta():
    fila = FilaTelasEtapa()
    fila.enfileirar("1", numero=1, nome="", etapa="Download", agora=0.0)
    # Mesma faixa/etapa com pasta: enriquece, não duplica a tela.
    fila.enfileirar("album|1", numero=1, total=10, nome="Blue Moon", etapa="Download", agora=0.1)
    assert fila.pendentes == 1
    # Etapa repetida depois de outra volta a aparecer (não some).
    fila.enfileirar("album|1", numero=1, total=10, nome="Blue Moon", etapa="Capa", agora=0.2)
    fila.enfileirar("album|1", numero=1, total=10, nome="Blue Moon", etapa="Download", agora=0.3)
    fila.enfileirar(
        "album|1", numero=1, total=10, nome="Blue Moon", etapa="Pronta ✓", terminal=True, agora=0.4
    )
    telas = [fila.tela(float(indice)) for indice in range(4)]
    assert telas == [
        "[01/10] Blue Moon - Download",
        "[01/10] Blue Moon - Capa",
        "[01/10] Blue Moon - Download",
        "[01/10] Blue Moon - Pronta ✓",
    ]


def test_buffer_limpar_link_libera_barreira_sem_descartar():
    fila = FilaTelasEtapa()
    fila.enfileirar("a|1", numero=1, total=3, nome="Um", etapa="Download", agora=0.0)
    fila.enfileirar("a|2", numero=2, total=3, nome="Dois", etapa="Capa", agora=0.1)
    fila.enfileirar("a|2", numero=2, total=3, nome="Dois", etapa="Pronta ✓", terminal=True, agora=0.2)
    assert fila.tela(0.0) == "[01/3] Um - Download"
    assert fila.tela(1.0) == "[01/3] Um - Download"  # barreira da 1
    # Troca de link/lançamento concluído sem terminal da 1: libera
    # a barreira e o buffer drena na ordem, sem descartar etapa.
    fila.limpar_link("a")
    assert fila.tela(2.0) == "[02/3] Dois - Capa"
    assert fila.tela(3.0) == "[02/3] Dois - Pronta ✓"
    # Letra provedor+sincronia no buffer ordenado, tela única ≤32.
    fila2 = FilaTelasEtapa()
    fila2.enfileirar("a|1", numero=1, total=10, nome="Um", provedor="Musixmatch", sincronizada=False)
    fila2.enfileirar("a|2", numero=2, total=10, nome="Dois", etapa="Download")
    tela = fila2.tela(0.0)
    assert "Musixmatch" in tela and "sem sync" in tela and len(tela) <= 32  # provedor inteiro
    assert fila2.tela(1.0) == tela  # posterior espera o terminal da 1


def test_titulo_andamento_preserva_etapa_escalonada():
    titulo = "[01/10] Um Nome de Música Extremamente Longo - Pronta ✓"
    gravado = titulo_andamento(titulo)
    assert len(gravado) <= 32
    assert gravado.startswith("[01/10] ")
    assert gravado.endswith(" - Pronta ✓")
    assert "…" in gravado
    com_prefixo = titulo_andamento(f"Fila 2/5 · {titulo}")
    assert len(com_prefixo) <= 32
    # Prefixo degrada p/ só a posição antes de comer o nome.
    assert com_prefixo.startswith("2/5 · [01/10] ")
    assert com_prefixo.endswith(" - Pronta ✓")
    # Prefixo 1/1 sai e título que já cabe passa intacto.
    assert titulo_andamento("Fila 1/1 · [01/10] Blue Moon - Tags") == "[01/10] Blue Moon - Tags"
    assert titulo_andamento("[01/10] Blue Moon - Tags") == "[01/10] Blue Moon - Tags"


def test_gravar_andamento_escalonado_sem_mutilar_etapa(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.gravar_andamento(
        "Fila 2/5 · [01/10] Um Nome de Música Extremamente Longo - LRCRED - sincronizada",
        "Artista — Um Nome de Música Extremamente Longo",
        programa="tidal",
        posicao="2/5",
    )
    andamento = fila.ler_andamento()
    assert andamento is not None
    assert len(andamento["titulo"]) <= 32
    assert andamento["titulo"].endswith(" - LRCRED - sincronizada")


def _config(tmp_path, monkeypatch):
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("ULTRA_DL_FILA_DIR", raising=False)
    return ler_config()


def _dono_escalonado(fila, telas_por_link, ambientes, comandos):
    """Delegado que emite as telas escalonadas no andamento, como o dono."""

    def executar_capturado(comando, **kwargs):
        ambientes.append(dict(kwargs["ambiente"]))
        comandos.append(list(comando))
        link = comando[2]
        for tela in telas_por_link[link]:
            # O dono publica cada evento real; o núcleo não pode
            # sobrescrever por cima durante a delegação.
            fila.gravar_andamento(tela, programa=kwargs.get("programa", ""))
            assert fila.ler_andamento()["titulo"] == tela
        base = kwargs["ambiente"].get(ENV_ANEL, "0/0")
        feito, total = (int(parte) for parte in base.split("/"))
        nome = "Artista — Disco" if "tidal" in link else "Artista — Álbum"
        dados = {
            "ok": True,
            "nome": nome,
            "total": 10,
            "prontas": 10,
            "novas": 10,
            "anel": {"feito": feito + 10000, "total": max(total, feito + 10000)},
        }
        return 0, json.dumps(dados), ""

    return executar_capturado


def test_direto_misto_delegado_escalonado_sem_duplicar(tmp_path, monkeypatch, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    ambientes: list[dict] = []
    comandos: list[list] = []
    telas = {
        "https://www.qobuz.com/album/aaa": [
            "[01/10] Blue Moon - Download",
            "[01/10] Blue Moon - Pronta ✓",
        ],
        "https://tidal.com/album/111": [
            "[01/10] Blue Moon - Letra",
            "[01/10] Blue Moon - Pronta ✓",
        ],
    }
    monkeypatch.setattr(
        consumo.programas, "executar_capturado", _dono_escalonado(fila, telas, ambientes, comandos)
    )
    monkeypatch.setattr(
        consumo,
        "comando_do_item",
        lambda config, item, **kw: (["dono", "dl", item.link, "--atalho", "--atalho-json"], ["dono"], {}),
    )
    from ultra_core.fila import Item

    iniciais = [
        Item(nome="", caminho="", link="https://www.qobuz.com/album/aaa", programa="qobuz"),
        Item(nome="", caminho="", link="https://tidal.com/album/111", programa="tidal"),
    ]
    codigo = baixar_fila(
        _config(tmp_path, monkeypatch), fila=fila, iniciais=iniciais, somente_iniciais=True, atalho=True
    )
    assert codigo == 0
    # Sessão/posição/modo direto e anel cumulativo sem zerar.
    assert [a[ENV_SESSAO] for a in ambientes] == ["1", "1"]
    assert [a[ENV_POSICAO] for a in ambientes] == ["1/2", "2/2"]
    assert [a[ENV_MODO] for a in ambientes] == ["direto", "direto"]
    assert [a[ENV_ANEL] for a in ambientes] == ["0/40000", "10000/40000"]
    saida = capsys.readouterr()
    # Resumo final único, só o total, nome Artista — Título uma vez
    # por link; progresso/heartbeat não vazam no resultado.
    assert saida.out.count("Artista — Álbum") == 1
    assert saida.out.count("Artista — Disco") == 1
    assert "10/10 prontas" in saida.out
    assert "processando" not in saida.out.lower()
    assert "heartbeat" not in saida.out.lower()
    assert "Blue Moon - Pronta" not in saida.out
    assert saida.err == ""


def test_retry_delegado_escalonado_sem_sobrescrever(tmp_path, monkeypatch, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.registrar_falho("https://tidal.com/album/111", "faltou", programa="tidal")
    fila.registrar_falho("https://www.qobuz.com/album/aaa", "faltou", programa="qobuz")
    ambientes: list[dict] = []
    comandos: list[list] = []
    telas = {
        "https://tidal.com/album/111": ["[01/10] Blue Moon - Pronta ✓"],
        "https://www.qobuz.com/album/aaa": ["[01/10] Blue Moon - Falha"],
    }
    monkeypatch.setattr(
        retry.programas, "executar_capturado", _dono_escalonado(fila, telas, ambientes, comandos)
    )
    monkeypatch.setattr(
        retry,
        "comando_do_item",
        lambda config, item, **kw: (["dono", "dl", item.link, "--atalho", "--atalho-json"], ["dono"], {}),
    )
    codigo = retry.retry_fila(_config(tmp_path, monkeypatch), fila=fila, atalho=True)
    assert codigo == 0
    assert [a[ENV_MODO] for a in ambientes] == ["retry", "retry"]
    assert [a[ENV_ANEL] for a in ambientes] == ["0/40000", "10000/40000"]
    saida = capsys.readouterr()
    assert "processando" not in saida.out.lower()
    assert "Blue Moon - Pronta" not in saida.out
    assert saida.err == ""


def test_terminal_delegado_sem_atalho_nem_heartbeat(tmp_path, monkeypatch, capsys):
    # Terminal: delegado sem --atalho (banner é só do Atalho), saída
    # rica herdada, nenhum heartbeat/progresso escalonado do núcleo.
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar("https://tidal.com/album/111")
    fila.adicionar("https://www.qobuz.com/album/aaa")
    ambientes: list[dict] = []
    comandos: list[list] = []

    def executar(comando, dono, **kwargs):
        ambientes.append(dict(kwargs["ambiente"]))
        comandos.append(list(comando))
        return 0

    monkeypatch.setattr(consumo.programas, "executar", executar)
    # comando_do_item de verdade montaria sem --atalho; aqui o dublê
    # registra o que o consumidor pediu.
    pedidos: list[dict] = []

    def comando_do_item(config, item, **kw):
        pedidos.append(dict(kw))
        return ["dono", "dl", item.link], ["dono"], {}

    monkeypatch.setattr(consumo, "comando_do_item", comando_do_item)
    codigo = baixar_fila(_config(tmp_path, monkeypatch), fila=fila)
    assert codigo == 0
    assert all(not pedido.get("atalho") for pedido in pedidos)
    assert all("--atalho" not in comando for comando in comandos)
    saida = capsys.readouterr()
    assert "processando" not in (saida.out + saida.err).lower()
    assert "heartbeat" not in (saida.out + saida.err).lower()
    assert "Pronta ✓" not in saida.out


def test_buffer_posicao_tardia_e_casos_de_borda():
    fila = FilaTelasEtapa()
    # Item registrado sem número (posição desconhecida) e depois
    # identificado: a ordem corrige e ele passa na frente do 2.
    fila.registrar_itens(["a|1"])
    fila.enfileirar("a|2", numero=2, total=3, nome="Dois", etapa="Download")
    fila.enfileirar("a|2", numero=2, total=3, nome="Dois", etapa="Pronta ✓", terminal=True)
    fila.enfileirar("a|1", numero=1, total=3, nome="Um", etapa="Download")
    assert fila.tela(0.0) == "[01/3] Um - Download"
    assert fila.tela(1.0) == "[01/3] Um - Download"  # barreira do 1
    fila.liberar_itens()  # sem prefixo: solta todas as barreiras
    assert fila.tela(2.0) == "[02/3] Dois - Download"
    # Fase desconhecida sem etapa livre não vira tela.
    assert not fila.enfileirar("a|3", numero=3, nome="Tres", fase="???")
    # Terminal sem pasta e depois com pasta: mesmo item encerrado,
    # registro tardio não volta a segurar o buffer.
    fila2 = FilaTelasEtapa()
    fila2.enfileirar("7", numero=1, nome="Solta", etapa="Pronta ✓", terminal=True)
    fila2.registrar_item("album|7", numero=1)
    fila2.enfileirar("album|8", numero=2, nome="Outra", etapa="Download")
    assert fila2.tela(0.0).endswith("Solta - Pronta ✓")
    assert fila2.tela(1.0).endswith("Outra - Download")


def test_buffer_troca_de_link_faixas_avulsas_mesma_chave_inicial():
    # Apontamento devin PR #78: duas faixas avulsas sucessivas com
    # a mesma chave inicial sem pasta -- a segunda não reabre a
    # primeira nem fica presa na barreira dela.
    fila = FilaTelasEtapa()
    fila.enfileirar("1", numero=1, nome="Primeira", etapa="Download")
    fila.enfileirar("a|1", numero=1, nome="Primeira", etapa="Pronta ✓", terminal=True)
    assert fila.tela(0.0).endswith("Primeira - Download")
    fila.limpar_link()
    fila.enfileirar("1", numero=1, nome="Segunda", etapa="Download")
    fila.enfileirar("b|1", numero=1, nome="Segunda", etapa="Pronta ✓", terminal=True)
    assert fila.tela(1.0).endswith("Primeira - Pronta ✓")
    assert fila.tela(2.0).endswith("Segunda - Download")
    assert fila.tela(3.0).endswith("Segunda - Pronta ✓")


def test_buffer_link_seguinte_mesmo_album_nao_passa_na_frente():
    # Apontamento devin PR #78: faixa 1 do link seguinte (mesmo
    # álbum) não aparece antes da conclusão pendente da faixa 9.
    fila = FilaTelasEtapa()
    fila.enfileirar("album|9", numero=9, total=10, nome="Nove", etapa="Download")
    fila.enfileirar("album|9", numero=9, total=10, nome="Nove", etapa="Pronta ✓", terminal=True)
    assert fila.tela(0.0) == "[09/10] Nove - Download"
    fila.limpar_link()
    fila.enfileirar("album|1", numero=1, total=10, nome="Um", etapa="Download")
    fila.enfileirar("album|1", numero=1, total=10, nome="Um", etapa="Pronta ✓", terminal=True)
    assert fila.tela(1.0) == "[09/10] Nove - Pronta ✓"
    assert fila.tela(2.0) == "[01/10] Um - Download"
    assert fila.tela(3.0) == "[01/10] Um - Pronta ✓"


def test_buffer_empate_ordem_explicita_nao_intercala():
    # Apontamento devin PR #78: mesma tupla de ordem em itens
    # diferentes desempata pelo registro do item, bloco completo.
    fila = FilaTelasEtapa()
    fila.enfileirar("a|1", numero=1, nome="Um", etapa="Download", ordem=(1, 1))
    fila.enfileirar("a|2", numero=2, nome="Dois", etapa="Download", ordem=(1, 1))
    fila.enfileirar("a|1", numero=1, nome="Um", etapa="Tags", ordem=(1, 1))
    fila.enfileirar("a|1", numero=1, nome="Um", etapa="Pronta ✓", terminal=True, ordem=(1, 1))
    fila.enfileirar("a|2", numero=2, nome="Dois", etapa="Pronta ✓", terminal=True, ordem=(1, 1))
    telas = [fila.tela(float(indice)) for indice in range(5)]
    assert [tela.split(" - ")[0].split("] ")[-1] for tela in telas] == [
        "Um",
        "Um",
        "Um",
        "Dois",
        "Dois",
    ]


def test_buffer_posicao_tardia_nao_reordena_telas_do_link_anterior():
    # Apontamento devin PR #78: mesma chave no link seguinte, com
    # posição descoberta depois, não reordena as telas pendentes
    # do link anterior.
    fila = FilaTelasEtapa()
    fila.enfileirar("album|1", numero=1, total=2, nome="Um", etapa="Pronta ✓", terminal=True)
    fila.enfileirar("album|2", numero=2, total=2, nome="Dois", etapa="Pronta ✓", terminal=True)
    fila.limpar_link()
    fila.enfileirar("album|1", nome="Um Novo", etapa="Download")  # sem número ainda
    fila.enfileirar("album|1", numero=1, total=2, nome="Um Novo", etapa="Tags")
    fila.enfileirar("album|1", numero=1, total=2, nome="Um Novo", etapa="Pronta ✓", terminal=True)
    telas = [fila.tela(float(indice)) for indice in range(5)]
    assert telas[0].endswith("Um - Pronta ✓")
    assert telas[1].endswith("Dois - Pronta ✓")
    assert telas[2].endswith("Um Novo - Download")


def test_buffer_empate_com_chave_ganhando_pasta_mantem_vez():
    # Apontamento devin PR #78: desempate estável acompanha a
    # chave que ganha prefixo de pasta entre duas etapas.
    fila = FilaTelasEtapa()
    fila.registrar_item("1", ordem=(1, 1))
    fila.registrar_item("album|2", ordem=(1, 1))
    fila.enfileirar("1", numero=1, nome="Um", etapa="Download", ordem=(1, 1))
    fila.enfileirar("album|1", numero=1, nome="Um", etapa="Pronta ✓", terminal=True, ordem=(1, 1))
    fila.enfileirar("album|2", numero=2, nome="Dois", etapa="Pronta ✓", terminal=True, ordem=(1, 1))
    telas = [fila.tela(float(indice)) for indice in range(3)]
    assert telas[0].endswith("Um - Download")
    assert telas[1].endswith("Um - Pronta ✓")
    assert telas[2].endswith("Dois - Pronta ✓")


def test_buffer_fechar_outro_lancamento_nao_desordena():
    # Apontamento devin PR #78: limpar_link com prefixo de outro
    # lançamento não move as telas pendentes deste p/ depois.
    fila = FilaTelasEtapa()
    fila.enfileirar("b|1", numero=1, nome="Um", etapa="Download", ordem=(2, 1))
    fila.enfileirar("b|2", numero=2, nome="Dois", etapa="Pronta ✓", terminal=True, ordem=(2, 2))
    fila.limpar_link("a")
    fila.enfileirar("b|1", numero=1, nome="Um", etapa="Pronta ✓", terminal=True, ordem=(2, 1))
    telas = [fila.tela(float(indice)) for indice in range(3)]
    assert telas[0].endswith("Um - Download")
    assert telas[1].endswith("Um - Pronta ✓")
    assert telas[2].endswith("Dois - Pronta ✓")


def test_buffer_pasta_descoberta_apos_fechar_outro_lancamento():
    # Apontamento devin PR #78: fechar outro lançamento por
    # prefixo e depois descobrir pasta+número não separa as
    # etapas da faixa (Pronta nunca antes do Download).
    fila = FilaTelasEtapa()
    fila.enfileirar("1", nome="Um", etapa="Download")  # sem número ainda
    fila.limpar_link("a")
    fila.enfileirar("b|1", numero=1, total=2, nome="Um", etapa="Pronta ✓", terminal=True)
    telas = [fila.tela(float(indice)) for indice in range(2)]
    assert telas[0].endswith("Um - Download")
    assert telas[1].endswith("Um - Pronta ✓")


def test_atual_nunca_maior_que_total_08_01():
    # Faixa 8 do álbum contra total 1 da fila/link único: o total
    # inconsistente sai, sem clamp do atual p/ 01.
    assert tela_etapa_escalonada(8, 1, "Blue Moon", "Letra") == "[08] Blue Moon - Letra"
    assert tela_etapa_escalonada("08/01", 0, "Blue Moon", "Letra") == "[08] Blue Moon - Letra"
    assert tela_etapa_escalonada(8, 12, "Blue Moon", "Letra") == "[08/12] Blue Moon - Letra"
    # Multidisco não é par atual/total: passa como está.
    assert tela_etapa_escalonada("02.01", 0, "Blue Moon", "Letra") == "[02.01] Blue Moon - Letra"
    # Prefixo de fila/download/retry inconsistente sai inteiro.
    assert (
        tela_etapa_escalonada(8, 12, "Blue Moon", "Letra", prefixo="Fila 8/1") == "[08/12] Blue Moon - Letra"
    )
    assert (
        tela_etapa_escalonada(1, 12, "Blue Moon", "Letra", prefixo="Download 1/1")
        == "[01/12] Blue Moon - Letra"
    )
    com_fila = tela_etapa_escalonada(1, 12, "Blue Moon", "Letra", prefixo="Fila 2/5")
    assert com_fila.startswith("Fila 2/5 · [01/12] ") and com_fila.endswith(" - Letra")
    # Título de andamento já gravado com 08/01 normaliza mesmo curto.
    assert titulo_andamento("[08/01] Blue Moon - Letra") == "[08] Blue Moon - Letra"
    assert titulo_andamento("Fila 8/1 · [08/12] Blue Moon - Letra") == "[08/12] Blue Moon - Letra"
    assert titulo_andamento("[08/12] Blue Moon - Letra") == "[08/12] Blue Moon - Letra"
