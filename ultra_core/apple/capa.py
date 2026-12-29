# Capa em alta resolução via Apple/iTunes: normalização de títulos/artistas,
# comparação de edições e a busca em si (``get_apple_hq_cover``).
#
# Extraído do ``apple_cover.py`` do qobuz-dl-ultra para o núcleo: os dois
# programas buscam a capa com as MESMAS regras e a mesma prova de identidade
# por UPC/ISRC; o que é do serviço (nome nas mensagens, variáveis de
# ambiente, pasta do diário) entra pelo ``VocabularioApple``. Os shims de
# cada programa reexportam estes nomes com o vocabulário deles.

# ------------------------------------------------------------------------
# Capa em alta resolucao via Apple/iTunes.
#
# O serviço normalmente entrega a capa menor que a da Apple (Qobuz até
# 600x600/"org"; Tidal até 1280x1280). A API de busca do iTunes frequentemente tem a
# mesma capa em ate 10000x10000 -- esta funcao tenta achar essa versao e
# so' a devolve se, por similaridade de texto, tiver uma confianca alta
# de que e' realmente a MESMA capa (mesmo artista/album/faixa), pra nunca
# arriscar colar a capa errada num album.
# ------------------------------------------------------------------------

import asyncio
import contextlib
import difflib
import functools
import re
import time
import unicodedata
import weakref
from collections import OrderedDict
from typing import Any
from typing import Optional as Optional  # reexport p/ shims dos programas

from ultra_core.apple import links as apple_links
from ultra_core.apple.vocabulario import VocabularioApple, vocabulario_de
from ultra_core.demora import vigiar_async
from ultra_core.diario_erros import DiarioErros, chave_segura, diario_compartilhado
from ultra_core.executores import rodar
from ultra_core.http_cliente import make_async_client
from ultra_core.http_streaming import get_json_limitado
from ultra_core.pipeline import PRAZO_BUSCA_CAPA_APPLE_S

# --- Reuso da busca inteira -------------------------------------------------
# Faixas paralelas do mesmo álbum (ou o mesmo pedido repetido numa
# playlist) faziam a MESMA busca na Apple várias vezes. Pedidos
# idênticos agora dividem uma busca só enquanto ela está em voo e o
# resultado fica em cache limitado: positivo por horas (a URL da arte
# não muda), negativo definitivo por minutos. Negativo com erro de
# rede NÃO é cacheado -- foi a rede, não a Apple dizendo "não tem".
# O escopo é a sessão injetada (ou a fábrica de cliente): sessões
# diferentes não dividem resultado, então fake de teste/proxy de um
# programa nunca vaza para outro. Com ``trace`` não há reuso: o
# diagnóstico quer ver cada requisição de verdade.
_CACHE_PEDIDOS_MAX = 256
_CACHE_POSITIVO_TTL_S = 6 * 60 * 60.0
_CACHE_NEGATIVO_TTL_S = 15 * 60.0
# chave -> (expira_em, resultado, links, weakref do escopo)
_cache_pedidos: OrderedDict = OrderedDict()
_pedidos_em_voo: dict = {}
# Teto do JSON da Apple (lookup de 200 faixas fica bem abaixo disso):
# acima, a leitura em streaming aborta antes do corpo inteiro.
_JSON_BYTES_MAX = 16 * 1024 * 1024
# Negativo de requisição solta (JSON/HEAD) na mesma sessão: curto,
# porque HTTP 429/500 costuma passar; positivo vale a sessão.
_REQUISICAO_NEGATIVO_TTL_S = 60.0
_JSON_CACHE_MAX = 512
_ARTWORK_CACHE_MAX = 512


def limpar_cache_capa() -> None:
    """Esvazia o cache de pedidos da capa Apple (testes; troca de sessão)."""
    _cache_pedidos.clear()


class _EstadoCliente:
    """Caches por sessão: JSON e HEAD da arte, limitados e com dedup.

    Antes o JSON ficava num dict sem limite no cliente e só algumas
    consultas passavam por ele; o HEAD da arte repetia a cada faixa.
    Agora tudo que é requisição repetível passa por aqui: uma em voo
    por chave, resultado positivo reaproveitado na sessão e negativo
    HTTP por pouco tempo, com LRU aparando o tamanho.
    """

    def __init__(self) -> None:
        self.json_cache: OrderedDict = OrderedDict()
        self.json_em_voo: dict = {}
        self.artwork_cache: OrderedDict = OrderedDict()
        self.artwork_em_voo: dict = {}
        # Quantos chamadores aguardam cada tarefa compartilhada: o
        # último a cancelar (prazo vencido) cancela a requisição,
        # em vez de ela seguir sem consumidor tentando resoluções.
        self.json_esperando: dict = {}
        self.artwork_esperando: dict = {}


def _estado_do_cliente(client: Any, local: _EstadoCliente) -> _EstadoCliente:
    estado = getattr(client, "_ultra_apple_estado", None)
    if isinstance(estado, _EstadoCliente):
        return estado
    estado = _EstadoCliente()
    with contextlib.suppress(Exception):
        client._ultra_apple_estado = estado
        return estado
    # Cliente sem atributo gravável: vale o estado local desta busca
    # (dedup dentro dela, sem reuso entre buscas).
    return local


async def _aguardar_compartilhada(tarefa: Any, esperando: dict, chave: Any) -> Any:
    esperando[chave] = esperando.get(chave, 0) + 1
    try:
        return await asyncio.shield(tarefa)
    except asyncio.CancelledError:
        if esperando.get(chave, 0) <= 1 and not tarefa.done():
            tarefa.cancel()
        raise
    finally:
        restantes = esperando.get(chave, 1) - 1
        if restantes > 0:
            esperando[chave] = restantes
        else:
            esperando.pop(chave, None)


def _consumir_excecao(tarefa: Any) -> None:
    """Marca a exceção da tarefa compartilhada como vista.

    Se todos os chamadores cancelarem, a tarefa termina sozinha; sem
    isto o asyncio loga "exception was never retrieved". Quem ainda
    estiver aguardando continua recebendo a exceção normalmente.
    """
    if not tarefa.cancelled():
        tarefa.exception()


_TRANSLITERACAO: dict[str, str | int | None] = {
    "ø": "o",
    "Ø": "O",
    "æ": "ae",
    "Æ": "AE",
    "œ": "oe",
    "Œ": "OE",
    "ß": "ss",
    "đ": "d",
    "Đ": "D",
    "ł": "l",
    "Ł": "L",
}

_TRANSLITERACAO_TABELA = str.maketrans(_TRANSLITERACAO)


@functools.lru_cache(maxsize=8192)
def extrair_essencia(texto: str) -> str:
    """Extract the essence of a text for fuzzy matching."""
    if not texto:
        return ""

    texto = texto.translate(_TRANSLITERACAO_TABELA)
    texto = unicodedata.normalize("NFKD", texto).encode("ASCII", "ignore").decode("utf-8").lower()
    texto = re.sub(r"\s+[-\u2013\u2014]\s+(?:single|ep)\s*$", "", texto)
    texto = re.sub(r"[\(\[].*?[\)\]]", "", texto)
    texto = re.sub(r"[^\w\s]", " ", texto)
    return " ".join(texto.split())


@functools.lru_cache(maxsize=8192)
def extrair_essencia_album(texto: str) -> str:
    """Essência do nome do ÁLBUM: sufixo de edição com hífen fora.

    "Rare - Deluxe Edition" e "Rare (Deluxe)" são a mesma edição: a
    essência é só o nome-base, senão a similaridade do álbum vetava
    a edição certa antes de qualquer prova. Só p/ álbum -- na faixa,
    "Intro - Bonus" x "Intro Bonus" é o mesmo título e remover o
    sufixo derrubava a similaridade da essência (devin PR #98).
    """
    # "- EP"/"- Single" explícitos saem antes de o hífen cair:
    # "Glow - EP" x "Glow" derrubava a similaridade de título curto
    # (0,73 < 0,80) e descartava o EP certo (devin PR #98).
    sem_tipo = re.sub(
        r"\s+[-\u2013\u2014]\s+(?:single|ep)\s*$", "", (texto or "").strip(), flags=re.IGNORECASE
    )
    base = extrair_titulo_completo(sem_tipo)
    limpo = re.sub(
        r"\s+\(?(?:(?:\d+(?:st|nd|rd|th)\s+)?(?:super\s+)?"
        r"(?:deluxe|expanded|expandida|platinum|collectors?|anniversary|"
        r"aniversario|tour|special|complete|ultimate|remaster(?:ed)?|bonus)"
        r"(?:\s+(?:edition|version|edicao|versao))?"
        r"|(?:edicao|versao)\s+(?:deluxe|expandida))\)?\s*$",
        "",
        base,
    )
    return extrair_essencia(limpo or base)


@functools.lru_cache(maxsize=8192)
def extrair_titulo_completo(texto: str) -> str:
    """Extract full title including version/parenthetical info."""
    if not texto:
        return ""

    texto = texto.translate(_TRANSLITERACAO_TABELA)
    texto = unicodedata.normalize("NFKD", texto).encode("ASCII", "ignore").decode("utf-8").lower()

    texto = texto.replace("&", " and ")
    texto = texto.replace("'", "").replace("\u2019", "").replace("\u2018", "")
    texto = re.sub(
        r"\s*[-\u2013\u2014]\s*(ao vivo|en vivo|en directo|live)\b",
        r" (\1)",
        texto,
        flags=re.IGNORECASE,
    )
    texto = re.sub(
        r"\b(\d{4})\s+remaster(?:ed)?\b",
        r"remastered \1",
        texto,
        flags=re.IGNORECASE,
    )
    texto = re.sub(r"\bpt\.(?=\s|$)", "part", texto)
    texto = re.sub(r"\bvol\.(?=\s|$)", "volume", texto)
    texto = re.sub(r"\bno\.(?=\s|$)", "number", texto)

    texto = texto.replace("[", "(").replace("]", ")")
    texto = re.sub(
        "[(][ ]*(?:featuring|feat|ft|with|com)[^)]*[)]",
        " ",
        texto,
    )
    texto = re.sub(r"[^\w\s\\(\\)]", " ", texto)
    texto = re.sub(r"\s+", " ", texto).strip()

    return re.sub(r"[-\s]*single\s*$", "", texto).strip()


_EDICOES_ALBUM = {
    "deluxe": re.compile(r"\bdeluxe\b"),
    "super": re.compile(r"\bsuper\b"),
    "expanded": re.compile(r"\b(?:expanded|expandida)\b"),
    "platinum": re.compile(r"\bplatinum\b"),
    "collector": re.compile(r"\bcollectors?\b"),
    "anniversary": re.compile(r"\b(?:anniversary|aniversario)\b"),
    "tour": re.compile(r"\btour\b"),
    "special": re.compile(r"\bspecial\b"),
    "complete": re.compile(r"\bcomplete\b"),
    "ultimate": re.compile(r"\bultimate\b"),
    "remaster": re.compile(r"\bremaster(?:ed)?\b"),
    "bonus": re.compile(r"\bbonus\b"),
}
_PALAVRAS_NEUTRAS_ALBUM = re.compile(r"\b(?:explicit|explicito|clean|edited|censored)\b")


@functools.lru_cache(maxsize=8192)
def edicao_album(texto: str) -> frozenset:
    """Palavras de edição do ÁLBUM (deluxe, expanded, anniversary...)."""
    base = extrair_titulo_completo(texto)
    return frozenset(nome for nome, rx in _EDICOES_ALBUM.items() if rx.search(base))


# A mesma edição escrita de jeitos diferentes: "(Deluxe Edition)",
# "(Deluxe Version)", "[Deluxe]" (colchete já vira parêntese) e o sufixo
# com traço "- Deluxe Edition" são o mesmo "(deluxe)" da Apple. Sem
# canonizar, "album x (deluxe edition)" x "album x (deluxe)" dava 0.80
# de similaridade e a edição certa caía no limiar do título completo.
_EDICAO_COM_TRACO = re.compile(
    # O traço já caiu em extrair_titulo_completo: sobra a frase de
    # edição solta no fim ("album x deluxe edition").
    r"\s+((?:super\s+)?(?:deluxe|expanded|expandida|platinum|"
    r"collectors?|anniversary|aniversario|tour|special|complete|ultimate|"
    r"remaster(?:ed)?|bonus)"
    r"\s+(?:edition|version|edicao|versao)"
    r"|(?:edicao|versao)\s+(?:deluxe|expandida))\s*$"
)
_PALAVRA_EDICAO_FINAL = re.compile(
    r"(\((?:\d+(?:st|nd|rd|th)\s+)?(?:super\s+)?(?:deluxe|expanded|expandida|platinum|collectors?|"
    r"anniversary|aniversario|tour|special|complete|ultimate|"
    r"remaster(?:ed)?|bonus))"
    r"\s+(?:edition|version|edicao|versao)\s*(?=\))"
)


@functools.lru_cache(maxsize=8192)
def titulo_album_comparavel(texto: str) -> str:
    """Título de álbum para comparar por similaridade: sem Explicit/Clean e
    sem parênteses repetidos ("Rare (Deluxe - Explicit) (Deluxe)" vira
    "rare (deluxe)"). A edição em si é conferida em edicao_album()."""
    # Sufixo de tipo explícito "- EP" sai antes de o hífen cair;
    # "EP" solto faz parte do nome ("Sessions EP" é outro lançamento
    # que "Sessions") e fica no título completo (devin PR #98).
    sem_tipo = re.sub(r"\s+[-\u2013\u2014]\s+ep\s*$", "", (texto or "").strip(), flags=re.IGNORECASE)
    t = _PALAVRAS_NEUTRAS_ALBUM.sub(" ", extrair_titulo_completo(sem_tipo))
    t = _EDICAO_COM_TRACO.sub(
        lambda m: f" ({re.sub(r'^(?:edicao|versao) | (?:edition|version|edicao|versao)$', '', m.group(1))})",
        t,
    )
    # "(deluxe edition)"/"(expanded version)"/"(tour edition)" -> só a
    # palavra da edição; "(version)" sozinho já some logo abaixo.
    t = _PALAVRA_EDICAO_FINAL.sub(r"\1", t)
    t = re.sub(r"\(\s*(?:edicao|versao)\s+(deluxe|expandida)\s*\)", r"(\1)", t)
    t = re.sub(
        r"\(\s*(?:version|versao|versão)\s*\)",
        " ",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"\(\s+", "(", t)
    t = re.sub(r"\s+\)", ")", t)
    t = re.sub(r"\(\s*\)", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    for _ in range(3):
        novo = re.sub(r"(\([^()]*\))(?:\s*\1)+", r"\1", t)
        if novo == t:
            break
        t = novo
    return t


def album_titulo_completo(album: dict) -> str:
    """Título do álbum JUNTO com a versão ("Rare" + "Deluxe" -> "Rare (Deluxe)").

    O serviço guarda título e versão em campos separados. Sem a versão, a busca
    da capa na Apple procurava "Rare" e voltava a capa da edição padrão.
    """
    album = album or {}
    titulo = (album.get("title") or "").strip()
    versao = (album.get("version") or "").strip()
    if versao and versao.casefold() not in titulo.casefold():
        titulo = f"{titulo} ({versao})"
    return titulo


# Sufixos de edicao que NAO mudam a gravacao: so' dizem em qual edicao do
# album a faixa aparece (a Apple escreve "Ressaca (Bonus Track)" no Deluxe;
# o serviço guarda so' "Ressaca"). Ficam de fora de proposito: Remaster,
# Radio Edit, Tour Edition etc., que identificam outra versao/edicao.
_SUFIXO_EDICAO_INOFENSIVO = re.compile(
    r"\s*\(\s*(?:"
    r"bonus\s+tracks?|faixa\s+bonus|"
    r"(?:deluxe|expanded)(?:\s+(?:edition|version|edicao|versao))?|"
    r"edicao\s+deluxe|explicit|"
    # Procedencia da faixa, nao outra gravacao: "(From The "X" Soundtrack)".
    r"from\s+[^()]*|"
    # "Single Version"/"Album Version": o serviço escreve, a Apple costuma omitir.
    r"(?:single|album|original)\s+version"
    r")\s*\)"
)

# Parenteses que contem SOMENTE um marcador de versao ("(Ao Vivo)",
# "(Live)", "(Acoustic Version)"). A identidade da versao e' conferida a
# parte, por conjunto de marcadores, e nao pela similaridade de texto.
_PAREN_MARCADOR_VERSAO = re.compile(
    r"\s*\(\s*(?:live|ao vivo|en vivo|en directo|acoustic|acustico|acustica|"
    r"unplugged|demo|remix|instrumental|extended)"
    r"(?:\s+(?:version|versao|session|sessao|mix))?\s*\)"
)

# Marcadores que mudam a gravacao (ao vivo, acustica, demo...). Se o pedido
# e o candidato nao tiverem o MESMO conjunto, a capa da Apple e' recusada.
_MARCADORES_VERSAO = {
    "live": re.compile(r"\b(?:live|ao vivo|en vivo|en directo)\b"),
    "acoustic": re.compile(r"\b(?:acoustic|acustico|acustica|unplugged)\b"),
    "demo": re.compile(r"\bdemo\b"),
    "remix": re.compile(r"\b(?:remix|rmx)\b"),
    "instrumental": re.compile(r"\binstrumental\b"),
    "extended": re.compile(r"\bextended\b"),
}


# A Apple identifica singles pelo sufixo do nome do álbum ("Ressaca - Single").
# EPs ("- EP") e álbuns são tratados como "completos": a regra de contagem de
# faixas do serviço e a da Apple divergem justamente entre EP e álbum, mas
# concordam em quem é single (<= 3 faixas).
_APPLE_SINGLE = re.compile(r"\s[-\u2013\u2014]\s*(?:single|sencillo|sencilla)\s*$", re.I)


def apple_release_kind(collection_name: str) -> str:
    """'single' para "X - Single" da Apple; 'full' para o resto (álbum/EP)."""
    return "single" if _APPLE_SINGLE.search(collection_name or "") else "full"


# Lojas extras, consultadas só quando as principais não resolvem: o catálogo
# varia por país, mas a capa do mesmo lançamento é a mesma.
_APPLE_FALLBACK_COUNTRIES = ("gb", "ca", "au", "de", "fr", "es", "mx", "jp")


@functools.lru_cache(maxsize=8192)
def termo_de_busca(texto: str | None) -> str:
    """Texto sem parênteses/colchetes e sem aspas, para usar como termo.
    ...
    """
    limpo = texto or ""
    while True:
        novo = re.sub(r"\s*[\(\[][^\(\)\[\]]*[\)\]]", " ", limpo)
        if novo == limpo:
            break
        limpo = novo
    limpo = limpo.replace('"', " ").replace("\u201c", " ").replace("\u201d", " ")
    return " ".join(limpo.split())


@functools.lru_cache(maxsize=8192)
def extrair_titulo_comparavel(texto: str) -> str:
    # Titulo completo SEM os sufixos que nao mudam a gravacao (Bonus Track,
    # Deluxe...) e sem parenteses que sao so' marcador de versao (Ao Vivo,
    # Live...). Os marcadores sao comparados em marcadores_versao().
    """Full title minus harmless edition suffixes and pure version markers."""
    base = extrair_titulo_completo(texto)
    limpo = base
    for _ in range(4):
        novo = _SUFIXO_EDICAO_INOFENSIVO.sub(" ", limpo)
        novo = _PAREN_MARCADOR_VERSAO.sub(" ", novo)
        novo = re.sub(r"\s+", " ", novo).strip()
        if novo == limpo:
            break
        limpo = novo
    limpo = re.sub(r"\s+bonus\s+tracks?\s*$", "", limpo)
    limpo = re.sub(r"\s+", " ", limpo).strip()
    return limpo or base


_ROMANOS = {
    "i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5,
    "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10,
}  # fmt: skip
_NUMEROS_POR_EXTENSO = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "um": 1, "dois": 2,
    "tres": 3, "quatro": 4, "cinco": 5,
}  # fmt: skip
_NUMERO_DE_SERIE = re.compile(
    r"\b(?:part|parte|volume|act|ato|chapter|capitulo|book|episode)\s+"
    r"([ivx]{1,4}|one|two|three|four|five|six|seven|eight|nine|ten|um|dois|"
    r"tres|quatro|cinco)\b"
)


@functools.lru_cache(maxsize=8192)
def numeros_do_titulo(texto: str) -> tuple:
    """Números do título comparável, ordenados: "Part 1" -> ("1",), "Part II" -> ("2",).

    A similaridade de texto quase não enxerga um número ("Interlude 1" x
    "Interlude 2" dá 0.95), mas ele troca a faixa/álbum. Inclui algarismos,
    romanos e por extenso depois de Part/Vol./Act e o ano do remaster.
    """
    base = extrair_titulo_comparavel(texto)
    achados = [str(int(n)) for n in re.findall(r"\d+", base)]
    for palavra in _NUMERO_DE_SERIE.findall(base):
        valor = _ROMANOS.get(palavra) or _NUMEROS_POR_EXTENSO.get(palavra)
        if valor:
            achados.append(str(valor))
    return tuple(sorted(achados))


def _resumo_faixa(titulo: str, album: str) -> tuple:
    """(marcadores, números, título comparável, título cru dobrado).

    Tudo que a equivalência de duas faixas precisa, normalizado uma
    vez por título: comparar tracklists renormalizava pedido e
    candidata (e os álbuns) a cada par -- O(N*M) normalizações para
    N pedidos x M candidatas.
    """
    return (
        marcadores_versao(titulo) | marcadores_versao(album),
        numeros_do_titulo(titulo),
        extrair_titulo_comparavel(titulo),
        (titulo or "").strip().casefold(),
    )


def _resumos_equivalentes(pedido: tuple, candidata: tuple, minimo: float) -> bool:
    if pedido[0] != candidata[0] or pedido[1] != candidata[1]:
        return False
    a, b = pedido[2], candidata[2]
    if not a and not b:  # títulos só de pontuação, como ":("
        return pedido[3] == candidata[3]
    comparador = difflib.SequenceMatcher(None, a, b)
    # quick_ratio/real_quick_ratio são tetos do ratio: abaixo do
    # mínimo, o ratio cheio também estaria -- pula o cálculo caro
    # sem mudar o veredito.
    if comparador.real_quick_ratio() < minimo or comparador.quick_ratio() < minimo:
        return False
    return comparador.ratio() >= minimo


def faixas_equivalentes(
    pedido: str,
    candidata: str,
    album_pedido: str = "",
    album_candidata: str = "",
    minimo: float = 0.85,
) -> bool:
    """Duas faixas são a mesma gravação? (título comparável + mesma versão)."""
    return _resumos_equivalentes(
        _resumo_faixa(pedido, album_pedido),
        _resumo_faixa(candidata, album_candidata),
        minimo,
    )


def contar_faixas_em_comum(titulos_pedidos, titulos_candidatos, album_pedido="", album_candidata="") -> int:
    """Quantas faixas pedidas existem na lista candidata (uma a uma, sem repetir).

    Mesma ordem gulosa de sempre (primeira candidata equivalente é
    consumida); o que muda é cada título ser normalizado uma vez só,
    não a cada par comparado.
    """
    livres = [_resumo_faixa(candidata, album_candidata) for candidata in titulos_candidatos]
    achadas = 0
    for titulo in titulos_pedidos:
        pedido = _resumo_faixa(titulo, album_pedido)
        for i, candidata in enumerate(livres):
            if _resumos_equivalentes(pedido, candidata, 0.85):
                achadas += 1
                del livres[i]
                break
    return achadas


@functools.lru_cache(maxsize=8192)
def marcadores_versao(texto: str) -> frozenset:
    """Version markers (live, acoustic, demo, remix, instrumental) in a title."""
    base = extrair_titulo_completo(texto)
    return frozenset(nome for nome, rx in _MARCADORES_VERSAO.items() if rx.search(base))


# Separadores que a Apple usa para listar varios artistas no mesmo campo
# (ex.: "Cardi B & Bruno Mars", "J Balvin, Dua Lipa, Bad Bunny & Tainy").
_SEPARADORES_ARTISTAS = re.compile(
    r"\s*(?:,|;|&|\+|/|\band\b|\be\b|\by\b|\bx\b|\bfeat\.?|\bft\.?"
    r"|\bfeaturing\b|\bwith\b|\bcom\b)\s*",
    re.IGNORECASE,
)


def _partes_artista(texto: str) -> set:
    # Devolve o artista inteiro + cada artista individual (normalizados).
    partes = {extrair_essencia(texto)}
    for parte in _SEPARADORES_ARTISTAS.split(texto or ""):
        partes.add(extrair_essencia(parte))
    partes.discard("")
    return partes


@functools.lru_cache(maxsize=8192)
def score_artista(pedido: str, candidato: str) -> float:
    # O serviço costuma guardar so' o artista principal ("Cardi B") enquanto a
    # Apple lista todos ("Cardi B & Bruno Mars"). Comparar as strings inteiras
    # derrubava o score (0.56) e rejeitava a musica certa. Aqui comparamos
    # cada artista individual dos dois lados e ficamos com o melhor par.
    """Best similarity between any artist of the request and of the candidate."""
    if not extrair_essencia(pedido):
        return 1.0
    melhor = 0.0
    for q in _partes_artista(pedido):
        for c in _partes_artista(candidato):
            melhor = max(
                melhor,
                difflib.SequenceMatcher(None, q, c).ratio(),
                difflib.SequenceMatcher(
                    None,
                    q.replace(" ", ""),
                    c.replace(" ", ""),
                ).ratio(),
            )
    return melhor


def _titulos_audio(resultados: Any) -> list[str]:
    """Títulos das faixas de ÁUDIO de um lookup da Apple.

    Álbum com clipes lista os vídeos junto (``kind="music-video"``) e
    eles entram no ``trackCount``: comparar a lista do serviço (só
    áudio) com vídeos dentro vetava a edição certa. Sem ``kind``
    (resposta antiga/dublê), o item com ``trackName`` conta como áudio.
    """
    return [
        str(item.get("trackName"))
        for item in (resultados or [])
        if isinstance(item, dict)
        and item.get("trackName")
        and str(item.get("kind") or "song") != "music-video"
    ]


def _contagem_audio_pedida(
    total_lista: int,
    album_track_count: int | None,
    album_video_count: int | None,
    comuns: int | None = None,
) -> int:
    """Quantos títulos de ÁUDIO a lista do pedido representa.

    `album_video_count` conta os clipes do total do álbum, mas a
    lista (`album_tracks`) pode vir mista (áudio+clipes, qobuz/deezer)
    ou já só de áudio (tidal filtra os vídeos da lista e passa o
    total com vídeos à parte). Descontar os clipes de uma lista já
    filtrada zerava o esperado e recusava o UPC certo (devin
    PR #98): o total informado distingue os dois formatos e, sem
    ele, os títulos em comum com a Apple decidem.
    """
    videos = int(album_video_count or 0)
    if not videos or total_lista <= 0:
        return total_lista
    if album_track_count:
        audio_total = int(album_track_count) - videos
        if total_lista == audio_total:
            return total_lista  # lista já só de áudio
        if total_lista == int(album_track_count):
            return max(0, audio_total)  # lista mista
    candidatos = [total_lista, max(0, total_lista - videos)]
    candidatos = [c for c in dict.fromkeys(candidatos) if c > 0] or [total_lista]
    if comuns is not None:
        return min(candidatos, key=lambda c: abs(c - comuns))
    return candidatos[-1]


def faixas_mesma_lista(pedidas: int, em_comum: int, na_apple: int) -> bool:
    """True se a lista de faixas da Apple é a MESMA do serviço (com tolerância de
    1 faixa por diferença de título). Deluxe x padrão tem faixas a mais, então
    "metade das faixas conferem" não basta: 12 de 16 faixas já é outra edição."""
    if pedidas <= 0:
        return False
    tol = 0 if pedidas <= 3 else (1 if pedidas <= 15 else pedidas // 15)
    return em_comum >= pedidas - tol and abs(na_apple - pedidas) <= tol


async def _buscar_apple_hq_cover(
    session=None,
    upc: str | None = None,
    isrc: str | None = None,
    artist: str | None = None,
    album: str | None = None,
    track_title: str | None = None,
    trace: list | None = None,
    release_kind: str | None = None,
    deep_album_search: bool = False,
    album_tracks: list | None = None,
    countries: tuple | None = None,
    fallback_countries: bool = False,
    strict_edition: bool = False,
    duration: float | None = None,
    track_number: int | None = None,
    disc_number: int | None = None,
    album_track_count: int | None = None,
    album_video_count: int | None = None,
    reference_cover_url: str | None = None,
    prova_identidade: bool | None = None,
    vocabulario: VocabularioApple | None = None,
    fabrica_cliente=None,
    quer_links: bool = False,
    prazo_s: float | None = None,
    diario: DiarioErros | None = None,
    fallback_capa: str = "",
) -> tuple[tuple[str | None, str | None, str | None], dict | None, bool]:
    """Busca uma capa Apple e devolve URL, fonte e motivo se não encontrar.

    trace: lista opcional que recebe TUDO o que foi consultado e decidido
    (requisições com todos os resultados, candidatos aceitos e rejeitados).
    É o que `tools/apple_cover_check.py --all` imprime.

    release_kind: "single" ou "full" (álbum/EP), vindo do serviço. Quando
    informado, um single só casa com "X - Single" da Apple e um álbum/EP
    nunca recebe a capa de um single (as artes costumam ser diferentes).
    deep_album_search: na busca por ÁLBUM (sem faixa), também procura nas
    demais fontes de álbuns (só o álbum, só o artista, catálogo do artista).
    album_tracks: títulos das faixas do álbum no serviço. Na busca por ÁLBUM, a
    versão certa é confirmada pela LISTA DE FAIXAS (cada álbum candidato da
    Apple tem as faixas listadas e comparadas): é assim que se distingue o
    single do álbum, o Deluxe do padrão e a versão estendida da normal.
    countries: lojas consultadas (padrão: br e us).
    fallback_countries: se as lojas principais não resolverem, tenta também
    gb, ca, au, de, fr, es, mx e jp.
    strict_edition: a edição (Deluxe, Expanded, Remaster...) tem que ser a
    MESMA nos dois sentidos, sem presumir nada: pedido sem edição só aceita
    candidato sem edição, e Deluxe só aceita Deluxe. Explicit/Clean seguem
    neutros. Sem isso, um pedido padrão aceitava a Deluxe quando a faixa só
    aparecia nela. RESERVA: candidato que só diverge na edição, no tipo
    (single x álbum) ou no nº de faixas -- mas confere em artista, título,
    versão, duração e posição -- não é aceito direto nem descartado: fica
    de reserva e só entra no fim, se nenhum candidato da edição certa
    existir E a imagem da Apple for provada a MESMA arte da capa de
    referência (`reference_cover_url`). É o caso do álbum que na Apple só
    existe em Deluxe (ou só padrão) com a mesma capa, e do total que
    diverge por vídeos/edição. Sem referência ou sem imagem verificável,
    a reserva não entra: devolve "não encontrada" (quem chamou mantém a
    capa atual) em vez de arriscar a capa errada.
    album_video_count: quantos itens do total (`album_track_count`) são
    vídeos, não áudio. A Apple conta os vídeos no `trackCount` em alguns
    álbuns e só o áudio em outros; as duas leituras conferem.

    PROVA DE IDENTIDADE (modo estrito, o padrão; ver apple_certeza.py): além do
    texto, o candidato precisa ter os mesmos números e a mesma versão no título
    e não contradizer a duração (`duration`, segundos), a posição
    (`track_number`/`disc_number`) e o nº de faixas (`album_track_count`) da
    serviço. Quando `duration` ou `reference_cover_url` (URL da capa do serviço)
    são informados, o candidato também precisa de PELO MENOS UMA prova positiva
    (duração confere, lista de faixas confere ou a imagem é a mesma arte); a
    imagem, quando verificável e diferente, veta. Todo candidato vetado depois
    de passar pelas regras de texto é um erro evitado e fica anotado em
    memoria.py (a próxima busca do mesmo pedido o pula).
    `prova_identidade=False` (ou a variável do vocabulário =normal) volta ao
    comportamento só por texto.

    Resultado: (url, fonte, motivo). Em sucesso, motivo é None. Em falha,
    url/fonte são None e motivo explica a principal causa da rejeição.

    UPC/ISRC são identificadores exatos: quando a Apple devolve um resultado
    por UPC (ou por ISRC no mesmo álbum), ele é aceito sem a checagem fuzzy de
    artista/título, que só vale para a busca textual.

    Retorno interno: (resultado, links do candidato ou None, cacheável).
    Quem expõe a API é ``get_apple_hq_cover``, que cuida do dedup/cache
    e de entregar os links na captura de cada chamador.

    ``prazo_s`` é o teto da busca inteira (padrão
    ``PRAZO_BUSCA_CAPA_APPLE_S`` = 30 s, igual nos três programas;
    15 s cortava busca lenta que entregaria): vencido, cai com
    motivo nomeado sem travar quem chama. O diário de erros que
    aprende (``diario`` ou o compartilhado da pasta de config do
    vocabulário) pula o mesmo pedido só após falha temporária
    repetida dentro do backoff e registra timeout/sem resposta e o
    ``fallback_capa`` que o programa usará; ausência legítima e
    candidato recusado não viram penalidade, e sucesso limpa.
    Com ``trace`` o diário não pula (diagnóstico vê a busca real).
    """

    estado_local = _EstadoCliente()
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/113.0.0.0 Safari/537.36"
        )
    }
    countries = tuple(countries) if countries else ("br", "us")
    fallback = (
        tuple(code for code in _APPLE_FALLBACK_COUNTRIES if code not in countries)
        if fallback_countries
        else ()
    )
    resolutions = ("10000x10000bb", "3000x3000bb", "1400x1400bb")
    thresholds = {
        "artist": 0.85,
        "album": 0.80,
        "track": 0.80,
        "full_album": 0.87,
        "full_track": 0.85,
    }

    q_artist = extrair_essencia(artist or "")
    q_album = extrair_essencia_album(album or "")
    q_track = extrair_essencia(track_title or "")
    q_album_full = titulo_album_comparavel(album or "")
    q_edition = edicao_album(album or "")
    # Titulo da faixa comparavel: sem "(Bonus Track)"/"(Deluxe)" e sem o
    # parenteses "(Ao Vivo)". Um album ao vivo implica faixa ao vivo mesmo
    # quando o serviço omite o sufixo no titulo da faixa.
    q_track_full = extrair_titulo_comparavel(track_title or "")
    q_markers = marcadores_versao(track_title or "") | marcadores_versao(album or "")

    # --- Prova de identidade (certeza.py) e diário de erros (memoria.py).
    from ultra_core.apple import certeza, memoria

    vocab = vocabulario_de(vocabulario)
    estrito = certeza.estrito_ativo(prova_identidade, vocab)
    # Com duração ou capa de referência informadas, é preciso ao menos UMA prova
    # positiva (duração, lista de faixas ou imagem); sem elas não há o que provar.
    exige_prova = estrito and bool(duration or reference_cover_url)
    chave_pedido = memoria.chave(upc, artist, album, track_title) if estrito else ""
    erros_conhecidos: dict = (
        await rodar("disco", memoria.erros_do_pedido, chave_pedido, vocab) if estrito else {}
    )
    # Diário que aprende: identidade só em hash, decisão antes de
    # consultar. Pular exige falha temporária repetida no backoff;
    # reduzir prazo não se aplica à capa (30 s já é o teto nomeado
    # e 15 s era pouco) -- só o pulo evita repetir consulta inútil.
    prazo_busca_s = PRAZO_BUSCA_CAPA_APPLE_S if prazo_s is None else max(0.0, float(prazo_s))
    diario_erros = diario or diario_compartilhado(vocab.pasta_config, env=vocab.env_diario)
    chave_diario = chave_segura(upc, isrc, artist, album, track_title)
    # Pedido (pula com 2+) e fonte Apple como um todo (pula só com
    # 3+ falhas seguidas em pedidos diferentes: Apple fora do ar
    # não é consultada álbum a álbum, mas um pedido ruim não
    # penaliza os outros).
    chaves_diario = (
        [("capa_apple", chave_diario, 2), ("capa_apple_fonte", chave_segura("apple"), 3)]
        if chave_diario
        else []
    )
    if chave_diario and trace is None:
        decisao = None
        for operacao_diario, chave_op, limiar in chaves_diario:
            candidata_decisao = await rodar(
                "disco",
                lambda op=operacao_diario, ch=chave_op, li=limiar: diario_erros.decisao(
                    op, "apple", ch, min_vezes_pular=li
                ),
            )
            if candidata_decisao.pular:
                decisao = candidata_decisao
                break
        if decisao is not None:
            motivo = (
                f"capa Apple pulada pelo diário de erros ({decisao.vezes}x "
                f"{decisao.tipo or 'falha'}: {decisao.motivo or 'sem resposta'})"
            )
            if fallback_capa or decisao.fallback_que_funcionou:
                motivo += f"; fallback: {fallback_capa or decisao.fallback_que_funcionou}"
            return (None, None, motivo), None, False
    # Por URL validada: provas positivas e dados do candidato (para o diário).
    provas_por_url: dict[str, set] = {}
    info_por_url: dict[str, dict] = {}
    erros_novos: list[dict] = []

    # (proximidade, motivo, descricao do candidato) de cada rejeicao. A
    # proximidade permite explicar a falha pelo candidato MAIS PARECIDO, em
    # vez do motivo mais frequente (que vinha de faixas de outros albuns).
    rejections: list[tuple[float, str, str]] = []
    search_had_results = False
    network_errors: list[str] = []
    # Só erros de requisição FRESCA (não vindos do cache negativo da
    # sessão): o diário aprende com falha confirmada, não conta o
    # mesmo HTTP 503 cacheado de novo a cada repetição da busca.
    network_errors_frescos: list[str] = []
    # Candidatos ACEITOS da busca textual (de todas as etapas e países):
    # (rank, ordem, url, perfeito). A escolha só acontece no fim, entre todos.
    accepted: list[tuple[float, int, str, bool]] = []
    # Candidatos de RESERVA (só divergem em edição/tipo/contagem):
    # (rank, ordem, url, motivo da divergência, rótulo). Só entram no
    # fim da busca inteira, com a imagem provada a mesma arte.
    reservas: list[tuple[float, int, str, str, str]] = []
    # Sem capa de referência a reserva nunca entra (a imagem provada
    # igual é quem decide): divergência volta a ser descarte imediato,
    # sem lookup/HEAD extra por candidato divergente.
    reserva_possivel = estrito and bool(reference_cover_url)
    # Resumo da etapa "faixa dentro do álbum" (aparece no motivo da falha, para
    # o log dizer se o álbum foi achado e se a faixa estava nele).
    album_notes: list[str] = []

    def note_album(text: str) -> None:
        if text not in album_notes:
            album_notes.append(text)

    def trace_add(entry: dict) -> None:
        if trace is not None:
            trace.append(entry)

    def record_request(tag: str, url: str, params, data) -> None:
        if trace is None:
            return
        rows = [
            {
                "tipo": r.get("wrapperType") or r.get("kind") or "?",
                "artista": r.get("artistName"),
                "album": r.get("collectionName"),
                "faixa": r.get("trackName"),
                "id": r.get("collectionId") or r.get("artistId"),
            }
            for r in (data or {}).get("results", [])
        ]
        trace.append(
            {
                "type": "request",
                "tag": tag,
                "url": url,
                "params": dict(params or {}),
                "results": rows,
            }
        )

    def reject(reason: str, candidate: str = "", closeness: float = 0.0) -> None:
        # O mesmo candidato pode chegar por mais de uma etapa/consulta.
        if (closeness, reason, candidate) in rejections:
            return
        rejections.append((closeness, reason, candidate))
        trace_add({"type": "reject", "reason": reason, "label": candidate})

    def anotar_erro(tipo: str, motivo: str, info: dict) -> None:
        # Um candidato que o texto aceitou e a prova de identidade vetou é um
        # ERRO evitado: fica no diário para a próxima busca não repeti-lo.
        if not estrito:
            return
        # A mesma busca reavalia o mesmo candidato em várias etapas/países:
        # anota uma vez só, para `vezes` contar buscas e não repetições.
        if any(e["candidato"] == info.get("id", "?") for e in erros_novos):
            return
        erros_novos.append(
            {
                "chave": chave_pedido,
                "candidato": info.get("id", "?"),
                "tipo": tipo,
                "motivo": motivo[:300],
                "pedido": f"{artist or ''} | {album or ''} | {track_title or ''}"[:200],
                "achado": str(info.get("label", ""))[:300],
            }
        )

    def ja_recusada(info: dict, label: str) -> bool:
        antigo = erros_conhecidos.get(info.get("id", ""))
        if not antigo:
            return False
        reject(
            f"já recusada antes ({antigo.get('tipo', '')}: "
            f"{antigo.get('motivo', '')}; {antigo.get('vezes', 1)}x)",
            label,
        )
        return True

    def identidade(result: dict, titulos: bool = True) -> tuple[str | None, set, str | None]:
        # (motivo do veto | None, provas positivas, divergência de reserva
        # | None). Só veta por CONTRADIÇÃO: dado ausente não veta (a
        # exigência de prova é feita em confirmar()). Contagem divergente
        # não veta sozinha: vira reserva (vídeos/edição explicam a
        # diferença; a imagem provada igual é quem decide no fim).
        provas: set = set()
        if not estrito:
            return None, provas, None
        cand_album = str(result.get("collectionName") or "")
        cand_track = str(result.get("trackName") or "")
        if titulos:
            motivo = None
            if artist and result.get("artistName"):
                # O conjunto de artistas inteiro, não "algum parece com algum".
                motivo = certeza.veto_artista(artist, str(result["artistName"]), vocab)
            if motivo:
                return motivo, provas, None
            if track_title and cand_track:
                motivo = certeza.veto_titulo(track_title, cand_track, album or "", cand_album)
            elif album and cand_album:
                motivo = certeza.veto_titulo(album, cand_album)
            if motivo:
                return motivo, provas, None
            if (
                track_title
                and album
                and cand_album
                and certeza.numeros_do_titulo(album) != certeza.numeros_do_titulo(cand_album)
            ):
                return (
                    f"números diferentes no álbum ({album!r} x {cand_album!r})",
                    provas,
                    None,
                )
        if cand_track:
            duracao = certeza.duracao_confere(duration, result.get("trackTimeMillis"))
            if duracao is False:
                return (
                    f"duração diferente ({vocab.nome_servico} {float(duration or 0):.0f}s, "
                    f"Apple {float(result.get('trackTimeMillis') or 0) / 1000:.0f}s)",
                    provas,
                    None,
                )
            if duracao:
                provas.add("duração")
            posicao = certeza.posicao_confere(
                track_number,
                disc_number,
                result.get("trackNumber"),
                result.get("discNumber"),
            )
            if posicao is False:
                return (
                    f"posição da faixa diferente ({vocab.nome_servico} disco {disc_number or 1} "
                    f"faixa {track_number}, Apple disco {result.get('discNumber')} "
                    f"faixa {result.get('trackNumber')})",
                    provas,
                    None,
                )
        divergencia = None
        if (
            certeza.contagem_confere(album_track_count, result.get("trackCount"), album_video_count or 0)
            is False
        ):
            divergencia = (
                f"número de faixas do álbum diferente ({vocab.nome_servico} {album_track_count}, "
                f"Apple {result.get('trackCount')})"
            )
        return None, provas, divergencia

    def final_reason() -> str:
        if not search_had_results:
            if network_errors:
                return "Apple API sem resposta válida: " + "; ".join(network_errors[:2])
            return "Apple não retornou resultados nas lojas BR/US para UPC/ISRC e busca textual"
        extras = ""
        if album_notes:
            extras += "; etapa do álbum: " + "; ".join(album_notes[:4])
        if network_errors:
            extras += "; erros de rede: " + "; ".join(network_errors[:2])
        if rejections:
            ordered = sorted(rejections, key=lambda item: item[0], reverse=True)
            detail = (
                f"{ordered[0][1]} (candidato mais próximo; {len(rejections)} rejeitado(s) no total)" + extras
            )
            examples = [f"{reason}: {label}" for _, reason, label in ordered[:3] if label]
            if examples:
                detail += "; exemplos: " + " | ".join(examples)
            return detail
        return "Apple retornou resultados, mas nenhum tinha capa em resolução acessível" + extras

    async def artwork_url(client, artwork: str) -> tuple[str | None, str | None]:
        if not artwork:
            return None, "resultado sem artworkUrl100"
        estado = _estado_do_cliente(client, estado_local)
        entrada = estado.artwork_cache.get(artwork)
        if entrada is not None:
            expira, url, erro = entrada
            if expira is None or time.monotonic() < expira:
                estado.artwork_cache.move_to_end(artwork)
                return url, erro
            del estado.artwork_cache[artwork]
        tarefa = estado.artwork_em_voo.get(artwork)
        if tarefa is None:
            tarefa = asyncio.ensure_future(_validar_artwork(client, artwork, estado))
            tarefa.add_done_callback(_consumir_excecao)
            estado.artwork_em_voo[artwork] = tarefa
        return await _aguardar_compartilhada(tarefa, estado.artwork_esperando, artwork)

    async def _validar_artwork(client, artwork: str, estado: _EstadoCliente):
        try:
            last_error = "nenhuma resolução foi verificada"
            # Negativo só é cacheado quando a Apple respondeu HTTP:
            # exceção de rede pode ser transitória e não fica guardada.
            respondeu_http = False
            for resolution in resolutions:
                url = artwork.replace("100x100bb", resolution)
                try:
                    response = await client.head(url, headers=headers, timeout=5, follow_redirects=True)
                    respondeu_http = True
                    if response.status_code == 200:
                        _guardar_artwork(estado, artwork, url, None)
                        return url, None
                    last_error = f"HTTP {response.status_code} em {resolution}"
                except Exception as exc:
                    last_error = f"{type(exc).__name__} em {resolution}"
            if respondeu_http:
                _guardar_artwork(estado, artwork, None, last_error)
            return None, last_error
        finally:
            if estado.artwork_em_voo.get(artwork) is asyncio.current_task():
                del estado.artwork_em_voo[artwork]

    def _guardar_artwork(estado: _EstadoCliente, artwork: str, url, erro) -> None:
        expira = None if url else time.monotonic() + _REQUISICAO_NEGATIVO_TTL_S
        estado.artwork_cache[artwork] = (expira, url, erro)
        estado.artwork_cache.move_to_end(artwork)
        while len(estado.artwork_cache) > _ARTWORK_CACHE_MAX:
            estado.artwork_cache.popitem(last=False)

    async def evaluate(data, client, exact: str = "", country: str = "") -> str | None:
        # exact: "" = busca textual (fuzzy), "upc" ou "isrc" = lookup exato.
        nonlocal search_had_results
        results = data.get("results", [])
        if results:
            search_had_results = True

        best_url = None
        best_score = 0.0
        junk_words = ("karaoke", "tribute", "cover", "instrumental", "mixed", "remix")
        # (rank, ordem, score, rótulo, proximidade, artwork, perfeito)
        fuzzy_candidates: list = []

        for order, result in enumerate(results):
            candidate_artist = str(result.get("artistName") or "")
            candidate_album = str(result.get("collectionName") or "")
            candidate_track = str(result.get("trackName") or "")
            label = f"artist={candidate_artist!r}, album={candidate_album!r}, track={candidate_track!r}"

            if not candidate_album:
                reject("resultado sem collectionName", label)
                continue

            cand_info = {
                "id": memoria.id_candidato(result),
                "label": label,
                "apple": apple_links.de_resultado(result),
            }
            if ja_recusada(cand_info, label):
                continue

            candidate_album_norm = extrair_essencia_album(candidate_album)
            candidate_track_norm = extrair_essencia(candidate_track)
            artist_score = score_artista(artist or "", candidate_artist) if q_artist else 1.0
            album_score = (
                difflib.SequenceMatcher(None, q_album, candidate_album_norm).ratio() if q_album else 1.0
            )
            compare_track = bool(track_title and candidate_track)
            track_full_score = track_score = 1.0
            if compare_track:
                track_full_score = difflib.SequenceMatcher(
                    None, q_track_full, extrair_titulo_comparavel(candidate_track)
                ).ratio()
                track_score = difflib.SequenceMatcher(None, q_track, candidate_track_norm).ratio()
            scores = [artist_score, album_score] + ([track_full_score] if compare_track else [])
            closeness = sum(scores) / len(scores)

            # --- Edição do álbum (Deluxe x padrão...): a capa muda de uma
            # edição pra outra. O UPC identifica a release exata e fica de
            # fora. O ISRC identifica a GRAVAÇÃO (que está em várias edições),
            # então exige edição idêntica nos dois sentidos. Na busca textual,
            # se o pedido tem edição (Deluxe...), o candidato tem que ser a
            # mesma; pedido SEM edição continua aceitando a Deluxe quando a
            # faixa só existe nela (ex.: Jão, "Ressaca (Bonus Track)"), com
            # preferência pela edição idêntica.
            divergencias: list[str] = []
            if q_album and exact != "upc" and (exact == "isrc" or q_edition or strict_edition):
                candidate_edition = edicao_album(candidate_album)
                if candidate_edition != q_edition:
                    motivo_edicao = (
                        f"edição do álbum incompatível "
                        f"(pedido={sorted(q_edition) or 'padrão'}, "
                        f"Apple={sorted(candidate_edition) or 'padrão'}; "
                        f"álbum Apple={candidate_album!r})"
                    )
                    if not reserva_possivel:
                        reject(motivo_edicao, label, closeness)
                        continue
                    # Não descarta: se tudo o mais conferir, fica de
                    # reserva (só entra com a imagem provada igual).
                    divergencias.append(motivo_edicao)

            # --- Lookup exato por UPC/ISRC: o identificador ja' diz que e' a
            # mesma release/gravacao, entao nao reprovamos por artista/titulo
            # (colaboracoes, "- Single", versao no titulo etc.).
            if exact:
                provas: set = set()
                if exact == "isrc" and q_album and album_score < 0.45:
                    # O mesmo ISRC pode aparecer em coletâneas -- e o
                    # single pedido pode só existir dentro do álbum na
                    # Apple. Reserva: só entra com a imagem provada a
                    # mesma arte da referência.
                    motivo_isrc = (
                        f"ISRC encontrado em outro álbum ({album_score:.2f} < 0.45; "
                        f"pedido={album!r}, Apple={candidate_album!r})"
                    )
                    if not reserva_possivel:
                        reject(motivo_isrc, label, closeness)
                        continue
                    divergencias.append(motivo_isrc)
                if (
                    exact == "isrc"
                    and q_album
                    and release_kind in ("single", "full")
                    and apple_release_kind(candidate_album) != release_kind
                ):
                    # A mesma gravação (mesmo ISRC) aparece no single, no álbum
                    # e em coletâneas: só vale o lançamento do mesmo tipo.
                    motivo_tipo = (
                        f"ISRC encontrado em lançamento de outro tipo "
                        f"(pedido={'single' if release_kind == 'single' else 'álbum/EP'}"
                        f"; álbum Apple={candidate_album!r})"
                    )
                    if not reserva_possivel:
                        reject(motivo_tipo, label, closeness)
                        continue
                    divergencias.append(motivo_tipo)
                # Edição estrita: o UPC do serviço nem sempre é o da edição que a
                # Apple vende com esse código. Antes de aceitar, a lista de
                # faixas da Apple tem que ser a mesma do serviço.
                if strict_edition and exact == "upc" and album_tracks and result.get("collectionId"):
                    lookup_tracks = await cached_get(
                        client,
                        "https://itunes.apple.com/lookup",
                        {
                            "id": result.get("collectionId"),
                            "entity": "song",
                            "country": country or "us",
                            "limit": 200,
                        },
                        f"lookup álbum {country or 'us'}",
                    )
                    apple_titles = _titulos_audio((lookup_tracks or {}).get("results", []))
                    common = contar_faixas_em_comum(album_tracks, apple_titles, album or "", candidate_album)
                    pedidas_audio = _contagem_audio_pedida(
                        len(album_tracks), album_track_count, album_video_count, common
                    )
                    if apple_titles and not faixas_mesma_lista(pedidas_audio, common, len(apple_titles)):
                        motivo_upc = (
                            f"UPC aponta para outra edição (faixas diferentes: "
                            f"{common}/{len(album_tracks)} {vocab.do_servico}, Apple tem "
                            f"{len(apple_titles)}; álbum Apple={candidate_album!r})"
                        )
                        # Reserva só com a lista menor contida na maior
                        # (Deluxe contém o padrão), mesma tolerância da
                        # busca por lista: UPC de outra obra, sem faixa
                        # em comum, não entra nem com a arte igual
                        # (devin PR #98).
                        menor = min(pedidas_audio, len(apple_titles))
                        tol = 0 if menor <= 3 else (1 if menor <= 15 else menor // 15)
                        contida = bool(menor) and common >= menor - tol
                        if not (reserva_possivel and contida):
                            reject(motivo_upc, label, closeness)
                            continue
                        divergencias.append(motivo_upc)
                    elif apple_titles:
                        provas.add("lista de faixas")
                # Prova de identidade: o UPC/ISRC já diz que é a mesma release/
                # gravação, mas o serviço erra UPC e o ISRC aparece em coletâneas;
                # duração, posição e nº de faixas não podem contradizer.
                motivo_id, provas_id, divergencia_id = identidade(result, titulos=False)
                if motivo_id:
                    reject(f"prova de identidade: {motivo_id}", label, closeness)
                    anotar_erro("identidade", motivo_id, cand_info)
                    continue
                if divergencia_id:
                    if not reserva_possivel:
                        reject(f"prova de identidade: {divergencia_id}", label, closeness)
                        anotar_erro("identidade", divergencia_id, cand_info)
                        continue
                    divergencias.append(divergencia_id)
                if divergencias and artist and candidate_artist:
                    # Reserva por lookup exato não afrouxa o artista:
                    # ISRC em álbum de outro artista não entra nem com
                    # duração/posição/arte iguais (devin PR #98). O
                    # título do álbum segue exceção (single x álbum).
                    motivo_artista = certeza.veto_artista(artist, candidate_artist, vocab)
                    if motivo_artista:
                        reject(f"prova de identidade: {motivo_artista}", label, closeness)
                        anotar_erro("identidade", motivo_artista, cand_info)
                        continue
                provas |= provas_id
                valid_url, url_error = await artwork_url(client, str(result.get("artworkUrl100") or ""))
                if not valid_url:
                    reject(f"URL da imagem não validada ({url_error})", label, closeness)
                    continue
                score = (artist_score + album_score) / 2.0
                if exact == "isrc" and q_album_full:
                    # Entre os álbuns com a mesma gravação, vence o de título
                    # idêntico ao pedido (edição certa).
                    score += (
                        0.05
                        * difflib.SequenceMatcher(
                            None, q_album_full, titulo_album_comparavel(candidate_album)
                        ).ratio()
                    )
                if divergencias:
                    reservas.append((score, len(reservas), valid_url, "; ".join(divergencias), label))
                    provas_por_url[valid_url] = provas
                    info_por_url[valid_url] = cand_info
                elif score > best_score or best_url is None:
                    best_score = score
                    best_url = valid_url
                    provas_por_url[valid_url] = provas
                    info_por_url[valid_url] = cand_info
                continue

            # --- Busca textual (fuzzy): mantem todas as travas.
            haystack = f"{candidate_album} {candidate_track}".casefold()
            requested_text = f"{album or ''} {track_title or ''}".casefold()
            junk = [word for word in junk_words if word in haystack and word not in requested_text]
            if junk:
                reject(f"termo indesejado {junk[0]!r}", label, closeness)
                continue

            if release_kind in ("single", "full"):
                candidate_kind = apple_release_kind(candidate_album)
                if candidate_kind != release_kind:
                    motivo_tipo = (
                        f"tipo de lançamento incompatível "
                        f"(pedido={'single' if release_kind == 'single' else 'álbum/EP'}, "
                        f"Apple={'single' if candidate_kind == 'single' else 'álbum/EP'}; "
                        f"álbum Apple={candidate_album!r})"
                    )
                    if not reserva_possivel:
                        reject(motivo_tipo, label, closeness)
                        continue
                    divergencias.append(motivo_tipo)

            if compare_track:
                candidate_markers = marcadores_versao(candidate_track) | marcadores_versao(candidate_album)
                if candidate_markers != q_markers:
                    reject(
                        f"versão da faixa incompatível "
                        f"(pedido={sorted(q_markers) or 'estúdio'}, "
                        f"Apple={sorted(candidate_markers) or 'estúdio'}; "
                        f"pedido={track_title!r}, Apple={candidate_track!r})",
                        label,
                        closeness,
                    )
                    continue
                if track_full_score < thresholds["full_track"]:
                    reject(
                        f"título completo da faixa incompatível "
                        f"({track_full_score:.2f} < {thresholds['full_track']:.2f}; "
                        f"pedido={track_title!r}, Apple={candidate_track!r})",
                        label,
                        closeness,
                    )
                    continue
                if track_score < thresholds["track"]:
                    reject(
                        f"similaridade da faixa insuficiente ({track_score:.2f} < {thresholds['track']:.2f})",
                        label,
                        closeness,
                    )
                    continue
            else:
                track_score = 1.0
                if not track_title and marcadores_versao(candidate_album) != marcadores_versao(album or ""):
                    # Álbum sem lista: "Greatest Hits Live (Deluxe)"
                    # não é o álbum de estúdio pedido, nem pela
                    # reserva com a arte igual (devin PR #98).
                    reject(
                        "versão do álbum incompatível "
                        f"(pedido={sorted(marcadores_versao(album or '')) or 'estúdio'}, "
                        f"Apple={sorted(marcadores_versao(candidate_album)) or 'estúdio'}; "
                        f"álbum Apple={candidate_album!r})",
                        label,
                        closeness,
                    )
                    continue
                if not track_title:
                    album_full_score = difflib.SequenceMatcher(
                        None,
                        q_album_full,
                        titulo_album_comparavel(candidate_album),
                    ).ratio()
                    # Reserva (edição/tipo divergentes): o título
                    # completo inclui justamente a divergência já
                    # registrada ("Rare (Deluxe)" x "Rare" = 0,47) e
                    # vetava antes da prova de imagem. Com o nome-base
                    # conferindo, quem decide é a arte provada igual
                    # no fim (devin PR #98).
                    if album_full_score < thresholds["full_album"] and not (
                        divergencias and reserva_possivel and album_score >= thresholds["album"]
                    ):
                        reject(
                            f"edição/título do álbum incompatível "
                            f"({album_full_score:.2f} < {thresholds['full_album']:.2f})",
                            label,
                            closeness,
                        )
                        continue

            if artist_score < thresholds["artist"]:
                reject(
                    f"artista incompatível ({artist_score:.2f} < "
                    f"{thresholds['artist']:.2f}; pedido={artist!r}, "
                    f"Apple={candidate_artist!r})",
                    label,
                    closeness,
                )
                continue

            if track_title:
                if album_score < 0.45:
                    reject(
                        f"álbum muito diferente ({album_score:.2f} < 0.45; "
                        f"pedido={album!r}, Apple={candidate_album!r})",
                        label,
                        closeness,
                    )
                    continue
            elif album_score < thresholds["album"]:
                reject(
                    f"álbum incompatível ({album_score:.2f} < "
                    f"{thresholds['album']:.2f}; pedido={album!r}, "
                    f"Apple={candidate_album!r})",
                    label,
                    closeness,
                )
                continue

            divisor = 3.0 if track_title else 2.0
            score = (artist_score + album_score + (track_score if track_title else 0)) / divisor
            if score < 0.80:
                reject(f"pontuação combinada baixa ({score:.2f} < 0.80)", label, closeness)
                continue

            # Prova de identidade: o texto aceitou, mas números, versão, duração,
            # posição e nº de faixas ainda podem desmentir.
            motivo_id, provas_id, divergencia_id = identidade(result)
            if motivo_id:
                reject(f"prova de identidade: {motivo_id}", label, closeness)
                anotar_erro("identidade", motivo_id, cand_info)
                continue
            if divergencia_id:
                if not reserva_possivel:
                    reject(f"prova de identidade: {divergencia_id}", label, closeness)
                    anotar_erro("identidade", divergencia_id, cand_info)
                    continue
                divergencias.append(divergencia_id)

            # Edição do álbum: entre candidatos igualmente válidos, o álbum de
            # título idêntico ao pedido (ex.: "Lobos" e não "LOBOS (Deluxe)")
            # vence. A validação da imagem (HEAD) fica para o melhor colocado.
            album_full_sim = (
                difflib.SequenceMatcher(None, q_album_full, titulo_album_comparavel(candidate_album)).ratio()
                if q_album_full
                else 1.0
            )
            fuzzy_candidates.append(
                (
                    score + 0.05 * album_full_sim,
                    order,
                    score,
                    label,
                    closeness,
                    str(result.get("artworkUrl100") or ""),
                    score >= 0.999 and album_full_sim >= 0.999 and not divergencias,
                    provas_id,
                    cand_info,
                    "; ".join(divergencias),
                )
            )

        if not exact:
            fuzzy_candidates.sort(key=lambda item: (-item[0], item[1]))
            for (
                rank,
                _order,
                _score,
                label,
                closeness,
                artwork,
                perfect,
                provas_cand,
                info_cand,
                divergencia_cand,
            ) in fuzzy_candidates:
                valid_url, url_error = await artwork_url(client, artwork)
                if not valid_url:
                    reject(f"URL da imagem não validada ({url_error})", label, closeness)
                    continue
                provas_por_url[valid_url] = provas_cand
                info_por_url[valid_url] = info_cand
                if divergencia_cand:
                    # Reserva: não encerra a busca nem vence candidato
                    # da edição certa; guarda (as 3 melhores) e segue
                    # avaliando em busca do candidato estrito.
                    if sum(1 for r in reservas if r[4] != label) < 3 or any(
                        r[2] == valid_url for r in reservas
                    ):
                        reservas.append((rank, len(reservas), valid_url, divergencia_cand, label))
                        trace_add({"type": "reserva", "rank": rank, "label": label})
                    continue
                accepted.append((rank, len(accepted), valid_url, perfect))
                trace_add({"type": "accept", "rank": rank, "perfect": perfect, "label": label})
                best_url = valid_url
                break

        return best_url

    async def confirmar(client, url: str) -> bool:
        # Últimas provas, só para o candidato que seria usado: a imagem tem de
        # ser a mesma arte do serviço e, com duração/capa de referência
        # informadas, ao menos uma prova positiva precisa ter confirmado.
        provas = set(provas_por_url.get(url, ()))
        info = info_por_url.get(url, {})
        if estrito and reference_cover_url:
            igual, detalhe = await certeza.comparar_imagens(client, reference_cover_url, url, headers)
            if igual is False:
                motivo = f"a imagem da Apple não é a mesma arte {vocab.do_servico} ({detalhe})"
                reject(f"prova de identidade: {motivo}", str(info.get("label", "")), 0.5)
                anotar_erro("imagem", motivo, info)
                return False
            if igual:
                provas.add("imagem")
            elif igual is None:
                # Prova indisponível (rede/Pillow): resultado não pode
                # ficar em cache como definitivo -- com a referência
                # de volta, a imagem poderia vetar esta capa.
                network_errors.append(f"prova de imagem indisponível ({detalhe})")
        if exige_prova and not provas:
            reject(
                "sem prova independente de que é a mesma gravação "
                "(duração, lista de faixas ou imagem não confirmadas)",
                str(info.get("label", "")),
                0.5,
            )
            return False
        trace_add({"type": "provas", "provas": sorted(provas), "url": url})
        return True

    async def pick_best(
        client,
    ) -> tuple[str | None, str | None, str | None] | None:
        # Maior rank; em empate vale o primeiro avaliado (a Apple já ordena
        # por relevância). Candidato que não passa na confirmação sai da lista
        # e vale o próximo. Só candidatos estritos: a reserva espera a
        # busca inteira (todas as lojas/etapas) sem achar a edição certa.
        while accepted:
            best = max(accepted, key=lambda item: (item[0], -item[1]))
            accepted.remove(best)
            if await confirmar(client, best[2]):
                return best[2], "Apple/iTunes", None
        return None

    async def pick_reserva(
        client,
    ) -> tuple[str | None, str | None, str | None] | None:
        # Último recurso, depois de todas as lojas/etapas: candidato que
        # só divergiu em edição/tipo/contagem (Deluxe x padrão, single x
        # álbum, total com vídeos) entra SOMENTE com a imagem provada a
        # mesma arte da capa de referência. Sem referência, sem Pillow ou
        # imagem ilegível, a divergência continua valendo e o motivo
        # original é o que explica a falha.
        vistas: set[str] = set()
        while reservas:
            best = max(reservas, key=lambda item: (item[0], -item[1]))
            reservas.remove(best)
            _rank, _ordem, url, divergencia, label = best
            if url in vistas:
                continue
            vistas.add(url)
            info = info_por_url.get(url, {})
            if not (estrito and reference_cover_url):
                reject(divergencia, label, 0.5)
                continue
            igual, detalhe = await certeza.comparar_imagens(client, reference_cover_url, url, headers)
            if igual:
                trace_add({"type": "reserva-aceita", "divergencia": divergencia, "label": label})
                return url, "Apple/iTunes", None
            if igual is False:
                motivo = f"a imagem da Apple não é a mesma arte {vocab.do_servico} ({detalhe})"
                reject(f"{divergencia}; {motivo}", label, 0.5)
                anotar_erro("imagem", motivo, info)
            else:
                network_errors.append(f"prova de imagem indisponível ({detalhe})")
                reject(divergencia, label, 0.5)
        return None

    async def _buscar_json(client, url: str, params: dict, tag: str):
        # (dados, erro, cacheável). Streaming com teto: JSON gigante é
        # abortado no meio da leitura, não depois do corpo inteiro.
        status, dados, estourou = await get_json_limitado(
            client, url, _JSON_BYTES_MAX, params=params, headers=headers, timeout=8
        )
        if status != 200:
            return None, f"{tag}: HTTP {status}", True
        if estourou:
            return None, f"{tag}: resposta maior que {_JSON_BYTES_MAX // (1024 * 1024)} MiB", True
        return dados, None, True

    async def cached_get(client, url: str, params: dict, tag: str, tag_trace: str | None = None):
        # Respostas são reaproveitadas na mesma sessão: um retag de álbum
        # inteiro consulta o mesmo álbum uma vez, não uma por faixa -- e
        # faixas paralelas dividem a requisição em voo. Com trace, busca
        # de verdade sempre: o diagnóstico quer ver cada requisição.
        if trace is not None:
            data, erro, _cacheavel = await _buscar_json(client, url, params, tag)
            if erro:
                network_errors.append(erro)
                network_errors_frescos.append(erro)
                return None
            record_request(tag_trace or tag, url, params, data)
            return data
        estado = _estado_do_cliente(client, estado_local)
        key = (url, tuple(sorted(params.items())))
        entrada = estado.json_cache.get(key)
        if entrada is not None:
            expira, data, erro = entrada
            if expira is None or time.monotonic() < expira:
                estado.json_cache.move_to_end(key)
                if erro:
                    network_errors.append(erro)
                return data
            del estado.json_cache[key]
        tarefa = estado.json_em_voo.get(key)
        if tarefa is None:
            tarefa = asyncio.ensure_future(_buscar_json_e_guardar(client, url, params, tag, estado, key))
            tarefa.add_done_callback(_consumir_excecao)
            estado.json_em_voo[key] = tarefa
        data, erro, _cacheavel = await _aguardar_compartilhada(tarefa, estado.json_esperando, key)
        if erro:
            network_errors.append(erro)
            network_errors_frescos.append(erro)
        return data

    async def _buscar_json_e_guardar(client, url: str, params: dict, tag: str, estado, key):
        try:
            data, erro, cacheavel = await _buscar_json(client, url, params, tag)
            if cacheavel:
                expira = None if erro is None else time.monotonic() + _REQUISICAO_NEGATIVO_TTL_S
                estado.json_cache[key] = (expira, data, erro)
                estado.json_cache.move_to_end(key)
                while len(estado.json_cache) > _JSON_CACHE_MAX:
                    estado.json_cache.popitem(last=False)
            return data, erro, cacheavel
        finally:
            if estado.json_em_voo.get(key) is asyncio.current_task():
                del estado.json_em_voo[key]

    async def collect_album_results(client, country: str) -> list:
        # A busca da Apple é irregular (um termo "Artista Álbum" pode devolver
        # só o álbum ao vivo), então os álbuns vêm de várias fontes: busca por
        # artista+álbum, só o álbum, só o artista e o catálogo do artista
        # (musicArtist -> lookup).
        search_url = "https://itunes.apple.com/search"
        lookup_url = "https://itunes.apple.com/lookup"
        results: list = []
        for params, tag in (
            (
                {
                    "term": f"{artist} {album}".strip(),
                    "entity": "album",
                    "country": country,
                    "limit": 25,
                },
                f"álbuns: artista+álbum {country}",
            ),
            (
                {"term": album, "entity": "album", "country": country, "limit": 50},
                f"álbuns: só o álbum {country}",
            ),
            (
                {
                    "term": f"{artist} {termo_de_busca(album)}".strip(),
                    "entity": "album",
                    "country": country,
                    "limit": 25,
                },
                f"álbuns: artista+álbum sem parênteses {country}",
            ),
            (
                {"term": artist, "entity": "album", "country": country, "limit": 200},
                f"álbuns: só o artista {country}",
            ),
        ):
            data = await cached_get(client, search_url, params, f"search {tag}")
            results.extend((data or {}).get("results", []))

        artist_data = await cached_get(
            client,
            search_url,
            {"term": artist, "entity": "musicArtist", "country": country, "limit": 5},
            f"search artista {country}",
        )
        artist_ids = [
            item["artistId"]
            for item in (artist_data or {}).get("results", [])
            if item.get("artistId")
            and score_artista(artist or "", str(item.get("artistName") or "")) >= thresholds["artist"]
        ][:2]
        for artist_id in artist_ids:
            data = await cached_get(
                client,
                lookup_url,
                {
                    "id": artist_id,
                    "entity": "album",
                    "country": country,
                    "limit": 200,
                },
                f"lookup catálogo do artista {country}",
            )
            results.extend((data or {}).get("results", []))
        return results

    async def accept_best(client, candidates: list, divergencia: str = "") -> str | None:
        # candidates: (rank, ordem, rótulo, proximidade, artwork, perfeito,
        # provas, info). Valida a imagem só do melhor colocado e registra o
        # aceito -- ou a reserva, quando `divergencia` vem preenchida.
        best_url = None
        for (
            rank,
            _order,
            label,
            closeness,
            artwork,
            perfect,
            provas_cand,
            info_cand,
        ) in sorted(candidates, key=lambda item: (-item[0], item[1])):
            valid_url, url_error = await artwork_url(client, artwork)
            if not valid_url:
                reject(f"URL da imagem não validada ({url_error})", label, closeness)
                continue
            provas_por_url[valid_url] = provas_cand
            info_por_url[valid_url] = info_cand
            if divergencia:
                reservas.append((rank, len(reservas), valid_url, divergencia, label))
                trace_add({"type": "reserva", "rank": rank, "label": label})
            else:
                accepted.append((rank, len(accepted), valid_url, perfect))
                trace_add({"type": "accept", "rank": rank, "perfect": perfect, "label": label})
                best_url = valid_url
            break
        return best_url

    async def verify_albums_by_tracklist(client, country: str) -> None:
        # Álbum: cada álbum candidato da Apple (mesmo artista, nome, tipo e
        # versão) tem as faixas listadas e comparadas com as do serviço. Só vale
        # o álbum cuja lista bate (single x álbum, Deluxe x padrão, versão
        # estendida x normal), e vence o que mais se parece.
        nonlocal search_had_results
        results = await collect_album_results(client, country)
        unique_albums = {}
        for result in results:
            collection_id = result.get("collectionId")
            if collection_id and collection_id not in unique_albums:
                unique_albums[collection_id] = result
        if unique_albums:
            search_had_results = True
        else:
            note_album(f"{country}: a busca de álbum não retornou resultados")
            return

        junk = ("karaoke", "tribute", "cover", "instrumental", "mixed", "remix")
        requested_text = (album or "").casefold()
        requested_markers = marcadores_versao(album or "")
        picks = []
        for order, (collection_id, result) in enumerate(unique_albums.items()):
            name = str(result.get("collectionName") or "")
            if not name:
                continue
            if score_artista(artist or "", str(result.get("artistName") or "")) < (thresholds["artist"]):
                continue
            if (
                difflib.SequenceMatcher(None, q_album, extrair_essencia_album(name)).ratio()
                < thresholds["album"]
            ):
                continue
            if marcadores_versao(name) != requested_markers:
                continue
            divergencias_album: list[str] = []
            if (q_edition or strict_edition) and edicao_album(name) != q_edition:
                divergencias_album.append(
                    f"edição do álbum incompatível "
                    f"(pedido={sorted(q_edition) or 'padrão'}, "
                    f"Apple={sorted(edicao_album(name)) or 'padrão'}; "
                    f"álbum Apple={name!r})"
                )
            if release_kind in ("single", "full") and (apple_release_kind(name) != release_kind):
                divergencias_album.append(
                    f"tipo de lançamento incompatível "
                    f"(pedido={'single' if release_kind == 'single' else 'álbum/EP'}, "
                    f"Apple={'single' if apple_release_kind(name) == 'single' else 'álbum/EP'}; "
                    f"álbum Apple={name!r})"
                )
            if divergencias_album and not reserva_possivel:
                continue
            if any(w in name.casefold() and w not in requested_text for w in junk):
                continue
            if estrito:
                info_album = {
                    "id": f"c{collection_id}",
                    "label": f"artist={result.get('artistName')!r}, album={name!r}",
                }
                if ja_recusada(info_album, info_album["label"]):
                    continue
                motivo_id = certeza.veto_titulo(album or "", name) or certeza.veto_artista(
                    artist or "", str(result.get("artistName") or ""), vocab
                )
                if motivo_id:
                    reject(f"prova de identidade: {motivo_id}", info_album["label"], 0.5)
                    anotar_erro("identidade", motivo_id, info_album)
                    continue
            similarity = difflib.SequenceMatcher(None, q_album_full, titulo_album_comparavel(name)).ratio()
            picks.append((-similarity, order, collection_id, name, result, "; ".join(divergencias_album)))

        if not picks:
            note_album(f"{country}: nenhum álbum compatível com {album!r} ({len(unique_albums)} vistos)")
            return

        # Estritos primeiro: reserva não ocupa a vaga de lookup do certo.
        picks.sort(key=lambda item: (bool(item[5]), item[0], item[1]))
        wanted = len(album_tracks or [])
        candidates = []
        candidates_reserva: list[tuple] = []
        for neg_similarity, order, collection_id, name, result, divergencia_album in picks[:8]:
            data = await cached_get(
                client,
                "https://itunes.apple.com/lookup",
                {
                    "id": collection_id,
                    "entity": "song",
                    "country": country,
                    "limit": 200,
                },
                f"lookup álbum {country}",
            )
            titles = _titulos_audio((data or {}).get("results", []))
            matched = contar_faixas_em_comum(album_tracks, titles, album or "", name)
            # Vídeos do pedido fora da conta: a lista da Apple aqui já é
            # só áudio (_titulos_audio) e o serviço pode listar clipes.
            wanted_audio = _contagem_audio_pedida(wanted, album_track_count, album_video_count, matched)
            union = wanted_audio + len(titles) - matched
            jaccard = matched / union if union else 0.0
            note_album(f"{country}: {name!r} ({len(titles)} faixas, {matched}/{wanted} conferem)")
            label = f"artist={result.get('artistName')!r}, album={name!r}, faixas Apple={len(titles)}"
            mesma_lista = (
                faixas_mesma_lista(wanted_audio, matched, len(titles))
                if strict_edition
                else (matched >= max(1, -(-wanted_audio // 2)) and jaccard >= 0.5)
            )
            # Contenção: a lista menor está (quase) toda na maior --
            # Deluxe contém o padrão e vice-versa; vídeos fora da lista
            # de áudio também caem aqui. Só vira reserva: a imagem
            # provada igual é quem decide no fim.
            menor = min(wanted_audio, len(titles))
            tol = 0 if menor <= 3 else (1 if menor <= 15 else menor // 15)
            contida = bool(menor) and matched >= menor - tol
            if not mesma_lista and not (contida and reserva_possivel):
                reject(
                    f"faixas do álbum não conferem ({matched}/{wanted} {vocab.do_servico} "
                    f"estão no álbum Apple, que tem {len(titles)})",
                    label,
                    jaccard,
                )
                continue
            similarity = -neg_similarity
            candidato = (
                jaccard + 0.05 * similarity,
                order,
                label,
                jaccard,
                str(result.get("artworkUrl100") or ""),
                jaccard >= 0.999 and similarity >= 0.999,
                {"lista de faixas"},
                {
                    "id": f"c{collection_id}",
                    "label": label,
                    "apple": apple_links.de_resultado(result),
                },
            )
            if mesma_lista and not divergencia_album:
                candidates.append(candidato)
            else:
                motivo_reserva = divergencia_album or (
                    f"faixas do álbum não conferem ({matched}/{wanted} {vocab.do_servico} "
                    f"estão no álbum Apple, que tem {len(titles)})"
                )
                candidates_reserva.append((candidato, motivo_reserva))
        await accept_best(client, candidates)
        for candidato, motivo_reserva in candidates_reserva[:3]:
            await accept_best(client, [candidato], divergencia=motivo_reserva)

    async def search_inside_album(client, country: str) -> None:
        # Acha os álbuns Apple que são o álbum pedido (mesmo artista, mesmo
        # nome, mesmo tipo de versão), lista as faixas de cada um e avalia
        # TODAS contra a faixa pedida.
        nonlocal search_had_results
        if not (track_title and q_artist and q_album):
            return
        lookup_url = "https://itunes.apple.com/lookup"
        results = await collect_album_results(client, country)

        unique_albums = {}
        for result in results:
            collection_id = result.get("collectionId")
            if collection_id and collection_id not in unique_albums:
                unique_albums[collection_id] = result
        if unique_albums:
            search_had_results = True
        else:
            note_album(f"{country}: a busca de álbum não retornou resultados")

        album_junk = ("karaoke", "tribute", "cover", "instrumental", "mixed", "remix")
        requested_text = f"{album or ''} {track_title or ''}".casefold()
        requested_album_markers = marcadores_versao(album or "")
        picks = []
        for order, (collection_id, result) in enumerate(unique_albums.items()):
            candidate_album = str(result.get("collectionName") or "")
            if not candidate_album:
                continue
            if score_artista(artist or "", str(result.get("artistName") or "")) < (thresholds["artist"]):
                continue
            if (
                difflib.SequenceMatcher(None, q_album, extrair_essencia_album(candidate_album)).ratio()
                < thresholds["album"]
            ):
                continue
            if marcadores_versao(candidate_album) != requested_album_markers:
                continue
            # Edição/tipo divergentes não são descartados aqui: as
            # faixas deles passam por evaluate(), que marca a reserva.
            divergente = bool(
                ((q_edition or strict_edition) and edicao_album(candidate_album) != q_edition)
                or (
                    release_kind in ("single", "full") and apple_release_kind(candidate_album) != release_kind
                )
            )
            if divergente and not reserva_possivel:
                continue
            lowered = candidate_album.casefold()
            if any(w in lowered and w not in requested_text for w in album_junk):
                continue
            similarity = difflib.SequenceMatcher(
                None, q_album_full, titulo_album_comparavel(candidate_album)
            ).ratio()
            picks.append((divergente, -similarity, order, collection_id, candidate_album))

        if unique_albums and not picks:
            note_album(f"{country}: nenhum álbum compatível com {album!r} ({len(unique_albums)} vistos)")
        picks.sort(key=lambda item: (item[0], item[1], item[2]))
        for _divergente, _similarity, _order, collection_id, collection_name in picks[:5]:
            tracks_data = await cached_get(
                client,
                lookup_url,
                {
                    "id": collection_id,
                    "entity": "song",
                    "country": country,
                    "limit": 200,
                },
                f"lookup álbum {country}",
            )
            tracks = [
                item
                for item in (tracks_data or {}).get("results", [])
                if item.get("trackName") and str(item.get("kind") or "song") != "music-video"
            ]
            note_album(f"{country}: {collection_name!r} ({len(tracks)} faixas)")
            if tracks:
                await evaluate({"results": tracks}, client)

    async def run_group(client, group_countries) -> tuple[str | None, str | None, str | None] | None:
        # Primeiro lookup exato por UPC/ISRC.
        for code, kind in ((upc, "upc"), (isrc, "isrc")):
            if not code or str(code).strip().lower() in ("n/a", "none"):
                continue
            for country in group_countries:
                try:
                    # Pelo cached_get: dedup/cache na sessão e teto em
                    # streaming, como as demais consultas.
                    data = await cached_get(
                        client,
                        "https://itunes.apple.com/lookup",
                        {kind: str(code), "country": country},
                        f"lookup {kind}/{country}",
                        tag_trace=f"lookup {kind} {country}",
                    )
                    if data is None:
                        continue
                    url = await evaluate(data, client, exact=kind, country=country)
                    if url and await confirmar(client, url):
                        return url, "Apple/iTunes", None
                except Exception as exc:
                    network_errors.append(f"lookup {kind}/{country}: {type(exc).__name__}: {exc}")
                    network_errors_frescos.append(network_errors[-1])

        # Busca textual. Nada aqui devolve "o primeiro que apareceu": todos os
        # candidatos de todas as etapas e países são avaliados e a escolha
        # acontece no fim. Só um candidato PERFEITO (artista, álbum e título
        # idênticos, sem o que melhorar) encerra a busca antes.
        query = f"{artist or ''} {track_title if track_title else album or ''}".strip()
        verify_mode = bool(album_tracks) and not track_title and q_artist and q_album
        if query:
            entity = "song" if track_title else "album"
            for country in group_countries:
                # Álbum com a lista de faixas do serviço: a versão certa é
                # confirmada pela lista (a busca por nome sozinha não basta).
                if verify_mode:
                    try:
                        await verify_albums_by_tracklist(client, country)
                    except Exception as exc:
                        network_errors.append(f"álbuns {country}: {type(exc).__name__}: {exc}")
                        network_errors_frescos.append(network_errors[-1])
                    if any(item[3] for item in accepted):
                        found = await pick_best(client)
                        if found:
                            return found
                    continue

                try:
                    main_data = await cached_get(
                        client,
                        "https://itunes.apple.com/search",
                        {
                            "term": query,
                            "entity": entity,
                            "country": country,
                            "limit": 50 if track_title else 25,
                        },
                        f"search {country}",
                        tag_trace=f"busca principal {entity} {country}",
                    )
                    if main_data is not None:
                        await evaluate(main_data, client)
                except Exception as exc:
                    network_errors.append(f"search {country}: {type(exc).__name__}: {exc}")
                    network_errors_frescos.append(network_errors[-1])
                if any(item[3] for item in accepted):
                    found = await pick_best(client)
                    if found:
                        return found

                # Faixa: segunda busca de músicas, agora pelo nome do ÁLBUM
                # (traz as faixas do álbum, não só as que casam com o título).
                if track_title and album:
                    try:
                        album_songs = await cached_get(
                            client,
                            "https://itunes.apple.com/search",
                            {
                                "term": f"{artist or ''} {album}".strip(),
                                "entity": "song",
                                "country": country,
                                "limit": 200,
                            },
                            f"search faixas do álbum {country}",
                        )
                        if album_songs:
                            await evaluate(album_songs, client)
                    except Exception as exc:
                        network_errors.append(f"faixas do álbum {country}: {type(exc).__name__}: {exc}")
                        network_errors_frescos.append(network_errors[-1])
                    if any(item[3] for item in accepted):
                        found = await pick_best(client)
                        if found:
                            return found

                # Faixa: termo limpo. Títulos com "(From The "X" Soundtrack)" e
                # aspas pioram a busca; o que está entre parênteses é conferido
                # depois, na avaliação.
                clean_title = termo_de_busca(track_title) if track_title else ""
                if clean_title and clean_title != (track_title or "").strip():
                    try:
                        clean_songs = await cached_get(
                            client,
                            "https://itunes.apple.com/search",
                            {
                                "term": f"{artist or ''} {clean_title}".strip(),
                                "entity": "song",
                                "country": country,
                                "limit": 50,
                            },
                            f"search faixa sem parênteses {country}",
                        )
                        if clean_songs:
                            await evaluate(clean_songs, client)
                    except Exception as exc:
                        network_errors.append(f"faixa limpa {country}: {type(exc).__name__}: {exc}")
                        network_errors_frescos.append(network_errors[-1])
                    if any(item[3] for item in accepted):
                        found = await pick_best(client)
                        if found:
                            return found

                # Álbum (usado pelo retag, que decide a capa por álbum): as
                # demais fontes de álbuns, avaliadas com as mesmas travas.
                if deep_album_search and not track_title and q_artist and q_album:
                    try:
                        deep_results = {
                            item["collectionId"]: item
                            for item in await collect_album_results(client, country)
                            if item.get("collectionId")
                        }
                        if deep_results:
                            await evaluate({"results": list(deep_results.values())}, client)
                    except Exception as exc:
                        network_errors.append(f"álbuns {country}: {type(exc).__name__}: {exc}")
                        network_errors_frescos.append(network_errors[-1])
                    if any(item[3] for item in accepted):
                        found = await pick_best(client)
                        if found:
                            return found

                # Faixa: procura o ÁLBUM certo e confere a faixa dentro dele.
                # A busca por faixa pode trazer só outra versão (ex.: ao vivo)
                # e nunca listar a gravação do álbum pedido.
                if track_title:
                    try:
                        await search_inside_album(client, country)
                    except Exception as exc:
                        network_errors.append(f"álbum {country}: {type(exc).__name__}: {exc}")
                        network_errors_frescos.append(network_errors[-1])
                    if any(item[3] for item in accepted):
                        found = await pick_best(client)
                        if found:
                            return found

        if accepted:
            found = await pick_best(client)
            if found:
                return found
        return None

    async def search(client) -> tuple[str | None, str | None, str | None]:
        # Lojas principais primeiro; as extras só se nada foi aceito.
        # A reserva (edição/tipo/contagem divergentes) só entra depois
        # de todas as lojas, com a imagem provada a mesma arte.
        for group in [countries] + ([fallback] if fallback else []):
            found = await run_group(client, group)
            if found:
                return found
        found = await pick_reserva(client)
        if found:
            return found
        return None, None, final_reason()

    async def preencher_links(client, url: str | None) -> tuple[dict | None, bool]:
        # Links do Apple Music do candidato escolhido. Só busca se alguém
        # pediu a captura (quer_links); sem ela, nenhuma consulta extra.
        # Devolve o payload em vez de escrever na captura: com dedup, cada
        # chamador recebe a própria cópia. É um bônus: nunca derruba a capa.
        if not quer_links or not url:
            return None, True
        try:
            apple = dict((info_por_url.get(url) or {}).get("apple") or {})
            if not apple:
                return None, True
            colecao = apple.get("album_id")
            if colecao:
                pais = apple_links.pais_da_url(apple.get("album_url")) or "us"
                dados = await cached_get(
                    client,
                    "https://itunes.apple.com/lookup",
                    {"id": colecao, "entity": "song", "country": pais, "limit": 200},
                    f"lookup álbum {pais}",
                )
                if dados is None:
                    # Lookup falhou: links incompletos, resultado não
                    # pode ficar 6 h no cache como se estivesse completo.
                    return apple, False
                apple["faixas"] = apple_links.faixas_de_lookup(dados)
            return apple, True
        except Exception:
            # Bônus: sem os links a capa segue normal; o COMMENT só fica sem a linha Apple.
            return None, False

    async def search_e_anotar(client):
        # O prazo é da BUSCA da capa: os links opcionais são bônus
        # depois da capa validada e não podem descartá-la nem virar
        # falha no diário se demorarem.
        try:
            resultado = await asyncio.wait_for(search(client), timeout=prazo_busca_s)
        finally:
            if erros_novos:
                await rodar("disco", memoria.anotar, list(erros_novos), vocab)
        # Cacheável só sem erro de rede/prova indisponível: achou com
        # prova faltando ou não achou por falha não fica guardado
        # como definitivo.
        cacheavel = not network_errors
        links_payload = None
        if resultado[0]:
            try:
                links_payload, links_completos = await asyncio.wait_for(
                    preencher_links(client, resultado[0]), timeout=5
                )
                cacheavel = cacheavel and links_completos
            except (asyncio.TimeoutError, TimeoutError):
                links_payload = None  # capa entregue sem os links
                cacheavel = False  # e sem guardar incompleto por 6 h
        return resultado, links_payload, cacheavel

    async def executar_busca():
        if session is not None:
            return await search_e_anotar(session)
        fabrica = fabrica_cliente or make_async_client
        async with fabrica() as client:
            return await search_e_anotar(client)

    def _anotar_falha_diario(tipo_falha: str, motivo_falha: str, duracao: float) -> None:
        for operacao_diario, chave_op, _limiar in chaves_diario:
            diario_erros.registrar_falha(
                operacao_diario,
                "apple",
                chave_op,
                tipo=tipo_falha,
                motivo=motivo_falha,
                prazo_s=prazo_busca_s,
                duracao_s=duracao,
                fallback=fallback_capa,
            )

    inicio_busca = time.monotonic()
    try:
        resultado, links_payload, cacheavel = await executar_busca()
    except (asyncio.TimeoutError, TimeoutError):
        # Teto nomeado vencido: cai sem travar, motivo diz o prazo e
        # o diário aprende (repetido, o mesmo pedido é pulado).
        motivo = f"busca de capa Apple excedeu o prazo de {prazo_busca_s:g}s"
        if chaves_diario:
            await rodar("disco", _anotar_falha_diario, "prazo", motivo, time.monotonic() - inicio_busca)
        return (None, None, motivo), None, False
    if chaves_diario:
        duracao_busca = time.monotonic() - inicio_busca
        erros_diario = list(dict.fromkeys(network_errors_frescos))
        if resultado[0]:
            await rodar(
                "disco",
                lambda: [
                    diario_erros.registrar_sucesso(op, "apple", ch) for op, ch, _limiar in chaves_diario
                ],
            )
        elif erros_diario:
            # Sem resposta/erro temporário FRESCO aprende; ausência
            # legítima, candidato recusado, prova de imagem
            # indisponível (sem Pillow não é a Apple fora do ar) e
            # erro vindo do cache negativo não penalizam.
            tipo_falha = "prazo" if any("timeout" in erro.lower() for erro in erros_diario) else "rede"
            await rodar("disco", _anotar_falha_diario, tipo_falha, erros_diario[0], duracao_busca)
    return resultado, links_payload, cacheavel


def _numero_chave(valor: Any) -> float | str | None:
    """Número da chave do cache; tipo estranho vira texto, sem levantar."""
    if not valor:
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return str(valor)


def _entregar_links(payload: dict | None) -> None:
    """Escreve os links na captura DESTE chamador (cópia, nunca o cache)."""
    destino = apple_links.destino_atual()
    if destino is None or not payload:
        return
    copia = dict(payload)
    if isinstance(copia.get("faixas"), list):
        copia["faixas"] = list(copia["faixas"])
    destino.clear()
    destino.update(copia)


async def get_apple_hq_cover(
    session=None,
    upc: str | None = None,
    isrc: str | None = None,
    artist: str | None = None,
    album: str | None = None,
    track_title: str | None = None,
    trace: list | None = None,
    release_kind: str | None = None,
    deep_album_search: bool = False,
    album_tracks: list | None = None,
    countries: tuple | None = None,
    fallback_countries: bool = False,
    strict_edition: bool = False,
    duration: float | None = None,
    track_number: int | None = None,
    disc_number: int | None = None,
    album_track_count: int | None = None,
    album_video_count: int | None = None,
    reference_cover_url: str | None = None,
    prova_identidade: bool | None = None,
    vocabulario: VocabularioApple | None = None,
    fabrica_cliente=None,
    prazo_s: float | None = None,
    diario: DiarioErros | None = None,
    fallback_capa: str = "",
) -> tuple[str | None, str | None, str | None]:
    """Busca uma capa Apple e devolve URL, fonte e motivo se não encontrar.

    Mesma assinatura e mesmo resultado de sempre (a busca em si é
    ``_buscar_apple_hq_cover``, onde estão as regras e os parâmetros
    explicados). ``prazo_s`` padrão é ``PRAZO_BUSCA_CAPA_APPLE_S``
    (30 s nos três programas); ``diario``/``fallback_capa`` são o
    diário que aprende e o fallback que o programa usará se a Apple
    falhar. Por cima dela, reuso sem mudar o que volta:

    - pedidos idênticos em voo dividem uma busca só (faixas paralelas
      do mesmo álbum não consultam a Apple N vezes); cancelar um
      chamador não cancela a busca dos outros;
    - o resultado fica em cache limitado por sessão/fábrica: positivo
      por 6h, negativo definitivo por 15min; negativo por erro de
      rede não é guardado;
    - os links do Apple Music são entregues na captura de cada
      chamador, mesmo quando o resultado veio do dedup/cache;
    - com ``trace`` não há reuso: cada requisição é feita de verdade
      para o diagnóstico ver tudo.
    """
    pedido = {
        "session": session,
        "upc": upc,
        "isrc": isrc,
        "artist": artist,
        "album": album,
        "track_title": track_title,
        "trace": trace,
        "release_kind": release_kind,
        "deep_album_search": deep_album_search,
        "album_tracks": album_tracks,
        "countries": countries,
        "fallback_countries": fallback_countries,
        "strict_edition": strict_edition,
        "duration": duration,
        "track_number": track_number,
        "disc_number": disc_number,
        "album_track_count": album_track_count,
        "album_video_count": album_video_count,
        "reference_cover_url": reference_cover_url,
        "prova_identidade": prova_identidade,
        "vocabulario": vocabulario,
        "fabrica_cliente": fabrica_cliente,
        "prazo_s": prazo_s,
        "diario": diario,
        "fallback_capa": fallback_capa,
    }
    quer_links = apple_links.destino_atual() is not None
    if trace is not None:
        async with vigiar_async("buscando capa", servico="Apple", item=album or artist or track_title or ""):
            resultado, payload, _cacheavel = await _buscar_apple_hq_cover(**pedido, quer_links=quer_links)
        _entregar_links(payload)
        return resultado

    from ultra_core.apple import certeza, memoria

    vocab = vocabulario_de(vocabulario)
    estrito = certeza.estrito_ativo(prova_identidade, vocab)
    escopo = session if session is not None else (fabrica_cliente or make_async_client)
    chave = (
        "sessao" if session is not None else "fabrica",
        id(escopo),
        str(upc) if upc else "",
        str(isrc) if isrc else "",
        artist or "",
        album or "",
        track_title or "",
        release_kind or "",
        bool(deep_album_search),
        tuple(str(t) for t in album_tracks) if album_tracks else (),
        tuple(str(c).lower() for c in countries) if countries else ("br", "us"),
        bool(fallback_countries),
        bool(strict_edition),
        _numero_chave(duration),
        _numero_chave(track_number),
        _numero_chave(disc_number),
        _numero_chave(album_track_count),
        _numero_chave(album_video_count),
        reference_cover_url or "",
        estrito,
        vocab.nome_servico,
        vocab.artigo,
        vocab.artigo_definido,
        vocab.preposicao,
        memoria.caminho(vocab) if estrito else None,
        quer_links,
        PRAZO_BUSCA_CAPA_APPLE_S if prazo_s is None else float(prazo_s),
        id(diario) if diario is not None else vocab.env_diario,
        fallback_capa,
    )
    # O cache persistente só guarda se dá para amarrar a entrada ao
    # escopo vivo (weakref): sem isso, o id() de uma sessão morta
    # poderia ser reusado por outra e devolver resultado alheio.
    try:
        escopo_ref: Any = weakref.ref(escopo)
    except TypeError:
        escopo_ref = None

    entrada = _cache_pedidos.get(chave)
    if entrada is not None:
        expira, resultado, payload, ref_guardada = entrada
        if ref_guardada is not None and ref_guardada() is escopo and time.monotonic() < expira:
            _cache_pedidos.move_to_end(chave)
            _entregar_links(payload)
            return resultado
        del _cache_pedidos[chave]

    tarefa = _pedidos_em_voo.get(chave)
    if tarefa is None:
        tarefa = asyncio.ensure_future(_buscar_apple_hq_cover(**pedido, quer_links=quer_links))
        _pedidos_em_voo[chave] = tarefa

        def _limpar_em_voo(concluida: Any, chave: tuple = chave) -> None:
            _consumir_excecao(concluida)
            if _pedidos_em_voo.get(chave) is concluida:
                del _pedidos_em_voo[chave]

        tarefa.add_done_callback(_limpar_em_voo)
    async with vigiar_async("buscando capa", servico="Apple", item=album or artist or track_title or ""):
        resultado, payload, cacheavel = await asyncio.shield(tarefa)
    if cacheavel and escopo_ref is not None:
        ttl = _CACHE_POSITIVO_TTL_S if resultado[0] else _CACHE_NEGATIVO_TTL_S
        _cache_pedidos[chave] = (time.monotonic() + ttl, resultado, payload, escopo_ref)
        _cache_pedidos.move_to_end(chave)
        while len(_cache_pedidos) > _CACHE_PEDIDOS_MAX:
            _cache_pedidos.popitem(last=False)
    _entregar_links(payload)
    return resultado
