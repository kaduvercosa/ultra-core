"""Pilha de letras sincronizadas compartilhada (extraída do qobuz-dl-ultra)."""

from ultra_core.letras.engine import LyricsCandidate, LyricsEngine, LyricsQuery
from ultra_core.letras.provedores import (
    PROVEDORES_DE_LETRA,
    PROVEDORES_ROTULOS,
    OpcoesLetra,
)
from ultra_core.letras.ttml import (
    EXTENSOES_SIDECAR_LETRA,
    LetraEstruturada,
    LinhaLetra,
    PalavraLetra,
    ResultadoDerivadosLetra,
    aplicar_derivados_letra,
    caminho_sidecar,
    campo_traducao,
    com_traducao,
    derivar_de_principal,
    destino_relacionado,
    eh_campo_traducao,
    gravar_sidecar_ttml,
    letra_de_lrcs,
    letra_de_ttml,
    relacionados_letra,
    renderizar_ttml,
)

__all__ = [
    "EXTENSOES_SIDECAR_LETRA",
    "PROVEDORES_DE_LETRA",
    "PROVEDORES_ROTULOS",
    "LetraEstruturada",
    "LinhaLetra",
    "LyricsCandidate",
    "LyricsEngine",
    "LyricsQuery",
    "OpcoesLetra",
    "PalavraLetra",
    "ResultadoDerivadosLetra",
    "aplicar_derivados_letra",
    "caminho_sidecar",
    "campo_traducao",
    "com_traducao",
    "derivar_de_principal",
    "destino_relacionado",
    "eh_campo_traducao",
    "gravar_sidecar_ttml",
    "letra_de_lrcs",
    "letra_de_ttml",
    "relacionados_letra",
    "renderizar_ttml",
]
