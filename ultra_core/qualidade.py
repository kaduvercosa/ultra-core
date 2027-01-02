"""Qualidade real do conteúdo: rótulos, agregação e probe do arquivo.

Regra aprovada pelo Eduardo (fatia "qualidade real em tudo", 2026-12-15):
bits/taxa/bitrate só aparecem quando são reais e conhecidos -- nunca o
teto do nível configurado no programa (o "192 kHz" fixo do tier) como se
fosse do conteúdo. Sem fonte confiável, a qualidade é
``"qualidade desconhecida"`` e a pasta não ganha qualidade falsa
(``rotulo_pasta == ""``).

Este módulo é a base única que qobuz-dl-ultra e tidal-dl-ultra consomem
para terminal, tags/COMMENT, resumo e nome de pasta:

- :class:`QualidadeReal`: uma faixa (formato/bits/taxa/bitrate/Atmos),
  com ``rotulo_curto`` (terminal/resumo), ``rotulo_longo`` (tags/COMMENT)
  e ``rotulo_pasta`` (sufixo da pasta, sem colchetes);
- :func:`agregar_qualidades`: álbum/playlist com qualidades mistas
  (``distintas``, ``grupos`` com contagem, ``tag_pasta`` até 3 distintas,
  ``linhas_resumo``/``texto_resumo``, bits/taxa só quando uniforme);
- :func:`sondar_qualidade`: probe do arquivo real com mutagen (sem
  ffprobe; funciona no iPhone/a-Shell), devolvendo ``None`` -- sem
  exceção vazando -- quando o arquivo é ilegível/ausente;
- cálculo/nome de pasta padrão (igual ao qobuz, p/ os três
  consumirem): :func:`qualidade_de_registro` (registro/API ->
  qualidade real, taxa em kHz ou Hz), :func:`valores_template_faixa`/
  :func:`valores_template_agregado` (placeholders ``{quality_tag}``
  etc. sem prometer teto no misto) e
  :func:`agregar_qualidades_de_arquivos` (organize/retroativo:
  sonda cada arquivo da pasta e agrega -- álbum misto não se divide
  nem promete a maior faixa).

Convenções de formatação:

- terminal/tags em pt-BR: vírgula decimal (``44,1kHz``), sem zeros à
  direita (``48kHz``, ``96kHz``, ``192kHz``);
- pasta com ponto decimal (aprovado): ``[FLAC 24/96]`` uniforme,
  ``[FLAC 24/96 · 16/44.1]`` misto (o formato repetido sai nas
  seguintes), ``[FLAC 24/96 · AAC 320]``, ``[ATMOS]``;
- formato com perda (AAC/MP3/...) não tem profundidade PCM: sai
  ``AAC 320 kbps``, nunca ``AAC 16bit/...`` (mesma regra histórica do
  ``sufixo_qualidade`` de ``ultra_core.biblioteca.nomes``, que delega
  para cá);
- Atmos sai ``Dolby Atmos`` (curto/longo) e ``ATMOS`` (pasta), sem
  bits/taxa/bitrate inventados do contêiner.

Limitação conhecida do probe: o mutagen não expõe sinal confiável de
Atmos num MP4/M4A (o codec ``ec-3`` pode ser Dolby Digital Plus comum
ou Atmos/JOC, e o átomo ``dec3`` não é interpretado). Por isso
:func:`sondar_qualidade` **nunca** afirma Atmos: um ``ec-3`` volta como
``EAC3`` (com bitrate se houver). Quem sabe pela API do serviço
constrói ``QualidadeReal(atmos=True)`` explicitamente.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass
from functools import total_ordering
from pathlib import Path
from typing import Any

__all__ = [
    "AgregadoQualidade",
    "QualidadeReal",
    "agregar_qualidades",
    "agregar_qualidades_de_arquivos",
    "qualidade_de_objeto",
    "qualidade_de_registro",
    "sondar_qualidade",
    "taxa_para_hz",
    "valores_template_agregado",
    "valores_template_faixa",
]

# Formatos com perda: bits/taxa do PCM de origem não são qualidade do
# arquivo -- o rótulo é por bitrate. (MP3/AAC já eram a regra do
# sufixo_qualidade; EAC3/AC3/AC4/Opus/Vorbis/WMA seguem a mesma lógica.)
_FORMATOS_COM_PERDA = frozenset({"AAC", "MP3", "EAC3", "AC3", "AC4", "OPUS", "OGG", "VORBIS", "WMA"})
# Formatos sem perda conhecidos: com bits/taxa presentes, bitrate é
# redundante e sai da forma canônica.
_FORMATOS_SEM_PERDA = frozenset({"FLAC", "ALAC", "WAV", "AIFF", "APE", "WV", "TTA", "DSF", "DFF"})
# Grafias que as APIs/contêineres usam para o mesmo formato.
_ALIASES_FORMATO = {
    "EC-3": "EAC3",
    "E-AC-3": "EAC3",
    "EC+3": "EAC3",
    "AC-3": "AC3",
    "AC-4": "AC4",
}
_FORMATOS_ATMOS = frozenset({"ATMOS", "DOLBY_ATMOS", "DOLBY ATMOS"})
# Desempate determinístico na ordenação (maior = vem antes na ordem
# maior->menor) quando classe/bits/taxa/bitrate empatam: AAC antes de
# MP3 no mesmo bitrate, FLAC antes de ALAC nos mesmos bits/taxa.
_PESO_FORMATO = {
    "FLAC": 50,
    "ALAC": 49,
    "WAV": 48,
    "AIFF": 47,
    "AAC": 40,
    "MP3": 39,
    "EAC3": 38,
    "AC3": 37,
    "AC4": 36,
    "OPUS": 35,
    "OGG": 34,
    "VORBIS": 33,
}


def _inteiro_positivo(valor: Any) -> int | None:
    """``int`` positivo de verdade, ou ``None`` (lixo não vira qualidade)."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor if valor > 0 else None
    if isinstance(valor, float) and valor > 0 and valor.is_integer():
        return int(valor)
    if isinstance(valor, str) and valor.strip().isdigit():
        return int(valor.strip()) or None
    return None


def _taxa_khz_texto(taxa_hz: int, separador_decimal: str) -> str:
    """44100 -> ``44,1``/``44.1``; 48000 -> ``48``; sem zeros à direita."""
    texto = f"{taxa_hz / 1000:.3f}".rstrip("0").rstrip(".")
    return texto.replace(".", separador_decimal)


@total_ordering
@dataclass(frozen=True)
class QualidadeReal:
    """Qualidade real e conhecida de uma faixa (nunca o teto do tier).

    Campos (todos opcionais; ``None``/``False`` = não conhecido):

    - ``formato``: ``"FLAC"``, ``"AAC"``, ``"MP3"``, ``"ALAC"``,
      ``"EAC3"``... (normalizado para maiúsculas; ``"ec-3"`` vira
      ``"EAC3"``; ``"ATMOS"``/``"Dolby Atmos"`` vira ``atmos=True``);
    - ``bits``: profundidade PCM (só faz sentido sem perda);
    - ``taxa_hz``: taxa de amostragem em Hz (``96000``, não ``96``);
    - ``bitrate_kbps``: bitrate de formato com perda (``320``);
    - ``atmos``: Dolby Atmos conhecido pela fonte (API), nunca
      deduzido de bits/taxa/bitrate.

    A construção normaliza para uma forma canônica, para a agregação
    não separar o que o rótulo junta:

    - ``atmos=True`` apaga formato/bits/taxa/bitrate (Atmos é a
      qualidade; o contêiner não vira profundidade PCM);
    - formato com perda apaga bits/taxa (``AAC`` não ganha ``16bit``);
    - bits/taxa presentes apagam o bitrate (redundante sem perda);
    - número inválido (``0``, negativo, não inteiro) vira ``None`` --
      valor sem fonte confiável não entra, em vez de virar default.
    """

    formato: str | None = None
    bits: int | None = None
    taxa_hz: int | None = None
    bitrate_kbps: int | None = None
    atmos: bool = False

    def __post_init__(self) -> None:
        formato = str(self.formato or "").strip().upper() or None
        atmos = bool(self.atmos)
        if formato in _FORMATOS_ATMOS:
            atmos = True
            formato = None
        elif formato is not None:
            formato = _ALIASES_FORMATO.get(formato, formato)
        bits = _inteiro_positivo(self.bits)
        taxa_hz = _inteiro_positivo(self.taxa_hz)
        bitrate_kbps = _inteiro_positivo(self.bitrate_kbps)
        if atmos:
            formato = bits = taxa_hz = bitrate_kbps = None
        elif formato in _FORMATOS_COM_PERDA:
            bits = taxa_hz = None
        elif bits is not None or taxa_hz is not None:
            # Sem perda (ou formato desconhecido) com bits/taxa: o
            # bitrate não acrescenta e dividiria o grupo à toa.
            bitrate_kbps = None
        object.__setattr__(self, "formato", formato)
        object.__setattr__(self, "bits", bits)
        object.__setattr__(self, "taxa_hz", taxa_hz)
        object.__setattr__(self, "bitrate_kbps", bitrate_kbps)
        object.__setattr__(self, "atmos", atmos)

    # -- estado ---------------------------------------------------------

    @property
    def conhecida(self) -> bool:
        """``False`` quando nada confiável é conhecido da faixa."""
        return bool(
            self.atmos
            or self.formato
            or self.bits is not None
            or self.taxa_hz is not None
            or self.bitrate_kbps is not None
        )

    @property
    def _com_perda(self) -> bool:
        """Rótulo por bitrate: formato com perda ou só bitrate conhecido."""
        if self.formato in _FORMATOS_COM_PERDA:
            return True
        return (
            self.formato not in _FORMATOS_SEM_PERDA
            and self.bits is None
            and self.taxa_hz is None
            and self.bitrate_kbps is not None
        )

    # -- rótulos --------------------------------------------------------

    @property
    def rotulo_curto(self) -> str:
        """Terminal/resumo: ``24bit/96kHz``, ``AAC 320 kbps``, ``Dolby Atmos``.

        Parcial não inventa o outro lado: só bits -> ``24bit``; só taxa
        -> ``96kHz``; só formato -> ``FLAC``. Desconhecida ->
        ``qualidade desconhecida``.
        """
        if self.atmos:
            return "Dolby Atmos"
        if not self.conhecida:
            return "qualidade desconhecida"
        if self._com_perda:
            if self.bitrate_kbps is not None:
                prefixo = f"{self.formato} " if self.formato else ""
                return f"{prefixo}{self.bitrate_kbps} kbps"
            return self.formato or "qualidade desconhecida"
        partes = []
        if self.bits is not None:
            partes.append(f"{self.bits}bit")
        if self.taxa_hz is not None:
            partes.append(f"{_taxa_khz_texto(self.taxa_hz, ',')}kHz")
        if partes:
            return "/".join(partes)
        return self.formato or "qualidade desconhecida"

    @property
    def rotulo_longo(self) -> str:
        """Tags/COMMENT: ``FLAC 24-bit / 96 kHz``, ``AAC 320 kbps``.

        Mesmas regras do curto (parcial não inventa, desconhecida é
        ``qualidade desconhecida``), com o formato na frente quando
        conhecido e espaçamento de texto corrido.
        """
        if self.atmos:
            return "Dolby Atmos"
        if not self.conhecida:
            return "qualidade desconhecida"
        if self._com_perda:
            return self.rotulo_curto
        partes = []
        if self.bits is not None:
            partes.append(f"{self.bits}-bit")
        if self.taxa_hz is not None:
            partes.append(f"{_taxa_khz_texto(self.taxa_hz, ',')} kHz")
        if not partes:
            return self.formato or "qualidade desconhecida"
        corpo = " / ".join(partes)
        return f"{self.formato} {corpo}" if self.formato else corpo

    @property
    def rotulo_pasta(self) -> str:
        """Sufixo da pasta, sem colchetes: ``FLAC 24/96``, ``AAC 320``, ``ATMOS``.

        Ponto decimal na taxa (``FLAC 16/44.1``, como aprovado). Sem
        taxa mas com bits: ``FLAC 24``. Só taxa: ``FLAC 96kHz`` (o
        ``kHz`` evita ler a taxa como bits). Desconhecida: ``""`` --
        pasta não ganha qualidade falsa.
        """
        if self.atmos:
            return "ATMOS"
        if not self.conhecida:
            return ""
        if self._com_perda:
            if self.bitrate_kbps is not None:
                prefixo = f"{self.formato} " if self.formato else ""
                return f"{prefixo}{self.bitrate_kbps}"
            return self.formato or ""
        if self.bits is not None and self.taxa_hz is not None:
            corpo = f"{self.bits}/{_taxa_khz_texto(self.taxa_hz, '.')}"
        elif self.bits is not None:
            corpo = f"{self.bits}" if self.formato else f"{self.bits}bit"
        elif self.taxa_hz is not None:
            corpo = f"{_taxa_khz_texto(self.taxa_hz, '.')}kHz"
        else:
            return self.formato or ""
        return f"{self.formato} {corpo}" if self.formato else corpo

    # -- ordenação ------------------------------------------------------

    def _chave_ordenacao(self) -> tuple[int, int, int, int, int, str]:
        """Maior qualidade = chave maior (``sorted(..., reverse=True)``).

        Ordem definida e documentada, da maior para a menor:

        1. sem perda (FLAC/ALAC/... ou bits/taxa conhecidos), por bits
           e depois taxa -- ``24/44,1`` vem antes de ``16/192``;
        2. Dolby Atmos (imersivo, acima do estéreo com perda, abaixo
           do PCM sem perda);
        3. com perda (AAC/MP3/...), por bitrate;
        4. desconhecida, por último.

        Empate de classe/números desempata pelo formato (AAC antes de
        MP3 no mesmo bitrate; FLAC antes de ALAC), de forma
        determinística.
        """
        if not self.conhecida:
            classe = 0
        elif self.atmos:
            classe = 2
        elif self._com_perda:
            classe = 1
        else:
            classe = 3
        return (
            classe,
            self.bits or 0,
            self.taxa_hz or 0,
            self.bitrate_kbps or 0,
            _PESO_FORMATO.get(self.formato or "", 0),
            self.formato or "",
        )

    def __lt__(self, outra: Any) -> bool:
        if not isinstance(outra, QualidadeReal):
            return NotImplemented
        return self._chave_ordenacao() < outra._chave_ordenacao()


@dataclass(frozen=True)
class AgregadoQualidade:
    """Qualidades de um álbum/playlist agregadas (misto sem mentir).

    Construa com :func:`agregar_qualidades`. ``grupos`` traz
    ``(QualidadeReal, contagem)`` da maior para a menor qualidade, com
    o grupo desconhecido -- ``(QualidadeReal(), n)`` -- por último
    quando há faixas sem qualidade conhecida; ``distintas`` ignora
    esse grupo. ``uniforme`` só é ``True`` com uma única distinta
    conhecida **e** nenhuma desconhecida: é essa a condição para
    ``bits``/``taxa_hz``/``formato``/``bitrate_kbps`` uniformes (os
    placeholders ``{bit_depth}``/``{sampling_rate}``/``{format}`` dos
    programas) terem valor; misto ou com desconhecida devolve ``None``
    em vez de prometer a qualidade de uma faixa pelas outras.

    ``tag_pasta`` descreve só as distintas **conhecidas**; com
    ``tem_desconhecida``, quem nomeia a pasta decide se renomeia --
    o agregado não esconde a desconhecida (``uniforme`` falso,
    ``desconhecidas`` contadas, resumo com a linha dela).
    """

    grupos: tuple[tuple[QualidadeReal, int], ...] = ()

    @property
    def total(self) -> int:
        """Faixas agregadas, conhecidas e desconhecidas."""
        return sum(contagem for _, contagem in self.grupos)

    @property
    def desconhecidas(self) -> int:
        """Faixas sem qualidade conhecida (``None`` ou desconhecida)."""
        return sum(contagem for qualidade, contagem in self.grupos if not qualidade.conhecida)

    @property
    def tem_desconhecida(self) -> bool:
        return self.desconhecidas > 0

    @property
    def distintas(self) -> tuple[QualidadeReal, ...]:
        """Qualidades conhecidas distintas, da maior para a menor."""
        return tuple(qualidade for qualidade, _ in self.grupos if qualidade.conhecida)

    @property
    def uniforme(self) -> bool:
        """Uma distinta conhecida e nenhuma desconhecida."""
        return len(self.distintas) == 1 and not self.tem_desconhecida

    @property
    def misto(self) -> bool:
        """Mais de uma distinta conhecida."""
        return len(self.distintas) > 1

    # -- valores uniformes (placeholders) --------------------------------

    @property
    def _unica(self) -> QualidadeReal | None:
        return self.distintas[0] if self.uniforme else None

    @property
    def formato(self) -> str | None:
        """Formato uniforme (``{format}``); misto/desconhecida -> ``None``."""
        unica = self._unica
        return unica.formato if unica else None

    @property
    def formato_comum(self) -> str | None:
        """Formato de TODAS as conhecidas, mesmo misto (``FLAC`` misto).

        ``None`` quando há troca de formato, Atmos no meio ou nenhuma
        conhecida -- é o ``{format}`` honesto da pasta mista.
        """
        distintas = self.distintas
        if not distintas or any(q.formato is None for q in distintas):
            return None
        formatos = {q.formato for q in distintas}
        return distintas[0].formato if len(formatos) == 1 else None

    @property
    def bits(self) -> int | None:
        """Bits uniformes; misto/desconhecida -> ``None``."""
        unica = self._unica
        return unica.bits if unica else None

    @property
    def bit_depth(self) -> int | None:
        """Alias de :attr:`bits` no nome do placeholder ``{bit_depth}``."""
        return self.bits

    @property
    def taxa_hz(self) -> int | None:
        """Taxa uniforme em Hz; misto/desconhecida -> ``None``."""
        unica = self._unica
        return unica.taxa_hz if unica else None

    @property
    def sampling_rate_khz(self) -> float | None:
        """Taxa uniforme em kHz (``44.1``/``96.0``) p/ ``{sampling_rate}``."""
        taxa = self.taxa_hz
        return taxa / 1000 if taxa is not None else None

    @property
    def bitrate_kbps(self) -> int | None:
        """Bitrate uniforme (AAC/MP3); misto/desconhecida -> ``None``."""
        unica = self._unica
        return unica.bitrate_kbps if unica else None

    @property
    def atmos(self) -> bool:
        """``True`` só quando uniforme e a única qualidade é Atmos."""
        unica = self._unica
        return bool(unica and unica.atmos)

    # -- pasta ------------------------------------------------------------

    @property
    def quality_tag(self) -> str:
        """Sufixo da pasta **sem** colchetes, p/ o ``{quality_tag}`` do template.

        Uniforme: ``FLAC 24/96``. Misto até 3 distintas, da maior para
        a menor, omitindo o formato repetido nas seguintes:
        ``FLAC 24/96 · 16/44.1``, ``FLAC 24/96 · AAC 320``,
        ``FLAC 24/96 · ATMOS``. Acima de 3 distintas: ``FLAC misto``
        quando todas são do mesmo formato, senão ``misto``. Sem
        nenhuma conhecida: ``""`` (o template dos programas já põe os
        colchetes -- ver :attr:`tag_pasta` para a forma com colchetes).
        """
        distintas = self.distintas
        if not distintas:
            return ""
        if len(distintas) > 3:
            formatos = {qualidade.formato for qualidade in distintas}
            if len(formatos) == 1:
                formato = distintas[0].formato
                if formato:
                    return f"{formato} misto"
            return "misto"
        partes: list[str] = []
        formato_anterior: str | None = None
        for qualidade in distintas:
            rotulo = qualidade.rotulo_pasta
            # "FLAC 24/96 · 16/44.1": o formato repetido sai; Atmos
            # (formato None) e troca de formato mantêm o rótulo inteiro.
            if (
                qualidade.formato is not None
                and qualidade.formato == formato_anterior
                and rotulo.startswith(f"{qualidade.formato} ")
            ):
                rotulo = rotulo[len(qualidade.formato) + 1 :]
            partes.append(rotulo)
            formato_anterior = qualidade.formato
        return " · ".join(partes)

    @property
    def tag_pasta(self) -> str:
        """``quality_tag`` com colchetes: ``[FLAC 24/96]``; vazia -> ``""``."""
        tag = self.quality_tag
        return f"[{tag}]" if tag else ""

    # -- resumo -----------------------------------------------------------

    def linhas_resumo(self) -> tuple[str, ...]:
        """Linhas agrupadas do resumo, com codec e plural correto.

        Ex.: ``("FLAC 24bit/96kHz · 10 faixas", "AAC 320 kbps · 1
        faixa", "qualidade desconhecida · 2 faixas")`` -- o codec entra
        na frente do rótulo curto quando ele não o traz (FLAC/ALAC);
        AAC/Atmos/desconhecida já se nomeiam.
        """
        linhas = []
        for qualidade, contagem in self.grupos:
            rotulo = qualidade.rotulo_curto
            if qualidade.formato and not qualidade._com_perda and rotulo != qualidade.formato:
                rotulo = f"{qualidade.formato} {rotulo}"
            unidade = "faixa" if contagem == 1 else "faixas"
            linhas.append(f"{rotulo} · {contagem} {unidade}")
        return tuple(linhas)

    def texto_resumo(self) -> str:
        """Resumo numa frase só (``qualidade=`` do resumo de download).

        ``FLAC 24bit/96kHz · 10 faixas · AAC 320 kbps · 2 faixas``;
        sem nenhuma faixa agregada, ``""``.
        """
        return " · ".join(self.linhas_resumo())

    def linhas_arvore(self, recuo: str = "    ") -> tuple[str, ...]:
        """Árvore indentada do resumo misto, um ramo por qualidade.

        ``├─ FLAC 24bit/96kHz · 10 faixas`` ... ``└─ AAC 320 kbps ·
        2 faixas`` -- a forma do resumo/terminal quando há mais de
        um grupo (uniforme devolve a linha única, sem ramo). Quem
        desenha escolhe o ``recuo`` p/ a largura da tela.
        """
        linhas = self.linhas_resumo()
        if len(linhas) <= 1:
            return linhas
        return tuple(
            f"{recuo}{'└─' if i == len(linhas) - 1 else '├─'} {linha}" for i, linha in enumerate(linhas)
        )


def agregar_qualidades(
    qualidades: Iterable[QualidadeReal | None],
) -> AgregadoQualidade:
    """Agrega as qualidades das faixas (``None`` = desconhecida).

    Aceita qualquer iterável (ex.: o gerador de
    :func:`sondar_qualidade` dos arquivos baixados). A ordem de
    entrada não importa: os grupos saem da maior para a menor
    qualidade, com as desconhecidas por último.
    """
    contagens: dict[QualidadeReal, int] = {}
    for qualidade in qualidades:
        if qualidade is None or not qualidade.conhecida:
            qualidade = QualidadeReal()
        contagens[qualidade] = contagens.get(qualidade, 0) + 1
    grupos = tuple(sorted(contagens.items(), key=lambda item: item[0], reverse=True))
    return AgregadoQualidade(grupos=grupos)


# ---------------------------------------------------------------------------
# Registro/template: o cálculo da pasta padrão, igual nos três programas
# ---------------------------------------------------------------------------


def _numero_positivo(valor: Any) -> float | None:
    """Número positivo de verdade (``"44,1"`` inclusive), ou ``None``."""
    if isinstance(valor, bool):
        return None
    try:
        numero = float(str(valor).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return numero if numero > 0 else None


def taxa_para_hz(valor: Any) -> int | None:
    """Taxa em kHz (``48``, ``44.1``, ``"44,1"``) ou Hz (``48000``) -> Hz.

    APIs/registros dos três programas misturam as duas unidades;
    acima de 1000 só pode ser Hz. Lixo/zero/negativo -> ``None``
    (não inventa taxa).
    """
    numero = _numero_positivo(valor)
    if numero is None:
        return None
    if numero > 1000:
        return round(numero)
    return round(numero * 1000)


def qualidade_de_registro(
    formato: Any = None,
    bit_depth: Any = None,
    sampling_rate: Any = None,
    bitrate_kbps: Any = None,
    *,
    atmos: bool = False,
) -> QualidadeReal:
    """Registro/API/tags -> :class:`QualidadeReal` (pasta ``[FLAC 24/48]``).

    ``sampling_rate`` aceita kHz ou Hz (:func:`taxa_para_hz`).
    Formato com perda não ganha bits/taxa do PCM de origem; formato
    vazio/``UNKNOWN`` é desconhecida (não inventa qualidade nem
    promete teto); codec de contêiner (``EAC3``) não vira Atmos sem
    a fonte afirmar (``atmos=True`` explícito). É a conversão única
    que qobuz/tidal/deezer consomem -- antes cada um tinha a sua.
    """
    if atmos:
        return QualidadeReal(atmos=True)
    fmt = str(formato or "").strip().upper() or None
    if fmt in (None, "UNKNOWN"):
        return QualidadeReal()
    bits = _numero_positivo(bit_depth)
    bitrate = _numero_positivo(bitrate_kbps)
    return QualidadeReal(
        formato=fmt,
        bits=int(bits) if bits else None,
        taxa_hz=taxa_para_hz(sampling_rate),
        bitrate_kbps=int(bitrate) if bitrate else None,
    )


def _khz_numero(taxa_hz: int | None) -> int | float | str:
    """``48000`` -> ``48``; ``44100`` -> ``44.1`` (``{sampling_rate}``).

    Numérico de verdade (devin #137): template com especificação
    ``{sampling_rate:.1f}`` funciona e o padrão renderiza ``48``
    sem zero à direita; desconhecida sai vazia.
    """
    if not taxa_hz:
        return ""
    khz = taxa_hz / 1000
    return int(khz) if khz.is_integer() else khz


def valores_template_faixa(qualidade: QualidadeReal | None) -> dict[str, Any]:
    """Placeholders de qualidade de UMA faixa, pela real dela.

    ``quality_tag`` é o sufixo da pasta sem colchetes (``FLAC
    24/48``, ``AAC 320``); desconhecida sai tudo vazio -- a limpeza
    do template tira o ``[]`` órfão em vez de prometer o teto.
    """
    if qualidade is None or not qualidade.conhecida:
        return {
            "quality_tag": "",
            "format": "",
            "bit_depth": "",
            "sampling_rate": "",
            "bitrate_kbps": "",
        }
    return {
        "quality_tag": qualidade.rotulo_pasta,
        "format": qualidade.formato or "",
        "bit_depth": qualidade.bits if qualidade.bits is not None else "",
        "sampling_rate": _khz_numero(qualidade.taxa_hz),
        "bitrate_kbps": qualidade.bitrate_kbps if qualidade.bitrate_kbps is not None else "",
    }


def valores_template_agregado(agregado: AgregadoQualidade) -> dict[str, Any]:
    """Placeholders da pasta do álbum/playlist, pelo agregado real.

    Uniforme: ``[FLAC 24/48]``. Misto: a tag lista as distintas
    (``FLAC 24/96 · 16/44.1``, ``FLAC misto`` acima de 3) e
    ``bit_depth``/``sampling_rate``/``bitrate_kbps`` saem vazios --
    nunca a maior faixa prometida pelas outras. ``format`` é o
    formato comum a todas as conhecidas (misto FLAC continua
    ``FLAC``). Com desconhecida ao lado, a tag descreve as
    conhecidas e os números uniformes somem (o resumo/árvore mostra
    a desconhecida). Sem nenhuma conhecida: tudo vazio.
    """
    if not agregado.distintas:
        return {
            "quality_tag": "",
            "format": "",
            "bit_depth": "",
            "sampling_rate": "",
            "bitrate_kbps": "",
        }
    return {
        "quality_tag": agregado.quality_tag,
        "format": agregado.formato_comum or "",
        "bit_depth": agregado.bit_depth if agregado.bit_depth is not None else "",
        "sampling_rate": _khz_numero(agregado.taxa_hz),
        "bitrate_kbps": agregado.bitrate_kbps if agregado.bitrate_kbps is not None else "",
    }


# ---------------------------------------------------------------------------
# Probe do arquivo real (mutagen, sem ffprobe)
# ---------------------------------------------------------------------------


def _kbps(bitrate_bps: Any) -> int | None:
    """Bits/s do mutagen -> kbps inteiro, ou ``None`` se não conhecido."""
    if isinstance(bitrate_bps, (int, float)) and bitrate_bps > 0:
        kbps = round(bitrate_bps / 1000)
        return kbps if kbps > 0 else None
    return None


def _de_flac(audio: Any) -> QualidadeReal:
    info = audio.info
    return QualidadeReal(
        formato="FLAC",
        bits=getattr(info, "bits_per_sample", None),
        taxa_hz=getattr(info, "sample_rate", None),
    )


def _de_mp3(audio: Any) -> QualidadeReal:
    # Só o bitrate: bits/taxa do PCM de origem não são qualidade do MP3.
    return QualidadeReal(
        formato="MP3",
        bitrate_kbps=_kbps(getattr(audio.info, "bitrate", None)),
    )


def _de_mp4(audio: Any) -> QualidadeReal | None:
    info = audio.info
    codec = str(getattr(info, "codec", "") or "").strip().lower()
    if not codec:
        # Contêiner sem trilha/codec de áudio conhecido (ex.: moov
        # vazio): a extensão sozinha não inventa AAC.
        return None
    bitrate_kbps = _kbps(getattr(info, "bitrate", None))
    if codec.startswith("mp4a"):
        # mp4a.40.x = AAC; mp4a.6B/69 = MP3 dentro do MP4 (objectType).
        formato = "MP3" if codec in ("mp4a.6b", "mp4a.69") else "AAC"
        # bits_per_sample/sample_rate do MP4 são do contêiner (16/44,1
        # típicos): não viram profundidade/taxa do AAC.
        return QualidadeReal(formato=formato, bitrate_kbps=bitrate_kbps)
    if codec == "alac":
        return QualidadeReal(
            formato="ALAC",
            bits=getattr(info, "bits_per_sample", None),
            taxa_hz=getattr(info, "sample_rate", None),
        )
    if codec in ("ec-3", "ac-3", "ac-4"):
        # Sem sinal confiável de Atmos no mutagen: EAC3/AC3/AC4 com o
        # bitrate que houver, atmos=False -- nunca "Dolby Atmos" nem
        # "AAC" deduzidos do contêiner.
        return QualidadeReal(
            formato=_ALIASES_FORMATO.get(codec.upper(), codec.upper()),
            bitrate_kbps=bitrate_kbps,
        )
    # Codec desconhecido: o nome que o arquivo declara é real; o
    # número que acompanha é o bitrate, se houver, senão bits/taxa.
    formato = codec.split(".")[0].upper()
    if bitrate_kbps is not None:
        return QualidadeReal(formato=formato, bitrate_kbps=bitrate_kbps)
    return QualidadeReal(
        formato=formato,
        bits=getattr(info, "bits_per_sample", None),
        taxa_hz=getattr(info, "sample_rate", None),
    )


def sondar_qualidade(caminho: str | os.PathLike[str]) -> QualidadeReal | None:
    """Qualidade real do arquivo em ``caminho``, via mutagen.

    FLAC devolve bits/taxa do STREAMINFO; MP3, o bitrate; MP4/M4A, o
    codec real da trilha (``mp4a`` -> AAC com bitrate, ``alac`` ->
    ALAC com bits/taxa, ``ec-3`` -> EAC3 **sem** afirmar Atmos -- ver
    a limitação no topo do módulo). A extensão conhecida
    (``.flac``/``.mp3``/``.m4a``/``.mp4``/``.m4b``) escolhe o parser,
    como no resto do núcleo; extensão desconhecida cai para a detecção
    do ``mutagen.File`` pelo cabeçalho. Arquivo ausente, ilegível,
    truncado ou sem trilha de áudio conhecida devolve ``None``, sem
    exceção vazando -- quem chama trata como qualidade desconhecida.
    """
    try:
        destino = str(caminho)
        extensao = Path(destino).suffix.lower()
        if extensao == ".flac":
            from mutagen.flac import FLAC

            return _de_flac(FLAC(destino))
        if extensao == ".mp3":
            from mutagen.mp3 import MP3

            return _de_mp3(MP3(destino))
        if extensao in (".m4a", ".mp4", ".m4b"):
            from mutagen.mp4 import MP4

            return _de_mp4(MP4(destino))
        import mutagen
        from mutagen.flac import FLAC
        from mutagen.mp3 import MP3
        from mutagen.mp4 import MP4

        audio = mutagen.File(destino)
        if isinstance(audio, FLAC):
            return _de_flac(audio)
        if isinstance(audio, MP3):
            return _de_mp3(audio)
        if isinstance(audio, MP4):
            return _de_mp4(audio)
        return None
    except Exception:
        # Probe é best-effort por contrato: qualquer falha de leitura/
        # parse (inclusive mutagen ausente) vira "desconhecida".
        return None


def qualidade_de_objeto(audio: Any) -> QualidadeReal | None:
    """Qualidade real de um objeto mutagen JÁ aberto (sem reparsear).

    É a metade "um parse por faixa" do probe: quem já abriu o
    arquivo para ler/gravar tags (``SessaoArquivo``) reaproveita o
    mesmo objeto em vez de ``sondar_qualidade`` abrir de novo.
    Objeto de outro tipo/sem info devolve ``None``, sem exceção.
    """
    try:
        from mutagen.flac import FLAC
        from mutagen.mp3 import MP3
        from mutagen.mp4 import MP4

        if isinstance(audio, FLAC):
            return _de_flac(audio)
        if isinstance(audio, MP3):
            return _de_mp3(audio)
        if isinstance(audio, MP4):
            return _de_mp4(audio)
    except Exception:
        return None
    return None


def agregar_qualidades_de_arquivos(
    caminhos: Iterable[str | os.PathLike[str]],
    *,
    sondar: Any = None,
) -> AgregadoQualidade:
    """Agregado sondando cada arquivo (organize/retroativo).

    É o cálculo da pasta no ``organize``: a qualidade sai dos
    arquivos que estão no disco, faixa a faixa -- uniforme vira
    ``[FLAC 24/48]``, misto lista as distintas sem prometer a
    maior, ilegível conta como desconhecida (não some nem inventa).
    ``sondar`` injetável p/ quem já tem probe cacheado por arquivo
    (um parse por faixa); o padrão é :func:`sondar_qualidade`.
    """
    probe = sondar if sondar is not None else sondar_qualidade
    return agregar_qualidades(probe(caminho) for caminho in caminhos)
