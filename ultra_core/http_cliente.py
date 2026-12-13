"""Fábrica mínima de cliente HTTP síncrono para a pilha de letras.

Os programas podem injetar a própria sessão em `LyricsEngine(session=...)`;
esta fábrica é só o padrão quando nenhuma sessão é passada. Decisão
documentada: `httpx` é dependência do núcleo porque os dois programas já o
usam e ele é Python puro (instala no a-Shell).
"""

from __future__ import annotations

from typing import Any

import httpx


def make_sync_client(**kwargs: Any) -> httpx.Client:
    kwargs.setdefault("timeout", 30.0)
    return httpx.Client(**kwargs)
