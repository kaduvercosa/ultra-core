"""Accent/presets/preview, home/doctor/ajuda e base do seletor."""

from __future__ import annotations

import pytest

from ultra_core.ui import (
    CORES_NOMEADAS,
    PRESETS_ACCENT,
    Accent,
    ComandoInfo,
    HistoricoBusca,
    TerminalUI,
    degrau_qualidade,
    escolher_accent,
    ordenar_itens,
    preview_accent,
    render_ajuda_comando,
    render_doctor,
    render_home,
    resolver_layout,
    tema_seletor,
    textos_linha_compacta,
)
from ultra_core.ui.cor import analisar_rgb, detectar_cor
from ultra_core.ui.texto import largura_celulas, sem_ansi

pytestmark = pytest.mark.unit


def test_accent_padrao_e_derivados():
    accent = Accent.de_texto("")
    assert accent.texto == "95;168;211"
    assert accent.hex == "#5fa8d3"
    assert accent.escape == "\033[38;2;95;168;211m"
    assert accent.rgb_escuro == (52, 92, 116)  # ×0,55
    assert Accent.de_texto("lixo").texto == "95;168;211"
    assert Accent.de_texto("255,100,50").texto == "255;100;50"
    assert Accent.de_texto("1;2;3", cor=False).escape == ""
    tons = accent.tons_qualidade()
    assert len(tons) == 4 and tons[1] == "#5fa8d3"


def test_accent_nomeado_en_e_pt_br():
    # Regressão: accent_color = red não pode cair no azul padrão nem
    # bloquear -- nome básico resolve para o RGB dele.
    assert analisar_rgb("red") == (255, 0, 0)
    assert analisar_rgb("vermelho") == (255, 0, 0)
    assert analisar_rgb(" BLUE ") == (0, 0, 255)
    assert analisar_rgb("azul-marinho") == analisar_rgb("azul marinho") == (0, 0, 128)
    assert analisar_rgb("salmão") == analisar_rgb("salmon")
    assert analisar_rgb("azul-aço") == (95, 168, 211)
    assert Accent.de_texto("red").texto == "255;0;0"
    assert Accent.de_texto("verde").texto == "0;128;0"
    # R;G;B continua idêntico e inválido continua None -> padrão.
    assert analisar_rgb("95;168;211") == (95, 168, 211)
    assert analisar_rgb("red!") is None  # pontuação não some na normalização
    assert analisar_rgb("lixo") is None
    assert analisar_rgb("300;0;0") is None
    assert Accent.de_texto("lixo").texto == "95;168;211"
    assert all(0 <= canal <= 255 for rgb in CORES_NOMEADAS.values() for canal in rgb)


def test_presets_do_wizard():
    assert len(PRESETS_ACCENT) == 9
    assert PRESETS_ACCENT[0].rgb == "95;168;211"
    assert PRESETS_ACCENT[-1].rgb is None  # personalizada


def test_preview_escuro_claro():
    largo = preview_accent("95;168;211", cor=False, largura=120)
    assert "Escuro:" in largo and "Claro:" in largo and "\n" not in largo
    estreito = preview_accent("95;168;211", cor=False, largura=50)
    assert estreito.count("\n") >= 3
    for linha in estreito.splitlines():
        assert largura_celulas(linha) <= 50


def test_escolher_accent_preset_e_personalizado_sem_tty() -> None:
    respostas = iter(["3", ""])  # Verde Menta + confirma
    escritos: list[str] = []
    escolhido = escolher_accent(
        ler=lambda prompt: next(respostas),
        escrever=escritos.append,
        cor=False,
        largura=80,
    )
    assert escolhido == "100;220;160"
    assert any("Verde Menta" in linha for linha in escritos)

    respostas = iter(["9", "300;0;0", "10;20;30", "n", "1", ""])
    escolhido = escolher_accent(
        ler=lambda prompt: next(respostas),
        escrever=lambda linha: None,
        cor=False,
        largura=80,
    )
    assert escolhido == "95;168;211"  # recusou a personalizada, pegou o padrão

    respostas = iter(["9", "vermelho", ""])
    escolhido = escolher_accent(
        ler=lambda prompt: next(respostas),
        escrever=lambda linha: None,
        cor=False,
        largura=80,
    )
    assert escolhido == "255;0;0"  # personalizada aceita nome de cor


def test_detectar_cor_injetavel():
    assert detectar_cor(env={"NO_COLOR": "1"}, argv=[], isatty=True) is False
    assert detectar_cor(env={}, argv=["--no-color"], isatty=True) is False
    assert detectar_cor(env={"FORCE_COLOR": "1", "TERM": "dumb"}, argv=[], isatty=False)
    assert detectar_cor(env={"TERM": "xterm"}, argv=[], isatty=True) is True
    assert detectar_cor(env={"TERM": "xterm"}, argv=[], isatty=False) is False


COMANDOS = [
    ComandoInfo(
        "dl",
        "baixa um álbum, faixa, artista ou playlist",
        "",
        "dl [opções] <URL>",
        'dl "https://exemplo.invalid/album/1"',
    ),
    ComandoInfo("doctor", "diagnostica config, banco e ambiente", "check"),
]


def test_home_snapshot_estreita():
    texto = render_home(
        "meu-dl",
        COMANDOS,
        versao="1.0",
        flags=[("--quiet", "só avisos e erros")],
        inicio_rapido=[("1", "meu-dl -r", "configura (só na primeira vez)")],
        dicas=[("meu-dl doctor", "se algo der errado")],
        largura=80,
    )
    assert "meu-dl 1.0" in texto
    assert "╭─ Início rápido ─" in texto
    assert "╭─ Comandos ─" in texto
    assert "uso meu-dl dl [opções] <URL>" in texto
    assert "(check)" in texto
    assert "╭─ Flags globais ─" in texto
    assert "╭─ Dicas ─" in texto
    assert all(largura_celulas(linha) <= 80 for linha in texto.splitlines())


def test_home_larga_tabela_e_centralizada():
    texto = render_home("meu-dl", COMANDOS, largura=140)
    assert "COMANDO" in texto and "O QUE FAZ" in texto and "COMO USAR" in texto
    linhas_caixa = [linha for linha in texto.splitlines() if "╭" in linha]
    assert linhas_caixa and linhas_caixa[0].startswith(" " * 15)  # (140-110)//2
    assert all(largura_celulas(linha) <= 140 for linha in texto.splitlines())


def test_doctor_snapshot():
    texto = render_doctor(
        "Doctor · saúde do ambiente",
        [
            ("PASS", "Python", "3.12"),
            ("WARN", "ffmpeg", "não encontrado"),
            ("FAIL", "config.ini", "ilegível"),
        ],
        acoes=[("config.ini", "rode: meu-dl -r")],
        resumo="1 verificação FALHOU, 1 aviso.",
        largura=80,
    )
    assert "│ ok     Python  3.12" in texto
    assert "│ aviso  ffmpeg  não encontrado" in texto
    assert "│ FALHA  config.ini  ilegível" in texto
    assert "╭─ Próximos passos ─" in texto
    assert "╭─ Resumo ─" in texto


def test_ajuda_comando_grupos():
    texto = render_ajuda_comando(
        "meu-dl",
        "meu-dl dl [opções] <URL>",
        "Baixa um álbum.",
        [("Qualidade", [("-q, --quality", "qualidade do áudio")])],
        exemplo='dl "https://exemplo.invalid/album/1" -q 27',
        largura=80,
    )
    assert "╭─ Uso ─" in texto
    assert "╭─ Qualidade ─" in texto
    assert "-q, --quality" in texto


def test_home_com_accent_tem_cor_e_sem_cor_nao():
    ui = TerminalUI(accent="255;100;100", cor=True, unicode=True, largura=80)
    texto = render_home("meu-dl", COMANDOS, largura=80, terminal=ui)
    assert "\033[38;2;255;100;100m" in texto
    assert "Comandos" in sem_ansi(texto)


def test_seletor_tema_tons_do_accent():
    tema = tema_seletor("95;168;211")
    assert tema["title"] == "fg:#5fa8d3 bold"
    assert tema["quality_1"] == "fg:#5fa8d3"
    assert tema["quality_3"].endswith("bold")
    assert "#c59b27" not in str(tema)  # nada de dourado fixo


def test_seletor_ordenacao_e_degau():
    itens = [
        {"title": "Zulu", "artist": "B", "year": "2001", "quality": "16b/44.1kHz"},
        {"title": "Ágata", "artist": "A", "year": "2020", "quality": "24b/192kHz"},
    ]
    assert [i["title"] for i in ordenar_itens(itens, "titulo")] == ["Ágata", "Zulu"]
    assert [i["title"] for i in ordenar_itens(itens, "data_desc")] == ["Ágata", "Zulu"]
    assert [i["title"] for i in ordenar_itens(itens, "qualidade")] == ["Ágata", "Zulu"]
    assert ordenar_itens(itens, "relevancia") == itens
    assert degrau_qualidade("24b/96kHz") == 2
    assert degrau_qualidade("MP3") == 0


def test_seletor_layout_e_compacto():
    assert resolver_layout("auto", True, "album", 120) == "tabela"
    assert resolver_layout("auto", False, "album", 50) == "cartao"
    assert resolver_layout("compacto", False, "album", 50) == "compacto"
    assert resolver_layout("auto", True, "filter", 120) == "cartao"
    principal, secundario, ano, qualidade = textos_linha_compacta(
        {"title": "Faixa", "artist": "Artista", "year": "2020", "quality": "24b/96kHz"},
        "track",
        80,
    )
    assert (principal, secundario, ano, qualidade) == ("Faixa", "Artista", "2020", "24/96")


def test_historico_busca():
    historico = HistoricoBusca()
    historico.registrar("daft punk")
    historico.registrar("bjork")
    assert historico.anterior("rascunho") == "bjork"
    assert historico.anterior() == "daft punk"
    assert historico.proxima() == "bjork"
    assert historico.proxima() == "rascunho"


def _trechos_coloridos(texto: str) -> list[str]:
    """Trechos entre um código ANSI de cor e o reset seguinte."""
    import re

    return re.findall(r"\033\[(?!0m)[0-9;]*m([^\033]*)", texto)


def test_home_so_comandos_coloridos():
    ui = TerminalUI(accent="255;100;100", cor=True, unicode=True, largura=80)
    texto = render_home(
        "meu-dl",
        COMANDOS,
        versao="1.0",
        logo="LOGO",
        flags=[("--quiet", "só avisos e erros")],
        inicio_rapido=[("1", "meu-dl -r", "configura (só na primeira vez)")],
        dicas=[("meu-dl doctor", "se algo der errado")],
        largura=80,
        terminal=ui,
    )
    coloridos = _trechos_coloridos(texto)
    # Comandos, flags, uso/exemplo, início rápido, dicas e logo: accent.
    for esperado in (
        "LOGO",
        "Uso:",
        "meu-dl",
        "meu-dl -r",
        "dl",
        "(check)",
        "meu-dl dl [opções] <URL>",
        "--quiet",
        "meu-dl doctor",
    ):
        assert any(esperado in trecho for trecho in coloridos), esperado
    # Bordas, títulos e explicações: cor padrão (nenhum trecho colorido).
    for proibido in (
        "╭",
        "│",
        "Início rápido",
        "Comandos",
        "Flags globais",
        "Dicas",
        "configura",
        "baixa um álbum",
        "só avisos",
        "se algo der errado",
    ):
        assert all(proibido not in trecho for trecho in coloridos), proibido
    # A versão, logo abaixo do logo, vai em cinza -- nunca em accent.
    assert "\033[38;5;245mmeu-dl 1.0\033[0m" in texto
    assert "\033[38;2;255;100;100mmeu-dl 1.0" not in texto
    # texto_versao é a linha pronta (logo com outro nome que o uso).
    outra = render_home(
        "udl", COMANDOS, texto_versao="ultra-core v1.0", largura=80, terminal=ui
    )
    assert "\033[38;5;245multra-core v1.0\033[0m" in outra
    assert "Uso:" in outra and "udl" in outra


def test_home_larga_so_comandos_coloridos():
    ui = TerminalUI(accent="255;100;100", cor=True, unicode=True, largura=140)
    texto = render_home("meu-dl", COMANDOS, largura=140, terminal=ui)
    coloridos = _trechos_coloridos(texto)
    assert any("meu-dl dl [opções] <URL>" in trecho for trecho in coloridos)
    for proibido in ("COMANDO", "O QUE FAZ", "COMO USAR", "baixa um álbum", "╭"):
        assert all(proibido not in trecho for trecho in coloridos), proibido


def test_ajuda_so_comandos_coloridos_e_doctor_intacto():
    ui = TerminalUI(accent="255;100;100", cor=True, unicode=True, largura=80)
    ajuda = render_ajuda_comando(
        "meu-dl",
        "meu-dl dl [opções] <URL>",
        "Baixa um álbum.",
        [("Qualidade", [("-q, --quality", "qualidade do áudio")])],
        exemplo='dl "https://exemplo.invalid/album/1" -q 27',
        largura=80,
        terminal=ui,
    )
    coloridos = _trechos_coloridos(ajuda)
    assert any("-q, --quality" in trecho for trecho in coloridos)
    assert any("meu-dl dl" in trecho for trecho in coloridos)
    for proibido in ("╭", "Uso", "Qualidade", "Baixa um álbum", "qualidade do áudio"):
        assert all(proibido not in trecho for trecho in coloridos), proibido
    # Doctor continua como era: título accent e detalhe mudo.
    doctor = render_doctor("Doctor", [("PASS", "Python", "3.12")], largura=80, terminal=ui)
    assert "\033[38;2;255;100;100m" in doctor
    assert any("Doctor" in trecho for trecho in _trechos_coloridos(doctor))


def test_rotulo_antes_dos_dois_pontos_colorido():
    ui = TerminalUI(accent="255;100;100", cor=True, unicode=True, largura=80)
    cmds = [
        ComandoInfo("search", "Busca interativa: procura e escolhe.", "", "search", "search termo"),
        ComandoInfo("dl", "Mostra tudo de uma faixa local bem detalhado: dados.", "", "dl <URL>", ""),
    ]
    texto = render_home(
        "meu-dl",
        cmds,
        flags=[("--ui", "modo visual: auto ou compacto"), ("--proxy", "usa proxy (http://exemplo.invalid)")],
        inicio_rapido=[("1", "meu-dl login", "entra na conta (PKCE: Hi-Res)")],
        largura=80,
        terminal=ui,
    )
    coloridos = _trechos_coloridos(texto)
    # Rótulo curto antes do ":" (com os dois-pontos) em accent...
    for esperado in ("Uso:", "Busca interativa:", "modo visual:"):
        assert any(esperado in trecho for trecho in coloridos), esperado
    # ...e o texto depois, frase longa antes do ":" e "(PKCE:" na cor padrão.
    for proibido in (
        "procura e escolhe",
        "auto ou compacto",
        "Mostra tudo de uma faixa",
        "PKCE",
        "Hi-Res",
        "entra na conta",
    ):
        assert all(proibido not in trecho for trecho in coloridos), proibido


def test_doctor_rotulo_colorido_sem_mudar_resto():
    ui = TerminalUI(accent="255;100;100", cor=True, unicode=True, largura=80)
    texto = render_doctor(
        "Doctor",
        [("WARN", "Opcional: rapidfuzz", "ausente")],
        acoes=[("config.ini", "rode: meu-dl -r")],
        largura=80,
        terminal=ui,
    )
    coloridos = _trechos_coloridos(texto)
    assert any("Opcional:" in trecho for trecho in coloridos)
    assert any("rode:" in trecho for trecho in coloridos)
    # "rapidfuzz" segue só negrito (como era), sem accent.
    assert "\033[38;2;255;100;100mOpcional:" in texto
    assert "\033[38;2;255;100;100mrapidfuzz" not in texto


def test_paineis_usam_terminal_menos_um():
    # A caixa nunca encosta na última coluna (a-Shell estreito).
    for largura in (40, 80):
        texto = render_home("meu-dl", COMANDOS, largura=largura)
        caixas = [linha for linha in texto.splitlines() if linha.startswith(("╭", "│", "╰"))]
        assert caixas
        assert all(largura_celulas(linha) == largura - 1 for linha in caixas)
    texto = render_doctor("Doctor", [("PASS", "Python", "3.12")], largura=40)
    assert all(largura_celulas(linha) <= 39 for linha in texto.splitlines())
