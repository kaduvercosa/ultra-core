"""Capa Apple HQ + links Apple Music, compartilhados pelos dois programas.

Extraído do qobuz-dl-ultra (``apple_cover``/``apple_links``/
``apple_certeza``/``apple_memoria``): mesma busca, mesma prova de
identidade por UPC/ISRC e mesmos links no COMMENT para Qobuz e Tidal.
O que é do serviço entra pelo ``VocabularioApple``.
"""

from ultra_core.apple import capa, certeza, links, memoria
from ultra_core.apple.capa import (
    PRAZO_BUSCA_CAPA_APPLE_S,
    get_apple_hq_cover,
    limpar_cache_capa,
)
from ultra_core.apple.vocabulario import (
    VOCABULARIO_PADRAO,
    VocabularioApple,
    vocabulario_de,
)

# Origem gravada em COVER_SOURCE / linha "Capa: ..." quando a capa é da Apple
# (mesmo texto nos dois programas).
COVER_SOURCE_APPLE = "Apple/iTunes"
COVER_SOURCE_TAG = "COVER_SOURCE"
# Tags de link derivadas das linhas do COMMENT (ver links.PREFIXO_*).
LINKS_APPLE = (
    (links.PREFIXO_FAIXA, "APPLE_MUSIC_TRACK_URL", "Apple Music (faixa)"),
    (links.PREFIXO_ALBUM, "APPLE_MUSIC_ALBUM_URL", "Apple Music (álbum)"),
)

__all__ = [
    "COVER_SOURCE_APPLE",
    "COVER_SOURCE_TAG",
    "LINKS_APPLE",
    "PRAZO_BUSCA_CAPA_APPLE_S",
    "VOCABULARIO_PADRAO",
    "VocabularioApple",
    "capa",
    "certeza",
    "get_apple_hq_cover",
    "limpar_cache_capa",
    "links",
    "memoria",
    "vocabulario_de",
]
