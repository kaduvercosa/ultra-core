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

# Comandos do orquestrador na home (nome, descrição, aliases, uso,
# exemplo). O uso/exemplo vão sem o ``udl``: o painel prefixa.
COMANDOS: tuple[ComandoInfo, ...] = (
    ComandoInfo(
        "<url>",
        "baixa direto: reconhece Qobuz/Tidal/Deezer pela URL",
        "",
        "<url>",
        "https://tidal.com/album/...",
    ),
    ComandoInfo(
        "dl",
        "baixa um lote, inclusive misto entre plataformas",
        "download, baixar",
        "dl <url> [url...]",
        "dl @lista.txt",
    ),
    ComandoInfo(
        "rotear",
        "mostra para qual programa iria, sem baixar",
        "",
        "rotear <url|id|isrc>",
    ),
    ComandoInfo(
        "search",
        "busca nos três catálogos, um depois do outro",
        "buscar",
        "search <termo>",
        "search artista álbum",
    ),
    ComandoInfo(
        "comparar",
        "mesma busca nos três, para comparar lado a lado",
        "compare",
        "comparar <termo>",
    ),
    ComandoInfo(
        "lucky",
        "primeiro resultado da busca, no programa escolhido",
        "",
        "lucky <termo> --em qobuz",
    ),
    ComandoInfo(
        "qobuz",
        "repasse fiel ao qobuz-dl-ultra (qdl)",
        "qdl",
        "qobuz <comando...>",
    ),
    ComandoInfo(
        "tidal",
        "repasse fiel ao tidal-dl-ultra (tdl)",
        "tdl",
        "tidal <comando...>",
    ),
    ComandoInfo(
        "deezer",
        "repasse fiel ao deezer-dl-ultra (dzdl)",
        "dzdl",
        "deezer <comando...>",
    ),
    ComandoInfo(
        "tags",
        "modo compartilhado no programa escolhido",
        "",
        "tags [pasta] --em tidal",
    ),
    ComandoInfo(
        "doctor",
        "diagnóstico dos três programas e do orquestrador",
        "",
        "doctor [--json] [--completo] [--fix] [--dry-run]",
    ),
    ComandoInfo(
        "fila",
        "fila compartilhada udl/Qobuz/Tidal/Deezer (@fila)",
        "queue",
        "fila adicionar|listar|nome|repetir|retry|limpar|baixar|remover",
    ),
    ComandoInfo(
        "adicionar",
        "atalho p/ fila adicionar: confirma com o nome",
        "add",
        "adicionar <url> [url...] [flags]",
        'adicionar "LINK"',
    ),
    ComandoInfo(
        "retry",
        "baixa de novo só o que faltou/falhou na fila",
        "",
        "retry [N] [--atalho] [--simular]",
    ),
    ComandoInfo(
        "config",
        "configuração e perfis do orquestrador",
        "",
        "config show|get|set|path|perfis|backup",
    ),
    ComandoInfo(
        "completion",
        "completar comandos no shell",
        "",
        "completion bash|zsh|fish|powershell",
    ),
    ComandoInfo(
        "update",
        "verifica versão nova dos pacotes ultra",
        "",
        "update --check",
    ),
)

# Início rápido: (número, comando, nota). A nota é explicação, na cor
# padrão -- rótulo curto antes de ":" é o único trecho em accent.
INICIO_RAPIDO: tuple[tuple[str, str, str], ...] = (
    (
        "1",
        "udl dl <url>",
        "reconhece Qobuz/Tidal/Deezer pela URL e baixa no programa certo",
    ),
    (
        "2",
        "udl doctor",
        "diagnóstico dos três programas e do orquestrador",
    ),
    (
        "3",
        "udl rotear <url>",
        "mostra para qual programa iria, sem baixar",
    ),
    (
        "4",
        "udl search <termo>",
        "busca nos três catálogos, um depois do outro",
    ),
)

FLAGS: tuple[tuple[str, str], ...] = (
    ("--em qobuz|tidal|deezer|ambos", "escolhe o programa (busca, modos compartilhados)"),
    ("--simular", "imprime o comando que rodaria, sem executar"),
    ("--perfil NOME", "perfil de configuração, antes do comando"),
    ("--version, -V", "versão do udl (ultra-core)"),
    ("--", "tudo depois vai ao programa do link, sem interpretação"),
)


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
    dicas.append(
        (
            "python3 -m ultra_core",
            "mesma home e mesma CLI, sem entry point no PATH",
        )
    )
    dicas.append(
        (
            "udl <modo> --em tidal",
            "modos compartilhados (tags, lyrics, library...): escolha o programa",
        )
    )
    dicas.append(
        (
            "udl dl <url> --multi-tags",
            "flags depois das URLs: repassadas fiéis ao programa do link",
        )
    )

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
        largura=total,
        terminal=term,
    )
