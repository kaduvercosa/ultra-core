"""Progresso escalonado do Atalho no papel do ultra-core (2026-12-25).

Desenho aprovado por Eduardo: no Atalho, progresso escalonado igual
ao terminal -- ``[01/10] Blue Moon - Download/Capa/Letra/
LRCRED - sincronizada/Tags/Pronta ✓`` (provedor + sincronia numa
tela só, nunca fonte e sync separados), nome da música no lugar de
``Faixa 01``, nome longo cortado com ``…`` e etapa sempre inteira,
tudo em até 32 caracteres. Paralelo: um evento real por vez, na
ordem em que acontece, intercalando faixas, sem rotação por relógio
nem agregado confuso; evento rápido coalesce a intermediária velha
da mesma faixa, nunca descarta Pronta/Falha. ``%`` só no anel.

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
    assert fila.tela(2.0) == "[02] BetterLyrics - sincronizada"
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


def test_fila_escalonada_ordem_real_intercalando_paralelo():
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
    telas = [fila.tela(agora) for agora in (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0)]
    assert telas == [
        "[01/10] Um - Download",
        "[02/10] Dois - Download",
        "Um - LRCRED - sincronizada",
        "[02/10] Dois - Capa",
        "[01/10] Um - Pronta ✓",
        "[02/10] Dois - Tags",
        "[02/10] Dois - Pronta ✓",
    ]


def test_fila_escalonada_coalesce_intermediaria_mas_nunca_terminal():
    fila = FilaTelasEtapa()
    # Eventos rápidos da mesma faixa: a intermediária velha sai.
    fila.enfileirar("a|1", numero=1, total=3, nome="Um", etapa="Download", agora=0.0)
    assert fila.tela(0.0) == "[01/3] Um - Download"
    fila.enfileirar("a|1", numero=1, total=3, nome="Um", etapa="Capa", agora=0.1)
    fila.enfileirar("a|1", numero=1, total=3, nome="Um", etapa="Letra", agora=0.2)
    fila.enfileirar("a|2", numero=2, total=3, nome="Dois", etapa="Falha", terminal=True, agora=0.3)
    fila.enfileirar("a|1", numero=1, total=3, nome="Um", etapa="Pronta ✓", terminal=True, agora=10.0)
    # Atrasou (relógio saltou): Capa coalesceu, Falha e Pronta ficam,
    # na ordem real, uma por chamada.
    assert fila.tela(10.0) == "[01/3] Um - Letra"  # intermediária recente fica
    assert fila.tela(11.0) == "[02/3] Dois - Falha"
    assert fila.tela(12.0) == "[01/3] Um - Pronta ✓"


def test_fila_escalonada_duplicata_enriquece_e_limpar_link_preserva_terminal():
    fila = FilaTelasEtapa()
    fila.enfileirar("1", numero=1, nome="", etapa="Download", agora=0.0)
    # Mesma faixa/etapa com pasta: enriquece, não duplica a tela.
    fila.enfileirar("album|1", numero=1, total=10, nome="Blue Moon", etapa="Download", agora=0.1)
    assert fila.pendentes == 1
    fila.enfileirar(
        "album|1", numero=1, total=10, nome="Blue Moon", etapa="Pronta ✓", terminal=True, agora=0.2
    )
    fila.enfileirar("album|2", numero=2, total=10, nome="Dois", etapa="Capa", agora=0.3)
    fila.limpar_link()  # troca de link: intermediária sai, terminal fica
    assert fila.tela(0.0) == "[01/10] Blue Moon - Pronta ✓"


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
        lambda config, item, **kw: (["dono", "dl", item.link, "--atalho", "--atalho-json"], ["dono"]),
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
        lambda config, item, **kw: (["dono", "dl", item.link, "--atalho", "--atalho-json"], ["dono"]),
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
        return ["dono", "dl", item.link], ["dono"]

    monkeypatch.setattr(consumo, "comando_do_item", comando_do_item)
    codigo = baixar_fila(_config(tmp_path, monkeypatch), fila=fila)
    assert codigo == 0
    assert all(not pedido.get("atalho") for pedido in pedidos)
    assert all("--atalho" not in comando for comando in comandos)
    saida = capsys.readouterr()
    assert "processando" not in (saida.out + saida.err).lower()
    assert "heartbeat" not in (saida.out + saida.err).lower()
    assert "Pronta ✓" not in saida.out
