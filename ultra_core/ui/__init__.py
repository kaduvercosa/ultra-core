"""UI/terminal compartilhada: accent, caixas, árvore, painéis e seletor.

É a Fase 4 do plano do núcleo: o terminal do qobuz-dl-ultra (árvore de
downloads com bloco atômico no paralelo, desenhista único de caixas
coloridas com ``accent_color``, home/help/doctor em painéis) vira um
desenho só para os dois programas. O núcleo não conhece serviço nenhum:
nome do programa, comandos, qualidade e métricas entram como parâmetros,
e nenhuma env de programa é lida aqui (estilo/teto de caixa são
parâmetros de :class:`TerminalUI`).

Sem dependência nova: só stdlib + o ``tqdm`` que o núcleo já usa para
escrever sem cortar barras. Nada de colorama/prompt_toolkit -- o tema do
seletor sai como dict e quem chama monta o ``Style``.

Uso (API única dos três programas; espaçamento é do núcleo)::

    from ultra_core.ui import Renderer

    tela = Renderer(accent=settings.accent_color, estilo_caixa=env_do_programa)
    tela.cabecalho("ÁLBUM", [("Título", titulo), ("Qualidade", qualidade)])
    with tela.bloco_faixa("01/15", paralelo=True) as faixa:
        faixa.baixando("Baixando: Faixa")
        faixa.concluir("Faixa", sucesso=True)

``TerminalUI``/``Apresentacao``/``Painel`` e a fachada de módulo
continuam como compatibilidade para clone desencontrado; código novo
e a migração dos programas vão pelo ``Renderer``.

A apresentação de uma operação (painel com conteúdo, pares
``rótulo: valor``, legenda de cores, bloco por item, resumo explicado e
resumo de download estruturado) é um desenho só em :class:`Apresentacao` (``ultra_core.ui.apresentacao``,
teto de 72 colunas), para todos os modos dos dois programas.

A fachada de módulo (``from ultra_core.ui import terminal as ui`` +
``ui.configure(...)``) mantém as chamadas históricas do ``ui.py`` do
qobuz para a adoção ser trocar o import.
"""

from ultra_core.ui.apresentacao import (
    LARGURA_APRESENTACAO,
    LEGENDA_PADRAO,
    ROTULO_MAX,
    Apresentacao,
    BlocoItem,
    DiffCampo,
    ItemResumo,
    LinhaResumo,
    LinkPainel,
    Par,
    colorir_rotulo,
    esquema_link_seguro,
    extrair_links,
    hiperlink,
    juntar_blocos,
    link_arquivo,
    parece_rotulo,
    partes_comentario,
    remover_osc8,
)
from ultra_core.ui.cor import (
    ACCENT_PADRAO,
    ACCENT_PRESETS,
    CORES_NOMEADAS,
    PRESETS_ACCENT,
    Accent,
    PresetAccent,
    accent_preview,
    analisar_rgb,
    detectar_cor,
    detectar_unicode,
    escape_rgb,
    escolher_accent,
    escurecer,
    formatar_rgb,
    preview_accent,
    rgb_para_hex,
    tom,
)
from ultra_core.ui.emissor import EmissorOrdenado, GrupoEmissao
from ultra_core.ui.paineis import (
    ComandoInfo,
    render_ajuda_comando,
    render_aviso_update,
    render_checks,
    render_doctor,
    render_home,
)
from ultra_core.ui.renderer import Bloco, FaixaRenderer, Renderer, TipoBloco, respiro_entre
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
    tema_seletor,
    textos_linha_compacta,
)
from ultra_core.ui.terminal import (
    ALBUM_BOX_COLS,
    BOX_MAX,
    BOX_MIN,
    BOX_RULE,
    COMPACT_WIDTH,
    ESTILOS_CAIXA,
    LAYOUTS_INTERATIVOS,
    MAX_WIDTH,
    MEDIUM,
    MIN_WIDTH,
    NARROW,
    PAINEL_COLS,
    LinhaLogica,
    Painel,
    TerminalUI,
    TqdmLoggingHandler,
    configure,
    estado_temporario,
    padrao,
)
from ultra_core.ui.texto import (
    alinhar,
    centralizar,
    largura_celulas,
    preencher,
    quebrar_linha_ansi,
    quebrar_linhas,
    sem_ansi,
    truncar,
)

__all__ = [  # noqa: RUF022 -- agrupado por seção, na ordem das fases
    # apresentação unificada (todos os modos)
    "LEGENDA_PADRAO",
    "LARGURA_APRESENTACAO",
    "ROTULO_MAX",
    "Apresentacao",
    "BlocoItem",
    "DiffCampo",
    "ItemResumo",
    "LinhaResumo",
    "LinkPainel",
    "Par",
    "colorir_rotulo",
    "esquema_link_seguro",
    "extrair_links",
    "hiperlink",
    "link_arquivo",
    "remover_osc8",
    "juntar_blocos",
    "EmissorOrdenado",
    "GrupoEmissao",
    # renderer único (blocos/painel/faixa/linha viva/espaçamento)
    "Bloco",
    "FaixaRenderer",
    "Renderer",
    "TipoBloco",
    "respiro_entre",
    "parece_rotulo",
    "partes_comentario",
    # cor/accent
    "ACCENT_PADRAO",
    "ACCENT_PRESETS",
    "CORES_NOMEADAS",
    "PRESETS_ACCENT",
    "Accent",
    "PresetAccent",
    "accent_preview",
    "analisar_rgb",
    "detectar_cor",
    "detectar_unicode",
    "escurecer",
    "escolher_accent",
    "escape_rgb",
    "formatar_rgb",
    "preview_accent",
    "rgb_para_hex",
    "tom",
    # terminal/caixas/árvore
    "ALBUM_BOX_COLS",
    "BOX_MAX",
    "BOX_MIN",
    "BOX_RULE",
    "COMPACT_WIDTH",
    "ESTILOS_CAIXA",
    "LAYOUTS_INTERATIVOS",
    "MAX_WIDTH",
    "MEDIUM",
    "MIN_WIDTH",
    "NARROW",
    "PAINEL_COLS",
    "LinhaLogica",
    "Painel",
    "TerminalUI",
    "TqdmLoggingHandler",
    "configure",
    "estado_temporario",
    "padrao",
    # painéis home/help/doctor
    "ComandoInfo",
    "render_ajuda_comando",
    "render_aviso_update",
    "render_checks",
    "render_doctor",
    "render_home",
    # seletor/busca
    "HistoricoBusca",
    "degrau_qualidade",
    "duracao_curta",
    "fragmentos_compactos",
    "layout_tabela",
    "linhas_detalhe_compacto",
    "ordenar_itens",
    "qualidade_curta",
    "render_caixa_busca",
    "resolver_layout",
    "tema_prompt",
    "tema_seletor",
    "textos_linha_compacta",
    # texto/células
    "alinhar",
    "centralizar",
    "largura_celulas",
    "preencher",
    "quebrar_linha_ansi",
    "quebrar_linhas",
    "sem_ansi",
    "truncar",
]
