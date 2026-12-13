"""Terminal mínimo padrão da pilha de letras.

Implementa, sem cores nem enfeites, o contrato que `LyricsEngine` espera
de um terminal (`tree_last`, `tree_mid`, `tail`, `join_meta`,
`tagged_lines`, `print_lock`). Os programas injetam o próprio módulo de UI
para manter a identidade visual deles; este é só o padrão neutro.
"""

from __future__ import annotations

import threading
from typing import Any

print_lock = threading.Lock()


def tree_last() -> str:
    return "└─"


def tree_mid() -> str:
    return "├─"


def join_meta(*partes: Any) -> str:
    return " · ".join(str(p) for p in partes if p)


def tail(*partes: Any) -> str:
    return " ".join(str(p) for p in partes if p)


def tagged_lines(kind: str, message: Any) -> list[str]:
    return [f"[{kind}] {message}"]
