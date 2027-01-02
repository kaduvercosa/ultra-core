"""Apresentação unificada: painel, pares, legenda, bloco, resumo e respiros."""

from __future__ import annotations

import re

import pytest

from ultra_core.ui import (
    LARGURA_APRESENTACAO,
    Apresentacao,
    BlocoItem,
    DiffCampo,
    ItemResumo,
    LinhaLogica,
    LinhaResumo,
    LinkPainel,
    TerminalUI,
    colorir_rotulo,
    hiperlink,
    juntar_blocos,
    parece_rotulo,
    partes_comentario,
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
    linhas = ap.pares([("Pasta", "/tmp/x"), ("Um rótulo comprido demais para a coluna", "valor")])
    assert linhas[0] == " • Pasta: /tmp/x"
    # Rótulo longo com valor curto: uma linha só, sem empurrar o grupo.
    assert linhas[1] == " • Um rótulo comprido demais para a coluna: valor"
    # Rótulo longo com valor longo: empilha, valor recuado abaixo.
    linhas = ap.pares([("Um rótulo comprido demais para a coluna", "um valor bem comprido " * 4)])
    assert linhas[0] == " • Um rótulo comprido demais para a coluna:"
    assert linhas[1].startswith("      um valor bem comprido")


def test_resumo_explicado_estreito_empilha_rotulo_longo():
    # A 40 colunas a coluna do valor espremeria a explicação numa
    # tirinha ("Erros : 0 falhas ao / gravar no / arquivo"): empilha.
    ap = _ap(largura=40)
    linhas = ap.resumo(
        "Resumo",
        [
            LinhaResumo("Arquivos analisados", 5, "faixas encontradas na pasta"),
            LinhaResumo("Erros", 0, "falhas ao gravar no arquivo", tom="cinza"),
        ],
    )
    assert linhas == [
        " Resumo:",
        " • Arquivos analisados:",
        "      5 faixas encontradas na pasta",
        " • Erros:",
        "      0 falhas ao gravar no arquivo",
    ]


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
    linhas = _ap().legenda_cores([("verde", "letra inserida ou alterada"), ("cinza", "nada a alterar")])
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
    assert linhas[-1] == (f"{ACCENT}[i] Para desfazer:{RESET} {ACCENT}meu-dl tags --undo abc123{RESET}")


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
    for bom in (
        "Pasta raiz",
        "Uso",
        "Capas Apple",
        "SIMULAÇÃO",
        "TPE1",
        "modo visual",
        "rode",
        "Sem letra / com falha",
        "Multi-tags",
    ):
        assert parece_rotulo(bom), bom
    for fragmento in (
        "a 4; padrão",
        "socks5 exige",
        "queda de rede)",
        "Tidal inválido...)",
        "scripts)",
        "http://exemplo",
        "Mostra tudo de uma faixa local bem detalhado",
        "rode sem --dry-run",
        "pasta/arquivo",
        "",
    ):
        assert not parece_rotulo(fragmento), fragmento


def test_colorir_rotulo_nao_colore_fragmento_de_explicacao():
    ui = TerminalUI(accent="255;128;0", cor=True, unicode=True, largura=80)
    assert colorir_rotulo("Pasta raiz: /tmp/x", ui) == f"{ACCENT}Pasta raiz:{RESET} /tmp/x"
    for fragmento in ("a 4; padrão: 27", "socks5 exige: usuário:senha", "queda de rede): tente de novo"):
        assert colorir_rotulo(fragmento, ui) == fragmento
    # URL e hora não são rótulo (":" colado no resto).
    assert colorir_rotulo("https://exemplo.invalid", ui) == "https://exemplo.invalid"
    assert colorir_rotulo("09:00", ui) == "09:00"


def test_sem_cor_nenhum_ansi_em_nenhum_bloco():
    ap = _ap(cor=False)
    texto = ap.juntar(
        ap.painel("TAGS", pares=[("Pasta", "/tmp/x")]),
        ap.legenda_cores(),
        ap.bloco_item(
            "a.flac", status="erro", detalhes=[("Erro", "x")], diffs=[DiffCampo("A", antigos="1", novos="2")]
        ),
        ap.resumo(
            "Resumo",
            [LinhaResumo("Erros", 1, "falhas", tom="vermelho")],
            conclusao="Fim.",
            comando="meu-dl tags",
        ),
        ap.texto("Atenção: confira a pasta."),
        ap.painel_links([("Álbum", "https://exemplo.invalid/album/123")]),
        ap.painel_opcao_alterada("accent_color", "95;168;211", "vermelho"),
        ap.lista(["um", "dois"]),
        ap.titulo_secao("CAPAS"),
    )
    assert "\x1b[" not in texto
    assert not texto.startswith("\n") and not texto.endswith("\n")
    assert "\n\n\n" not in texto


def test_emitir_respeita_quiet_e_nao_poe_respiro_inicial() -> None:
    escritos: list[str] = []
    ui = TerminalUI(
        cor=False,
        unicode=True,
        largura=80,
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


# -- resumo de download estruturado -------------------------------------------


def _resumo_album(ap: Apresentacao) -> list[str]:
    titulos = ["Abertura em Maré Alta", "Quando a Cidade Dorme Cedo Demais"] + [
        f"Faixa {i}" for i in range(3, 16)
    ]
    return ap.resumo_download(
        "RESUMO DO ÁLBUM",
        subtitulo="Maré Alta — Edição Comemorativa de Dez Anos",
        pares=[
            ("Baixadas", "15/15", "", "verde"),
            ("Tamanho baixado", "412 MB"),
            ("Velocidade média", "9,8 MB/s"),
            ("Tempo total", "42,0 s"),
        ],
        itens=[ItemResumo(titulo) for titulo in titulos],
        qualidade="24bit/44,1kHz · 15 faixas",
        diagnostico=("15 faixas no limite do catálogo, confirmado pelo playback (é o máximo deste álbum)."),
    )


def test_resumo_download_snapshot_40_colunas():
    # O desenho aprovado: caixa de 39 (terminal - 1), respiro entre
    # seções, itens resumidos, qualidade/diagnóstico empilhados.
    linhas = _resumo_album(_ap(largura=40))
    assert linhas == [
        "╭─ RESUMO DO ÁLBUM ───────────────────╮",
        "│ Maré Alta — Edição Comemorativa de  │",
        "│ Dez Anos                            │",
        "├─────────────────────────────────────┤",
        "│ Baixadas        : 15/15             │",
        "│ Tamanho baixado : 412 MB            │",
        "│ Velocidade média: 9,8 MB/s          │",
        "│ Tempo total     : 42,0 s            │",
        "│                                     │",
        "│ Itens: 15 faixas                    │",
        "│ • [01/15] Abertura em Maré Alta     │",
        "│ • [02/15] Quando a Cidade Dorme     │",
        "│           Cedo Demais               │",
        "│ • [03/15] Faixa 3                   │",
        "│ • [04/15] Faixa 4                   │",
        "│ • [05/15] Faixa 5                   │",
        "│ • … e mais 10 faixas                │",
        "│                                     │",
        "│ Qualidade entregue:                 │",
        "│    24bit/44,1kHz · 15 faixas        │",
        "│ Diagnóstico:                        │",
        "│    15 faixas no limite do catálogo, │",
        "│    confirmado pelo playback (é o    │",
        "│    máximo deste álbum).             │",
        "╰─────────────────────────────────────╯",
    ]


def test_resumo_download_snapshot_80_colunas():
    # No largo: teto de 72 e qualidade/diagnóstico na mesma linha do
    # rótulo, continuação alinhada sob o texto.
    linhas = _resumo_album(_ap(largura=80))
    assert all(largura_celulas(linha) == 72 for linha in linhas)
    texto = "\n".join(linhas)
    assert "│ Baixadas        : 15/15" in texto
    assert "│ • … e mais 10 faixas" in texto
    assert "│ Qualidade entregue: 24bit/44,1kHz · 15 faixas" in texto
    assert "│ Diagnóstico: 15 faixas no limite do catálogo, confirmado pelo" in texto
    assert "│              playback (é o máximo deste álbum)." in texto


def test_resumo_download_cores_rotulo_accent_valor_padrao():
    linhas = _resumo_album(_ap(cor=True, largura=40))
    texto = "\n".join(linhas)
    assert CINZA not in texto  # nada cinza
    assert f"{ACCENT}Baixadas        :{RESET} {VERDE}15/15{RESET}" in texto
    assert f"{ACCENT}Tamanho baixado :{RESET} 412 MB" in texto
    assert f"{ACCENT}Itens:{RESET} 15 faixas" in texto
    assert f"{ACCENT}Qualidade entregue:{RESET}" in texto
    assert f"{ACCENT}Diagnóstico:{RESET}" in texto


def test_resumo_download_falhas_e_puladas_sempre_todas():
    ap = _ap(largura=80)
    itens = [ItemResumo(f"Faixa {i}") for i in range(1, 11)]
    itens.append(ItemResumo("Pulou Essa", status="pulada", detalhe="indisponível"))
    itens.append(ItemResumo("Quebrou", status="falha", detalhe="erro de rede"))
    linhas = ap.resumo_download(
        "RESUMO DO ÁLBUM",
        pares=[("Baixadas", "10/12", "", "verde")],
        itens=itens,
    )
    texto = "\n".join(linhas)
    assert "Itens: 12 faixas" in texto
    assert "• … e mais 5 faixas" in texto
    assert "↷ [11/12] Pulou Essa — indisponível" in texto
    assert "✖ [12/12] Quebrou — erro de rede" in texto
    # max_itens=None lista todos os baixados, sem reticências.
    texto = "\n".join(ap.resumo_download("RESUMO", itens=itens, max_itens=None))
    assert "… e mais" not in texto
    assert "[10/12] Faixa 10" in texto


def test_resumo_download_itens_tupla_dict_e_texto():
    ap = _ap(largura=80)
    linhas = ap.resumo_download(
        "RESUMO DA PLAYLIST",
        itens=[
            ("Primeira", "ok", (1, 3)),
            {"titulo": "Segunda", "status": "existente"},
            "Terceira",
        ],
        rotulo_itens="Itens",
        unidade_itens="faixas",
    )
    texto = "\n".join(linhas)
    assert "Itens: 3 faixas" in texto
    assert "• [1/3] Primeira" in texto
    assert "• [2/3] Segunda" in texto
    assert "• [3/3] Terceira" in texto
    assert ap.resumo_download("RESUMO") == []


# -- painel LINKS (OSC 8 por segmento) e OPÇÃO ALTERADA ------------------------

URL_LONGA = "https://exemplo.invalid/albuns/mare-alta-edicao-comemorativa-de-dez-anos?faixa=1&origem=teste"


def test_painel_links_snapshot_40_colunas_sem_cor():
    # Sem clique não há retângulo: texto puro e URL íntegra copiável.
    linhas = _ap(largura=40).painel_links([("Álbum", "https://exemplo.invalid/a/1")])
    assert linhas == ["Álbum:", "https://exemplo.invalid/a/1"]


def test_painel_links_80_colunas_teto_72_e_descricao():
    linhas = _ap(cor=True, largura=80).painel_links(
        [
            LinkPainel("Álbum", "https://exemplo.invalid/album/123", "página do álbum"),
            ("Artista", "https://exemplo.invalid/artista/456"),
        ]
    )
    # Terminal de 80, painel no teto único de 72; URL curta cabe e a
    # caixa fecha alinhada em todas as linhas.
    assert all(largura_celulas(linha) == 72 for linha in linhas)
    texto = "\n".join(sem_ansi(linha) for linha in linhas)
    assert "│ Álbum: página do álbum" in texto
    assert "│    https://exemplo.invalid/album/123" in texto
    assert "│ Artista:" in texto
    assert "│    https://exemplo.invalid/artista/456" in texto
    # Respiro de uma linha entre os links.
    assert "│" + " " * 70 + "│" in [sem_ansi(linha) for linha in linhas]


def test_painel_links_url_longa_segmentos_osc8_url_inteira_40_72_80():
    # Regressão da foto no a-Shell: o painel não alarga e a borda fecha
    # em toda linha; a URL quebra só visualmente e CADA segmento abre
    # um OSC 8 (terminador ST) para a URL inteira -- tocar qualquer
    # trecho, inclusive a continuação, abre o endereço completo.
    for largura_terminal, largura_painel in ((40, 39), (72, 71), (80, 72)):
        linhas = _ap(cor=True, largura=largura_terminal).painel_links([("Álbum", URL_LONGA)])
        assert f"{ACCENT}Álbum:{RESET}" in linhas[1]
        assert all(largura_celulas(linha) == largura_painel for linha in linhas)
        segmentos = re.findall(
            r"\x1b\]8;id=([^;]*);([^\x1b]*)\x1b\\([^\x1b]*)\x1b\]8;;\x1b\\", "\n".join(linhas)
        )
        assert len(segmentos) >= 2
        # Alvo de todos os segmentos: a URL inteira, nunca o pedaço.
        assert {alvo for _id, alvo, _visivel in segmentos} == {URL_LONGA}
        # Mesmo id em todos os segmentos: um link só. O id leva um
        # resumo da URL para não ser reaproveitado por outro endereço.
        ids = {ident for ident, _alvo, _visivel in segmentos}
        assert len(ids) == 1
        assert next(iter(ids)).startswith("ultra-links-1-")
        # Concatenar os trechos visíveis devolve a URL exata.
        assert "".join(visivel for _id, _alvo, visivel in segmentos) == URL_LONGA
        # Nenhum terminador BEL (divergência da ponte do tidal) e
        # nenhuma linha física transbordando o retângulo.
        assert "\x07" not in "\n".join(linhas)


def test_painel_links_espelho_e_esquema_nao_web_sem_osc8():
    # Espelho do Atalho: sem ANSI nenhum, sem retângulo e URL íntegra
    # numa linha só, pronta para copiar.
    ui = TerminalUI(accent="255;128;0", cor=True, unicode=True, largura=40, espelho=lambda _t: None)
    linhas = Apresentacao(ui).painel_links([("Álbum", URL_LONGA)])
    assert linhas == ["Álbum:", URL_LONGA]
    assert "\x1b" not in "\n".join(linhas)
    # Esquema não-web de tag alheia nunca vira clique, mas não some.
    linhas = _ap(cor=True, largura=40).painel_links(
        [("Arquivo", "file:///tmp/uma/faixa/muito/comprida/para/caber.flac")]
    )
    assert "\x1b]8" not in "\n".join(linhas)
    assert all(largura_celulas(linha) == 39 for linha in linhas)
    assert "file:///tmp/uma/faixa/muito/comp" in sem_ansi("\n".join(linhas))


def test_painel_links_sem_cor_url_integra_sem_ansi():
    linhas = _ap(cor=False, largura=40).painel_links([("Álbum", URL_LONGA)])
    texto = "\n".join(linhas)
    assert "\x1b" not in texto
    assert linhas == ["Álbum:", URL_LONGA]


def test_painel_links_no_color_e_sem_tty_degradam_sem_ansi(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    ui = TerminalUI(accent="255;128;0", unicode=True, largura=40)
    texto = "\n".join(Apresentacao(ui).painel_links([("Álbum", URL_LONGA)]))
    assert "\x1b" not in texto
    assert URL_LONGA in texto
    # Sem NO_COLOR, mas sem TTY (stdout capturado pelo pytest): idem.
    monkeypatch.delenv("NO_COLOR")
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    ui = TerminalUI(accent="255;128;0", unicode=True, largura=40)
    texto = "\n".join(Apresentacao(ui).painel_links([("Álbum", URL_LONGA)]))
    assert "\x1b" not in texto
    assert URL_LONGA in texto


def test_painel_links_entradas_e_vazios():
    ap = _ap(cor=True, largura=80)
    assert ap.painel_links([]) == []
    assert ap.painel_links([("Álbum", ""), "  ", ("", None)]) == []
    linhas = ap.painel_links(
        [
            {"rotulo": "Álbum", "url": "https://exemplo.invalid/a/1"},
            "https://exemplo.invalid/solta/2",
        ]
    )
    texto = "\n".join(sem_ansi(linha) for linha in linhas)
    assert "│ Álbum:" in texto
    assert "│    https://exemplo.invalid/a/1" in texto
    assert "│    https://exemplo.invalid/solta/2" in texto


def test_painel_links_descricao_empilha_no_estreito():
    linhas = _ap(cor=True, largura=40).painel_links(
        [("Álbum", "https://exemplo.invalid/a/1", "página do álbum na loja oficial")]
    )
    assert sem_ansi(linhas[1]).startswith("│ Álbum:")
    assert "página do álbum" not in linhas[1]
    assert any("página do álbum na loja oficial" in linha for linha in linhas[2:-1])
    assert "https://exemplo.invalid/a/1" in linhas[-2]


def test_hiperlink_osc8_sem_cor_e_sanitizacao():
    ui_cor = TerminalUI(cor=True, unicode=True, largura=80)
    ui_sem = TerminalUI(cor=False, unicode=True, largura=80)
    url = "https://exemplo.invalid/a/1"
    assert hiperlink(url, terminal=ui_cor) == f"\x1b]8;;{url}\x1b\\{url}\x1b]8;;\x1b\\"
    assert hiperlink(url, terminal=ui_sem) == url
    assert hiperlink(url, "abrir", terminal=ui_cor) == (f"\x1b]8;;{url}\x1b\\abrir\x1b]8;;\x1b\\")
    # Medição por células enxerga só o texto exibido do OSC 8 (o alvo
    # não conta, e o exibido não some): é o que alinha a caixa.
    assert sem_ansi(hiperlink(url, terminal=ui_cor)) == url
    assert largura_celulas(hiperlink(url, terminal=ui_cor)) == len(url)
    # Escape/controle vindos da plataforma não injetam ANSI; espaço
    # cru vira %20 em vez de quebrar a URL ao copiar.
    suja = "https://exemplo.invalid/a b\x1b[31m\x07"
    limpa = hiperlink(suja, terminal=ui_sem)
    assert limpa == "https://exemplo.invalid/a%20b"
    assert "\x1b" not in hiperlink(suja, terminal=ui_cor).replace("\x1b]8;;", "").replace("\x1b\\", "")


def test_caixa_nao_parte_linha_logica():
    ui = TerminalUI(cor=False, unicode=True, largura=40)
    linhas = ui.caixa("X", [LinhaLogica("a" * 50)], largura_exata=39)
    assert len(linhas) == 3
    assert "a" * 50 in linhas[1]
    # Linha comum continua quebrando na largura interna.
    linhas = ui.caixa("X", ["a" * 50], largura_exata=39)
    assert len(linhas) > 3


def test_painel_opcao_alterada_40_e_80():
    for largura_terminal, largura_painel in ((40, 39), (80, 72)):
        linhas = _ap(largura=largura_terminal).painel_opcao_alterada("accent_color", "95;168;211", "vermelho")
        assert linhas[0].startswith("╭─ OPÇÃO ALTERADA ")
        assert all(largura_celulas(linha) == largura_painel for linha in linhas)
        texto = "\n".join(linhas)
        assert "Opção" in texto and "accent_color" in texto
        assert "Antes" in texto and "95;168;211" in texto
        assert "Agora" in texto and "vermelho" in texto
    com_cor = _ap(cor=True, largura=80).painel_opcao_alterada("directory", "", "/tmp/Musica")
    texto = "\n".join(com_cor)
    assert f"{ACCENT}Opção:{RESET} directory" in texto
    assert f"{ACCENT}Antes:{RESET} (vazio)" in texto
    assert f"{ACCENT}Agora:{RESET} /tmp/Musica" in texto
    assert _ap().painel_opcao_alterada("", "a", "b") == []


def test_painel_opcao_alterada_preserva_espacos_do_valor():
    # Caminho com dois espaços não pode sair com um só no recibo:
    # Antes e Agora pareceriam iguais, embora o gravado seja outro.
    linhas = _ap(largura=80).painel_opcao_alterada("directory", "/tmp/Musica ao vivo", "/tmp/Musica  ao vivo")
    texto = "\n".join(linhas)
    assert "Antes: /tmp/Musica ao vivo" in texto
    assert "Agora: /tmp/Musica  ao vivo" in texto
    # Valor longo desce recuado, exato, numa linha lógica só.
    longo = "/tmp/uma pasta bem comprida/com  dois espacos/e mais um trecho final"
    linhas = _ap(largura=40).painel_opcao_alterada("directory", "/tmp/a", longo)
    assert [linha for linha in linhas if longo in linha] == [f"│    {longo} │"]


def test_painel_links_rotulo_longo_e_descricao_sem_rotulo():
    linhas = _ap(cor=True, largura=40).painel_links(
        [
            ("Um rótulo bem comprido para a caixa estreita", "https://exemplo.invalid/a/1"),
            LinkPainel("", "https://exemplo.invalid/b/2", "só a descrição"),
            ("https://exemplo.invalid/c/3",),
        ]
    )
    texto = "\n".join(sem_ansi(linha) for linha in linhas)
    assert "Um rótulo bem comprido" in texto
    assert "só a descrição" in texto
    for url in (
        "https://exemplo.invalid/a/1",
        "https://exemplo.invalid/b/2",
        "https://exemplo.invalid/c/3",
    ):
        assert url in texto


# -- COMMENT destrinchado (OUTRAS TAGS do inspect) ------------------------------

COMMENT_TECNICO = (
    "Fonte: Tidal\n"
    "Qualidade: FLAC 24-bit / 96 kHz / Estéreo\n"
    "Máx. no Tidal: FLAC 24-bit / 192 kHz\n"
    "Hi-res: Sim\n"
    "Duração: 3:45\n"
    "Trk ID: 123456789\n"
    "Faixa Tidal: https://tidal.com/track/123456789\n"
    "Álbum na Apple Music: https://music.apple.com/br/album/mare-alta/1234567890?i=1234567891\n"
    "Letra: Musixmatch (sincronizada)"
)


def test_partes_comentario_linhas_massa_e_livre():
    partes = partes_comentario(COMMENT_TECNICO)
    assert [(p.rotulo, p.valor) for p in partes] == [
        ("Fonte", "Tidal"),
        ("Qualidade", "FLAC 24-bit / 96 kHz / Estéreo"),
        ("Máx. no Tidal", "FLAC 24-bit / 192 kHz"),
        ("Hi-res", "Sim"),
        ("Duração", "3:45"),
        ("Trk ID", "123456789"),
        ("Faixa Tidal", "https://tidal.com/track/123456789"),
        (
            "Álbum na Apple Music",
            "https://music.apple.com/br/album/mare-alta/1234567890?i=1234567891",
        ),
        ("Letra", "Musixmatch (sincronizada)"),
    ]
    # Massa juntada com " / " (multi-valor do inspect) destrincha igual,
    # sem partir o " / " de dentro da qualidade.
    massa = " / ".join(COMMENT_TECNICO.split("\n"))
    assert [(p.rotulo, p.valor) for p in partes_comentario(massa)] == [(p.rotulo, p.valor) for p in partes]
    # Lista de valores, linha livre e URL solta não se perdem nem viram rótulo.
    assert [(p.rotulo, p.valor) for p in partes_comentario(["Fonte: Qobuz", "nota livre"])] == [
        ("Fonte", "Qobuz"),
        ("", "nota livre"),
    ]
    assert [(p.rotulo, p.valor) for p in partes_comentario("https://exemplo.invalid/a")] == [
        ("", "https://exemplo.invalid/a")
    ]
    assert partes_comentario("") == []
    assert partes_comentario(None) == []


def test_comment_destrinchado_painel_outras_tags_40_72_80():
    for largura_terminal, largura_painel in ((40, 39), (72, 71), (80, 72)):
        ap = _ap(cor=True, largura=largura_terminal)
        linhas = ap.painel(
            "OUTRAS TAGS (2)",
            pares=[("COMMENT", COMMENT_TECNICO), ("ENCODER", "ultra")],
        )
        assert all(largura_celulas(linha) == largura_painel for linha in linhas)
        texto = "\n".join(sem_ansi(linha) for linha in linhas)
        # Nada de massa: cada parte na própria linha, campo sozinho.
        assert "│ COMMENT:" in texto
        assert "Fonte: Tidal Qualidade" not in texto
        for rotulo in ("Fonte", "Qualidade", "Máx. no Tidal", "Hi-res", "Trk ID", "Letra"):
            assert any(sem_ansi(linha).strip(" │").startswith(rotulo) for linha in linhas), rotulo
        # Rótulo de cada parte em accent; valor na cor padrão.
        assert f"{ACCENT}Fonte" in "\n".join(linhas)
        assert f"{ACCENT}Máx. no Tidal    :" in "\n".join(linhas)  # coluna fixa (17)
        # Links do COMMENT: segmentos OSC 8 para a URL inteira.
        segmentos = re.findall(
            r"\x1b\]8;id=([^;]*);([^\x1b]*)\x1b\\([^\x1b]*)\x1b\]8;;\x1b\\", "\n".join(linhas)
        )
        alvos = {alvo for _id, alvo, _visivel in segmentos}
        assert "https://tidal.com/track/123456789" in alvos
        assert "https://music.apple.com/br/album/mare-alta/1234567890?i=1234567891" in alvos
        for alvo in alvos:
            visivel = "".join(v for _i, a, v in segmentos if a == alvo)
            assert visivel == alvo


def test_comment_destrinchado_painel_kv_e_sem_cor_url_copiavel():
    # O caminho do inspect: Painel.kv em OUTRAS TAGS.
    ui = TerminalUI(accent="255;128;0", cor=True, unicode=True, largura=72)
    painel = ui.painel("OUTRAS TAGS (1)")
    painel.kv("COMMENT", COMMENT_TECNICO)
    linhas = painel.render()
    assert all(largura_celulas(linha) == 71 for linha in linhas)
    texto = "\n".join(sem_ansi(linha) for linha in linhas)
    assert "Fonte: Tidal Qualidade" not in texto
    assert f"{ACCENT}Fonte" in "\n".join(linhas)
    # Sem cor: sem ANSI e cada URL íntegra numa linha lógica só.
    linhas = _ap(cor=False, largura=40).painel("OUTRAS TAGS (1)", pares=[("COMMENT", COMMENT_TECNICO)])
    assert "\x1b" not in "\n".join(linhas)
    assert any(
        "https://music.apple.com/br/album/mare-alta/1234567890?i=1234567891" in linha for linha in linhas
    )


def test_comment_destrinchado_diff_e_valor_comum_intacto():
    ap = _ap(cor=True, largura=72)
    linhas = ap.bloco_item(
        "a.flac",
        status="alterado",
        diffs=[DiffCampo("COMMENT", antigos=COMMENT_TECNICO, novos="Fonte: Qobuz\nLetra: Genius")],
    )
    texto = "\n".join(sem_ansi(linha) for linha in linhas)
    # Diff agrupado por categoria, coluna de valores fixa (17).
    assert "- 01 ORIGEM" in texto
    assert "-   Fonte            : Tidal" in texto
    assert "-   Qualidade        : FLAC 24-bit / 96 kHz / Estéreo" in texto
    assert "+ 07 LETRA" in texto
    assert "+   Letra            : Genius" in texto
    # Valor comum de uma linha com ": " dentro não destrincha.
    linhas = ap.painel("X", pares=[("Nota", "a: 1 / b: 2")])
    assert "Nota: a: 1 / b: 2" in "\n".join(sem_ansi(linha) for linha in linhas)


def test_comment_legado_mp3_e_lista_de_valores_nos_paineis():
    # Separador legado " | " do COMMENT ID3/MP3 antigo destrincha e o
    # link sai clicável para a URL inteira (devin-ai, PR da fatia).
    legado = "Fonte: Qobuz | Faixa Qobuz: https://open.qobuz.com/track/555 | Capa: Qobuz"
    assert [(p.rotulo, p.valor) for p in partes_comentario(legado)] == [
        ("Fonte", "Qobuz"),
        ("Faixa Qobuz", "https://open.qobuz.com/track/555"),
        ("Capa", "Qobuz"),
    ]
    # " | " dentro do valor, sem rótulo depois, não parte a parte.
    assert [(p.rotulo, p.valor) for p in partes_comentario("Capa embutida: Apple | 3000x3000")] == [
        ("Capa embutida", "Apple | 3000x3000")
    ]
    linhas = _ap(cor=True, largura=40).painel("OUTRAS TAGS (1)", pares=[("COMMENT", legado)])
    assert re.search(
        r"\x1b\]8;id=ultra-comentario-2-[0-9a-f]{12};"
        r"https://open\.qobuz\.com/track/555\x1b\\",
        "\n".join(linhas),
    )
    # Lista de valores (ler_tags) nos dois painéis, inclusive um único
    # valor multi-linha: sem colchetes/aspas, com link clicável.
    valores = [COMMENT_TECNICO]
    linhas = _ap(cor=True, largura=72).painel("OUTRAS TAGS (1)", pares=[("COMMENT", valores)])
    texto = "\n".join(sem_ansi(linha) for linha in linhas)
    assert "['" not in texto and "Fonte: Tidal Qualidade" not in texto
    assert ";https://tidal.com/track/123456789\x1b\\" in "\n".join(linhas)
    ui = TerminalUI(accent="255;128;0", cor=True, unicode=True, largura=72)
    painel = ui.painel("OUTRAS TAGS (1)")
    painel.kv("COMMENT", ["Fonte: Tidal", "Faixa Tidal: https://tidal.com/track/123"])
    linhas = painel.render()
    texto = "\n".join(sem_ansi(linha) for linha in linhas)
    assert "['" not in texto and "Fonte" in texto
    assert ";https://tidal.com/track/123\x1b\\" in "\n".join(linhas)


def test_comment_diff_link_clicavel_e_copiavel_sem_cor():
    # Link longo do COMMENT no diff: cada segmento OSC 8 aponta para
    # a URL inteira; sem cor, a URL sai íntegra numa linha só.
    url = "https://music.apple.com/br/album/mare-alta/1234567890?i=1234567891"
    linhas = _ap(cor=True, largura=40).bloco_item(
        "a.flac",
        status="alterado",
        diffs=[DiffCampo("COMMENT", antigos=COMMENT_TECNICO, novos="Fonte: Qobuz")],
    )
    segmentos = re.findall(r"\x1b\]8;id=([^;]*);([^\x1b]*)\x1b\\([^\x1b]*)\x1b\]8;;\x1b\\", "\n".join(linhas))
    assert {alvo for _id, alvo, _v in segmentos} >= {url}
    assert "".join(v for _i, a, v in segmentos if a == url) == url
    assert len({i for i, a, _v in segmentos if a == url}) == 1
    linhas = _ap(cor=False, largura=40).bloco_item(
        "a.flac",
        status="alterado",
        diffs=[DiffCampo("COMMENT", antigos=COMMENT_TECNICO, novos="Fonte: Qobuz")],
    )
    assert "\x1b" not in "\n".join(linhas)
    assert any(url in linha for linha in linhas)


def test_painel_links_ids_distintos_e_sem_vazar_do_retangulo():
    # Correção do Eduardo: URL quebrada para a linha de baixo por
    # causa do retângulo, bordas intactas, um link só por URL (mesmo
    # id nos segmentos) e id diferente entre links.
    linhas = _ap(cor=True, largura=40).painel_links(
        [("Álbum", URL_LONGA), ("Artista", "https://exemplo.invalid/artista/muito-longo/456")]
    )
    assert all(largura_celulas(linha) == 39 for linha in linhas)
    assert all(sem_ansi(linha).startswith(("╭", "│", "╰")) for linha in linhas)
    assert all(sem_ansi(linha).endswith(("╮", "│", "╯")) for linha in linhas)
    segmentos = re.findall(r"\x1b\]8;id=([^;]*);([^\x1b]*)\x1b\\([^\x1b]*)\x1b\]8;;\x1b\\", "\n".join(linhas))
    ids_por_url = {}
    for ident, alvo, _visivel in segmentos:
        ids_por_url.setdefault(alvo, set()).add(ident)
    assert len(ids_por_url[URL_LONGA]) == 1
    assert next(iter(ids_por_url[URL_LONGA])).startswith("ultra-links-1-")
    outro = ids_por_url["https://exemplo.invalid/artista/muito-longo/456"]
    assert len(outro) == 1
    assert next(iter(outro)).startswith("ultra-links-2-")

    # Outro painel na mesma sessão, também na posição 1: URL diferente
    # não reaproveita o id; a mesma URL mantém o id dela.
    def _ids(url):
        painel = _ap(cor=True, largura=40).painel_links([("Álbum", url)])
        return {
            ident
            for ident, _alvo, _visivel in re.findall(
                r"\x1b\]8;id=([^;]*);([^\x1b]*)\x1b\\([^\x1b]*)\x1b\]8;;\x1b\\",
                "\n".join(painel),
            )
        }

    assert _ids(URL_LONGA) == ids_por_url[URL_LONGA]
    assert _ids("https://exemplo.invalid/outro-album/muito-longo/789") != ids_por_url[URL_LONGA]
    # Mesmo numa largura explícita mínima, o segmento da URL respeita
    # o espaço que sobra depois do recuo do diff.
    ui = TerminalUI(accent="255;128;0", cor=True, unicode=True, largura=40)
    linhas = Apresentacao(ui, largura=20).bloco_item(
        "a.flac",
        status="alterado",
        diffs=[DiffCampo("COMMENT", antigos="Fonte: Qobuz", novos=f"Faixa: {URL_LONGA}")],
    )
    segmentos = [linha for linha in linhas if "\x1b]8;id=ultra-diff-" in linha]
    assert segmentos
    assert all(largura_celulas(linha) <= 20 for linha in segmentos)


def test_comment_multilinha_pipe_no_valor_e_diff_multivalor():
    # " | " em COMMENT multilinha é valor, não campo novo (devin-ai).
    partes = partes_comentario("Fonte: Qobuz\nNota: edição remasterizada | Mix: original")
    assert [(p.rotulo, p.valor) for p in partes] == [
        ("Fonte", "Qobuz"),
        ("Nota", "edição remasterizada | Mix: original"),
    ]
    # Diff de COMMENT multi-valor: par rótulo-URL isolado também é
    # link clicável inteiro (e copiável sem cor), com marcador.
    url = "https://music.apple.com/br/album/mare-alta/1234567890?i=1234567891"
    novos = ["Fonte: Tidal", f"Faixa Apple Music: {url}"]
    linhas = _ap(cor=True, largura=40).bloco_item(
        "a.flac", status="alterado", diffs=[DiffCampo("COMMENT", antigos="Fonte: Qobuz", novos=novos)]
    )
    segmentos = re.findall(r"\x1b\]8;id=([^;]*);([^\x1b]*)\x1b\\([^\x1b]*)\x1b\]8;;\x1b\\", "\n".join(linhas))
    assert {alvo for _id, alvo, _v in segmentos} == {url}
    assert "".join(v for _i, _a, v in segmentos) == url
    assert "+   Faixa Apple Music:" in "\n".join(sem_ansi(linha) for linha in linhas)
    linhas = _ap(cor=False, largura=40).bloco_item(
        "a.flac", status="alterado", diffs=[DiffCampo("COMMENT", antigos="Fonte: Qobuz", novos=novos)]
    )
    assert any(url in linha for linha in linhas)


def test_comment_lista_valor_legado_com_outro_valor():
    # Lista multi-valor: o valor legado de linha única destrincha pelo
    # " | " mesmo com outro valor ao lado; link clicável inteiro.
    valores = [
        "Fonte: Qobuz | Faixa Qobuz: https://open.qobuz.com/track/555",
        "Letra: Qobuz",
    ]
    assert [(p.rotulo, p.valor) for p in partes_comentario(valores)] == [
        ("Fonte", "Qobuz"),
        ("Faixa Qobuz", "https://open.qobuz.com/track/555"),
        ("Letra", "Qobuz"),
    ]
    ui = TerminalUI(accent="255;128;0", cor=True, unicode=True, largura=40)
    painel = ui.painel("OUTRAS TAGS (1)")
    painel.kv("COMMENT", valores)
    linhas = painel.render()
    assert all(largura_celulas(linha) == 39 for linha in linhas)
    assert ";https://open.qobuz.com/track/555\x1b\\" in "\n".join(linhas)
    assert "Faixa Qobuz:" in "\n".join(sem_ansi(linha) for linha in linhas)


def test_comment_nota_com_pipe_literal_em_lista_nao_vira_campo():
    # Entrada de linha única não é necessariamente legado MP3: nota
    # com " | " diante de rótulo não-técnico fica inteira (devin-ai).
    valores = ["Fonte: Qobuz", "Nota: edição remasterizada | Mix: original"]
    assert [(p.rotulo, p.valor) for p in partes_comentario(valores)] == [
        ("Fonte", "Qobuz"),
        ("Nota", "edição remasterizada | Mix: original"),
    ]
    # E o legado de verdade, diante de rótulo técnico, continua partindo.
    assert [(p.rotulo, p.valor) for p in partes_comentario("Fonte: Qobuz | Capa: Qobuz | Letra: Genius")] == [
        ("Fonte", "Qobuz"),
        ("Capa", "Qobuz"),
        ("Letra", "Genius"),
    ]


def test_comment_legado_nota_apos_link_e_pipe_literal():
    # Nota depois do campo de link não engole a URL (devin-ai).
    legado = "Fonte: Qobuz | Faixa Qobuz: https://open.qobuz.com/track/555 | Nota: remasterização"
    assert [(p.rotulo, p.valor) for p in partes_comentario(legado)] == [
        ("Fonte", "Qobuz"),
        ("Faixa Qobuz", "https://open.qobuz.com/track/555"),
        ("Nota", "remasterização"),
    ]
    linhas = _ap(cor=True, largura=40).painel("OUTRAS TAGS (1)", pares=[("COMMENT", legado)])
    assert ";https://open.qobuz.com/track/555\x1b\\" in "\n".join(linhas)
    # Pipe literal dentro da nota não some nem vira campo (devin-ai).
    nota = "Nota: edição remasterizada | Faixa bônus | Capa: Qobuz"
    assert [(p.rotulo, p.valor) for p in partes_comentario(nota)] == [
        ("Nota", "edição remasterizada | Faixa bônus"),
        ("Capa", "Qobuz"),
    ]


def test_resumo_download_status_do_pipeline_parcial_nao_some():
    # Estados do pipeline direto no resumo: parcial é atenção
    # (nunca resumida no "… e mais N" como ok), ja_existia é
    # existente e pronta é baixada.
    ap = _ap(largura=80)
    itens = [
        ItemResumo("Faixa 1", status="pronta"),
        ItemResumo("Faixa 2", status="ja_existia", detalhe="já existia"),
        ItemResumo("Faixa 3", status="parcial", detalhe="letra não gravada"),
        ItemResumo("Faixa 4", status="falha", detalhe="rede"),
        ItemResumo("Faixa 5", status="pronta"),
        ItemResumo("Faixa 6", status="pronta"),
    ]
    texto = "\n".join(ap.resumo_download("RESUMO", itens=itens, max_itens=2))
    assert "↷ [3/6] Faixa 3 — letra não gravada" in texto
    assert "✖ [4/6] Faixa 4 — rede" in texto
    assert "• … e mais 2 faixas" in texto
