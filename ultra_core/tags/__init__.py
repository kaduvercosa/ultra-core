"""Tags/metadados genéricos: gravar e ler FLAC/MP3/M4A sem conhecer serviço.

Quem chama monta o dicionário estilo Vorbis, descreve o próprio
vocabulário (IDs e links) e entrega opções; o núcleo traduz para cada
contêiner preservando o que já estava no arquivo e não foi mencionado.
"""

from ultra_core.tags.capa import dimensoes_imagem, image_mime, imagem_quadrada
from ultra_core.tags.escrita import gravar_tags, ler_capa, ler_tags
from ultra_core.tags.links import url_da_linha, urls_do_comentario
from ultra_core.tags.modelo import (
    CAMPOS_MULTI_VALOR_PADRAO,
    NOMES_COM_VIRGULA_PADRAO,
    LinkServico,
    OpcoesTags,
    VocabularioServico,
)
from ultra_core.tags.valores import (
    dividir_multi,
    normalizar_tags,
    numero_e_total,
    separar_numero_total,
    valores_para_campo,
)

__all__ = [
    "CAMPOS_MULTI_VALOR_PADRAO",
    "NOMES_COM_VIRGULA_PADRAO",
    "LinkServico",
    "OpcoesTags",
    "VocabularioServico",
    "dimensoes_imagem",
    "dividir_multi",
    "gravar_tags",
    "image_mime",
    "imagem_quadrada",
    "ler_capa",
    "ler_tags",
    "normalizar_tags",
    "numero_e_total",
    "separar_numero_total",
    "url_da_linha",
    "urls_do_comentario",
    "valores_para_campo",
]
