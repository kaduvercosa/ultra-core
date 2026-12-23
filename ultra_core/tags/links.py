"""Tags de link: a URL pura de cada link do COMMENT, uma tag por link.

Por que existe: os links ficam no COMMENT ("Faixa <Serviço>: https://..."),
mas muitos players mostram só a primeira linha de um comentário com várias
linhas, e copiar o texto leva junto o rótulo. Numa tag própria a URL
aparece inteira, sozinha, e dá para copiar ou abrir.

As tags são SEMPRE derivadas do COMMENT final já montado/ordenado pelo
registro único (``ultra_core.comentario``), então os dois nunca
divergem; o COMMENT continua com os links. Quais links existem é do
vocabulário de quem chama (``VocabularioServico.links``) -- aqui só mora a
mecânica, extraída do ``link_tags.py`` do qobuz-dl-ultra. Quem grava no
arquivo é ``escrita`` (FLAC: campo próprio; MP3: frame WXXX; M4A:
freeform).
"""

from __future__ import annotations

from collections.abc import Iterable

from ultra_core.comentario import (
    _chave_servico,
    _servico_da_url,
    analisar_comentario,
    slot_por_rotulo_comentario,
)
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
    (MP3 antigo) ou lista de valores. A primeira ocorrência válida de
    cada campo vence -- inclusive o excedente de outro serviço que a
    ordenação preservou na categoria 08 (biblioteca mista qobuz+tidal:
    a tag do Tidal sai do ``Faixa Tidal:`` no fim, e a do Qobuz, do
    ocupante do slot, sem um derrubar o outro).
    """
    links = _links_de(vocabulario)
    if not links or not comentario:
        return {}
    # Deriva pelo slot do registro: legado EN ("Track Qobuz:") e
    # "Álbum na Apple Music:" alimentam a mesma tag do rótulo canônico.
    linhas = analisar_comentario(comentario)
    achadas: dict[str, str] = {}
    for prefixo, campo, _descricao in links:
        slot = slot_por_rotulo_comentario(prefixo.rstrip(":"), "https://exemplo.invalid/")
        if slot is not None:
            # O slot é compartilhado entre serviços: link de OUTRO
            # serviço não alimenta a tag deste vocabulário ("Faixa
            # Tidal:" não vira QOBUZ_APP_TRACK_URL -- devin-ai), mas
            # também não bloqueia o link deste serviço que vem depois
            # dele no COMMENT misto. "Amazon" e "Amazon Music" são o
            # mesmo serviço. Rótulo pelado ("Faixa: https://tidal..."):
            # o serviço sai do host da URL, mesma identificação dos
            # excedentes mistos -- sem isso, pular um "Faixa Qobuz:
            # indisponível" gravava a URL do Tidal na tag do Qobuz
            # (devin-ai). Host desconhecido não nomeia serviço e o
            # link pelado continua alimentando o vocabulário.
            palavras = prefixo.rstrip(":").split()
            servico_prefixo = _chave_servico(" ".join(palavras[1:]).strip())
            for linha in linhas:
                if linha.slot != slot.chave or not linha.valor.strip():
                    continue
                detectado = (
                    _chave_servico(linha.servico_detectado)
                    if linha.servico_detectado.strip()
                    else _servico_da_url(linha.valor)
                )
                if servico_prefixo and detectado and detectado != servico_prefixo:
                    continue
                url = linha.valor.strip()
                if url.startswith(("http://", "https://")) and not any(
                    c.isspace() for c in url
                ):
                    achadas[campo] = url
                    break
            continue
        for trecho in _comentario.split_segments(comentario):  # type: ignore[arg-type]
            url_legado = url_da_linha(trecho, prefixo)
            if url_legado:
                achadas.setdefault(campo, url_legado)
                break
    return achadas
