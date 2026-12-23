"""COMMENT com categorias e endereço fixo: o registro único dos programas.

Cada parte técnica do COMMENT tem um endereço que nunca muda (categoria
``01``--``08`` + slot dentro dela), para as informações não trocarem de
lugar a cada atualização -- download, ``tags``, ``--covers-only``,
``--tags-only``, ``lyrics`` e offline consomem o mesmo registro:

===========  =================  ============================================
Endereço     Categoria          Slots (ordem fixa)
===========  =================  ============================================
01           ORIGEM             ``fonte``
02           QUALIDADE          ``qualidade`` · ``maximo_servico`` · ``hi_res``
03           FAIXA              ``duracao`` · ``tipo`` · ``lancamento`` · ``trk_id``
04           LINKS DO SERVIÇO   ``faixa_servico`` · ``album_servico`` ·
                                ``artista_servico``
05           LINKS EXTERNOS     ``faixa_apple`` · ``album_apple``
06           CAPA               ``capa_embutida`` · ``capa``
07           LETRA              ``letra``
08           NOTAS              linhas do usuário/desconhecidas, na ordem
                                relativa dele
===========  =================  ============================================

Decisões de Eduardo (2026-12-23): o cabeçalho de categoria aparece **só
no painel** (na tag vão as linhas de sempre, na ordem canônica, sem
``01 ORIGEM``); slot vazio **colapsa** (sem ``Máx.``, o ``Hi-res:`` sobe
uma linha, mas o endereço 02.3 e os vizinhos não mudam; nada de
placeholder ``—`` na tag); nota do usuário mora sempre na categoria 08,
no fim.

Regras de montar/mesclar/ordenar (valem para todo caminho parcial --
ninguém anexa no fim à mão):

- **Troca no slot**: valor novo explícito troca o slot dele no lugar.
- **Sem valor novo, mantém o antigo**: vazio/``None``/ausente nunca
  apaga (inclui capa/letra/links Apple num re-download sem eles).
- **Duplicata de slot**: com valor novo explícito, o novo vence; sem
  novo, vale a **primeira** ocorrência (links e Apple, a mesma regra).
  Exceção da biblioteca mista: excedente de **outro serviço** no mesmo
  slot (``Faixa Tidal:`` ao lado de ``Faixa Qobuz:``) não é duplicata
  -- é informação de outro programa e é preservado com o texto exato
  na categoria 08 (fim/notas), na ordem relativa dele; duplicata do
  mesmo serviço continua caindo. Valor novo de outro serviço também
  não apaga o ocupante antigo: ele desce para a 08. É esse excedente
  preservado que continua alimentando a tag de link derivada do
  serviço dele.
- **Legado reconhecido pelo slot**, com o texto antigo preservado até a
  parte ser reescrita por outro motivo (aí sai o rótulo canônico):
  ``Cover:`` -> 06.1, ``Álbum na Apple Music:`` -> 05.2, rótulos EN
  ``Track/Album/Artist ...`` -> 04, MP3 antigo de linha única separada
  por ``" | "`` (parte só diante de rótulo técnico, como o painel já
  fazia) e o primeiro trecho sem rótulo (``Qobuz``) -> 01.1.
- **Só reordenar não é diff -- exceto no ``tags`` retroativo**:
  :func:`comparar_comentarios` compara por slot (valor, não rótulo nem
  posição), então download/parcial/offline não regravam só para
  reordenar (nada de diff fantasma em massa). Decisão de Eduardo
  (2026-12-23): o modo retroativo ``tags`` **força** a ordem canônica
  mesmo quando a única mudança é reordenar -- reordenação pura conta
  como alteração e regrava. Para isso o núcleo expõe
  :func:`precisa_reordenar_comentario`,
  :func:`precisa_canonicalizar_comentario`,
  :func:`forcar_ordem_canonica_comentario` e
  :func:`mesmo_conteudo_fora_de_ordem`: o ``tags`` regrava quando
  ``precisa_canonicalizar_comentario`` (ou o conteúdo mesclado difere
  por slot), e a segunda execução, já canônica, não muda nada.
- **Fragmento não trava**: COMMENT parcial (só capa/letra) é lido por
  slot e o próximo caminho completo preenche os slots que faltam no
  lugar certo (:func:`mesclar_comentario`).
- Se o álbum Apple novo é outro e não veio faixa Apple nova, a faixa
  Apple antiga sai junto: ela apontaria para o álbum errado (a regra
  que ``ultra_core.apple.links.mesclar`` já tinha).
- Nota nova explícita **soma** às notas antigas (ordem relativa das
  antigas, depois as novas que ainda não estavam lá); omitir nota nunca
  apaga nota.

Uso típico nos programas (todos os caminhos)::

    from ultra_core.comentario import mesclar_comentario, montar_comentario

    # Download/retroativo completo: monta a espinha e preserva o que o
    # arquivo já tinha nos slots que esta execução não trouxe.
    comentario = mesclar_comentario(
        comentario_atual,
        {
            "fonte": "Qobuz",
            "qualidade": "FLAC 24-bit / 96 kHz",
            "maximo_servico": "FLAC 24-bit / 192 kHz",  # ou None: colapsa
            "duracao": "3:45",
            "tipo": "Album",
            "lancamento": "2020-05-01",
            "trk_id": "555",
            "faixa_servico": "https://open.qobuz.com/track/555",
            "album_servico": "https://open.qobuz.com/album/999",
            "artista_servico": "https://open.qobuz.com/artist/111",
            "faixa_apple": faixa_apple_url,   # None mantém o antigo
            "album_apple": album_apple_url,
            "capa_embutida": "Apple | 3000x3000",
            "capa": "Apple/iTunes",
            "letra": "Qobuz (sincronizada, EN)",  # com ou sem "Letra:"
        },
        servico="Qobuz",
    )

    # Caminho parcial (--covers-only, lyrics, links): só o slot dele.
    comentario = mesclar_comentario(comentario_atual, {"capa": "Qobuz"},
                                    servico="Qobuz")
    # ... ou, equivalente, atualizar_comentario(atual, servico="Qobuz",
    #                                           capa="Qobuz")

    # Diff sem fantasma de reordenação:
    if not comentarios_equivalentes(antigo, novo):
        gravar(novo)

As tags de link derivadas saem sempre do COMMENT final, depois de
ordenar (``ultra_core.tags.links.urls_do_comentario`` já lê por slot,
inclusive legado EN/``na Apple Music``).

Este módulo é puro (só stdlib, sem mutagen): roda no a-Shell e em
Python 3.10--3.15, e pode ser importado pela UI para o painel agrupado.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

__all__ = [
    "CATEGORIAS_COMENTARIO",
    "CHAVES_SLOTS_COMENTARIO",
    "SLOTS_COMENTARIO",
    "CategoriaComentario",
    "DiferencaComentario",
    "GrupoComentario",
    "LinhaComentario",
    "SlotComentario",
    "agrupar_comentario",
    "analisar_comentario",
    "atualizar_comentario",
    "comentarios_equivalentes",
    "comparar_comentarios",
    "extrair_linha_comentario",
    "forcar_ordem_canonica_comentario",
    "largura_rotulo_comentario",
    "linhas_mescladas_comentario",
    "linhas_ordenadas_comentario",
    "mesclar_comentario",
    "mesmo_conteudo_fora_de_ordem",
    "montar_comentario",
    "montar_linhas_comentario",
    "ordenar_comentario",
    "precisa_canonicalizar_comentario",
    "precisa_reordenar_comentario",
    "rotulo_canonico_comentario",
    "slot_comentario",
    "slot_por_rotulo_comentario",
    "valor_do_slot_comentario",
]


@dataclass(frozen=True)
class SlotComentario:
    """Um endereço fixo do COMMENT (ex.: 02.2 ``maximo_servico``).

    ``rotulo_modelo`` é o rótulo canônico gravado na tag, com
    ``{servico}`` onde o nome do serviço entra (``Máx. no {servico}``,
    ``Faixa {servico}``); vazio só no slot ``notas`` (08), que não tem
    rótulo próprio -- cada nota guarda o texto dela.
    """

    endereco: str
    chave: str
    categoria: str
    rotulo_modelo: str = ""

    def rotulo(self, servico: str | None = None) -> str:
        """Rótulo canônico (sem ``:``); sem serviço, o modelo sem sufixo."""
        if "{servico}" not in self.rotulo_modelo:
            return self.rotulo_modelo
        nome = str(servico or "").strip()
        if nome:
            return self.rotulo_modelo.replace("{servico}", nome)
        # Sem serviço conhecido o rótulo sai sem sufixo ("Faixa:",
        # "Máx.:") e continua reconhecível na leitura; quem sabe o
        # serviço passa ``servico=`` e ganha o rótulo completo.
        return re.sub(r"\s+(?:no\s+)?\{servico\}", "", self.rotulo_modelo).strip()


@dataclass(frozen=True)
class CategoriaComentario:
    """Uma categoria do painel (ex.: 04 LINKS DO SERVIÇO) e seus slots."""

    endereco: str
    chave: str
    titulo: str
    slots: tuple[SlotComentario, ...]

    @property
    def cabecalho(self) -> str:
        """``"04 LINKS DO SERVIÇO"`` -- só painel, nunca gravado na tag."""
        return f"{self.endereco} {self.titulo}"


def _categoria(
    endereco: str, chave: str, titulo: str, slots: list[tuple[str, str]]
) -> CategoriaComentario:
    return CategoriaComentario(
        endereco=endereco,
        chave=chave,
        titulo=titulo,
        slots=tuple(
            SlotComentario(
                endereco=f"{endereco}.{indice}",
                chave=slot_chave,
                categoria=chave,
                rotulo_modelo=rotulo,
            )
            for indice, (slot_chave, rotulo) in enumerate(slots, start=1)
        ),
    )


# O registro único: categorias e slots na ordem canônica. É a fonte da
# ordem para montar/mesclar/ordenar, para o painel agrupado e para a
# comparação por slot -- nenhum outro módulo redefine esta ordem.
CATEGORIAS_COMENTARIO: tuple[CategoriaComentario, ...] = (
    _categoria("01", "origem", "ORIGEM", [("fonte", "Fonte")]),
    _categoria(
        "02",
        "qualidade",
        "QUALIDADE",
        [
            ("qualidade", "Qualidade"),
            ("maximo_servico", "Máx. no {servico}"),
            ("hi_res", "Hi-res"),
        ],
    ),
    _categoria(
        "03",
        "faixa",
        "FAIXA",
        [
            ("duracao", "Duração"),
            ("tipo", "Tipo"),
            ("lancamento", "Lançamento"),
            ("trk_id", "Trk ID"),
        ],
    ),
    _categoria(
        "04",
        "links_servico",
        "LINKS DO SERVIÇO",
        [
            ("faixa_servico", "Faixa {servico}"),
            ("album_servico", "Álbum {servico}"),
            ("artista_servico", "Artista {servico}"),
        ],
    ),
    _categoria(
        "05",
        "links_externos",
        "LINKS EXTERNOS",
        [
            ("faixa_apple", "Faixa Apple Music"),
            ("album_apple", "Álbum Apple Music"),
        ],
    ),
    _categoria(
        "06",
        "capa",
        "CAPA",
        [
            ("capa_embutida", "Capa embutida"),
            ("capa", "Capa"),
        ],
    ),
    _categoria("07", "letra", "LETRA", [("letra", "Letra")]),
    # 08 NOTAS não tem slots técnicos: o slot pseudo "notas" carrega as
    # linhas do usuário/desconhecidas na ordem relativa dele.
    CategoriaComentario(
        endereco="08",
        chave="notas",
        titulo="NOTAS",
        slots=(SlotComentario(endereco="08", chave="notas", categoria="notas"),),
    ),
)

SLOTS_COMENTARIO: tuple[SlotComentario, ...] = tuple(
    slot for categoria in CATEGORIAS_COMENTARIO for slot in categoria.slots
)
CHAVES_SLOTS_COMENTARIO: tuple[str, ...] = tuple(slot.chave for slot in SLOTS_COMENTARIO)

_SLOT_POR_CHAVE = {slot.chave: slot for slot in SLOTS_COMENTARIO}
_CATEGORIA_POR_CHAVE = {categoria.chave: categoria for categoria in CATEGORIAS_COMENTARIO}
_ORDEM_SLOT = {slot.chave: indice for indice, slot in enumerate(SLOTS_COMENTARIO)}

# Serviços conhecidos para detectar o sufixo dos rótulos e o trecho
# legado sem rótulo ("Qobuz | Trk ID: 1"). Outro serviço qualquer entra
# pelo parâmetro ``servico=`` e pelo sufixo do próprio rótulo.
_SERVICOS_CONHECIDOS = {
    "qobuz": "Qobuz",
    "tidal": "Tidal",
    "amazon music": "Amazon Music",
    "amazon": "Amazon Music",
    "deezer": "Deezer",
}


@dataclass(frozen=True)
class LinhaComentario:
    """Uma linha do COMMENT já classificada no registro.

    ``texto`` é a linha como estava gravada (legado preservado);
    ``rotulo``/``valor`` são as partes dela (nota sem rótulo tem
    ``rotulo == ""`` e ``valor == texto``); ``indice`` é a posição
    original, que mantém a ordem relativa das notas. ``slot`` é a chave
    do slot (``"notas"`` para desconhecida) e ``endereco`` o endereço
    fixo dele (``"02.2"``; ``"08"`` nas notas).
    """

    slot: str
    categoria: str
    endereco: str
    rotulo: str
    valor: str
    texto: str
    indice: int = 0
    servico_detectado: str = ""

    @property
    def tecnica(self) -> bool:
        """True se a linha ocupa um slot técnico (01--07)."""
        return self.slot != "notas"

    def linha_canonica(self, servico: str | None = None) -> str:
        """A linha com o rótulo canônico do slot (nota: o texto dela).

        É a forma que sai quando a parte é reescrita; sem reescrita,
        vale ``texto`` (legado preservado).
        """
        if not self.tecnica:
            return self.texto
        nome = servico or self.servico_detectado or None
        rotulo = _SLOT_POR_CHAVE[self.slot].rotulo(nome)
        return f"{rotulo}: {self.valor}" if self.valor else f"{rotulo}:"


@dataclass(frozen=True)
class GrupoComentario:
    """Uma categoria presente no COMMENT, com as linhas dela em ordem."""

    categoria: CategoriaComentario
    linhas: tuple[LinhaComentario, ...]

    @property
    def endereco(self) -> str:
        return self.categoria.endereco

    @property
    def titulo(self) -> str:
        return self.categoria.titulo

    @property
    def cabecalho(self) -> str:
        """``"04 LINKS DO SERVIÇO"`` -- cabeçalho só do painel."""
        return self.categoria.cabecalho


@dataclass(frozen=True)
class DiferencaComentario:
    """Um slot que mudou entre dois COMMENTs (comparação por slot).

    ``antigo``/``novo`` são os **valores** do slot (``None`` = slot
    ausente/vazio); nas notas, os textos juntos com ``"\\n"``.
    Reordenação pura e troca de rótulo legado pelo canônico com o mesmo
    valor não geram diferença.
    """

    slot: str
    endereco: str
    antigo: str | None
    novo: str | None


def slot_comentario(chave: str) -> SlotComentario:
    """O slot de ``chave``; ``ValueError`` listando as chaves válidas."""
    try:
        return _SLOT_POR_CHAVE[str(chave).strip()]
    except KeyError:
        raise ValueError(
            f"slot de COMMENT desconhecido: {chave!r} "
            f"(válidos: {', '.join(CHAVES_SLOTS_COMENTARIO)})"
        ) from None


def rotulo_canonico_comentario(slot: str | SlotComentario, servico: str | None = None) -> str:
    """Rótulo canônico do slot (sem ``:``); ``""`` para ``notas``."""
    objeto = slot if isinstance(slot, SlotComentario) else slot_comentario(slot)
    return objeto.rotulo(servico)


def largura_rotulo_comentario(servico: str | None = None) -> int:
    """Largura fixa da coluna de valores do painel.

    É a do maior rótulo canônico (``Faixa Apple Music``/``Álbum Apple
    Music``, 17; serviço de nome mais longo alarga para caber o
    ``Artista <serviço>`` dele). Não depende de quais slots estão
    presentes: sem ``Máx.``, a coluna não anda.
    """
    candidatos = [servico] if servico else ["Qobuz", "Tidal"]
    return max(
        len(slot.rotulo(nome))
        for nome in candidatos
        for slot in SLOTS_COMENTARIO
        if slot.chave != "notas"
    )


# ---------------------------------------------------------------------------
# Classificação de rótulos (canônicos e legados)
# ---------------------------------------------------------------------------
def _normalizar_rotulo(rotulo: str) -> str:
    """Rótulo para comparar: sem acento/caixa, espaços colapsados."""
    texto = unicodedata.normalize("NFKD", str(rotulo or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(texto.casefold().split()).strip(" :")


# Rótulo normalizado -> slot. Inclui os legados vivos (Cover, EN,
# "na Apple Music", sem acento) -- o texto antigo é preservado na
# leitura; o canônico só sai quando a parte é reescrita.
_ROTULOS_EXATOS: dict[str, str] = {
    "fonte": "fonte",
    "source": "fonte",
    "qualidade": "qualidade",
    "quality": "qualidade",
    "max": "maximo_servico",
    "max.": "maximo_servico",
    "maximo": "maximo_servico",
    "hi-res": "hi_res",
    "hi res": "hi_res",
    "hires": "hi_res",
    "hi-resolution": "hi_res",
    "duracao": "duracao",
    "duration": "duracao",
    "tipo": "tipo",
    "type": "tipo",
    "lancamento": "lancamento",
    "data de lancamento": "lancamento",
    "release": "lancamento",
    "release date": "lancamento",
    "trk id": "trk_id",
    "track id": "trk_id",
    "faixa apple music": "faixa_apple",
    "faixa na apple music": "faixa_apple",
    "track apple music": "faixa_apple",
    "track on apple music": "faixa_apple",
    "apple music track": "faixa_apple",
    "album apple music": "album_apple",
    "album na apple music": "album_apple",
    "album on apple music": "album_apple",
    "apple music album": "album_apple",
    "capa embutida": "capa_embutida",
    "capa incorporada": "capa_embutida",
    "embedded cover": "capa_embutida",
    "cover": "capa_embutida",  # legado do --covers-only (06.1)
    "capa": "capa",
    "fonte da capa": "capa",
    "cover source": "capa",
    "letra": "letra",
    "lyrics": "letra",
    "lyric": "letra",
}

# Prefixo normalizado -> slot, com o serviço como sufixo do rótulo
# ("faixa qobuz", "max. no tidal", "track qobuz"...). O sufixo Apple já
# caiu nos exatos acima; "faixa na apple music" idem.
_PREFIXOS_SERVICO: tuple[tuple[str, str, int], ...] = (
    # (prefixo normalizado, slot, palavras antes do nome do serviço)
    ("max. no ", "maximo_servico", 2),
    ("max no ", "maximo_servico", 2),
    ("maximo no ", "maximo_servico", 2),
    ("maximum on ", "maximo_servico", 2),
    ("maximum in ", "maximo_servico", 2),
    ("faixa ", "faixa_servico", 1),
    ("album ", "album_servico", 1),
    ("artista ", "artista_servico", 1),
    ("track ", "faixa_servico", 1),
    ("artist ", "artista_servico", 1),
)

# Rótulo pelado de link ("Faixa: https://...", "Track: https://..."):
# só vira slot de link quando o valor é URL -- "Álbum: Nome" continua
# nota do usuário.
_ROTULOS_LINK_PELADOS: dict[str, str] = {
    "faixa": "faixa_servico",
    "track": "faixa_servico",
    "album": "album_servico",
    "artista": "artista_servico",
    "artist": "artista_servico",
}


def _classificar_rotulo(rotulo: str, valor: str = "") -> tuple[str, str]:
    """(chave do slot, serviço detectado no rótulo); notas se desconhecido."""
    normalizado = _normalizar_rotulo(rotulo)
    if not normalizado or normalizado in ("http", "https"):
        return "notas", ""
    exato = _ROTULOS_EXATOS.get(normalizado)
    if exato:
        return exato, ""
    for prefixo, slot, palavras in _PREFIXOS_SERVICO:
        if normalizado.startswith(prefixo) and len(normalizado) > len(prefixo):
            sufixo = " ".join(str(rotulo).split()[palavras:]).strip()
            # "Faixa na Apple Music" já é exato; sufixo começando com
            # "na/no" é outra coisa ("Faixa na rádio") -- nota.
            if _normalizar_rotulo(sufixo).split(" ")[0] in ("na", "no", "on", "in"):
                return "notas", ""
            # Nota com rótulo parecido ("Faixa bônus: versão ao vivo")
            # não é link: slot de link exige valor URL ou serviço
            # conhecido no sufixo; "Máx. no volume: alto" idem, exige
            # serviço conhecido ou valor com cara de qualidade. Sem
            # isso a nota sumia na deduplicação do slot (devin-ai).
            servico_conhecido = _normalizar_rotulo(sufixo) in _SERVICOS_CONHECIDOS
            if slot == "maximo_servico":
                qualidade = any(
                    marca in _normalizar_rotulo(valor)
                    for marca in ("flac", "mp3", "aac", "khz", "kbps", "-bit", "bit /")
                )
                if not (servico_conhecido or qualidade):
                    return "notas", ""
            elif not (
                servico_conhecido
                or str(valor).strip().startswith(("http://", "https://"))
            ):
                return "notas", ""
            return slot, sufixo
    pelado = _ROTULOS_LINK_PELADOS.get(normalizado)
    if pelado and str(valor).strip().startswith(("http://", "https://")):
        return pelado, ""
    return "notas", ""


def slot_por_rotulo_comentario(rotulo: str, valor: str = "") -> SlotComentario | None:
    """Slot técnico de um rótulo (canônico ou legado); ``None`` se nota.

    ``valor`` só importa para o rótulo pelado de link (``Faixa:`` só é
    04.1 quando o valor é URL).
    """
    chave, _servico = _classificar_rotulo(rotulo, valor)
    return None if chave == "notas" else _SLOT_POR_CHAVE[chave]


# ---------------------------------------------------------------------------
# Leitura: COMMENT (qualquer formato já gravado) -> linhas classificadas
# ---------------------------------------------------------------------------
# " | " legado só parte diante de rótulo técnico conhecido -- em COMMENT
# multilinha as quebras já separam, e "Nota: edição | Mix: original" é
# valor, não campo novo. Mesmo critério do painel (partes_comentario).
_ROTULOS_LEGADO = (
    r"(?:Fonte|Source|Qualidade|Quality|M[áa]x\.?\s+no\s+[^:|/]{1,24}?|"
    r"Hi-?res|Dura[çc][ãa]o|Duration|Tipo|Type|Lan[çc]amento|Release|"
    r"Trk ID|Track ID|Faixa\s+[^:|/]{1,30}?|[ÁA]lbum\s+[^:|/]{1,30}?|"
    r"Artista\s+[^:|/]{1,30}?|Track\s+[^:|/]{1,30}?|Album\s+[^:|/]{1,30}?|"
    r"Artist\s+[^:|/]{1,30}?|Capa(?:\s+embutida)?|Cover(?:\s+source)?|"
    r"Letra|Lyrics)"
)
_RE_CORTE_LEGADO = re.compile(rf"\s+\|\s+(?={_ROTULOS_LEGADO}:)", re.IGNORECASE)
_RE_LINHA_ROTULADA = re.compile(r"^([^:/|]{1,48}?):(?:\s+(.*))?$", re.DOTALL)
_RE_NOTA_APOS_LINK = re.compile(r"^([^:/|]{1,48}?):\s+(https?://\S+)\s+\|\s+(.+)$", re.DOTALL)


def _valores_entrada(comentario: Any) -> list[str]:
    if comentario is None:
        return []
    if isinstance(comentario, bytes):
        return [comentario.decode("utf-8", "replace")]
    if isinstance(comentario, str):
        return [comentario]
    if isinstance(comentario, Iterable):
        return [str(v) for v in comentario if v is not None]
    return [str(comentario)]


def _segmentos_de_valor(texto: str) -> list[str]:
    """Trechos de UM valor: linhas, ou o legado ``" | "`` de linha única."""
    linhas = [linha.strip() for linha in texto.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    linhas = [linha for linha in linhas if linha]
    if len(linhas) <= 1:
        bruto = linhas[0] if linhas else ""
        trechos = _RE_CORTE_LEGADO.split(bruto) if bruto else []
    else:
        trechos = linhas
    segmentos: list[str] = []
    for trecho in trechos:
        segmentos.extend(_partir_nota_apos_link(trecho.strip()))
    return [segmento for segmento in segmentos if segmento]


_RE_NOTA_APOS_CAMPO = re.compile(
    r"^([^:/|]{1,48}?):\s+([^|]+?)\s+\|\s+(.+)$", re.DOTALL
)


def _partir_nota_apos_link(trecho: str) -> list[str]:
    """``Faixa Qobuz: https://... | Nota: x`` -> link + nota separada.

    A URL fecha o campo de link; o resto é trecho próprio (e ainda pode
    trazer ``" | "`` diante de rótulo técnico). O mesmo vale para a
    linha de letra (o valor dela nunca contém ``|``) e para a fonte de
    serviço conhecido: ``Letra: X | minha nota`` é letra + nota, nunca
    nota engolida pelo valor (devin-ai: a nota sumia na troca seguinte).
    Pipe em valor comum (``Capa: Apple | 3000x3000``) não parte nada.
    """
    casamento = _RE_NOTA_APOS_LINK.match(trecho)
    if casamento:
        rotulo, url, resto = (
            casamento.group(1).strip(),
            casamento.group(2),
            casamento.group(3).strip(),
        )
        chave, _servico = _classificar_rotulo(rotulo, url)
        if chave in (
            "faixa_servico",
            "album_servico",
            "artista_servico",
            "faixa_apple",
            "album_apple",
        ):
            return [f"{rotulo}: {url}", *_segmentos_de_valor(resto)]
        return [trecho]
    casamento = _RE_NOTA_APOS_CAMPO.match(trecho)
    if not casamento:
        return [trecho]
    rotulo, valor, resto = (
        casamento.group(1).strip(),
        casamento.group(2).strip(),
        casamento.group(3).strip(),
    )
    chave, _servico = _classificar_rotulo(rotulo, valor)
    if chave == "letra" or (
        chave == "fonte" and _normalizar_rotulo(valor) in _SERVICOS_CONHECIDOS
    ):
        return [f"{rotulo}: {valor}", *_segmentos_de_valor(resto)]
    return [trecho]


def _linha_de_segmento(
    segmento: str, indice: int, *, primeiro: bool = False
) -> LinhaComentario:
    # Nome de serviço solto só é fonte no PRIMEIRO trecho (o legado
    # "Qobuz | Trk ID: 1"); depois de outro campo é nota do usuário
    # ("Fonte: Qobuz | Tidal" não vira duas origens -- devin-ai).
    servico_solto = _SERVICOS_CONHECIDOS.get(_normalizar_rotulo(segmento))
    if primeiro and servico_solto and ":" not in segmento:
        # Primeiro trecho legado sem rótulo ("Qobuz | Trk ID: 1"): é a
        # fonte (01.1), com o texto preservado até ser reescrita.
        slot = _SLOT_POR_CHAVE["fonte"]
        return LinhaComentario(
            slot="fonte",
            categoria=slot.categoria,
            endereco=slot.endereco,
            rotulo="",
            valor=segmento,
            texto=segmento,
            indice=indice,
            servico_detectado=servico_solto,
        )
    casamento = _RE_LINHA_ROTULADA.match(segmento)
    rotulo = casamento.group(1).strip() if casamento else ""
    if casamento and len(rotulo.split()) <= 6:
        valor = (casamento.group(2) or "").strip()
        chave, servico = _classificar_rotulo(rotulo, valor)
        if chave != "notas":
            slot = _SLOT_POR_CHAVE[chave]
            return LinhaComentario(
                slot=chave,
                categoria=slot.categoria,
                endereco=slot.endereco,
                rotulo=rotulo,
                valor=valor,
                texto=segmento,
                indice=indice,
                servico_detectado=servico,
            )
        return LinhaComentario(
            slot="notas",
            categoria="notas",
            endereco="08",
            rotulo=rotulo,
            valor=valor,
            texto=segmento,
            indice=indice,
        )
    return LinhaComentario(
        slot="notas",
        categoria="notas",
        endereco="08",
        rotulo="",
        valor=segmento,
        texto=segmento,
        indice=indice,
    )


def analisar_comentario(comentario: Any) -> list[LinhaComentario]:
    """Linhas do COMMENT classificadas, na ordem gravada (com duplicatas).

    Aceita o COMMENT como gravado (uma linha por item), lista de valores
    (multi-valor do ``ler_tags``) e o MP3 antigo de linha única separada
    por ``" | "``. Nada se perde: linha desconhecida vira nota (08).
    """
    linhas: list[LinhaComentario] = []
    for valor in _valores_entrada(comentario):
        segmentos = _segmentos_de_valor(valor)
        for indice_segmento, segmento in enumerate(segmentos):
            # Serviço solto é fonte no primeiro trecho do COMMENT ou no
            # início de um valor independente com estrutura legada de
            # linha única separada por " | " (multi-valor:
            # ["Letra: X", "Qobuz | Trk ID: 555"] -- devin-ai); depois
            # de outro campo, ou abrindo nota multilinha, é nota.
            legado_pipe = "\n" not in valor.strip() and " | " in valor
            primeiro = not linhas or (
                indice_segmento == 0 and len(segmentos) > 1 and legado_pipe
            )
            linhas.append(
                _linha_de_segmento(segmento, len(linhas), primeiro=primeiro)
            )
    return linhas


def _primeiras_por_slot(
    linhas: Iterable[LinhaComentario],
) -> dict[str, LinhaComentario]:
    """Primeira ocorrência com valor de cada slot técnico."""
    primeiras: dict[str, LinhaComentario] = {}
    for linha in linhas:
        if linha.tecnica and linha.valor and linha.slot not in primeiras:
            primeiras[linha.slot] = linha
    return primeiras


def _chave_servico(nome: str) -> str:
    """Nome de serviço comparável (``Amazon`` e ``Amazon Music`` são um)."""
    normalizado = _normalizar_rotulo(nome)
    conhecido = _SERVICOS_CONHECIDOS.get(normalizado)
    return _normalizar_rotulo(conhecido) if conhecido else normalizado


# Hosts conhecidos para o link pelado ("Faixa: https://tidal.com/...")
# ou o valor novo entregue sem ``servico=``: o serviço sai da URL.
_HOSTS_SERVICO = (
    ("qobuz", "Qobuz"),
    ("tidal", "Tidal"),
    ("deezer", "Deezer"),
    ("amazon", "Amazon Music"),
    ("music.apple", "Apple Music"),
)


def _servico_da_url(valor: str) -> str:
    casamento = re.match(r"https?://([^/\s]+)", str(valor or "").strip(), re.IGNORECASE)
    if not casamento:
        return ""
    host = casamento.group(1).casefold()
    for marca, nome in _HOSTS_SERVICO:
        if marca in host:
            return _chave_servico(nome)
    return ""


def _servico_da_linha(linha: LinhaComentario) -> str:
    """Serviço dono da linha técnica (``""`` se a linha não o nomeia).

    Vem do sufixo do rótulo (``Faixa Tidal:``, ``Máx. no Qobuz:``), do
    valor da fonte (``Fonte: Tidal``/``Qobuz`` solto), do slot Apple
    ou, no link pelado, do host da URL. Slot sem serviço no nome
    (qualidade, capa, letra...) devolve ``""``: duplicata dele é
    duplicata mesmo, não excedente misto.
    """
    if linha.servico_detectado:
        return _chave_servico(linha.servico_detectado)
    if linha.slot == "fonte":
        return _chave_servico(linha.valor)
    if linha.slot in ("faixa_apple", "album_apple"):
        return _chave_servico("Apple Music")
    if linha.slot in ("faixa_servico", "album_servico", "artista_servico"):
        return _servico_da_url(linha.valor)
    return ""


def _excedentes_mistos(linhas: Iterable[LinhaComentario]) -> list[LinhaComentario]:
    """Linhas técnicas fora do slot por serem de outro serviço.

    A primeira ocorrência de cada slot é a ocupante; ocorrência
    seguinte de serviço ainda não visto naquele slot é excedente
    misto (biblioteca qobuz+tidal) e se preserva na categoria 08.
    Ocorrência do mesmo serviço já visto é duplicata e cai. Ocupante
    sem serviço nomeado (link pelado de host desconhecido) não prova
    ser do mesmo serviço do excedente: o excedente fica.
    """
    vistos: dict[str, set[str]] = {}
    excedentes: list[LinhaComentario] = []
    for linha in linhas:
        if not linha.tecnica or not linha.valor:
            continue
        servico = _servico_da_linha(linha)
        if linha.slot not in vistos:
            vistos[linha.slot] = {servico}
        elif servico and servico not in vistos[linha.slot]:
            vistos[linha.slot].add(servico)
            excedentes.append(linha)
    return excedentes


def _itens_categoria_08(
    linhas: Iterable[LinhaComentario],
) -> list[tuple[int, str]]:
    """(índice original, texto) das notas + excedentes mistos, em ordem."""
    lista = list(linhas)
    itens = [(linha.indice, linha.texto) for linha in lista if not linha.tecnica]
    itens.extend((linha.indice, linha.texto) for linha in _excedentes_mistos(lista))
    return sorted(itens)


def _notas_de(linhas: Iterable[LinhaComentario]) -> list[str]:
    """Textos da categoria 08: notas e excedentes mistos, ordem relativa."""
    return [texto for _indice, texto in _itens_categoria_08(linhas)]


def _servico_detectado(
    servico: str | None,
    *conjuntos: Iterable[LinhaComentario],
    valores: Mapping[str, str] | None = None,
) -> str | None:
    if servico and str(servico).strip():
        return str(servico).strip()
    if valores:
        fonte = _SERVICOS_CONHECIDOS.get(_normalizar_rotulo(valores.get("fonte", "")))
        if fonte:
            return fonte
    for linhas in conjuntos:
        for linha in linhas:
            if linha.servico_detectado:
                return linha.servico_detectado
            if linha.slot == "fonte":
                conhecido = _SERVICOS_CONHECIDOS.get(_normalizar_rotulo(linha.valor))
                if conhecido:
                    return conhecido
    return None


def extrair_linha_comentario(comentario: Any, slot: str) -> str | None:
    """Texto gravado da primeira ocorrência do slot; ``None`` se ausente.

    O texto vem como está no arquivo (legado inclusive) -- para o valor
    puro, :func:`valor_do_slot_comentario`.
    """
    chave = slot_comentario(slot).chave
    if chave == "notas":
        notas = _notas_de(analisar_comentario(comentario))
        return "\n".join(notas) if notas else None
    linha = _primeiras_por_slot(analisar_comentario(comentario)).get(chave)
    return linha.texto if linha else None


def valor_do_slot_comentario(comentario: Any, slot: str) -> str | None:
    """Valor da primeira ocorrência do slot (sem rótulo); ``None`` se ausente."""
    chave = slot_comentario(slot).chave
    if chave == "notas":
        notas = _notas_de(analisar_comentario(comentario))
        return "\n".join(notas) if notas else None
    linha = _primeiras_por_slot(analisar_comentario(comentario)).get(chave)
    return linha.valor if linha else None


# ---------------------------------------------------------------------------
# Ordenar e agrupar (exibição e canonicalização sem reescrever texto)
# ---------------------------------------------------------------------------
def linhas_ordenadas_comentario(comentario: Any) -> list[str]:
    """Linhas na ordem canônica, texto preservado (legado inclusive).

    Duplicata de slot: fica a primeira ocorrência -- mas excedente de
    outro serviço no mesmo slot (biblioteca mista) não cai: desce com
    o texto exato para a categoria 08. Slot vazio colapsa. Notas e
    excedentes vão para a 08, na ordem relativa deles.
    """
    linhas = analisar_comentario(comentario)
    primeiras = _primeiras_por_slot(linhas)
    ordenadas = [primeiras[chave].texto for chave in CHAVES_SLOTS_COMENTARIO if chave in primeiras]
    return [*ordenadas, *_notas_de(linhas)]


def ordenar_comentario(comentario: Any) -> str:
    """COMMENT ordenado por endereço fixo, sem reescrever texto algum.

    O MP3 antigo de linha única continua de linha única (``" | "``);
    o resto sai uma linha por item. Só ordenar não é diff -- ver
    :func:`comparar_comentarios`.
    """
    linhas = linhas_ordenadas_comentario(comentario)
    valores = _valores_entrada(comentario)
    tem_nota = any(not linha.tecnica for linha in analisar_comentario(comentario))
    if (
        not tem_nota
        and len(valores) == 1
        and "\n" not in valores[0]
        and " | " in valores[0]
    ):
        # O separador legado só fica se a forma ordenada reler igual,
        # item a item. Com nota do usuário ("Letra: X | minha nota") ou
        # excedente misto de rótulo pelado movido para depois da capa
        # ("Capa: Qobuz | Faixa: https://tidal.com/..."), a releitura
        # reuniria os itens e o link viraria parte do valor anterior:
        # sai uma linha por item, sem perder nada (devin-ai).
        candidato = " | ".join(linhas)
        if [linha.texto for linha in analisar_comentario(candidato)] == linhas:
            return candidato
    return "\n".join(linhas)


def agrupar_comentario(comentario: Any) -> list[GrupoComentario]:
    """Categorias presentes, em ordem, com as linhas de cada uma.

    Para o painel/inspect: cabeçalho de categoria só aqui (na exibição),
    linhas ordenadas pelo slot, duplicatas mantidas (o painel mostra o
    que está no arquivo), slot vazio colapsado e notas em 08 na ordem
    relativa. Não grava nada.
    """
    linhas = [
        linha for linha in analisar_comentario(comentario) if not linha.tecnica or linha.valor
    ]
    linhas.sort(key=lambda linha: (_ORDEM_SLOT[linha.slot], linha.indice))
    grupos: list[GrupoComentario] = []
    for categoria in CATEGORIAS_COMENTARIO:
        do_grupo = tuple(linha for linha in linhas if linha.categoria == categoria.chave)
        if do_grupo:
            grupos.append(GrupoComentario(categoria=categoria, linhas=do_grupo))
    return grupos


# ---------------------------------------------------------------------------
# Montar e mesclar (a escrita: rótulo canônico no slot reescrito)
# ---------------------------------------------------------------------------
def _limpar_valor(slot: str, valor: Any) -> str:
    """Valor puro de um slot: tira o rótulo se ele já veio na linha.

    Aceita o valor pelado (``"Qobuz (sincronizada)"``) e a linha pronta
    (``"Letra: Qobuz (sincronizada)"``, legado inclusive). Vazio/``None``
    vira ``""`` -- e vazio nunca apaga nem ocupa slot.
    """
    if valor is None:
        return ""
    texto = " ".join(str(valor).splitlines()).strip()
    if not texto:
        return ""
    linha = _linha_de_segmento(texto, 0)
    if linha.slot == slot and linha.rotulo:
        return linha.valor
    return texto


def _notas_explicitas(bruto: Any) -> list[str]:
    if bruto is None:
        return []
    if isinstance(bruto, str):
        return [linha.strip() for linha in bruto.splitlines() if linha.strip()]
    return [str(nota).strip() for nota in bruto if str(nota).strip()]


def _valores_explicitos(
    novo: Any,
) -> tuple[dict[str, str], list[str], list[LinhaComentario]]:
    """(slot -> valor novo, notas novas, linhas analisadas) de ``novo``.

    ``novo`` pode ser o dict slot->valor dos programas, um COMMENT/lista
    de linhas (fragmento ou completo) ou ``None``. Chave desconhecida no
    dict é erro claro (typo não vira nota silenciosa).
    """
    if novo is None:
        return {}, [], []
    if isinstance(novo, Mapping):
        desconhecidas = [str(chave) for chave in novo if str(chave) not in _SLOT_POR_CHAVE]
        if desconhecidas:
            raise ValueError(
                f"slot(s) de COMMENT desconhecido(s): {', '.join(desconhecidas)} "
                f"(válidos: {', '.join(CHAVES_SLOTS_COMENTARIO)})"
            )
        valores: dict[str, str] = {}
        for chave, bruto in novo.items():
            if str(chave) == "notas":
                continue
            valor = _limpar_valor(str(chave), bruto)
            if valor:
                valores[str(chave)] = valor
        return valores, _notas_explicitas(novo.get("notas")), []
    linhas = analisar_comentario(novo)
    valores = {chave: linha.valor for chave, linha in _primeiras_por_slot(linhas).items()}
    return valores, _notas_de(linhas), linhas


def montar_linhas_comentario(
    valores: Any = None,
    *,
    servico: str | None = None,
    notas: Any = (),
) -> list[str]:
    """Linhas canônicas a partir de valores por slot (sem cabeçalho).

    ``valores`` é o dict slot->valor (ver o exemplo no topo do módulo)
    ou linhas/COMMENT para canonicalizar o rótulo. Slot vazio colapsa;
    ``notas`` (texto ou lista) fecha na categoria 08, na ordem dada.
    """
    explicitos, notas_novas, linhas = _valores_explicitos(valores)
    nome = _servico_detectado(servico, linhas, valores=explicitos)
    saida = [
        f"{_SLOT_POR_CHAVE[chave].rotulo(nome)}: {explicitos[chave]}"
        for chave in CHAVES_SLOTS_COMENTARIO
        if chave in explicitos
    ]
    return [*saida, *notas_novas, *_notas_explicitas(notas)]


def montar_comentario(
    valores: Any = None,
    *,
    servico: str | None = None,
    notas: Any = (),
) -> str:
    """COMMENT montado do zero, uma linha por item, ordem canônica."""
    return "\n".join(montar_linhas_comentario(valores, servico=servico, notas=notas))


def _servico_explicito(
    chave: str,
    explicitos: Mapping[str, str],
    linhas_novas: list[LinhaComentario],
    nome: str | None,
) -> str:
    """Serviço dono do valor novo explícito do slot (``""`` se não nomeia).

    Sai da linha nova (quando ``novo`` veio como COMMENT), do valor da
    fonte, do host da URL ou do ``servico=`` da chamada -- é o que
    decide se o ocupante antigo é do mesmo serviço (substituído) ou
    de outro (preservado na categoria 08, biblioteca mista).
    """
    linha_nova = _primeiras_por_slot(linhas_novas).get(chave)
    if linha_nova is not None:
        servico = _servico_da_linha(linha_nova)
        if servico:
            return servico
    if chave == "fonte":
        return _chave_servico(explicitos.get(chave, ""))
    if chave in ("faixa_apple", "album_apple"):
        return _chave_servico("Apple Music")
    if chave in ("maximo_servico", "faixa_servico", "album_servico", "artista_servico"):
        return _servico_da_url(explicitos.get(chave, "")) or _chave_servico(nome or "")
    return ""


def linhas_mescladas_comentario(
    antigo: Any,
    novo: Any = None,
    *,
    servico: str | None = None,
) -> list[str]:
    """Mescla ``novo`` sobre ``antigo`` slot a slot; devolve as linhas.

    Valor novo explícito troca o slot (rótulo canônico); slot sem valor
    novo mantém a linha antiga como estava (legado preservado, vazio
    nunca apaga). Fragmento antigo (só capa/letra) ganha a espinha que
    ``novo`` trouxer, cada parte no endereço dela. Notas antigas ficam
    em 08 e nota nova soma sem duplicar texto já presente. Biblioteca
    mista: excedente de outro serviço fica na 08 e ocupante antigo de
    outro serviço deslocado por valor novo também desce para a 08 --
    nada do outro programa some na mesclagem.
    """
    linhas_antigas = analisar_comentario(antigo)
    antigas = _primeiras_por_slot(linhas_antigas)
    explicitos, notas_novas, linhas_novas = _valores_explicitos(novo)
    nome = _servico_detectado(
        servico,
        linhas_novas,
        linhas_antigas,
        valores=explicitos,
    )
    # Álbum Apple trocou e não veio faixa Apple nova: a faixa antiga
    # apontaria para o álbum errado, sai junto (regra do apple.links).
    album_novo = explicitos.get("album_apple")
    if (
        album_novo
        and "faixa_apple" not in explicitos
        and "album_apple" in antigas
        and antigas["album_apple"].valor != album_novo
    ):
        antigas.pop("faixa_apple", None)
    saida: list[str] = []
    for chave in CHAVES_SLOTS_COMENTARIO:
        if chave in explicitos:
            saida.append(f"{_SLOT_POR_CHAVE[chave].rotulo(nome)}: {explicitos[chave]}")
        elif chave in antigas:
            saida.append(antigas[chave].texto)
    # Categoria 08 final: notas antigas e excedentes mistos na ordem
    # relativa deles, mais o ocupante de outro serviço deslocado por
    # valor novo explícito. Excedente do mesmo serviço do valor novo
    # foi substituído por ele e sai (duplicata do mesmo serviço).
    servicos_explicitos = {
        chave: _servico_explicito(chave, explicitos, linhas_novas, nome)
        for chave in explicitos
    }
    indices_excedentes = {linha.indice for linha in _excedentes_mistos(linhas_antigas)}
    itens_08: list[tuple[int, str]] = []
    for linha in linhas_antigas:
        if not linha.tecnica:
            itens_08.append((linha.indice, linha.texto))
        elif linha.indice in indices_excedentes:
            novo_servico = servicos_explicitos.get(linha.slot, "")
            if not novo_servico or _servico_da_linha(linha) != novo_servico:
                itens_08.append((linha.indice, linha.texto))
    textos_08 = {texto for _indice, texto in itens_08}
    for linha in linhas_antigas:
        if not linha.tecnica or not linha.valor or linha.slot not in explicitos:
            continue
        servico_linha = _servico_da_linha(linha)
        novo_servico = servicos_explicitos.get(linha.slot, "")
        if (
            servico_linha
            and novo_servico
            and servico_linha != novo_servico
            and linha.texto not in textos_08
        ):
            itens_08.append((linha.indice, linha.texto))
            textos_08.add(linha.texto)
    notas = [texto for _indice, texto in sorted(itens_08)]
    for nota in notas_novas:
        if nota not in notas:
            notas.append(nota)
    return [*saida, *notas]


def mesclar_comentario(
    antigo: Any,
    novo: Any = None,
    *,
    servico: str | None = None,
) -> str:
    """COMMENT final: ``novo`` mesclado sobre ``antigo``, ordem canônica.

    É a função de todos os caminhos (download, retroativo, parcial):
    quem chama entrega só os slots que esta execução realmente trouxe e
    o resto do arquivo fica onde estava, no endereço de sempre.
    """
    return "\n".join(linhas_mescladas_comentario(antigo, novo, servico=servico))


def atualizar_comentario(
    antigo: Any,
    *,
    servico: str | None = None,
    **valores: Any,
) -> str:
    """``mesclar_comentario`` com os slots como palavras-chave.

    ``atualizar_comentario(atual, servico="Tidal", capa="Tidal",
    letra=linha)`` -- slot ausente/vazio mantém o antigo.
    """
    return mesclar_comentario(antigo, valores, servico=servico)


# ---------------------------------------------------------------------------
# Comparação por slot (só reordenar não é diff)
# ---------------------------------------------------------------------------
def _mapa_comparacao(comentario: Any) -> tuple[dict[str, str], tuple[str, ...]]:
    linhas = analisar_comentario(comentario)
    valores = {chave: linha.valor for chave, linha in _primeiras_por_slot(linhas).items()}
    return valores, tuple(_notas_de(linhas))


def comparar_comentarios(antigo: Any, novo: Any) -> tuple[DiferencaComentario, ...]:
    """Diferenças slot a slot entre dois COMMENTs, na ordem dos endereços.

    Compara o **valor** da primeira ocorrência de cada slot e a
    categoria 08 (notas + excedentes mistos) na ordem relativa:
    reordenação pura, separador legado ``" | "`` x linhas e rótulo
    legado x canônico com o mesmo valor não são diferença -- nada de
    diff fantasma em massa ao canonicalizar. Derrubar o excedente de
    outro serviço, ao contrário, **é** diferença (perda de conteúdo).
    """
    valores_antigos, notas_antigas = _mapa_comparacao(antigo)
    valores_novos, notas_novas = _mapa_comparacao(novo)
    diferencas: list[DiferencaComentario] = []
    for chave in CHAVES_SLOTS_COMENTARIO:
        if chave == "notas":
            continue
        antes, depois = valores_antigos.get(chave), valores_novos.get(chave)
        if antes != depois:
            diferencas.append(
                DiferencaComentario(
                    slot=chave,
                    endereco=_SLOT_POR_CHAVE[chave].endereco,
                    antigo=antes,
                    novo=depois,
                )
            )
    if notas_antigas != notas_novas:
        diferencas.append(
            DiferencaComentario(
                slot="notas",
                endereco="08",
                antigo="\n".join(notas_antigas) if notas_antigas else None,
                novo="\n".join(notas_novas) if notas_novas else None,
            )
        )
    return tuple(diferencas)


def comentarios_equivalentes(antigo: Any, novo: Any) -> bool:
    """True se os dois COMMENTs têm os mesmos slots/valores/notas."""
    return not comparar_comentarios(antigo, novo)


# ---------------------------------------------------------------------------
# Forçar a ordem canônica (modo retroativo ``tags``)
# ---------------------------------------------------------------------------
def _sequencia_enderecos(comentario: Any) -> list[str]:
    """Slots na ordem gravada (nota = ``"notas"``; slot vazio não conta).

    Excedente misto conta como ``"notas"``: o endereço dele é a
    categoria 08, então excedente já no fim está na ordem canônica e
    excedente no meio dos slots técnicos está fora de ordem.
    """
    linhas = analisar_comentario(comentario)
    indices_excedentes = {linha.indice for linha in _excedentes_mistos(linhas)}
    return [
        "notas" if linha.indice in indices_excedentes else linha.slot
        for linha in linhas
        if not linha.tecnica or linha.valor
    ]


def precisa_reordenar_comentario(comentario: Any) -> bool:
    """True se as linhas não estão na ordem dos endereços fixos.

    Nota no meio, letra antes da capa, link depois da letra: fora de
    ordem. Rótulo legado na posição certa (``Cover:`` em 06.1) **não**
    é fora de ordem -- o texto antigo é preservado até a parte ser
    reescrita por outro motivo. Duplicata de slot na posição certa
    também não é reordenação (é canonicalização, ver
    :func:`precisa_canonicalizar_comentario`).
    """
    sequencia = _sequencia_enderecos(comentario)
    canonica = sorted(sequencia, key=lambda slot: _ORDEM_SLOT[slot])
    return sequencia != canonica


def _texto_atual_normalizado(comentario: Any) -> str:
    """Texto gravado para comparar com a forma canônica forçada.

    No ramo que mantém o formato legado ``" | "`` (valor único, sem
    nota), normaliza pelos trechos que o parser reconhece -- pipe
    dentro de valor comum ("Capa embutida: Apple  |  3000x3000") é
    valor e fica como está, senão a decisão sinalizava mudança para
    sempre. Fora desse ramo, preserva as linhas físicas gravadas: nota
    separada por pipe na mesma linha ("Letra: X | minha nota") difere
    da forma canônica (nota na linha seguinte) e dispara a primeira
    gravação do ``tags``; depois de regravado, não dispara mais
    (devin-ai).
    """
    linhas = analisar_comentario(comentario)
    valores = _valores_entrada(comentario)
    tem_nota = any(not linha.tecnica for linha in linhas)
    if (
        not tem_nota
        and len(valores) == 1
        and "\n" not in valores[0]
        and " | " in valores[0]
    ):
        return " | ".join(linha.texto for linha in linhas)
    fisicas: list[str] = []
    for valor in valores:
        fisicas.extend(
            linha.strip()
            for linha in valor.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            if linha.strip()
        )
    return "\n".join(fisicas)


def forcar_ordem_canonica_comentario(comentario: Any) -> str:
    """COMMENT na ordem canônica, texto preservado (legado inclusive).

    É a forma que o modo retroativo ``tags`` grava mesmo quando nenhum
    valor novo entrou e a única mudança é a ordem (decisão de Eduardo,
    2026-12-23): reordenação pura conta como alteração nesse modo.
    Nos outros caminhos, quem decide regravar compara por slot
    (:func:`comentarios_equivalentes`) e não regrava só para reordenar.
    Idempotente: forçar de novo devolve o mesmo texto.
    """
    return ordenar_comentario(comentario)


def precisa_canonicalizar_comentario(comentario: Any) -> bool:
    """True se forçar a ordem canônica mudaria o texto gravado.

    Cobre reordenação pura, nota/excedente misto fora da categoria 08,
    duplicata do mesmo serviço (fica a primeira) e slot vazio
    (colapsa). É a decisão de regravar do ``tags`` retroativo quando
    nenhum valor novo entrou:
    ``True`` regrava na ordem canônica; na segunda execução, já
    canônico, devolve ``False`` (sem diff fantasma). Rótulo legado na
    posição certa não dispara: o texto é preservado.
    """
    return forcar_ordem_canonica_comentario(comentario) != _texto_atual_normalizado(
        comentario
    )


def mesmo_conteudo_fora_de_ordem(antigo: Any, novo: Any) -> bool:
    """True se é o mesmo conteúdo por slot, mas fora da ordem canônica.

    Distingue "só reordenou" de "mudou valor": equivalentes por slot
    (:func:`comentarios_equivalentes`) e pelo menos um dos lados fora
    da ordem dos endereços. O ``tags`` retroativo trata isso como
    alteração e regrava; os outros caminhos, não.
    """
    return comentarios_equivalentes(antigo, novo) and (
        precisa_reordenar_comentario(antigo) or precisa_reordenar_comentario(novo)
    )

