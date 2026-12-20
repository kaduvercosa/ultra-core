"""Home/ajuda do ``udl`` no desenho único da família ultra.

Regra do Eduardo (2026-12-13): só comandos e rótulos antes de ``:``
em ``accent_color``; explicações na cor padrão do terminal.
"""

from __future__ import annotations

import os
import sys

from ultra_core import __version__
from ultra_core.orquestrador.config import Config
from ultra_core.ui import TerminalUI
from ultra_core.ui.apresentacao import Apresentacao
from ultra_core.ui.cor import Accent, detectar_cor

GRUPOS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "Baixar (roteia pela URL)",
        [
            ("udl <url>", "baixar: reconhece Qobuz/Tidal pela URL"),
            ("udl dl <url> [url...]", "lote, inclusive misto dos dois programas"),
            ("udl dl @lista.txt", "lote de arquivo, um link por linha"),
            ("udl rotear <url|id|isrc>", "mostrar para qual programa iria, sem baixar"),
        ],
    ),
    (
        "Buscar e comparar",
        [
            ("udl search <termo>", "buscar nos dois catálogos, um depois do outro"),
            ("udl comparar <termo>", "mesma busca nos dois, para comparar lado a lado"),
            ("udl lucky <termo> --em qobuz", "primeiro resultado, no programa escolhido"),
        ],
    ),
    (
        "Programas e modos compartilhados",
        [
            ("udl qobuz <comando...>", "repasse fiel ao qobuz-dl-ultra (qdl)"),
            ("udl tidal <comando...>", "repasse fiel ao tidal-dl-ultra (tdl)"),
            ("udl tags [pasta] --em tidal", "modo compartilhado no programa escolhido"),
            ("udl doctor", "diagnóstico dos dois programas e do orquestrador"),
        ],
    ),
    (
        "Fila e programa",
        [
            ("udl fila adicionar <url>", "fila unificada dos dois programas"),
            ("udl fila listar|rodar|limpar", "ver, executar ou limpar a fila"),
            ("udl config show|get|set|path", "configuração e perfis do orquestrador"),
            ("udl completion bash|zsh|fish", "completar comandos no shell"),
            ("udl update --check", "verificar versão nova dos três pacotes"),
        ],
    ),
]


def apresentacao(config: Config) -> Apresentacao:
    cor = detectar_cor(os.environ, sys.argv)
    terminal = TerminalUI(accent=Accent.de_texto(config["accent_color"], cor=cor))
    return Apresentacao(terminal)


def home_texto(config: Config, estado: list[tuple[str, str]] | None = None) -> str:
    ap = apresentacao(config)
    blocos: list[list[str]] = []
    pares = list(estado or [])
    if config.perfil:
        pares.append(("Perfil", config.perfil))
    blocos.append(ap.painel(f"udl — orquestrador ultra (ultra-core {__version__})", pares=pares))
    for grupo, itens in GRUPOS:
        blocos.append(ap.painel(grupo, linhas=[f"{cmd}: {desc}" for cmd, desc in itens]))
    blocos.append(
        ap.painel(
            "Início rápido",
            linhas=[
                "udl https://www.qobuz.com/album/...: baixa pelo qobuz-dl-ultra",
                "udl https://tidal.com/album/...: baixa pelo tidal-dl-ultra",
                "flags depois das URLs: repassadas fiéis ao programa do link",
            ],
        )
    )
    return ap.juntar(*blocos)
