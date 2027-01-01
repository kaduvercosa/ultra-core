# ==============================================================================
# provedores_letra.py
# ------------------------------------------------------------------------------
# Nomes das fontes de letra e a leitura de `--provedor` / `lyrics_providers`.
# Só biblioteca padrão de propósito: o parser de comandos (`commands.py`) usa
# isto para validar a opção sem carregar rede, tags nem capas.
#
# ONDE PROCURAR quando precisar mexer em algo:
#   - fonte nova de letra: some o nome em PROVEDORES_DE_LETRA/PROVEDORES_ROTULOS
#     (na ordem da cascata de `LyricsEngine.PROVIDERS`) e crie o `_provider_<nome>`;
#   - apelido ou erro de digitação aceito: _APELIDOS_PROVEDOR;
#   - como o motor aplica a escolha: `LyricsEngine._provedores_ativos`.
# ==============================================================================

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# # Fontes de letra que a busca pode usar, na ordem da cascata
# # (`LyricsEngine.PROVIDERS`). Escolher só algumas não muda essa ordem.
PROVEDORES_DE_LETRA: tuple[str, ...] = (
    "qobuz",
    "lrcred",
    "betterlyrics",
    "binilyrics",
    "musixmatch",
    "unison",
    "lyricsplus",
    "simpmusic",
    "lrclib",
    "kugou",
    "megalobiz",
)
# Ordem compartilhada dos três programas: a fonte NATIVA da
# plataforma vem primeiro (qobuz no qobuz-dl-ultra; a nativa do
# tidal/deezer entra pelo mesmo slot, injetada pelo programa), e as
# externas seguem sempre nesta ordem, sem programa reordenar.
# PROVEDORES_DE_LETRA acima é a instância com a nativa "qobuz" e
# continua igual por compatibilidade (config/CLI já publicados).
PROVEDORES_EXTERNOS_DE_LETRA: tuple[str, ...] = PROVEDORES_DE_LETRA[1:]
ORDEM_PROVEDORES_LETRA: tuple[str, ...] = ("nativa", *PROVEDORES_EXTERNOS_DE_LETRA)


def ordem_provedores_de_letra(nativa: str = "qobuz") -> tuple[str, ...]:
    """Ordem da cascata com a nativa do programa no primeiro slot.

    ``nativa`` é o nome da fonte da plataforma (``qobuz``/``tidal``/
    ``deezer``...); nome vazio ou igual a uma externa é erro, para
    nenhum programa duplicar/reordenar a cascata sem perceber.
    """
    nome = str(nativa or "").strip().lower()
    if not nome or nome in PROVEDORES_EXTERNOS_DE_LETRA:
        raise ValueError(f"provedor nativo inválido: {nativa!r}")
    return (nome, *PROVEDORES_EXTERNOS_DE_LETRA)


PROVEDORES_ROTULOS: dict[str, str] = {
    "qobuz": "Qobuz",
    "lrcred": "LrcRed",
    "betterlyrics": "BetterLyrics",
    "binilyrics": "BiniLyrics",
    "lyricsplus": "LyricsPlus",
    "simpmusic": "SimpMusic",
    "musixmatch": "Musixmatch",
    "lrclib": "LRCLIB",
    "unison": "Unison",
    "kugou": "KuGou",
    "megalobiz": "Megalobiz",
}
# # Grafias aceitas além do nome certo (inclui erros comuns de digitação).
_APELIDOS_PROVEDOR = {
    "musicmatch": "musixmatch",
    "musix": "musixmatch",
    "mxm": "musixmatch",
    "bini": "binilyrics",
    "binylyrics": "binilyrics",
    "binilyric": "binilyrics",
    "lrc": "lrclib",
    "lrc.red": "lrcred",
    "lrc-red": "lrcred",
    "lrc_red": "lrcred",
    "better-lyrics": "betterlyrics",
    "lyrics-plus": "lyricsplus",
    "simp-music": "simpmusic",
    "ku-gou": "kugou",
}


def normalizar_provedores_de_letra(valor: Any) -> tuple[str, ...]:
    """Converte "musixmatch,lrclib" (ou uma lista) na tupla de nomes certos.

    A saída segue a ordem da cascata e não repete nome. Vazio, "todos" ou "all"
    devolvem () = todas as fontes. Nome desconhecido levanta ValueError com a
    lista dos válidos (mensagem pronta para o usuário).
    """
    if valor is None:
        return ()
    if isinstance(valor, str):
        pedacos: list[str] = [valor]
    else:
        pedacos = [str(p) for p in valor]
    escolhidos: set[str] = set()
    for pedaco in pedacos:
        for nome in pedaco.replace(";", ",").replace(" ", ",").split(","):
            nome = nome.strip().lower()
            if not nome:
                continue
            if nome in ("todos", "todas", "all"):
                return ()
            nome = _APELIDOS_PROVEDOR.get(nome, nome)
            if nome not in PROVEDORES_DE_LETRA:
                raise ValueError(
                    f"provedor de letra desconhecido: '{nome}' (valores: {', '.join(PROVEDORES_DE_LETRA)})"
                )
            escolhidos.add(nome)
    return tuple(n for n in PROVEDORES_DE_LETRA if n in escolhidos)


FORMATOS_LETRA = ("lrc", "ttml", "ambos")
LOCAIS_LETRA = ("embutida", "arquivo", "ambos")


def normalizar_formato_letra(valor: object) -> str:
    texto = str(valor or "lrc").strip().lower()
    if texto not in FORMATOS_LETRA:
        raise ValueError(f"lyrics_format inválido: {valor!r} (valores: lrc, ttml, ambos)")
    return texto


def normalizar_local_letra(valor: object) -> str:
    texto = str(valor or "embutida").strip().lower()
    if texto not in LOCAIS_LETRA:
        raise ValueError(f"lyrics_location inválido: {valor!r} (valores: embutida, arquivo, ambos)")
    return texto


@dataclass(frozen=True)
class DestinosLetra:
    """Matriz formato x local resolvida (quatro destinos independentes).

    ``traducao_separada`` é a representação ``lyrics_separate_translation``:
    ``False`` (padrão, juntas) original+tradução intercalados em
    ``LYRICS`` com timestamps iguais, sem campo; ``True`` (separadas)
    original só em ``LYRICS`` e tradução só em ``LYRICS-<LANG>``, sem
    duplicar, só com LRC embutida na matriz.
    """

    formato: str = "lrc"
    local: str = "embutida"
    traducao_separada: bool = False

    @property
    def lrc_embutida(self) -> bool:
        return self.formato in ("lrc", "ambos") and self.local in ("embutida", "ambos")

    @property
    def lrc_arquivo(self) -> bool:
        return self.formato in ("lrc", "ambos") and self.local in ("arquivo", "ambos")

    @property
    def ttml_embutida(self) -> bool:
        return self.formato in ("ttml", "ambos") and self.local in ("embutida", "ambos")

    @property
    def ttml_arquivo(self) -> bool:
        return self.formato in ("ttml", "ambos") and self.local in ("arquivo", "ambos")

    @property
    def campo_traducao_embutido(self) -> bool:
        """Campo da tradução só nas separadas com LRC embutida."""
        return bool(self.traducao_separada and self.lrc_embutida)

    @property
    def algum(self) -> bool:
        return self.lrc_embutida or self.lrc_arquivo or self.ttml_embutida or self.ttml_arquivo


def destinos_letra(
    formato: object = None,
    local: object = None,
    *,
    lyrics_ttml_legado: bool = False,
    lyrics_separate_translation: bool = False,
) -> DestinosLetra:
    """Resolve formato/local; legado ``lyrics_ttml=true`` vira ambos/ambos.

    ``lyrics_separate_translation`` (padrão ``False`` juntas; ``True``
    separadas) não muda formato/local nem cria destino novo fora da
    matriz: separadas só se representam com LRC embutida.
    """
    if lyrics_ttml_legado:
        formato = "ambos" if formato is None else formato
        local = "ambos" if local is None else local
    return DestinosLetra(
        formato=normalizar_formato_letra(formato),
        local=normalizar_local_letra(local),
        traducao_separada=bool(lyrics_separate_translation),
    )


@dataclass(frozen=True)
class OpcoesLetra:
    """Contrato de opções da pilha de letras (duck-typed).

    É tudo que `LyricsEngine` e `ExtraLyricsProviders` leem de um objeto de
    configurações: qualquer objeto com estes atributos serve (o
    `QobuzDLSettings` do qobuz-dl-ultra já os tem, com os mesmos padrões;
    atributo ausente cai no padrão via `getattr`).
    Quem chama resolve config.ini/CLI e entrega as opções prontas; a pilha
    de letras não lê arquivo de configuração. Este é o contrato que o
    futuro pacote `ultra-core` vai expor para os dois programas.
    """

    # Fontes permitidas, na ordem da cascata; () = todas.
    lyrics_providers: tuple[str, ...] = ()
    # Gravar sincronização por palavra quando a fonte a oferece.
    lyrics_word_sync: bool = False
    # Só letra sincronizada, em qualquer hipótese: plana/TTML sem
    # tempos é descartada e nunca apaga a existente sem substituto
    # sincronizado. False antigo é aceito por compatibilidade e
    # normalizado para True em __post_init__ -- não reabre a plana
    # (nem a nativa do programa).
    # kw_only: não desloca os argumentos posicionais já publicados
    # (o terceiro continua sendo lyrics_translation_lang).
    only_synced_lyrics: bool = field(default=True, kw_only=True)
    # Idioma da tradução pedida ("pt-BR", "en"...); "" explícito = sem
    # tradução. Ausente (default daqui/config) = pt-BR.
    lyrics_translation_lang: str = "pt-BR"
    # Tradução automática opt-in (padrão desligado): sem tradução humana de
    # nenhuma fonte, traduzir a melhor letra pelo Google Tradutor web não
    # oficial, enviando as linhas da letra ao Google. Ver
    # ultra_core.letras.traducao_automatica.
    lyrics_auto_translation: bool = False
    # Formato e local independentes; padrão aprovado lrc + embutida.
    # TTML embutido vai no campo LYRICS_TTML; arquivo é sidecar.
    # lyrics_word_sync é independente dos dois.
    lyrics_format: str = "lrc"
    lyrics_location: str = "embutida"
    # Legada: True migra para formato=ambos/local=ambos quando os dois
    # estão no padrão (superset do sidecar antigo, sem apagar nada).
    lyrics_ttml: bool = False
    # Representação da tradução: False (padrão, juntas) intercalada
    # em LYRICS com timestamps iguais; True (separadas) original em
    # LYRICS e tradução em LYRICS-<LANG>, sem duplicar.
    # kw_only para não deslocar posicionais já publicados.
    lyrics_separate_translation: bool = field(default=False, kw_only=True)
    # Diário de erros que aprende (ultra_core.diario_erros): instância
    # pronta, ou caminho/pasta de config do programa onde mora
    # diario_erros.json. Sem nenhum, vale o aprendizado de sessão do
    # motor + a variável ULTRA_DIARIO_ERROS (off desliga). kw_only
    # para não deslocar posicionais já publicados.
    diario_erros: Any = field(default=None, kw_only=True)
    diario_erros_caminho: str | None = field(default=None, kw_only=True)
    diario_erros_pasta_config: Any = field(default=None, kw_only=True)
    diario_erros_env: str = field(default="ULTRA_DIARIO_ERROS", kw_only=True)

    def __post_init__(self) -> None:
        # Regra absoluta: só sincronizada. False legado não reabre.
        object.__setattr__(self, "only_synced_lyrics", True)
        formato = normalizar_formato_letra(self.lyrics_format)
        local = normalizar_local_letra(self.lyrics_location)
        if self.lyrics_ttml:
            if formato == "lrc":
                formato = "ambos"
            if local == "embutida":
                local = "ambos"
        object.__setattr__(self, "lyrics_format", formato)
        object.__setattr__(self, "lyrics_location", local)

    @property
    def destinos(self) -> DestinosLetra:
        return DestinosLetra(
            formato=self.lyrics_format,
            local=self.lyrics_location,
            traducao_separada=bool(self.lyrics_separate_translation),
        )
