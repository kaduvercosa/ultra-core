"""Pilha de letras sincronizadas compartilhada (extraída do qobuz-dl-ultra)."""

from ultra_core.letras.engine import LyricsCandidate, LyricsEngine, LyricsQuery
from ultra_core.letras.provedores import (
    PROVEDORES_DE_LETRA,
    PROVEDORES_ROTULOS,
    OpcoesLetra,
)

__all__ = [
    "LyricsCandidate",
    "LyricsEngine",
    "LyricsQuery",
    "OpcoesLetra",
    "PROVEDORES_DE_LETRA",
    "PROVEDORES_ROTULOS",
]
