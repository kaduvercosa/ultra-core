"""Modelo neutro das tags: opções de gravação e vocabulário do serviço.

O núcleo não conhece nenhum serviço de streaming. Quem chama descreve o
próprio vocabulário (nome da fonte, chaves dos IDs, links do COMMENT) num
``VocabularioServico`` e as preferências de gravação num ``OpcoesTags``;
``escrita.gravar_tags`` faz o resto igual para os dois programas.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field

from ultra_core.letras.idiomas import uslt_lang

# Campos que podem conter vários créditos (ex.: "A, B") e que, por padrão,
# são gravados como tags multivaloradas de verdade (uma entrada por valor),
# em vez de um texto único com separador. É a mesma lista que o
# qobuz-dl-ultra usa (`MULTI_VALUE_FIELDS`); quem preferir o texto único
# passa ``multi_value_fields=frozenset()`` (ou um conjunto menor).
CAMPOS_MULTI_VALOR_PADRAO = frozenset(
    {
        "ARTIST",
        "ARTISTSORT",
        "ALBUMARTIST",
        "ALBUMARTISTSORT",
        "COMPOSER",
        "GENRE",
        "LYRICIST",
        "PRODUCER",
        "MIXER",
        "ENGINEER",
        "ARRANGER",
    }
)

# Nomes que TÊM vírgula no próprio nome. Sem proteção, "Tyler, The Creator"
# viraria dois artistas ao quebrar um campo multivalorado por ", ". Quem
# chama pode somar nomes (configuração, artistas estruturados da própria
# API) em ``OpcoesTags.nomes_com_virgula``.
NOMES_COM_VIRGULA_PADRAO = frozenset(
    {
        "Tyler, The Creator",
        "Earth, Wind & Fire",
        "Crosby, Stills, Nash & Young",
        "Crosby, Stills & Nash",
        "Emerson, Lake & Palmer",
        "Blood, Sweat & Tears",
        "Peter, Paul and Mary",
        "Peter, Paul & Mary",
    }
)

# Um link do serviço: (rótulo da linha no COMMENT, campo Vorbis da tag de
# link, descrição do frame WXXX no MP3). No M4A o campo vira freeform
# ``----:com.apple.iTunes:<campo>``.
LinkServico = tuple[str, str, str]


def _conjunto_maiusculo(valores: Collection[str]) -> frozenset[str]:
    return frozenset(str(v).strip().upper() for v in valores if str(v).strip())


@dataclass(frozen=True)
class OpcoesTags:
    """Preferências de ``gravar_tags`` (todas têm padrão neutro).

    - ``multi_value_fields``: campos cujo texto "A, B" é quebrado em vários
      valores (protegendo ``nomes_com_virgula``). Um valor já entregue como
      sequência é gravado como está, sem quebra, em qualquer campo.
    - ``idioma_uslt``: idioma do frame USLT do MP3, normalizado por
      ``letras.idiomas.uslt_lang`` ("pt"/"por" -> "por", "en" -> "eng",
      desconhecido -> "xxx"). O padrão é "por".
    - ``preservar_desconhecidas``: o comportamento central da fase. Com
      ``True`` (padrão), ``gravar_tags`` NÃO apaga tags existentes que não
      estejam no dicionário de entrada -- inclusive chaves de outro
      vocabulário (IDs/links de outro serviço) e chaves desconhecidas.
      Com ``False``, limpeza total: todas as tags (e a capa, se nenhuma
      nova for entregue) são apagadas antes de gravar, como o
      tidal-dl-ultra fazia com ``clear()``/``delete()``.
    - ``remover_chaves``: chaves apagadas explicitamente mesmo preservando
      o resto. Se uma chave também estiver no dicionário de entrada, o
      valor do dicionário vence.
    - ``aplicar_link_tags``: derivar as tags de link do COMMENT usando o
      vocabulário (ver ``links``). Desligado, as tags de link existentes
      ficam como estão.
    - ``id3_v2_version``: 3 ou 4; ``None`` (padrão) escolhe 4 só quando há
      algum campo multivalorado de verdade (precisa do v2.4), senão 3,
      para não mudar a compatibilidade com players antigos.
    - ``lyrics_word_sync``: word-by-word da letra gravada pelas tags.
      ``False`` (padrão, o ``lyrics_word_sync=false`` da configuração)
      converte LRC estendido/TTML por palavra para linha por linha;
      só ``True`` explícito mantém os spans de palavra. Letra plana
      nunca é gravada, com qualquer valor.
    - ``lyrics_separate_translation``: representação da tradução.
      ``False`` (padrão, juntas) grava original+tradução intercalados
      em ``LYRICS`` com timestamps iguais, sem campo novo; ``True``
      (separadas) grava original só em ``LYRICS`` e tradução só em
      ``LYRICS-<LANG>``, sem duplicar. Chave de campo
      entregue explicitamente no dicionário de ``gravar_tags`` é
      pedido explícito de quem chama e continua valendo.
    - ``forcar_letra``: ``--force`` da letra nas tags. Nas juntas
      (``lyrics_separate_translation=False``), remove só o valor de
      campo exatamente igual à tradução já intercalada na principal
      final; alternativa diferente é preservada. Sem force, campo
      existente fica intacto.
    - ``lyrics_preserve_field_values``: uso interno do retroativo --
      valores de campo entregues são os restantes já existentes após
      remover a duplicata exata e voltam como estão (plano/word
      inclusive), para a remoção não perder a alternativa.
    """

    multi_value_fields: Collection[str] = CAMPOS_MULTI_VALOR_PADRAO
    nomes_com_virgula: Collection[str] = NOMES_COM_VIRGULA_PADRAO
    idioma_uslt: str = "por"
    preservar_desconhecidas: bool = True
    remover_chaves: Collection[str] = frozenset()
    aplicar_link_tags: bool = True
    id3_v2_version: int | None = None
    lyrics_word_sync: bool = False
    lyrics_separate_translation: bool = False
    forcar_letra: bool = False
    lyrics_preserve_field_values: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "multi_value_fields", _conjunto_maiusculo(self.multi_value_fields))
        object.__setattr__(
            self,
            "nomes_com_virgula",
            frozenset(str(n).strip() for n in self.nomes_com_virgula if str(n).strip()),
        )
        object.__setattr__(self, "idioma_uslt", uslt_lang(self.idioma_uslt))
        object.__setattr__(self, "remover_chaves", _conjunto_maiusculo(self.remover_chaves))
        object.__setattr__(self, "lyrics_word_sync", bool(self.lyrics_word_sync))
        object.__setattr__(self, "lyrics_separate_translation", bool(self.lyrics_separate_translation))
        object.__setattr__(self, "forcar_letra", bool(self.forcar_letra))
        object.__setattr__(self, "lyrics_preserve_field_values", bool(self.lyrics_preserve_field_values))
        if self.id3_v2_version not in (None, 3, 4):
            raise ValueError(f"id3_v2_version deve ser 3, 4 ou None: {self.id3_v2_version!r}")


@dataclass(frozen=True)
class VocabularioServico:
    """O que é específico de um serviço, descrito por quem chama.

    - ``nome_fonte``: nome legível da fonte (ex.: para montar o COMMENT;
      o núcleo só o carrega, não o grava sozinho).
    - ``chave_id_faixa``/``chave_id_album``/``chave_id_artista``: nomes das
      tags de ID do serviço (ex.: ``"QOBUZTRACKID"`` num programa,
      ``"TIDALTRACKID"`` no outro). São tags comuns para o núcleo: entram
      e saem pelo dicionário; o vocabulário as declara para quem chama
      saber quais chaves são suas (e para testes de preservação cruzada).
    - ``links``: tupla de ``(rótulo no COMMENT, campo Vorbis, descrição
      WXXX)``; as tags de link são derivadas do COMMENT a cada gravação.
      Só os campos do PRÓPRIO vocabulário são gerenciados: campos de link
      de outro serviço são preservados como qualquer chave desconhecida.
    """

    nome_fonte: str = ""
    chave_id_faixa: str | None = None
    chave_id_album: str | None = None
    chave_id_artista: str | None = None
    links: tuple[LinkServico, ...] = field(default_factory=tuple)

    @property
    def chaves_id(self) -> tuple[str, ...]:
        """Chaves de ID declaradas (sem os ``None``), na ordem faixa/álbum/artista."""
        return tuple(
            chave
            for chave in (
                self.chave_id_faixa,
                self.chave_id_album,
                self.chave_id_artista,
            )
            if chave
        )

    @property
    def campos_link(self) -> tuple[str, ...]:
        """Campos Vorbis das tags de link deste vocabulário."""
        return tuple(campo for _, campo, _ in self.links)
