"""Apresentação unificada: painel, pares, legenda, bloco, resumo e respiros."""

from __future__ import annotations

import pytest

from ultra_core.ui import (
    LARGURA_APRESENTACAO,
    Apresentacao,
    BlocoItem,
    DiffCampo,
    LinhaResumo,
    TerminalUI,
    colorir_rotulo,
    juntar_blocos,
    parece_rotulo,
)
from ultra_core.ui.texto import largura_celulas, sem_ansi

pytestmark = pytest.mark.unit

ACCENT = "\033[38;2;255;128;0m"
VERDE = "\033[32m"
AMARELO = "\033[33m"
CINZA = "\033[38;5;245m"
VERMELHO = "\033[31m"
RESET = "\033[0m"


def _ap(cor: bool = False, largura: int = 80, unicode: bool = True) -> Apresentacao:
    ui = TerminalUI(accent="255;128;0", cor=cor, unicode=unicode, largura=largura)
    return Apresentacao(ui)


def test_painel_com_conteudo_snapshot_sem_cor():
    ap = _ap()
    linhas = ap.painel(
        "TAGS RETROATIVAS",
        pares=[
            ("Pasta", "/tmp/audit/Musica"),
            ("Arquivos", 5),
            ("Modo", "simulação (--dry-run)"),
            ("Capas Apple", "não pesquisadas (sem login/API)"),
        ],
    )
    assert linhas[0].startswith("╭─ TAGS RETROATIVAS ─")
    assert linhas[0].endswith("╮")
    assert linhas[-1].startswith("╰") and linhas[-1].endswith("╯")
    # Largura única de 72 num terminal de 80, corpo DENTRO da caixa.
    assert all(largura_celulas(linha) == LARGURA_APRESENTACAO for linha in linhas)
    assert "│ Pasta      : /tmp/audit/Musica" in linhas[1]
    assert "│ Capas Apple: não pesquisadas (sem login/API)" in linhas[4]


def test_painel_sem_corpo_nao_desenha_caixa_vazia():
    ap = _ap()
    assert ap.painel("TÍTULO") == []
    assert ap.painel("TÍTULO", pares=[], linhas=[]) == []
    assert ap.painel("TÍTULO", linhas=["", None]) == []


def test_painel_rotulo_accent_valor_padrao():
    ap = _ap(cor=True)
    linhas = ap.painel("LIMPEZA (simulação)", pares=[("Pasta", "/tmp/x"), ("A remover", 1)])
    corpo = linhas[1]
    assert f"{ACCENT}Pasta    :{RESET} /tmp/x" in corpo
    # Valor sem cor própria: nenhum código entre o reset do rótulo e o valor.
    assert f"{RESET} /tmp/x{RESET}" in corpo


def test_largura_unica_teto_e_terminal_estreito():
    assert _ap(largura=200).largura == 72
    assert _ap(largura=80).largura == 72
    assert _ap(largura=48).largura == 47
    assert _ap(largura=32).largura == 31
    # Largura explícita só encolhe o teto.
    ui = TerminalUI(cor=False, unicode=True, largura=200)
    assert Apresentacao(ui, largura=60).largura == 60
    assert Apresentacao(ui, largura=100).largura == 72
    # Bloco aberto e painel usam a mesma largura.
    ap = _ap(largura=48)
    painel = ap.painel("X", pares=[("Pasta", "/tmp/um/caminho/bem/longo/para/quebrar")])
    assert all(largura_celulas(linha) == 47 for linha in painel)
    pares = ap.pares([("Modo", "refazer pausas (só letras que já têm o símbolo)")])
    assert all(largura_celulas(linha) <= 47 for linha in pares)


def test_pares_valor_longo_quebra_alinhado_sob_o_valor():
    ap = _ap()
    linhas = ap.pares(
        [
            ("Pasta", "/tmp/audit/Musica"),
            ("Modo", "refazer pausas (só letras que já têm o símbolo; nada mais é inserido)"),
        ]
    )
    assert linhas[0] == " • Pasta: /tmp/audit/Musica"
    assert linhas[1].startswith(" • Modo : refazer pausas")
    # Continuação alinhada sob o valor, nunca solta na margem.
    assert all(linha.startswith("          ") for linha in linhas[2:])
    assert all(largura_celulas(linha) <= 72 for linha in linhas)


def test_pares_rotulo_longo_nao_empurra_o_grupo():
    ap = _ap()
    linhas = ap.pares(
        [("Pasta", "/tmp/x"), ("Um rótulo comprido demais para a coluna", "valor")]
    )
    assert linhas[0] == " • Pasta: /tmp/x"
    assert "Um rótulo comprido demais para a coluna:" in linhas[1]
    assert linhas[2].strip() == "valor"


def test_legenda_cores_snapshot_e_cores():
    sem_cor = _ap().legenda_cores()
    assert sem_cor == [
        " Legenda das cores:",
        "   • verde     alteração aplicada",
        "   • amarelo   atenção: algo ficou pendente",
        "   • cinza     nada a alterar",
        "   • vermelho  erro",
    ]
    com_cor = _ap(cor=True).legenda_cores()
    assert f"{ACCENT}Legenda das cores:{RESET}" in com_cor[0]
    assert f"{VERDE}• verde{RESET}" in com_cor[1]
    assert f"{AMARELO}• amarelo{RESET}" in com_cor[2]
    assert f"{CINZA}• cinza{RESET}" in com_cor[3]
    assert f"{VERMELHO}• vermelho{RESET}" in com_cor[4]
    # Explicação na cor padrão.
    assert "alteração aplicada" in sem_ansi(com_cor[1])
    assert com_cor[1].endswith("alteração aplicada")


def test_legenda_explicacoes_do_programa():
    linhas = _ap().legenda_cores(
        [("verde", "letra inserida ou alterada"), ("cinza", "nada a alterar")]
    )
    assert linhas[1].strip().startswith("• verde")
    assert "letra inserida ou alterada" in linhas[1]


def test_bloco_item_alterado_com_diff_snapshot():
    ap = _ap()
    linhas = ap.bloco_item(
        BlocoItem(
            "02 - Segunda.flac",
            status="alterado",
            indice=(2, 5),
            detalhes=[("Capa", "não pesquisada")],
            diffs=[
                DiffCampo(
                    "ARTIST",
                    antigos="Artista Teste, Convidado",
                    novos=["Artista Teste", "Convidado"],
                )
            ],
        )
    )
    assert linhas == [
        "[+] [2/5] 02 - Segunda.flac",
        "   Capa: não pesquisada",
        "      ~ ARTIST:",
        "          - Artista Teste, Convidado",
        "          + Artista Teste",
        "          + Convidado",
    ]


def test_bloco_item_cores_por_status_e_detalhe_accent():
    ap = _ap(cor=True)
    alterado = ap.bloco_item("a.flac", status="alterado", detalhes=[("Capa", "ok")])
    assert alterado[0] == f"{VERDE}[+] a.flac{RESET}"
    assert alterado[1] == f"   {ACCENT}Capa:{RESET} ok"
    inalterado = ap.bloco_item("b.flac", status="inalterado", detalhes=[("Capa", "ok")])
    assert inalterado[0] == f"{CINZA}[-] b.flac{RESET}"
    # Detalhe do inalterado também tem rótulo em accent (não some a cor).
    assert inalterado[1] == f"   {ACCENT}Capa:{RESET} ok"
    erro = ap.bloco_item("c.flac", status="erro", detalhes=[("Erro", "arquivo inválido")])
    assert erro[0] == f"{VERMELHO}[!] c.flac{RESET}"
    atencao = ap.bloco_item("d.flac", status="atencao")
    assert atencao[0] == f"{AMARELO}[!] d.flac{RESET}"
    diff = ap.bloco_item(
        "e.flac", status="alterado", diffs=[DiffCampo("TITLE", antigos="velho", novos="novo")]
    )
    assert diff[1] == f"      {VERDE}~ TITLE:{RESET}"
    assert diff[2] == f"{AMARELO}          - velho{RESET}"
    assert diff[3] == f"{VERDE}          + novo{RESET}"


def test_bloco_item_diff_remocao_mostra_vazio_e_texto_livre():
    ap = _ap()
    linhas = ap.bloco_item(
        "a.flac",
        status="alterado",
        detalhes=["sem login/API: capa não pesquisada"],
        diffs=[("COMMENT", "link antigo", ())],
    )
    assert "   sem login/API: capa não pesquisada" in linhas
    assert "          + (vazio)" in linhas


def test_blocos_itens_com_respiro_entre_eles():
    ap = _ap()
    linhas = ap.blocos_itens(
        [BlocoItem("a.flac", status="alterado"), BlocoItem("b.flac", status="inalterado")]
    )
    assert linhas == ["[+] a.flac", "", "[-] b.flac"]


def test_resumo_explicado_snapshot_sem_cor():
    ap = _ap()
    linhas = ap.resumo(
        "Resumo da simulação",
        [
            LinhaResumo("Arquivos analisados", 5, "faixas encontradas na pasta"),
            LinhaResumo("Seriam atualizados", 1, "faixas com tags alteradas", tom="verde"),
            LinhaResumo("Erros", 0, "falhas ao gravar tags", tom="cinza"),
        ],
        conclusao="Simulação concluída -- nenhum arquivo foi alterado.",
        comando="meu-dl tags --offline",
        rotulo_comando="Para aplicar de verdade",
    )
    assert linhas[0] == "[+] Simulação concluída -- nenhum arquivo foi alterado."
    assert linhas[1] == ""
    assert linhas[2] == " Resumo da simulação:"
    assert linhas[3] == " • Arquivos analisados: 5 faixas encontradas na pasta"
    assert linhas[4] == " • Seriam atualizados : 1 faixas com tags alteradas"
    assert linhas[5] == " • Erros              : 0 falhas ao gravar tags"
    assert linhas[6] == ""
    assert linhas[7] == "[i] Para aplicar de verdade: meu-dl tags --offline"


def test_resumo_cores_rotulo_numero_e_comando():
    ap = _ap(cor=True)
    linhas = ap.resumo(
        "Resumo",
        [LinhaResumo("Atualizados", 1, "faixas alteradas", tom="verde")],
        comando="meu-dl tags --undo abc123",
        rotulo_comando="Para desfazer",
    )
    assert f"{ACCENT}Resumo:{RESET}" in linhas[0]
    # Rótulo em accent, número no tom, explicação na cor padrão.
    assert f"{ACCENT}Atualizados:{RESET} {VERDE}1{RESET} faixas alteradas" in linhas[1]
    # Comando sugerido em accent (rótulo e comando), sem cor na explicação.
    assert linhas[-1] == (
        f"{ACCENT}[i] Para desfazer:{RESET} {ACCENT}meu-dl tags --undo abc123{RESET}"
    )


def test_comando_sugerido_rotulo_longo_desce_o_comando():
    ap = _ap(cor=True)
    linhas = ap.comando_sugerido(
        "meu-dl tags --offline --dry-run",
        rotulo="Para aplicar de verdade, rode sem --dry-run",
    )
    assert sem_ansi(linhas[0]) == "[i] Para aplicar de verdade, rode sem --dry-run:"
    assert sem_ansi(linhas[1]) == "    meu-dl tags --offline --dry-run"
    assert ACCENT in linhas[1]


def test_juntar_blocos_um_respiro_sem_inicio_nem_fim():
    assert juntar_blocos(["a"], None, [], ["b", "c"], "", "d\n") == "a\n\nb\nc\n\nd"
    assert juntar_blocos() == ""
    assert juntar_blocos([], None) == ""


def test_heuristica_rotulo_curto():
    for bom in ("Pasta raiz", "Uso", "Capas Apple", "SIMULAÇÃO", "TPE1",
                "modo visual", "rode", "Sem letra / com falha", "Multi-tags"):
        assert parece_rotulo(bom), bom
    for fragmento in ("a 4; padrão", "socks5 exige", "queda de rede)",
                      "Tidal inválido...)", "scripts)", "http://exemplo",
                      "Mostra tudo de uma faixa local bem detalhado",
                      "rode sem --dry-run", "pasta/arquivo", ""):
        assert not parece_rotulo(fragmento), fragmento


def test_colorir_rotulo_nao_colore_fragmento_de_explicacao():
    ui = TerminalUI(accent="255;128;0", cor=True, unicode=True, largura=80)
    assert colorir_rotulo("Pasta raiz: /tmp/x", ui) == f"{ACCENT}Pasta raiz:{RESET} /tmp/x"
    for fragmento in ("a 4; padrão: 27", "socks5 exige: usuário:senha",
                      "queda de rede): tente de novo"):
        assert colorir_rotulo(fragmento, ui) == fragmento
    # URL e hora não são rótulo (":" colado no resto).
    assert colorir_rotulo("https://exemplo.invalid", ui) == "https://exemplo.invalid"
    assert colorir_rotulo("09:00", ui) == "09:00"


def test_sem_cor_nenhum_ansi_em_nenhum_bloco():
    ap = _ap(cor=False)
    texto = ap.juntar(
        ap.painel("TAGS", pares=[("Pasta", "/tmp/x")]),
        ap.legenda_cores(),
        ap.bloco_item("a.flac", status="erro", detalhes=[("Erro", "x")],
                      diffs=[DiffCampo("A", antigos="1", novos="2")]),
        ap.resumo("Resumo", [LinhaResumo("Erros", 1, "falhas", tom="vermelho")],
                  conclusao="Fim.", comando="meu-dl tags"),
        ap.texto("Atenção: confira a pasta."),
        ap.lista(["um", "dois"]),
        ap.titulo_secao("CAPAS"),
    )
    assert "\x1b[" not in texto
    assert not texto.startswith("\n") and not texto.endswith("\n")
    assert "\n\n\n" not in texto


def test_emitir_respeita_quiet_e_nao_poe_respiro_inicial():
    escritos: list[str] = []
    ui = TerminalUI(
        cor=False, unicode=True, largura=80,
        saida=lambda texto, fim: escritos.append(texto + fim),
    )
    ap = Apresentacao(ui)
    ap.emitir(ap.painel("X", pares=[("Pasta", "/tmp/x")]), ap.legenda_cores())
    assert len(escritos) == 1
    assert escritos[0].startswith("╭")
    assert escritos[0].endswith("erro\n")
    ui.quiet = True
    ap.emitir(ap.conclusao("Fim."))
    assert len(escritos) == 1
    ap.emitir(ap.conclusao("Fim."), sempre=True)
    assert len(escritos) == 2


def test_terminal_apresentacao_e_ascii_sem_unicode():
    ui = TerminalUI(cor=False, unicode=False, largura=80)
    ap = ui.apresentacao()
    linhas = ap.painel("LIMPEZA", pares=[("Pasta", "/tmp/x")])
    assert linhas[0].startswith("+- LIMPEZA -")
    assert ap.pares([("Pasta", "/tmp/x")]) == [" - Pasta: /tmp/x"]
    assert ap.legenda_cores()[1].strip().startswith("- verde")
