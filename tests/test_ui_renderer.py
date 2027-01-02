"""Contrato do renderer único: espaçamento igual nos três programas.

Snapshot estreito/largo, sequencial/paralelo e compatibilidade das
portas antigas (TerminalUI/Apresentacao/fachada) -- clone desencontrado
não quebra e o respiro sai do núcleo, nunca do programa.
"""

from __future__ import annotations

from contextvars import copy_context

from ultra_core.ui import Bloco, Renderer, TerminalUI, TipoBloco, juntar_blocos, respiro_entre
from ultra_core.ui.texto import largura_celulas


def tela(largura: int = 80) -> tuple[Renderer, list[str]]:
    saida: list[str] = []
    renderer = Renderer(
        cor=False,
        unicode=True,
        largura=largura,
        saida=lambda texto, fim: saida.append(texto + fim),
    )
    return renderer, saida


def test_respiro_entre_tipos_de_bloco():
    painel, faixa, secao, linha = (
        TipoBloco.PAINEL,
        TipoBloco.FAIXA,
        TipoBloco.SECAO,
        TipoBloco.LINHA,
    )
    assert respiro_entre(painel, faixa) and respiro_entre(faixa, painel)
    assert respiro_entre(secao, secao) and respiro_entre(painel, painel)
    assert not respiro_entre(faixa, faixa)
    assert not respiro_entre(linha, secao) and not respiro_entre(secao, linha)
    # Painel respira até junto de linha comum no mesmo lote (devin #136).
    assert respiro_entre(painel, linha) and respiro_entre(linha, painel)
    assert juntar_blocos(Bloco.painel(["╭─ P ─╮", "╰─────╯"]), Bloco.linha("depois")) == (
        "╭─ P ─╮\n╰─────╯\n\ndepois"
    )
    # Bloco de faixa pronto: branco interno some (devin #136).
    assert Bloco.faixa(["Baixando: A", "", "Concluído: A"]).linhas == (
        "Baixando: A",
        "Concluído: A",
    )


def test_juntar_blocos_por_tipo_sem_branco_nas_pontas():
    texto = juntar_blocos(
        Bloco.painel(["╭─ A ─╮", "╰─────╯"]),
        Bloco.faixa(["[01/02] Baixando: A", "[01/02] └─ Concluído: A"]),
        Bloco.faixa(["[02/02] Baixando: B", "[02/02] └─ Concluído: B"]),
        ["seção solta"],
        Bloco.linha("continuação"),
        None,
        [],
    )
    assert texto == (
        "╭─ A ─╮\n╰─────╯\n"
        "\n"
        "[01/02] Baixando: A\n[01/02] └─ Concluído: A\n"
        "[02/02] Baixando: B\n[02/02] └─ Concluído: B\n"
        "\n"
        "seção solta\n"
        "continuação"
    )


def _fluxo(largura: int) -> str:
    renderer, saida = tela(largura)
    renderer.cabecalho("ÁLBUM", [("Título", "Disco"), ("Qualidade", "FLAC 24/96")])
    for indice, titulo in (("01/02", "Primeira"), ("02/02", "Segunda")):
        with renderer.bloco_faixa(indice, paralelo=True) as faixa:
            faixa.baixando(f"Baixando: {titulo}")
            faixa.anotar_ramo("Capa", "Apple HQ")
            faixa.concluir(titulo)
    renderer.painel("RESUMO", pares=[("Baixadas", "2/2")])
    renderer.permanente("depois do painel")
    return "".join(saida)


def test_snapshot_largo_painel_faixas_resumo():
    texto = _fluxo(100)
    linhas = texto.split("\n")
    # Um branco antes/depois de cada painel, nenhum entre faixas.
    assert linhas[0] == ""
    assert "Apple HQ\n[02/02] Baixando: Segunda" in texto
    assert "\n\n\n" not in texto
    assert texto.count("\n\n") == 3  # antes/depois do cabeçalho, antes do resumo
    assert "╯\n\ndepois do painel\n" in texto
    assert "[01/02] └─ Concluído: Primeira" in texto


def test_snapshot_estreito_mesmo_espaçamento_e_largura():
    texto = _fluxo(40)
    assert "\n\n\n" not in texto
    assert "Apple HQ\n[02/02] Baixando: Segunda" in texto
    assert "╯\n\ndepois do painel\n" in texto
    for linha in texto.split("\n"):
        assert largura_celulas(linha) <= 40, linha


def test_paralelo_sem_branco_mesmo_com_respiro_do_programa():
    # Programa antigo chamando separator/blank/emit("")/emitir no meio
    # do bloco: o núcleo suprime, igual nos três.
    renderer, saida = tela(80)
    ctx_a, ctx_b = copy_context(), copy_context()

    def larga(titulo: str, indice: str) -> None:
        with renderer.bloco_faixa(indice, paralelo=True) as faixa:
            faixa.baixando(f"Baixando: {titulo}")
            renderer.separador()
            renderer.terminal.blank()
            renderer.terminal.emit("")
            renderer.emitir(Bloco.secao(["detalhe", "", "outro detalhe"]))
            faixa.concluir(titulo)

    ctx_a.run(larga, "A", "01/02")
    ctx_b.run(larga, "B", "02/02")
    texto = "".join(saida)
    assert "\n\n" not in texto
    assert texto == (
        "[01/02] Baixando: A\ndetalhe\noutro detalhe\n[01/02] └─ Concluído: A\n"
        "[02/02] Baixando: B\ndetalhe\noutro detalhe\n[02/02] └─ Concluído: B\n"
    )


def test_emitir_chamadas_separadas_respira_uma_vez():
    renderer, saida = tela(80)
    renderer.emitir(["primeira seção"])
    renderer.emitir(["segunda seção"])
    renderer.separador()
    renderer.emitir(Bloco.painel(["╭─ P ─╮", "╰─────╯"]))
    renderer.emitir(Bloco.linha("colada depois do respiro do painel"))
    texto = "".join(saida)
    assert texto == (
        "primeira seção\n\nsegunda seção\n\n╭─ P ─╮\n╰─────╯\n\ncolada depois do respiro do painel\n"
    )


def test_emissor_ordenado_ligado_ao_renderer(monkeypatch):
    renderer, saida = tela(80)
    monkeypatch.setattr(renderer.terminal, "suporta_linha_viva", lambda: True)
    relogio = [0.0]
    emissor = renderer.emissor_ordenado(
        [("album", Bloco.painel(["╭─ ÁLBUM ─╮", "╰─────────╯"]), ["a", "b"])],
        texto_viva=lambda: "processando…",
        relogio=lambda: relogio[0],
    )
    emissor.concluir("b", Bloco.secao(["item b"]))
    assert saida == []  # fora de ordem espera, painel não sai antes
    relogio[0] = 6.0
    assert emissor.verificar_linha_viva() is True
    emissor.concluir("a", Bloco.secao(["item a"]))
    texto = "".join(saida)
    assert texto.index("╭─ ÁLBUM") < texto.index("item a") < texto.index("item b")
    assert "╯\n\nitem a\n\nitem b\n" in texto
    emissor.finalizar()


def test_compat_portas_antigas_mesmo_respiro():
    # TerminalUI direto, Apresentacao.emitir e Painel: mesmo contrato.
    saida: list[str] = []
    ui = TerminalUI(cor=False, unicode=True, largura=80, saida=lambda t, f: saida.append(t + f))
    ui.emit("antes")
    ui.header("ÁLBUM", [("Título", "X")])
    ui.apresentacao().emitir(["seção da apresentação"])
    painel = ui.painel("RELATÓRIO")
    painel.kv("Pasta", "/tmp/x")
    painel.emit()
    ui.emit("depois")
    texto = "".join(saida)
    assert "\n\n\n" not in texto
    assert "antes\n\n╭" in texto
    assert "╯\n\nseção da apresentação\n\n╭" in texto
    assert "╯\n\ndepois\n" in texto


def test_renderer_adota_terminal_existente_e_recusa_dois():
    ui = TerminalUI(cor=False, unicode=True, largura=80)
    renderer = Renderer(ui)
    assert renderer.terminal is ui
    assert ui.renderer().terminal is ui
    try:
        Renderer(ui, largura=40)
    except TypeError:
        pass
    else:  # pragma: no cover - o contrato é recusar
        raise AssertionError("terminal + parâmetros tinha de recusar")


def test_renderer_superficie_completa_sem_branco_extra():
    renderer, saida = tela(80)
    renderer.configure(quiet=False)
    renderer.etapa("Procurando")
    renderer.ok("pronto")
    renderer.aviso("atenção")
    renderer.erro("falhou")
    renderer.detalhe("detalhe recuado")
    renderer.linha_viva("etapa viva")
    renderer.limpar_linha_viva()
    renderer.permanente("permanente", sempre=True)
    with renderer.bloco_faixa("01/01") as faixa:
        faixa.baixando("Baixando: X")
        faixa.etapa("Capa")
        faixa.audio_transferido("Áudio transferido")
        faixa.letras("Letras: sincronizada")
        faixa.concluir("X")
    with renderer.bloco_faixa("02/02") as faixa:
        faixa.existente("Já existe: Y")
    renderer.resumo("RESUMO", [("Baixadas", "1/1", "ok")])
    renderer.resumo_downloads("DO ÁLBUM", "Disco", success=1, total=1)
    texto = "".join(saida)
    assert "\n\n\n" not in texto
    assert "Baixando: X" in texto and "Concluído: X" in texto
    assert Bloco.secao(["a"]).texto == "a" and not Bloco.secao([])
    assert renderer.apresentacao is not None


def test_gate_atalho_comum_buffer_resumo_e_erro_fatal():
    # Gate antes duplicado em cada programa: intermediário não sai,
    # resumo é o resultado; sem resumo, buffer sai inteiro no fim.
    espelhado: list[str] = []
    renderer, saida = tela(80)
    renderer.terminal.espelho = lambda texto: espelhado.append(str(texto))
    renderer.definir_atalho(True)
    renderer.aviso("aviso intermediário")
    renderer.erro("erro intermediário")
    assert saida == []
    assert espelhado  # banner do Atalho continua recebendo
    renderer.resultado_atalho("resumo total")
    renderer.aviso("tardio")
    renderer.encerrar_atalho()
    assert "".join(saida) == "resumo total\n"

    renderer, saida = tela(80)
    renderer.terminal.definir_atalho(True)
    renderer.terminal.emit_always("erro fatal sem resumo")
    renderer.encerrar_atalho()
    assert "".join(saida) == "erro fatal sem resumo\n"

    # Desligar antes do resumo descarrega (comando que não baixa).
    renderer, saida = tela(80)
    renderer.terminal.configure(atalho=True)
    renderer.terminal.emit_always("listagem")
    renderer.terminal.configure(atalho=False)
    assert "".join(saida) == "listagem\n"


def test_emissor_sem_tty_nao_grava_aviso_temporario():
    # Saída redirecionada: nada de "[*] processando…" no arquivo (devin #136).
    renderer, saida = tela(80)
    relogio = [0.0]
    emissor = renderer.emissor_ordenado(
        [("album", None, ["a"])],
        texto_viva=lambda: "processando…",
        relogio=lambda: relogio[0],
    )
    relogio[0] = 6.0
    assert emissor.verificar_linha_viva() is False
    emissor.concluir("a", Bloco.secao(["item a"]))
    assert "".join(saida) == "item a\n"
    emissor.finalizar()
