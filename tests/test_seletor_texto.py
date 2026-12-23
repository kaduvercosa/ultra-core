"""Seletor interativo (modelo puro) e quebra/medição de texto por células.

Complementa ``test_ui_cor_paineis_seletor``: aqui entram os layouts de
tabela por categoria, a linha compacta apertada (ano/secundário cedendo),
o painel de detalhes de cada categoria, o histórico de busca nos limites
e as quebras de linha com prefixo/ANSI que o terminal usa em tela estreita.
"""

from __future__ import annotations

import pytest

from ultra_core.ui.seletor import (
    HistoricoBusca,
    degrau_qualidade,
    duracao_curta,
    fragmentos_compactos,
    layout_tabela,
    linhas_detalhe_compacto,
    ordenar_itens,
    qualidade_curta,
    render_caixa_busca,
    resolver_layout,
    tema_prompt,
    textos_linha_compacta,
)
from ultra_core.ui.texto import (
    alinhar,
    centralizar,
    largura_celulas,
    preencher,
    quebrar_com_prefixo,
    quebrar_linha_ansi,
    quebrar_linhas,
    sem_ansi,
    truncar,
)

pytestmark = pytest.mark.unit


def test_tema_prompt_cursor_no_accent():
    tema = tema_prompt("255;0;0")
    assert tema["prompt_cursor"] == "fg:#ff0000 bold"
    assert tema["prompt_text"] == "fg:#ffffff bold"
    # Sem accent (ou inválido) cai no padrão do núcleo, sem levantar.
    assert tema_prompt(None)["prompt_cursor"] == "fg:#5fa8d3 bold"
    assert tema_prompt("lixo")["prompt_cursor"] == "fg:#5fa8d3 bold"


def test_duracao_e_qualidade_curtas():
    assert duracao_curta("00:03:20") == "03:20"
    assert duracao_curta("01:02:03") == "1:02:03"
    assert duracao_curta("3:20") == "3:20"  # fora do padrão volta igual
    assert duracao_curta(None) == ""
    assert qualidade_curta("FLAC 24 bit / 44,1 kHz") == "24/44"
    assert qualidade_curta("24b/192kHz") == "24/192"
    assert qualidade_curta("MP3 320") == "MP3 320"
    assert qualidade_curta(None) == ""


def test_degau_qualidade_fronteiras():
    assert degrau_qualidade("16b/192kHz") == 0  # CD nunca sobe de degrau
    assert degrau_qualidade("24b/44.1kHz") == 1
    assert degrau_qualidade("24b/48kHz") == 1
    assert degrau_qualidade("24b/96kHz") == 2
    assert degrau_qualidade("24b/192kHz") == 3
    assert degrau_qualidade("") == 0


def test_layout_tabela_por_categoria():
    cabe, larguras, cabecalhos, bordas = layout_tabela(120, True, "album")
    assert cabe and cabecalhos[0] == "ÁLBUM" and len(larguras) == 6
    assert bordas["top"].startswith("┌") and bordas["bot"].endswith("┘")
    # Com função no álbum (participações), o cabeçalho troca TIPO->FUNÇÃO.
    assert layout_tabela(120, False, "album", album_role=True)[2][2] == "FUNÇÃO"

    cabe, larguras, cabecalhos, _ = layout_tabela(120, False, "track")
    assert cabe and cabecalhos == ["FAIXA", "ARTISTA", "ÁLBUM", "FUNÇÃO", "ANO", "QUALIDADE"]
    assert sum(larguras) + 5 * 3 + 3 + 4 == 120  # flex + fixas + prefixo/margem

    cabe, _, cabecalhos, _ = layout_tabela(100, False, "playlist")
    assert cabe and cabecalhos[0] == "NOME DA PLAYLIST"

    cabe, larguras, cabecalhos, _ = layout_tabela(80, False, "artist")
    assert cabe and cabecalhos == ["NOME DO ARTISTA", "LANÇAMENTOS"]
    assert larguras[1] == 15


def test_layout_tabela_nao_cabe_e_categoria_desconhecida():
    assert layout_tabela(40, False, "album") == (False, [], [], {})
    assert layout_tabela(200, False, "filtro") == (False, [], [], {})


def test_resolver_layout_preferencias():
    assert resolver_layout("cartao", True, "album", 120) == "cartao"
    assert resolver_layout("compacto", True, "album", 120) == "compacto"
    assert resolver_layout("tabela", True, "album", 120) == "tabela"
    # Preferência inválida vale auto; sem tabela e estreito, compacto só
    # quando o teto configurado permite.
    assert resolver_layout("lixo", False, "album", 40, largura_max_compacto=50) == "compacto"
    assert resolver_layout("lixo", False, "album", 80, largura_max_compacto=50) == "cartao"
    assert resolver_layout("auto", True, "menu", 120) == "cartao"


def test_ordenar_itens_criterios_restantes():
    itens = [
        {"title": "B", "artist": "Zé", "year": "sem ano", "quality": "16b/44.1kHz"},
        {"name": "Ágata", "owner": "Ana", "year": "1999-05-01", "quality": "24b/96kHz"},
        {"title": "C", "artist": "Mia", "year": "2020", "quality": "24b/192kHz"},
    ]
    original = list(itens)
    assert [i.get("title") or i.get("name") for i in ordenar_itens(itens, "data")] == [
        "B",  # ano ilegível vale 0, vai primeiro na crescente
        "Ágata",
        "C",
    ]
    assert ordenar_itens(itens, "artista")[0]["owner"] == "Ana"
    assert ordenar_itens(itens, "qualidade")[0]["title"] == "C"
    assert ordenar_itens(itens, "desconhecido") == itens
    assert itens == original  # não muta a lista de quem chamou


def test_textos_linha_compacta_categorias():
    assert textos_linha_compacta({"name": "Mix", "owner": "Eu", "count": 12}, "playlist", 80) == (
        "Mix",
        "Eu",
        "",
        "12 fx",
    )
    assert textos_linha_compacta({"name": "Mix", "owner": "Eu"}, "playlist", 80)[3] == ""
    assert textos_linha_compacta({"name": "Art", "count": 3}, "artist", 80) == (
        "Art",
        "",
        "",
        "3 lanç.",
    )
    assert textos_linha_compacta(None, "album", 80) == ("", "", "", "")


def test_textos_linha_compacta_ano_e_funcao():
    meta = {
        "title": "Álbum",
        "artist": "Artista",
        "role": "Principal",
        "show_role": True,
        "year": "2020",
        "quality": "24b/96kHz",
    }
    # Larga: ano aparece; com papel, o secundário é a função, não o artista.
    assert textos_linha_compacta(meta, "album", 80, album_role=True) == (
        "Álbum",
        "Principal",
        "2020",
        "24/96",
    )
    # Estreita sem papel: ano some e volta o artista.
    assert textos_linha_compacta(meta, "album", 40) == ("Álbum", "Artista", "", "24/96")
    # Estreita COM papel: o ano fica (é o que distingue as edições).
    assert textos_linha_compacta(meta, "album", 40, album_role=True)[2] == "2020"


def test_fragmentos_compactos_largo():
    fragmentos = fragmentos_compactos("> ", "Título", "Artista", "2020", "24/96", 80)
    tipos = [tipo for tipo, _ in fragmentos]
    assert tipos == ["prefix", "title", "sub", "fill", "year", "fill", "quality"]
    assert sum(largura_celulas(texto) for _, texto in fragmentos) == 79


def test_fragmentos_compactos_apertado_cede_ano_depois_secundario():
    # Apertado: título truncado com …, secundário fora, ano+qualidade ficam.
    fragmentos = fragmentos_compactos(
        "> ", "Título bem longo aqui mesmo", "Artista Longo", "2020", "24/96", 30
    )
    tipos = [tipo for tipo, _ in fragmentos]
    assert "sub" not in tipos and "year" in tipos and "quality" in tipos
    assert dict(fragmentos)["title"].endswith("…")
    assert sum(largura_celulas(texto) for _, texto in fragmentos) <= 29

    # Muito apertado: ano cede antes da qualidade.
    fragmentos = fragmentos_compactos("> ", "Título longo", "", "2020", "24/96", 16)
    tipos = [tipo for tipo, _ in fragmentos]
    assert "year" not in tipos and "quality" in tipos

    # Sem espaço nenhum: só prefixo+título, sem estourar a largura.
    fragmentos = fragmentos_compactos("> ", "Título", "Artista", "2020", "24/96", 8)
    assert [tipo for tipo, _ in fragmentos] == ["prefix", "title"]
    assert sum(largura_celulas(texto) for _, texto in fragmentos) <= 7


def test_linhas_detalhe_compacto_album_e_faixa():
    linhas = linhas_detalhe_compacto(
        {
            "title": "Álbum X",
            "artist": "Ar",
            "year": "2020",
            "type": "Álbum",
            "quality": "24b/96kHz",
            "tracks_count": 10,
            "duration": "00:40:00",
        },
        "album",
        80,
    )
    assert len(linhas) == 3
    assert linhas[0] == ("class:item_title", " Álbum X")
    assert "10 faixas" in linhas[1][1] and "40:00" in linhas[1][1]
    assert linhas[2] == ("", "")

    # Faixa: mostra o álbum; duração/tipo de ausência ("--") não entram.
    linhas = linhas_detalhe_compacto(
        {"title": "Faixa", "artist": "Ar", "album": "Alb", "duration": "--:--", "type": "--"},
        "track",
        80,
    )
    assert "💿 Alb" in linhas[1][1] and "--" not in linhas[1][1]


def test_linhas_detalhe_compacto_playlist_artista_e_vazio():
    linhas = linhas_detalhe_compacto(
        {"name": "Play", "owner": "Eu", "count": 5, "duration": "01:02:03"}, "playlist", 80
    )
    assert "5 faixas" in linhas[1][1] and "1:02:03" in linhas[1][1]

    linhas = linhas_detalhe_compacto({"name": "Art", "count": 7}, "artist", 80)
    assert linhas[1][1].strip() == "7 lançamentos"

    # Sem meta: painel continua com as 3 linhas (altura fixa da TUI).
    assert linhas_detalhe_compacto(None, "album", 80) == [("", ""), ("", ""), ("", "")]


def test_linhas_detalhe_compacto_titulo_longo_quebra_em_duas():
    linhas = linhas_detalhe_compacto(
        {"title": "Um título muito longo que não cabe de jeito nenhum nesta largura"},
        "album",
        30,
    )
    assert linhas[0][0] == linhas[1][0] == "class:item_title"
    assert linhas[1][1].endswith("…")
    assert all(largura_celulas(texto) <= 29 for _, texto in linhas)


def test_historico_busca_limites_e_rascunho():
    historico = HistoricoBusca(limite=2)
    assert historico.anterior("atual") == "atual"  # vazio não mexe
    assert historico.proxima("atual") == "atual"
    for termo in ("a", "b", "b", " c ", ""):
        historico.registrar(termo)
    assert len(historico) == 2  # limite + duplicata consecutiva fora
    assert historico.anterior("rascunho") == "c"
    assert historico.anterior() == "b"
    assert historico.anterior() == "b"  # já no topo, fica
    assert historico.proxima() == "c"
    assert historico.proxima() == "rascunho"  # passando da última, o rascunho
    assert historico.proxima("x") == "x"


def test_render_caixa_busca():
    caixa = render_caixa_busca("álbuns", largura=60)
    linhas = caixa.splitlines()
    assert "NOVA PESQUISA" in linhas[0]
    assert any("Buscando em: álbuns" in linha for linha in linhas)
    assert any("❯ O que você deseja ouvir?" in linha for linha in linhas)
    assert len({largura_celulas(linha) for linha in linhas}) == 1  # caixa alinhada
    # Largura mínima não quebra a caixa.
    assert render_caixa_busca("faixas", largura=10, pergunta="Buscar?").splitlines()


def test_texto_medicao_e_corte():
    assert sem_ansi("\x1b[31mvermelho\x1b[0m") == "vermelho"
    assert largura_celulas("\x1b]8;;https://exemplo\x07link\x1b]8;;\x07") == 4
    assert largura_celulas("🎵a") == 3  # emoji vale 2 células
    assert truncar("abcdef", 4) == "a..."
    assert truncar("abcdef", 3) == "abc"  # sem espaço p/ reticências
    assert truncar("abc", 10) == "abc"
    assert truncar("\x1b[31mvermelho demais\x1b[0m", 8).endswith("...")
    assert preencher("oi", 5) == "oi   "
    assert preencher("longo demais", 3) == "longo demais"
    assert centralizar("oi", 10) == "    oi    "
    assert alinhar(None, 5) == "     "
    assert alinhar("abcdef", 4) == "a..."
    assert alinhar("oi", 4) == "oi  "


def test_quebrar_linhas_paragrafos_e_token_longo():
    assert quebrar_linhas("um dois\n\ntrês quatro cinco seis sete", 12) == [
        "um dois",
        "",
        "três quatro",
        "cinco seis",
        "sete",
    ]
    linhas = quebrar_linhas("tokenmuitolongoquenaocabe resto", 12)
    assert linhas[0] == "tokenmuitolo" and linhas[-1].endswith("resto")
    assert quebrar_linhas("", 12) == [""]
    # Piso de 12 colunas: limite menor não vira picadinho.
    assert quebrar_linhas("um dois três", 4) == ["um dois três"]


def test_quebrar_com_prefixo():
    assert quebrar_com_prefixo("um dois três quatro cinco seis sete", 20, "- ", "  ") == [
        "- um dois três",
        "  quatro cinco seis",
        "  sete",
    ]
    # Token maior que o espaço útil é partido, prefixo seguinte nas continuações.
    assert quebrar_com_prefixo("palavramuitolonga outra", 12, "- ", "  ") == [
        "- palavramui",
        "  tolonga",
        "  outra",
    ]
    assert quebrar_com_prefixo("", 20, "- ", "  ") == []
    linhas = quebrar_com_prefixo("a b c d e f g h i j k", 10, "• ", "  ")
    assert all(largura_celulas(linha) <= 10 for linha in linhas)


def test_quebrar_linha_ansi_recuo_e_caminho_longo():
    assert quebrar_linha_ansi("curta", 20) == ["curta"]
    linhas = quebrar_linha_ansi("• item um dois três quatro cinco seis sete oito", 20)
    assert linhas[0].startswith("• item")
    assert all(linha.startswith("  ") for linha in linhas[1:])  # recuo do marcador
    linhas = quebrar_linha_ansi("[x] item um dois três quatro cinco seis", 20)
    assert all(linha.startswith("    ") for linha in linhas[1:])
    # Palavra maior que a linha (caminho) não é partida: fica copiável.
    caminho = "/pasta/muito/longa/arquivo.flac"
    linhas = quebrar_linha_ansi(f"destino {caminho} fim", 20)
    assert any(caminho in linha for linha in linhas)
    # Cor preservada e largura visível dentro do limite.
    colorida = "\x1b[32m" + "palavra " * 6 + "\x1b[0m"
    linhas = quebrar_linha_ansi(colorida.strip(), 20)
    assert len(linhas) > 1
    assert all(largura_celulas(linha) <= 19 for linha in linhas)
