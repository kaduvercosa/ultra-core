"""Contrato do renderer único: espaçamento igual nos três programas.

Snapshot estreito/largo, sequencial/paralelo e compatibilidade das
portas antigas (TerminalUI/Apresentacao/fachada) -- clone desencontrado
não quebra e o respiro sai do núcleo, nunca do programa.
"""

from __future__ import annotations

import contextlib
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


def test_booklet_secao_respira_um_branco_antes_do_primeiro_baixando():
    # Foto qobuz: "Concluído: Digital Booklet" agarrado no primeiro
    # Baixando. Seção -> faixa = exatamente um branco; entre blocos
    # de faixa, nenhum; painel mantém um antes/depois sem somar.
    renderer, saida = tela(80)
    renderer.cabecalho("ÁLBUM", [("Título", "Disco")])
    renderer.etapa("Gerando Digital Booklet...")
    renderer.ok(" └─ Concluído: Digital Booklet.txt (Credits & Review)")
    for indice, titulo in (("01/02", "A"), ("02/02", "B")):
        with renderer.bloco_faixa(indice, paralelo=True) as faixa:
            faixa.baixando(f"Baixando: {titulo}")
            faixa.concluir(titulo)
    texto = "".join(saida)
    assert "Concluído: Digital Booklet.txt (Credits & Review)\n\n[01/02] Baixando: A\n" in texto
    assert "Concluído: A\n[02/02] Baixando: B\n" in texto
    assert "\n\n\n" not in texto
    # Seção via emitir/Bloco também arma o respiro; faixa via Bloco consome.
    renderer, saida = tela(80)
    renderer.emitir(Bloco.secao(["seção solta"]))
    renderer.emitir(Bloco.faixa(["[01/01] Baixando: A", "[01/01] └─ Concluído: A"]))
    renderer.emitir(Bloco.faixa(["[01/01] Baixando: B"]))
    assert "".join(saida) == (
        "seção solta\n\n[01/01] Baixando: A\n[01/01] └─ Concluído: A\n[01/01] Baixando: B\n"
    )
    # Painel logo antes: o branco de depois já é o respiro, sem segundo.
    renderer, saida = tela(80)
    renderer.painel("ÁLBUM", pares=[("Título", "Disco")])
    with renderer.bloco_faixa("01/01", paralelo=True) as faixa:
        faixa.baixando("Baixando: A")
        faixa.concluir("A")
    assert "╯\n\n[01/01] Baixando: A\n" in "".join(saida)
    assert "\n\n\n" not in "".join(saida)


def test_paralelo_download_sai_a_medida_que_acontece_sem_ordenar():
    # Regra nova: nada segurando/ordenando entre faixas -- B conclui
    # antes de A e sai antes; só a mesma faixa é coerente.
    renderer, saida = tela(80)
    ctx_a, ctx_b = copy_context(), copy_context()

    def abre(ctx, indice, titulo):
        ctx.run(lambda: renderer.terminal.set_track_index(indice))
        ctx.run(lambda: renderer.terminal.begin_track_view(parallel=True, titulo=titulo))

    abre(ctx_a, "01/02", "A")
    abre(ctx_b, "02/02", "B")
    ctx_a.run(renderer.terminal.progress, "Baixando: A")
    ctx_b.run(renderer.terminal.progress, "Baixando: B")
    ctx_b.run(renderer.terminal.finish_track_view, "B", True)
    # Flush imediato: B já está na tela sem A ter concluído.
    assert "[02/02] └─ Concluído: B\n" in "".join(saida)
    ctx_a.run(renderer.terminal.finish_track_view, "A", True)
    assert "".join(saida) == (
        "[01/02] Baixando: A\n[02/02] Baixando: B\n[02/02] └─ Concluído: B\n[01/02] └─ Concluído: A\n"
    )


def test_coerencia_mesma_faixa_baixando_antes_do_concluido():
    # Fechamento chegando antes da largada (paralelo fora de ordem):
    # o núcleo emite o Baixando antes, suprime o tardio e o segundo
    # fechamento/ramo tardio nunca sai depois do Concluído.
    renderer, saida = tela(80)
    renderer.etapa("Gerando Digital Booklet...")
    renderer.ok(" └─ Concluído: Digital Booklet.txt")
    ctx = copy_context()

    def invertida():
        with renderer.bloco_faixa("01/02", paralelo=True) as faixa:
            faixa.concluir("A")
            faixa.baixando("Baixando: A")
            faixa.anotar_ramo("Capa", "Apple HQ")
            faixa.concluir("A")

    ctx.run(invertida)
    texto = "".join(saida)
    assert texto.index("Baixando: A") < texto.index("Concluído: A")
    assert texto.count("Baixando: A") == 1 and texto.count("Concluído: A") == 1
    assert "Apple HQ" not in texto
    assert "Digital Booklet.txt\n\n[01/02] Baixando: A\n" in texto
    # Sequencial idem, e falha com ramo aberto fecha coerente.
    renderer, saida = tela(80)
    with renderer.bloco_faixa("01/01") as faixa:
        faixa.concluir("X")
        faixa.baixando("Baixando: X")
    assert "".join(saida) == "[01/01] Baixando: X\n[01/01] └─ Concluído: X\n"


def test_vigia_faixa_aberta_linha_viva_apos_5s_nomeando_espera(monkeypatch):
    renderer, _saida = tela(80)
    relogio = [100.0]
    renderer.terminal.relogio = lambda: relogio[0]
    renderer.terminal._ultima_permanente_em = relogio[0]
    monkeypatch.setattr(renderer.terminal, "suporta_linha_viva", lambda: True)
    vivas: list[str] = []
    monkeypatch.setattr(renderer.terminal, "step_inline", lambda msg: vivas.append(str(msg)))
    with renderer.bloco_faixa("01/15", paralelo=True, titulo="Faixa Lenta") as faixa:
        faixa.baixando("Baixando: Faixa Lenta")
        renderer.terminal._ultima_permanente_em = relogio[0]
        relogio[0] += 4.9
        assert renderer.terminal.verificar_linha_viva_faixa() is False
        relogio[0] += 2.1
        assert renderer.terminal.verificar_linha_viva_faixa() is True
        assert vivas == ["Aguardando: [01/15] Faixa Lenta · sem atualização há 7s"]
        # Não redesenha a cada tick: um slot só, ~1x/s.
        assert renderer.terminal.verificar_linha_viva_faixa() is False
        relogio[0] += 1.0
        assert renderer.terminal.verificar_linha_viva_faixa() is True
        assert vivas[-1].endswith("há 8s")
        faixa.concluir("Faixa Lenta")
    # Permanente ocupou o slot; sem faixa aberta, nada de viva.
    relogio[0] += 30.0
    assert renderer.terminal.verificar_linha_viva_faixa() is False
    # Sem TTY/quiet/Atalho: transitória nunca vira permanente no arquivo.
    renderer.terminal.configure(quiet=True)
    assert renderer.terminal.verificar_linha_viva_faixa() is False


def test_vigia_faixa_cede_slot_a_demora_que_nomeia_motivo(monkeypatch):
    from ultra_core import demora

    renderer, _saida = tela(80)
    relogio = [0.0]
    renderer.terminal.relogio = lambda: relogio[0]
    monkeypatch.setattr(renderer.terminal, "suporta_linha_viva", lambda: True)
    vivas: list[str] = []
    monkeypatch.setattr(renderer.terminal, "step_inline", lambda msg: vivas.append(str(msg)))
    demora.reiniciar_linha_viva()
    try:
        with renderer.bloco_faixa("01/01", paralelo=True, titulo="A") as faixa:
            faixa.baixando("Baixando: A")
            # Demora assume o slot depois da permanente (tick dela).
            demora.assumir_linha_viva("demora")
            assert demora.dono_linha_viva() == "demora"
            renderer.terminal._ultima_permanente_em = 0.0
            relogio[0] = 9.0
            assert renderer.terminal.verificar_linha_viva_faixa() is False
            assert vivas == []
            faixa.concluir("A")
    finally:
        demora.reiniciar_linha_viva()


def test_vigia_faixa_timeout_nao_congela_nem_impede_religar():
    import asyncio

    renderer, _saida = tela(80)

    async def cenario():
        with renderer.bloco_faixa("01/01", paralelo=True, titulo="A"):
            vigia = renderer.terminal._vigia_faixa
            assert vigia is not None and not vigia.done()
            renderer.terminal._viva_faixa_ativa = True
            vigia.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await vigia
            await asyncio.sleep(0)  # callback de limpeza da vigia
            assert renderer.terminal._viva_faixa_ativa is False
            # Próxima faixa religa a vigia (referência morta não trava).
            with renderer.bloco_faixa("01/01", paralelo=True, titulo="B"):
                nova = renderer.terminal._vigia_faixa
                assert nova is not None and nova is not vigia and not nova.done()

    asyncio.run(cenario())


def test_saida_padrao_flush_imediato(monkeypatch):
    # Baixando/Concluído à medida que acontecem: nada preso no
    # buffer do stdout (a-Shell lia como terminal travado).
    import sys

    from ultra_core.ui.terminal import _saida_padrao

    class Fluxo:
        encoding = "utf-8"

        def __init__(self):
            self.texto = ""
            self.flushes = 0

        def write(self, texto):
            self.texto += texto
            return len(texto)

        def flush(self):
            self.flushes += 1

        def isatty(self):
            return True

    fluxo = Fluxo()
    monkeypatch.setattr(sys, "stdout", fluxo)
    _saida_padrao("[01/01] Baixando: A", "\n")
    assert "Baixando: A" in fluxo.texto
    assert fluxo.flushes >= 1


def test_vigia_nao_conta_silencio_anterior_a_abertura_da_faixa(monkeypatch):
    # Devin #137: silêncio antes da faixa não dispara a viva na
    # largada nem infla a espera exibida.
    renderer, _saida = tela(80)
    relogio = [1000.0]
    renderer.terminal.relogio = lambda: relogio[0]
    renderer.terminal._ultima_permanente_em = 0.0  # silêncio antigo
    monkeypatch.setattr(renderer.terminal, "suporta_linha_viva", lambda: True)
    vivas: list[str] = []
    monkeypatch.setattr(renderer.terminal, "step_inline", lambda msg: vivas.append(str(msg)))
    with renderer.bloco_faixa("01/01", paralelo=True, titulo="A") as faixa:
        faixa.baixando("Baixando: A")
        renderer.terminal._ultima_permanente_em = 0.0
        assert renderer.terminal.verificar_linha_viva_faixa() is False
        relogio[0] += 6.0
        assert renderer.terminal.verificar_linha_viva_faixa() is True
        assert vivas[-1].endswith("há 6s")
        faixa.concluir("A")
