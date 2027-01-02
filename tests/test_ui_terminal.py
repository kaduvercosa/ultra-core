"""Snapshot do terminal unificado: sem cor, largura fixa (auditoria §6.3).

O mesmo download simulado tem de sair igual nos dois programas -- só muda
o que o programa injeta (nome do serviço nas métricas, qualidade).
"""

from __future__ import annotations

from contextvars import copy_context

import pytest

from ultra_core.ui import TerminalUI
from ultra_core.ui.texto import largura_celulas, quebrar_linhas, sem_ansi, truncar

pytestmark = pytest.mark.unit


def terminal(largura: int = 80, **kwargs) -> tuple[TerminalUI, list[str]]:
    saida: list[str] = []

    def escrever(texto: str, fim: str = "\n") -> None:
        saida.append(texto + fim)

    ui = TerminalUI(
        cor=False,
        unicode=True,
        largura=largura,
        saida=escrever,
        **kwargs,
    )
    return ui, saida


def test_caixa_header_snapshot():
    ui, saida = terminal()
    ui.header(
        "ÁLBUM",
        [
            ("Título", "Random Access Memories"),
            ("Qualidade", "FLAC (24bit/88.2kHz)"),
            ("Modo", "Paralelo (4 workers)"),
        ],
    )
    assert "".join(saida) == (
        "\n"
        "╭─ ÁLBUM ──────────────────────────────────────╮\n"
        "│ TÍTULO     Random Access Memories            │\n"
        "│ QUALIDADE  FLAC (24bit/88.2kHz)              │\n"
        "│ MODO       Paralelo (4 workers)              │\n"
        "╰──────────────────────────────────────────────╯\n"
        "\n"
    )


def test_caixa_um_espaco_antes_e_depois():
    # Respiro exato: exatamente UMA linha em branco antes e UMA
    # depois do painel. A informação da capa logo após o painel do
    # álbum não sai agarrada na borda, e separator/blank/lead do
    # bloco seguinte não soma o segundo branco.
    ui, saida = terminal()
    ui.emit("antes")
    ui.header("ÁLBUM", [("Título", "X")])
    ui.ok("Capa salva")
    texto = "".join(saida)
    assert "antes\n\n╭" in texto
    assert "╯\n\n[+] Capa salva\n" in texto
    assert "\n\n\n" not in texto

    for respiro in ("separator", "blank", "emit_vazio"):
        ui, saida = terminal()
        ui.header("ÁLBUM", [("Título", "X")])
        getattr(ui, respiro, lambda ui=ui: ui.emit(""))()
        ui.emit("seguinte")
        assert "".join(saida).endswith("╯\n\nseguinte\n"), respiro

    # Branco já impresso antes não duplica com o lead do painel, e
    # painel após painel/resumo fica com um branco só entre eles.
    ui, saida = terminal()
    ui.emit("antes")
    ui.separator()
    ui.header("ÁLBUM", [("Título", "X")])
    ui.header("FAIXA", [("Título", "Y")])
    ui.summary_downloads("DO ÁLBUM", "X", 1, 1)
    ui.emit("fim")
    texto = "".join(saida)
    assert texto.count("\n\n\n") == 0
    assert texto.endswith("╯\n\nfim\n")

    ui, saida = terminal()
    ui.header("ÁLBUM", [("Título", "X")], lead=False)
    assert "".join(saida).startswith("╭")
    assert "".join(saida).endswith("╯\n\n")


def test_step_inline_isola_primeira_linha_viva_e_nao_abre_novas_atualizacoes(monkeypatch):
    from ultra_core.ui import terminal as terminal_mod

    class TTY:
        encoding = "utf-8"

        def __init__(self):
            self.texto = ""

        def isatty(self):
            return True

        def write(self, texto):
            self.texto += texto
            return len(texto)

        def flush(self):
            pass

    tty = TTY()
    monkeypatch.setattr(terminal_mod.sys, "stdout", tty)
    ui = TerminalUI(cor=False, unicode=False, largura=80)
    ui.emit("antes")
    ui.step_inline("aguardando")
    assert "antes\n\n\r\033[K[*] aguardando" in tty.texto  # um branco antes do slot

    ui.step_inline("ainda aguardando")
    assert tty.texto.count("ainda aguardando") == 1
    assert tty.texto.count("\n") == 2  # updates occupy the same physical line

    ui.emit("resultado")
    assert "\r\033[2Kresultado\n" in tty.texto  # permanente ocupa o slot, sem salto


@pytest.mark.parametrize(
    "estilo,topo",
    [
        ("round", "╭─ X ─"),
        ("square", "┌─ X ─"),
        ("double", "╔═ X ═"),
        ("heavy", "┏━ X ━"),
        ("ascii", "+- X -"),
        ("invalido", "╭─ X ─"),
    ],
)
def test_estilos_de_caixa(estilo, topo):
    ui, _ = terminal(estilo_caixa=estilo)
    assert ui.box("X", ["oi"])[0].startswith(topo)


def test_sem_unicode_cai_para_ascii() -> None:
    saida: list[str] = []

    def escrever(texto: str, fim: str = "\n") -> None:
        saida.append(texto + fim)

    ui = TerminalUI(
        cor=False,
        unicode=False,
        largura=80,
        saida=escrever,
    )
    linhas = ui.box("ÁLBUM", ["oi"])
    assert linhas[0].startswith("+- ")
    assert linhas[1].startswith("| ")
    assert ui.tree_last() == "`-"
    assert ui.tree_mid() == "|-"
    assert ui.join_meta("a", "b") == "a, b"


def test_caixa_mede_por_celulas_emoji_e_cjk():
    ui, _ = terminal()
    linhas = ui.box("T", ["🎵 música", "日本語テスト"])
    larguras = {largura_celulas(linha) for linha in linhas}
    assert len(larguras) == 1  # borda direita alinhada


def test_resumo_snapshot():
    # Desenho único: painel de 72 (não mais a caixa de 48), pares
    # "rótulo: valor" alinhados e decimais com vírgula.
    ui, saida = terminal()
    ui.summary_downloads(
        "DO ÁLBUM",
        "Random Access Memories",
        13,
        13,
        existing=2,
        elapsed=84,
        total_bytes=812_000_000,
    )
    texto = "".join(saida)
    assert "╭─ RESUMO DO ÁLBUM ─" in texto
    assert all(
        largura_celulas(linha) == 72 for linha in texto.splitlines() if linha.startswith(("╭", "│", "├", "╰"))
    )
    assert "│ Baixadas        : 13/13" in texto
    assert "│ Já existentes   : 2" in texto
    assert "│ Tempo total     : 1 min 24 s" in texto


def test_resumo_notas_legadas_sem_cinza():
    # Compatibilidade: notes em texto livre continuam, mas na cor
    # padrão com rótulo em accent -- nada do cinza inteiro de antes.
    ui, saida = terminal()
    ui.configure(cor=True)
    ui.summary_downloads(
        "DO ÁLBUM",
        "Álbum",
        1,
        1,
        notes=["Qualidade: FLAC 24-bit", "texto livre qualquer"],
    )
    texto = "".join(saida)
    assert "\033[38;5;245m" not in texto  # CINZA
    assert "Qualidade:" in sem_ansi(texto)


def test_decimais_com_virgula():
    ui, _ = terminal()
    assert ui.format_elapsed(42.0) == "42,0 s"
    assert ui.format_bytes(9_800_000) == "9,8 MB"
    assert ui.format_bytes(412_000_000) == "412 MB"
    assert ui.format_speed(412_000_000, 42.0) == "9,8 MB/s"
    assert ui.stats_text(57.4 * 1024 * 1024, 3.7, 57.4 * 1024 * 1024) == ("57,4 MB · 3,7 s · 15,5 MB/s")


def test_painel_detail_rotulo_e_comando_em_accent() -> None:
    saida: list[str] = []

    def escrever(texto: str, fim: str = "\n") -> None:
        saida.append(texto + fim)

    ui = TerminalUI(
        accent="255;128;0",
        cor=True,
        unicode=True,
        largura=80,
        saida=escrever,
    )
    painel = ui.painel("INSPECT", cols=48)
    painel.detail("Comando: meu-dl tags PASTA").detail("Pasta: /tmp/x")
    texto = "\n".join(painel.render())
    accent = "\033[38;2;255;128;0m"
    assert "\033[38;5;245m" not in texto  # nada de cinza inteiro
    assert f"{accent}Comando:\033[0m{accent} meu-dl tags PASTA\033[0m" in texto
    assert f"{accent}Pasta:\033[0m /tmp/x" in texto


def test_painel_snapshot():
    ui, _ = terminal()
    painel = ui.painel("ESTATISTICAS", cols=48)
    painel.kv("Total", "1234").ok("tudo certo").warn("atenção").rule().detail("nota")
    linhas = painel.render()
    assert linhas[0].startswith("╭─ ESTATISTICAS ─")
    assert any("TOTAL" in linha and "1234" in linha for linha in linhas)
    assert any(linha.startswith("├") for linha in linhas)
    assert linhas[-1].startswith("╰")


def _download(ui: TerminalUI, paralelo: bool) -> None:
    token = ui.begin_track_view(parallel=paralelo)
    indice = ui.set_track_index(ui.format_index(1, 15))
    try:
        ui.progress(ui.tail("Baixando: Essa Confusao", "57,4 MB · capa Apple (HQ)"))
        ui.done(
            ui.tail(
                "Concluído: Essa Confusao",
                ui.stats_text(57.4 * 1024 * 1024, 3.7, 57.4 * 1024 * 1024) + " · 4 conexões",
            )
        )
        ui.search("Procurando letras: Essa Confusao")
        for linha in ui.tagged_lines(
            "ok",
            ui.tail(
                "Letras: Essa Confusao",
                "sincronizadas · bilíngue PT · via Servico",
            ),
        ):
            ui.emit(linha)
        ui.finish_track_view("Essa Confusao", True)
    finally:
        ui.reset_track_index(indice)
        ui.end_track_view(token)


def test_arvore_sequencial_snapshot():
    ui, saida = terminal()
    _download(ui, paralelo=False)
    assert "".join(saida) == (
        "[01/15] Baixando: Essa Confusao   57,4 MB · capa Apple (HQ)\n"
        "[01/15] ├─ Áudio transferido   57,4 MB · 3,7 s · 15,5 MB/s · 4 conexões\n"
        "[01/15] ├─ Procurando letras: Essa Confusao\n"
        "[01/15] ├─ Letras: Essa Confusao   sincronizadas · bilíngue PT · via Servico\n"
        "[01/15] └─ Concluído: Essa Confusao\n"
    )


def test_arvore_paralela_bloco_atomico_snapshot():
    ui, saida = terminal()
    _download(ui, paralelo=True)
    # Largada + UM bloco (uma escrita) com um único └─ final.
    assert len(saida) == 2
    assert "".join(saida) == (
        "[01/15] Baixando: Essa Confusao   57,4 MB · capa Apple (HQ)\n"
        "[01/15] └─ Concluído: Essa Confusao\n"
        "           ├─ Arquivo  57,4 MB · 3,7 s · 15,5 MB/s\n"
        "           ├─ Origem   via Servico · 4 conexões\n"
        "           └─ Letras   sincronizadas · bilíngue PT\n"
    )


def test_blocos_sequenciais_sem_branco_entre_blocos():
    ui, saida = terminal()
    for indice, titulo in ((1, "Primeira"), (2, "Segunda")):
        token = ui.begin_track_view(parallel=False)
        token_indice = ui.set_track_index(ui.format_index(indice, 2))
        try:
            ui.progress(f"Baixando: {titulo}")
            ui.finish_track_view(titulo, True)
        finally:
            ui.reset_track_index(token_indice)
            ui.end_track_view(token)

    texto = "".join(saida)
    assert not texto.startswith("\n")
    # Regra do Eduardo (foto deezer): sem branco entre blocos de
    # faixa; respiro só o do painel.
    assert "\n\n" not in texto
    assert "Concluído: Primeira\n[02/02] Baixando: Segunda" in texto


def test_blocos_paralelos_sem_branco_mesmo_se_as_tarefas_ja_comecaram():
    ui, saida = terminal()
    primeira = copy_context()
    segunda = copy_context()
    token_a = primeira.run(ui.begin_track_view, True)
    indice_a = primeira.run(ui.set_track_index, ui.format_index(1, 2))
    primeira.run(ui.progress, "Baixando: Primeira")
    token_b = segunda.run(ui.begin_track_view, True)
    indice_b = segunda.run(ui.set_track_index, ui.format_index(2, 2))
    segunda.run(ui.progress, "Baixando: Segunda")

    primeira.run(ui.finish_track_view, "Primeira", True)
    segunda.run(ui.finish_track_view, "Segunda", True)
    primeira.run(ui.end_track_view, token_a)
    primeira.run(ui.reset_track_index, indice_a)
    segunda.run(ui.end_track_view, token_b)
    segunda.run(ui.reset_track_index, indice_b)

    texto = "".join(saida)
    assert not texto.startswith("\n")
    assert "\n\n" not in texto
    assert "Concluído: Primeira\n[02/02] └─ Concluído: Segunda\n" in texto


def test_arvore_paralela_erro_de_letra_sai_no_quiet():
    ui, saida = terminal(quiet=True)
    token = ui.begin_track_view(parallel=True)
    indice = ui.set_track_index(ui.format_index(2, 15))
    try:
        ui.progress("Baixando: Outra")
        ui.done(ui.tail("Concluído: Outra", "10.0 MB"))
        assert ui.tagged_lines("error", "Erro na pesquisa de letras: Outra") == []
        ui.finish_track_view("Outra", True)
    finally:
        ui.reset_track_index(indice)
        ui.end_track_view(token)
    texto = "".join(saida)
    assert "Concluído: Outra" in texto
    assert "erro na pesquisa de letras" in texto


def test_arvore_falha_fecha_com_nao_concluida():
    ui, saida = terminal()
    token = ui.begin_track_view(parallel=False)
    indice = ui.set_track_index(ui.format_index(3, 15))
    try:
        ui.progress("Baixando: Quebrada")
        ui.search("Procurando letras: Quebrada")
        ui.finish_track_view("Quebrada", False)
    finally:
        ui.reset_track_index(indice)
        ui.end_track_view(token)
    assert saida[-1] == "[03/15] └─ Não concluída: Quebrada\n"


def test_ja_existe_nao_fecha_arvore_e_avisa_no_quiet():
    ui, saida = terminal(quiet=True)
    token = ui.begin_track_view(parallel=True)
    indice = ui.set_track_index(ui.format_index(4, 15))
    try:
        ui.skip("Pulando: Ja Baixada (Ja existe)")
        ui.finish_track_view("Ja Baixada", True)
    finally:
        ui.reset_track_index(indice)
        ui.end_track_view(token)
    assert "".join(saida) == "[04/15] [!] Pulando: Ja Baixada (Ja existe)\n" or (
        "Pulando: Ja Baixada (Ja existe)" in "".join(saida) and "Concluído" not in "".join(saida)
    )


def test_ramo_extra_parametrizavel():
    ui, saida = terminal()
    token = ui.begin_track_view(parallel=True)
    indice = ui.set_track_index(ui.format_index(1, 2))
    try:
        ui.progress("Baixando: Faixa")
        ui.done(ui.tail("Concluído: Faixa", "10.0 MB"))
        ui.anotar_ramo("Capa", "Apple (HQ)", "1200x1200")
        ui.finish_track_view("Faixa", True)
    finally:
        ui.reset_track_index(indice)
        ui.end_track_view(token)
    texto = "".join(saida)
    assert "├─ Arquivo  10.0 MB" in texto
    assert "└─ Capa     Apple (HQ) · 1200x1200" in texto


def test_arvore_estreita_sem_rotulos():
    ui, saida = terminal(largura=50)
    _download(ui, paralelo=True)
    texto = "".join(saida)
    assert "Arquivo" not in texto
    assert "57,4 MB" in texto


@pytest.mark.parametrize(
    "args,esperado",
    [
        ((1, 15), "01/15"),
        ((5, 15, 2, 3), "02.05"),
        ((5, None, None, 1, True), "05"),
        ((5,), "05"),
        (("x", 15), ""),
    ],
)
def test_format_index(args, esperado):
    assert TerminalUI.format_index(*args) == esperado


def test_mensagens_tags_e_quiet():
    ui, saida = terminal(quiet=True)
    ui.ok("certo")
    ui.step("etapa")
    ui.warn("aviso")
    ui.error("erro")
    ui.skip("pulou")
    texto = "".join(saida)
    assert "certo" not in texto and "etapa" not in texto and "pulou" not in texto
    assert "[!] aviso" in texto and "[!] erro" in texto


def test_texto_celulas_quebra_e_trunca():
    assert largura_celulas("\033[31m🎵ab\033[0m") == 4
    assert sem_ansi("\033[31mab\033[0m") == "ab"
    assert truncar("abcdefghij", 6) == "abc..."
    linhas = quebrar_linhas("uma palavra bem comprida aqui", 12)
    assert all(largura_celulas(linha) <= 12 for linha in linhas)


def test_step_inline_cabe_na_largura_viva_e_primeira_saida_sem_branco_no_topo(monkeypatch):
    # Janela atual de 37 colunas (iPad em Split View) com largura do
    # boot em 100: a etapa viva cabe em 36, sem ocupar a última
    # coluna nem quebrar fisicamente (quebra = duplicação no a-Shell).
    import os

    from ultra_core.ui import terminal as terminal_mod
    from ultra_core.ui.texto import largura_celulas, sem_ansi

    class TTY:
        encoding = "utf-8"

        def __init__(self):
            self.texto = ""

        def isatty(self):
            return True

        def fileno(self):
            return 1

        def write(self, texto):
            self.texto += texto
            return len(texto)

        def flush(self):
            pass

    tty = TTY()
    monkeypatch.setattr(terminal_mod.sys, "stdout", tty)
    monkeypatch.setattr(terminal_mod.os, "get_terminal_size", lambda _fd: os.terminal_size((37, 24)))
    ui = TerminalUI(cor=False, unicode=True, largura=100)
    ui.step_inline("Etapa: consultando um serviço com nome bem longo demais")
    assert not tty.texto.startswith("\n")
    visivel = sem_ansi(tty.texto).removeprefix("\r")
    assert "\n" not in visivel
    assert largura_celulas(visivel) <= 36


def test_paralelo_sem_branco_entre_baixando_e_concluido_nem_entre_blocos():
    # Foto do deezer: branco entre Baixando/Concluído. No paralelo,
    # outra faixa conclui no meio e o branco de separação caía
    # dentro do bloco da primeira. Respiro só o do painel.
    ui, saida = terminal()
    ctx_a, ctx_b = copy_context(), copy_context()

    def larga(titulo, indice):
        ui.begin_track_view(parallel=True)
        ui.set_track_index(indice)
        ui.progress(f"Baixando: {titulo}")
        ui.separator()
        ui.blank()
        ui.emit("")

    ctx_a.run(larga, "A", "01/02")
    ctx_b.run(larga, "B", "02/02")
    ctx_b.run(ui.finish_track_view, "B", True)
    ctx_a.run(ui.finish_track_view, "A", True)
    texto = "".join(saida)
    assert "\n\n" not in texto
    assert texto == (
        "[01/02] Baixando: A\n[02/02] Baixando: B\n[02/02] └─ Concluído: B\n[01/02] └─ Concluído: A\n"
    )

    # Sequencial: branco interno de texto multilinha colapsa e
    # separator/blank/emit("") dentro da vista não entram.
    ui, saida = terminal()
    ui.begin_track_view(parallel=False)
    ui.set_track_index("01/01")
    ui.progress("Baixando: A")
    ui.emit("detalhe\n\noutro detalhe")
    ui.separator()
    ui.finish_track_view("A", True)
    texto = "".join(saida)
    assert "\n\n" not in texto
    assert "detalhe\noutro detalhe\n" in texto

    # Painel mantém exatamente um branco antes/depois.
    ui, saida = terminal()
    ui.emit("antes")
    ui.header("ÁLBUM", [("Título", "X")])
    ui.emit("depois")
    texto = "".join(saida)
    assert "antes\n\n╭" in texto and "╯\n\ndepois\n" in texto
    assert "\n\n\n" not in texto
