"""Home/ajuda do ``udl`` no desenho único da família ultra.

Mesma tela inicial dos programas irmãos (referência: a home do
tidal-dl-ultra): logo em bloco ``ULTRA``/``CORE`` em ``accent_color``,
versão em cinza logo abaixo, ``Uso: udl ...``, painel de início
rápido, comandos, flags globais e dicas -- tudo desenhado por
:func:`ultra_core.ui.paineis.render_home`, a primitiva compartilhada.

Regra do Eduardo (2026-12-13): só comandos e rótulos antes de ``:``
em ``accent_color`` (o logo é a marca); explicações, bordas e títulos
na cor padrão do terminal e a versão em cinza. Com ``NO_COLOR``/sem
TTY não sai ANSI nenhum e o texto continua legível; em terminal
estreito (40 colunas inclusive) o logo em bloco ainda cabe -- abaixo
disso ele degrada para o texto ``ULTRA-CORE``.
"""

from __future__ import annotations

import os
import sys

from ultra_core import __version__
from ultra_core.orquestrador.config import Config
from ultra_core.ui import ComandoInfo, TerminalUI, render_home
from ultra_core.ui.apresentacao import Apresentacao
from ultra_core.ui.cor import Accent, detectar_cor
from ultra_core.ui.paineis import LARGURA_MAX, LARGURA_MIN
from ultra_core.ui.texto import largura_celulas

# Glifos do logo em bloco, no mesmo desenho 5x5 das homes do
# qobuz-dl-ultra/tidal-dl-ultra (``ULTRA`` já é a segunda palavra dos
# dois logos; ``CORE`` segue o mesmo traço).
_GLIFOS: dict[str, tuple[str, ...]] = {
    "U": ("█   █", "█   █", "█   █", "█   █", " ███ "),
    "L": ("█    ", "█    ", "█    ", "█    ", "█████"),
    "T": ("█████", "  █  ", "  █  ", "  █  ", "  █  "),
    "R": ("████ ", "█   █", "████ ", "█ █  ", "█  █ "),
    "A": (" ███ ", "█   █", "█████", "█   █", "█   █"),
    "C": (" ████", "█    ", "█    ", "█    ", " ████"),
    "O": (" ███ ", "█   █", "█   █", "█   █", " ███ "),
    "E": ("█████", "█    ", "████ ", "█    ", "█████"),
}

# Ajuda completa do udl: nenhum comando/subcomando/alias/flag do
# orquestrador fica escondido. Descrição concisa (<= 44 células),
# uso curto e exemplo só onde ajuda; o teste de inventário
# (tests/test_ajuda_completa.py) confere parser x esta lista, cada
# item uma vez. Uso/exemplo vão sem o ``udl``: o painel prefixa.
COMANDOS: tuple[ComandoInfo, ...] = (
    ComandoInfo("<url>", "baixa direto pelo link do serviço", "", "<url>", "https://tidal.com/album/..."),
    ComandoInfo(
        "dl", "baixa lote, até misto entre serviços", "download, baixar", "dl <url> [url...]", "dl @lista.txt"
    ),
    ComandoInfo("rotear", "mostra o programa dono, sem baixar", "", "rotear <url|id|isrc>"),
    ComandoInfo("search", "busca nos três catálogos", "buscar", "search <termo>", "search artista álbum"),
    ComandoInfo("comparar", "busca nos três p/ comparar", "compare", "comparar <termo>"),
    ComandoInfo("qobuz", "repasse fiel ao qobuz-dl-ultra", "qdl", "qobuz <comando...>", "qobuz dl <url>"),
    ComandoInfo("tidal", "repasse fiel ao tidal-dl-ultra", "tdl", "tidal <comando...>", "tidal dl <url>"),
    ComandoInfo(
        "deezer", "repasse fiel ao deezer-dl-ultra", "dzdl", "deezer <comando...>", "deezer dl <url>"
    ),
    ComandoInfo("doctor", "diagnóstico dos programas e do udl", "", "doctor [flags]"),
    ComandoInfo("fila", "fila única dos três programas", "queue", "fila <ação> [args]"),
    ComandoInfo(
        "adicionar", "põe na fila e confirma o nome", "add", "adicionar <url> [flags]", 'adicionar "LINK"'
    ),
    ComandoInfo("retry", "baixa só o que faltou/falhou", "", "retry [N] [flags]"),
    ComandoInfo("config", "configuração e perfis do udl", "", "config <ação> [args]"),
    ComandoInfo("perfil", "lista os perfis de configuração", "perfis", "perfil"),
    ComandoInfo("completion", "completar comandos no shell", "", "completion <shell>"),
    ComandoInfo("hooks", "exemplos de comandos configurados", "", "hooks [exemplos]"),
    ComandoInfo("update", "versão nova dos pacotes ultra", "", "update [--check]"),
    ComandoInfo("home", "mostra esta ajuda completa", "ajuda, help", "home"),
    ComandoInfo("version", "versão do udl (ultra-core)", "", "version"),
)

# Modos que existem nos programas: o udl repassa ao dono (--em, URL
# ou programa_padrao decidem; flags do modo vão fiéis depois dele).
MODOS: tuple[ComandoInfo, ...] = (
    ComandoInfo("lucky", "baixa o 1º resultado da busca", "", "lucky <termo> --em qobuz"),
    ComandoInfo("tags", "corrige tags/capas já baixadas", "", "tags [pasta] --em tidal"),
    ComandoInfo("lyrics", "busca/corrige letras já baixadas", "", "lyrics [pasta] --em qobuz"),
    ComandoInfo("organize", "reorganiza pastas já baixadas", "", "organize [pasta] --em tidal"),
    ComandoInfo("inspect", "inspeciona arquivo/pasta baixada", "", "inspect [pasta] --em qobuz"),
    ComandoInfo("library", "biblioteca local do programa", "", "library --em tidal"),
    ComandoInfo("scan", "varre o disco p/ o catálogo local", "", "scan --em qobuz"),
    ComandoInfo("stats", "estatísticas da biblioteca local", "", "stats --em tidal"),
    ComandoInfo("duplicates", "acha duplicatas na biblioteca", "", "duplicates --em qobuz"),
    ComandoInfo("cleanup", "limpeza do programa e da lixeira", "", "cleanup --em tidal"),
    ComandoInfo("watch", "vigia e baixa novidades", "", "watch --em qobuz"),
    ComandoInfo("artists", "artistas seguidos/favoritos", "", "artists --em tidal"),
    ComandoInfo("sync-playlist", "sincroniza uma playlist", "", "sync-playlist <url>"),
    ComandoInfo("import-playlist", "importa uma playlist", "", "import-playlist <url>"),
    ComandoInfo("export-playlist", "exporta uma playlist", "", "export-playlist <url>"),
    ComandoInfo("sync-favorites", "sincroniza os favoritos", "", "sync-favorites --em ambos"),
    ComandoInfo("sync-db", "sincroniza o banco local", "", "sync-db --em qobuz"),
    ComandoInfo("login", "entra na conta do programa", "", "login --em tidal"),
    ComandoInfo("logout", "sai da conta do programa", "", "logout --em qobuz"),
    ComandoInfo("auth", "estado da sessão do programa", "", "auth --em deezer"),
    ComandoInfo("atalho", "modo Atalho do programa dono", "", "atalho --em tidal"),
)

# Subcomandos próprios (fila/config/completion/hooks): nome completo
# no painel, alias ao lado, uso curto sem repetir o udl.
SUBCOMANDOS: tuple[ComandoInfo, ...] = (
    ComandoInfo("fila adicionar", "põe links na fila, com nome", "add", "fila adicionar <url> [flags]"),
    ComandoInfo("fila listar", "mostra fila e andamento", "list, ls", "fila listar"),
    ComandoInfo("fila nome", "programa, tipo e nome do link", "", "fila nome <url> [url...]"),
    ComandoInfo("fila repetir", "falhos voltam p/ a fila", "", "fila repetir"),
    ComandoInfo("fila retry", "baixa só o que faltou/falhou", "", "fila retry [N] [flags]"),
    ComandoInfo("fila baixar", "esvazia a fila nos donos", "rodar, run", "fila baixar [flags]"),
    ComandoInfo("fila remover", "remove pelo número da lista", "remove, rm", "fila remover <número>"),
    ComandoInfo(
        "fila limpar", "apaga tudo, pendentes ou falhos", "clear", "fila limpar [tudo|pendentes|falhos]"
    ),
    ComandoInfo("config show", "mostra a configuração atual", "mostrar", "config show"),
    ComandoInfo("config get", "mostra o valor de uma chave", "", "config get <chave>"),
    ComandoInfo("config set", "grava o valor de uma chave", "", "config set <chave> <valor>"),
    ComandoInfo("config path", "caminho do arquivo de config", "", "config path"),
    ComandoInfo("config perfis", "lista os perfis existentes", "perfil", "config perfis"),
    ComandoInfo("config backup", "backup do config sem segredos", "", "config backup [destino]"),
    ComandoInfo("completion bash", "completar no bash", "", "completion bash"),
    ComandoInfo("completion zsh", "completar no zsh", "", "completion zsh"),
    ComandoInfo("completion fish", "completar no fish", "", "completion fish"),
    ComandoInfo("completion powershell", "completar no PowerShell", "pwsh", "completion powershell"),
    ComandoInfo("hooks exemplos", "exemplos prontos de hooks", "", "hooks exemplos"),
)

# Início rápido: (número, comando, nota curta na cor padrão).
INICIO_RAPIDO: tuple[tuple[str, str, str], ...] = (
    ("1", "udl dl <url>", "baixa no programa certo pelo link"),
    ("2", "udl doctor", "diagnóstico dos programas e do udl"),
    ("3", "udl rotear <url>", "mostra o programa dono, sem baixar"),
    ("4", "udl search <termo>", "busca nos três catálogos"),
)

FLAGS: tuple[tuple[str, str], ...] = (
    ("--perfil NOME", "perfil do udl, antes do comando"),
    ("--perfil=NOME", "mesmo perfil, forma com igual"),
    ("--em qobuz|tidal|deezer|ambos", "escolhe o programa dono"),
    ("--em=NOME", "mesma escolha, forma com igual"),
    ("--simular", "mostra o comando, sem executar"),
    ("--version, -V", "versão do udl (ultra-core)"),
    ("--", "resto vai ao dono, sem interpretar"),
)

# Flags por contexto: cada flag do orquestrador uma vez, com o
# comando onde vale no próprio rótulo (accent) e descrição curta.
GRUPOS_FLAGS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "Flags de download e fila",
        (
            ("dl @fila", "consome a fila compartilhada"),
            ("dl @lista.txt", "links de um arquivo, um por linha"),
            ("dl --atalho", "Atalho iOS: texto puro, resumo único"),
            ("dl --atalho --atalho-json", "Atalho + linha JSON no resumo"),
            ("dl [flags do dono]", "depois dos links, repasse fiel"),
            ("adicionar [flags]", "guardadas p/ baixar o item"),
            ("retry N", "só o N-ésimo falho da lista"),
            ("retry --atalho", "retry no Atalho, texto puro"),
            ("retry --atalho --atalho-json", "retry no Atalho + JSON"),
            ("fila baixar --tentativas N", "tentativas por link na rodada"),
            ("fila baixar --espera SEG", "pausa entre tentativas"),
            ("fila baixar --atalho", "esvazia a fila no Atalho"),
            ("fila baixar --atalho --atalho-json", "fila no Atalho + JSON"),
        ),
    ),
    (
        "Flags de busca e doctor",
        (
            ("search -t, --type TIPO", "tipo buscado (álbum, faixa...)"),
            ("search --tipo TIPO", "mesmo tipo (Deezer/Tidal traduzem)"),
            ("search -l, --limit N", "máximo de resultados"),
            ("search --filter-label TEXTO", "filtra por selo (só Qobuz)"),
            ("search -sd, --sort-date", "ordena por data (só Qobuz)"),
            ("search -sq, --skip-quality", "sem filtro de qualidade (Qobuz)"),
            ("doctor --completo", "doctor de cada programa também"),
            ("doctor --json", "diagnóstico em JSON"),
            ("doctor --fix", "força a limpeza da lixeira iOS"),
            ("doctor --dry-run", "só simula, não apaga nada"),
            ("doctor --quiet, -q", "sem a linha da lixeira"),
        ),
    ),
    (
        "Flags de config e portas leves",
        (
            ("config show|get|set --perfil NOME", "lê/grava no perfil nomeado"),
            ("update --check", "só verifica, não instala nada"),
            ("python3 -m ultra_core", "mesma CLI, sem udl no PATH"),
            ("python3 -m ultra_core.fila", "fila leve, sem o orquestrador"),
            ("fila leve --dir PASTA", "pasta da fila (avançado)"),
            ("fila leve --perfil NOME", "perfil gravado no item"),
            ("report_viewer caminho", "HTML do .report.json ou pasta"),
            ("report_viewer -o, --saida", "arquivo HTML de saída"),
            ("report_viewer --abrir", "abre o HTML no navegador"),
        ),
    ),
)


def _pares(comandos: tuple[ComandoInfo, ...]) -> tuple[tuple[str, str], ...]:
    """(uso + aliases, descrição) p/ painel compacto da ajuda."""
    pares = []
    for comando in comandos:
        rotulo = comando.uso or comando.nome
        if comando.aliases:
            rotulo = f"{rotulo} ({comando.aliases})"
        pares.append((rotulo, comando.descricao))
    return tuple(pares)


def _terminal(config: Config) -> TerminalUI:
    cor = detectar_cor(os.environ, sys.argv)
    return TerminalUI(accent=Accent.de_texto(config["accent_color"], cor=cor), cor=cor)


def apresentacao(config: Config) -> Apresentacao:
    return Apresentacao(_terminal(config))


def _palavra_logo(palavra: str, *, unicode_ligado: bool) -> list[str]:
    linhas = [" ".join(_GLIFOS[letra][i] for letra in palavra) for i in range(5)]
    if not unicode_ligado:
        linhas = [linha.replace("█", "#") for linha in linhas]
    # Sem rstrip: todas as linhas têm a mesma largura e o centramento
    # usa essa largura -- aparar cada linha desalinharia os glifos.
    return linhas


def _centrado(texto: str, largura: int) -> str:
    margem = max((largura - largura_celulas(texto)) // 2, 0)
    return " " * margem + texto


def logo_texto(largura_caixa: int, *, unicode_ligado: bool = True) -> str:
    """Logo ``ULTRA``/``CORE`` em bloco, centrado na largura da caixa.

    Abaixo da largura do bloco (terminal muito estreito) degrada para
    o texto ``ULTRA-CORE``, que continua legível sem quebrar a tela.
    """
    palavras = [_palavra_logo(palavra, unicode_ligado=unicode_ligado) for palavra in ("ULTRA", "CORE")]
    maior = max(largura_celulas(linha) for palavra in palavras for linha in palavra)
    if maior > largura_caixa:
        return _centrado("ULTRA-CORE", largura_caixa)
    return "\n".join(_centrado(linha, largura_caixa) for palavra in palavras for linha in palavra)


def home_texto(
    config: Config,
    estado: list[tuple[str, str]] | None = None,
    *,
    largura: int | None = None,
    terminal: TerminalUI | None = None,
) -> str:
    """A home inteira (sem args/``--help``), pronta para imprimir.

    ``estado`` são os pares (programa, situação) que a CLI já apura
    (instalado/não instalado): entram nas dicas, sem esconder o aviso
    de programa ausente que a home antiga mostrava no topo.
    ``largura``/``terminal`` são injetáveis para teste (40/72/80
    colunas, com e sem cor) sem depender do TTY de quem roda.
    """
    term = terminal if terminal is not None else _terminal(config)
    total = largura if largura is not None else term.raw_width(fallback=(100, 24))
    total = max(LARGURA_MIN, int(total))
    caixa = min(total - 1, LARGURA_MAX)

    dicas: list[tuple[str, str]] = []
    for nome, situacao in estado or []:
        dicas.append(("udl doctor", f"{nome}: {situacao}"))
    if config.perfil:
        dicas.append((f"--perfil {config.perfil}", "perfil ativo nesta chamada"))
    dicas.append(("udl <modo> --em tidal", "modo sem URL: escolha o programa"))
    dicas.append(("udl dl <url> --multi-tags", "flag depois do link vai ao dono"))
    dicas.append(("udl qobuz --help", "ajuda do programa, repasse fiel"))

    return render_home(
        "udl",
        COMANDOS,
        texto_versao=_centrado(f"ultra-core v{__version__}", caixa),
        logo=logo_texto(caixa, unicode_ligado=term.unicode_ligado),
        flags=FLAGS,
        # Sem ajuda por comando no udl: anunciar só a ajuda geral
        # (nos comandos próprios, --help abre esta home; nos demais,
        # a flag é do programa irmão e vai repassada).
        descricao_ajuda="mostra esta home (ajuda geral)",
        inicio_rapido=INICIO_RAPIDO,
        dicas=dicas,
        # Modos/subcomandos em pares compactos (uso no rótulo accent,
        # descrição curta ao lado): ajuda completa sem parede de uso/ex.
        grupos_flags=(
            ("Modos compartilhados", _pares(MODOS)),
            ("Subcomandos", _pares(SUBCOMANDOS)),
            *GRUPOS_FLAGS,
        ),
        flags_separadores=True,
        largura=total,
        terminal=term,
    )
