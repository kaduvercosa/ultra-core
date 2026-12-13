"""Tags de link: a URL pura de cada link do COMMENT, uma tag por link.

Por que existe: os links ficam no COMMENT ("Faixa <Serviço>: https://..."),
mas muitos players mostram só a primeira linha de um comentário com várias
linhas, e copiar o texto leva junto o rótulo. Numa tag própria a URL
aparece inteira, sozinha, e dá para copiar ou abrir.

As tags são SEMPRE derivadas do COMMENT já montado, então os dois nunca
divergem; o COMMENT continua com os links. Quais links existem é do
vocabulário de quem chama (``VocabularioServico.links``) -- aqui só mora a
mecânica, extraída do ``link_tags.py`` do qobuz-dl-ultra. Quem grava no
arquivo é ``escrita`` (FLAC: campo próprio; MP3: frame WXXX; M4A:
freeform).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import cast

from ultra_core.letras import comentario as _comentario
from ultra_core.tags.modelo import LinkServico, VocabularioServico


def url_da_linha(linha: object, prefixo: str) -> str | None:
    """URL de uma linha ``"Rótulo: https://..."`` ou None se não for link válido."""
    texto = str(linha).strip()
    if not texto.startswith(prefixo):
        return None
    url = texto[len(prefixo) :].strip()
    if url.startswith(("http://", "https://")) and not any(c.isspace() for c in url):
        return url
    return None


def _links_de(
    vocabulario: VocabularioServico | Iterable[LinkServico] | None,
) -> tuple[LinkServico, ...]:
    if vocabulario is None:
        return ()
    if isinstance(vocabulario, VocabularioServico):
        return vocabulario.links
    return tuple(vocabulario)


def urls_do_comentario(
    comentario: object,
    vocabulario: VocabularioServico | Iterable[LinkServico] | None = None,
) -> dict[str, str]:
    """``{campo: url}`` dos links do vocabulário presentes no COMMENT.

    Aceita o COMMENT em qualquer formato já usado pelos programas: uma
    linha por item (FLAC/MP3 novo), linha única separada por ``" | "``
    (MP3 antigo) ou lista de valores. A primeira ocorrência de cada campo
    vence.
    """
    links = _links_de(vocabulario)
    if not links or not comentario:
        return {}
    achadas: dict[str, str] = {}
    for trecho in _comentario.split_segments(cast("str | Iterable[object]", comentario)):
        for prefixo, campo, _descricao in links:
            url = url_da_linha(trecho, prefixo)
            if url:
                achadas.setdefault(campo, url)
    return achadas
