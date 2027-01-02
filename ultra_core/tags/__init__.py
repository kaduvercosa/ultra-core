"""Tags/metadados genéricos: gravar e ler FLAC/MP3/M4A sem conhecer serviço.

Quem chama monta o dicionário estilo Vorbis, descreve o próprio
vocabulário (IDs e links) e entrega opções; o núcleo traduz para cada
contêiner preservando o que já estava no arquivo e não foi mencionado.

O COMMENT tem endereço fixo por categoria/slot (``comentario``):
``montar_comentario``/``mesclar_comentario`` são o caminho de todos os
modos (download, retroativo e parcial) -- ninguém anexa linha no fim
à mão, slot vazio colapsa e nota do usuário fecha na categoria 08.
"""

from ultra_core.explicito import (
    advisory_itunes,
    eh_explicito,
    nome_com_marcador_explicito,
    titulo_com_marcador_explicito,
)
from ultra_core.tags.capa import (
    capa_candidata_substitui,
    dimensoes_imagem,
    image_mime,
    imagem_quadrada,
)
from ultra_core.tags.comentario import (
    CATEGORIAS_COMENTARIO,
    CHAVES_SLOTS_COMENTARIO,
    SLOTS_COMENTARIO,
    CategoriaComentario,
    DiferencaComentario,
    GrupoComentario,
    LinhaComentario,
    SlotComentario,
    agrupar_comentario,
    analisar_comentario,
    atualizar_comentario,
    comentarios_equivalentes,
    comparar_comentarios,
    extrair_linha_comentario,
    forcar_ordem_canonica_comentario,
    largura_rotulo_comentario,
    linhas_mescladas_comentario,
    linhas_ordenadas_comentario,
    mesclar_comentario,
    mesmo_conteudo_fora_de_ordem,
    montar_comentario,
    montar_linhas_comentario,
    ordenar_comentario,
    precisa_canonicalizar_comentario,
    precisa_reordenar_comentario,
    rotulo_canonico_comentario,
    slot_comentario,
    slot_por_rotulo_comentario,
    valor_do_slot_comentario,
)
from ultra_core.tags.escrita import (
    LeituraArquivo,
    LetraEmbutida,
    SessaoArquivo,
    gravar_tags,
    gravar_tags_e_letra,
    ler_arquivo,
    ler_capa,
    ler_tags,
)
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
    "CATEGORIAS_COMENTARIO",
    "CHAVES_SLOTS_COMENTARIO",
    "NOMES_COM_VIRGULA_PADRAO",
    "SLOTS_COMENTARIO",
    "CategoriaComentario",
    "DiferencaComentario",
    "GrupoComentario",
    "LeituraArquivo",
    "LetraEmbutida",
    "LinhaComentario",
    "LinkServico",
    "OpcoesTags",
    "SessaoArquivo",
    "SlotComentario",
    "VocabularioServico",
    "advisory_itunes",
    "agrupar_comentario",
    "analisar_comentario",
    "atualizar_comentario",
    "capa_candidata_substitui",
    "comentarios_equivalentes",
    "comparar_comentarios",
    "dimensoes_imagem",
    "dividir_multi",
    "eh_explicito",
    "extrair_linha_comentario",
    "forcar_ordem_canonica_comentario",
    "gravar_tags",
    "gravar_tags_e_letra",
    "image_mime",
    "imagem_quadrada",
    "largura_rotulo_comentario",
    "ler_arquivo",
    "ler_capa",
    "ler_tags",
    "linhas_mescladas_comentario",
    "linhas_ordenadas_comentario",
    "mesclar_comentario",
    "mesmo_conteudo_fora_de_ordem",
    "montar_comentario",
    "montar_linhas_comentario",
    "nome_com_marcador_explicito",
    "normalizar_tags",
    "numero_e_total",
    "ordenar_comentario",
    "precisa_canonicalizar_comentario",
    "precisa_reordenar_comentario",
    "rotulo_canonico_comentario",
    "separar_numero_total",
    "slot_comentario",
    "slot_por_rotulo_comentario",
    "titulo_com_marcador_explicito",
    "url_da_linha",
    "urls_do_comentario",
    "valor_do_slot_comentario",
    "valores_para_campo",
]
