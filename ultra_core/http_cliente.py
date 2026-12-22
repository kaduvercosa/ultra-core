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


def make_async_client(**kwargs: Any) -> httpx.AsyncClient:
    """Cliente assíncrono padrão (capa Apple, MusicBrainz).

    Mesmo desenho do ``make_client`` do qobuz-dl-ultra: timeout 60s
    (connect 10s), redirects ligados, pool 32/16 e HTTP/2 quando o pacote
    ``h2`` existe (extra opcional; sem ele, HTTP/1.1 -- a-Shell). Quem tem
    proxy/sessão própria injeta a fábrica dele.
    """
    import importlib.util

    def _tem_h2() -> bool:
        # find_spec levanta ValueError com __spec__ None em
        # sys.modules: sem guarda, o extra opcional derrubava a
        # fábrica em vez de só desligar o HTTP/2.
        try:
            return importlib.util.find_spec("h2") is not None
        except (ImportError, ValueError):
            return False

    http2 = kwargs.pop("http2", None)
    if http2 is None:
        http2 = _tem_h2()
    elif http2 and not _tem_h2():
        http2 = False
    max_conn = kwargs.pop("max_connections", 32)
    max_keep = kwargs.pop("max_keepalive_connections", 16)
    kwargs.setdefault("timeout", httpx.Timeout(60.0, connect=10.0))
    kwargs.setdefault("follow_redirects", True)
    kwargs.setdefault(
        "limits",
        httpx.Limits(
            max_connections=max_conn,
            max_keepalive_connections=max_keep,
            keepalive_expiry=30.0,
        ),
    )
    try:
        return httpx.AsyncClient(http2=http2, **kwargs)
    except Exception:
        # httpx antigo sem http2/limits compatível: cliente simples.
        kwargs.pop("limits", None)
        return httpx.AsyncClient(**kwargs)
