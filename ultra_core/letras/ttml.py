"""Letra estruturada e TTML opcional (sidecar), sem tocar na letra principal.

A letra principal continua sendo o LRC intercalado de sempre (original e
tradução no mesmo timestamp, o formato que o Neutron mostra uma abaixo da
outra). Este módulo só acrescenta, a partir de um modelo estruturado de
linhas (original/tradução/tempos/palavras):

- o arquivo ``.ttml`` ao lado do áudio (opt-in, ``lyrics_ttml=false`` por
  padrão): ``xml:lang`` da raiz é o idioma original, a tradução vai no
  ``<head>`` como ``ttm:translation type="subtitle"`` com
  ``automaticallyCreated`` verdadeiro só para tradução automática, cada
  linha tem ``xml:id`` e a tradução aponta para ela com ``for``; ``end``
  só aparece quando a fonte o conhece ou quando a próxima linha/palavra
  o delimita -- nenhum tempo é inventado;
- a representação da tradução nas tags, pela opção
  ``lyrics_separate_translation``: ``false`` (padrão) = juntas, original
  e tradução intercalados em ``LYRICS`` com timestamps iguais (Neutron),
  sem campo; ``true`` = separadas, original só em ``LYRICS`` e tradução
  só em ``LYRICS-<LANG>``, sem duplicar em nenhum dos dois;
- a derivação retroativa a partir do que já está gravado, sem rede e sem
  Google: só acrescenta o que deriva de forma inequívoca, nunca apaga
  nem substitui campo/arquivo existente (tradução humana existente vence
  qualquer derivação automática).

Só letra sincronizada é aceita, em qualquer hipótese: plana/TTML sem
tempos nunca vira principal, campo, ``LYRICS_TTML`` ou sidecar novo
(``only_synced_lyrics=false`` antigo não reabre); existente plana não
conta como completa e só sobe quando uma sincronizada a substitui com
segurança, sem apagar nada antes disso.

Word-by-word segue a configuração: ``lyrics_word_sync=false`` (padrão)
converte LRC estendido/TTML por palavra para linha por linha,
preservando o timestamp da linha e a tradução no mesmo timestamp;
só ``true`` explícito mantém os spans de palavra no que é gravado.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from ultra_core.letras import binilyrics, mxm_traducao
from ultra_core.letras.idiomas import uslt_lang

if TYPE_CHECKING:
    from ultra_core.letras.provedores import DestinosLetra

# Extensões de sidecar de letra que acompanham a faixa no `organize`
# dos programas (mesmo stem do áudio). O `.ttml` entra aqui para os dois
# programas moverem o relacionado junto, sem apagar nada.
EXTENSOES_SIDECAR_LETRA: tuple[str, ...] = (".lrc", ".ttml")

_IDIOMA_RE = re.compile(r"^[a-z]{2,3}(?:-[a-z0-9]{2,8})*$")
_CAMPO_TRADUCAO_RE = re.compile(r"^LYRICS-([A-Z]{2,3}(?:-[A-Z]{4})?)$")
_TAG_LRC_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
_TAG_PALAVRA_RE = re.compile(r"<(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?>")
_METADADO_LRC_RE = re.compile(r"^\[[a-zA-Z#][^]]*\]\s*$")
_OFFSET_RE = re.compile(r"^\[offset:\s*([+-]?\d+)\s*\]\s*$", re.IGNORECASE)
_PAUSA = "♪ ♪ ♪"


def normalizar_idioma(valor: object) -> str:
    """``pt-BR``/``PT_br`` -> ``pt-br``; desconhecido/inválido -> ``""``."""
    texto = str(valor or "").strip().lower().replace("_", "-")
    if texto in ("unknown", "translated", "und", "unk", "zxx"):
        return ""
    return texto if _IDIOMA_RE.fullmatch(texto) else ""


def idioma_para_xml(valor: object) -> str:
    """Idioma para ``xml:lang`` com caixa BCP 47 (``pt-BR``, ``zh-Hans``).

    Português sem região sai ``pt-BR`` (é o PT entregue pelos
    programas); ``pt-PT`` explícito fica como veio.
    """
    idioma = normalizar_idioma(valor)
    if not idioma:
        return ""
    if idioma == "pt":
        idioma = "pt-br"
    partes = idioma.split("-")
    saida = [partes[0]]
    for parte in partes[1:]:
        if len(parte) == 4 and parte.isalpha():
            saida.append(parte.capitalize())  # script: Hans, Latn
        elif len(parte) == 2 or parte.isdigit():
            saida.append(parte.upper())  # região: BR, 419
        else:
            saida.append(parte)
    return "-".join(saida)


def campo_traducao(idioma: object) -> str | None:
    """Campo só da tradução: ``pt``/``pt-BR`` -> ``LYRICS-PT``.

    A região não entra (``LYRICS-PT`` cobre pt-BR, como aprovado); o
    script entra quando muda a escrita (``zh-Hans`` -> ``LYRICS-ZH-HANS``,
    para não colidir com ``zh-Hant``). Idioma inválido/desconhecido não
    tem campo: ``None`` (a principal continua valendo sozinha).
    """
    normalizado = normalizar_idioma(idioma)
    if not normalizado:
        return None
    partes = normalizado.split("-")
    sufixo = partes[0].upper()
    for parte in partes[1:]:
        if len(parte) == 4 and parte.isalpha():
            sufixo = f"{sufixo}-{parte.upper()}"
            break
    return f"LYRICS-{sufixo}"


def eh_campo_traducao(chave: object) -> bool:
    """True para ``LYRICS-PT``/``LYRICS-ZH-HANS`` (não para LYRICS_SOURCE)."""
    return bool(_CAMPO_TRADUCAO_RE.fullmatch(str(chave or "").strip().upper()))


@dataclass(frozen=True)
class PalavraLetra:
    """Fragmento temporizado de uma linha (nem sempre uma palavra inteira)."""

    texto: str
    inicio_ms: int | None = None
    fim_ms: int | None = None
    espaco_apos: bool = False


@dataclass(frozen=True)
class LinhaLetra:
    """Uma linha: original, tradução (quando há) e tempos conhecidos."""

    texto: str
    inicio_ms: int | None = None
    fim_ms: int | None = None
    traducao: str | None = None
    palavras: tuple[PalavraLetra, ...] = ()
    agente: str | None = None
    secao: str | None = None


@dataclass(frozen=True)
class LetraEstruturada:
    """Modelo estruturado da letra entregue (principal continua o LRC).

    ``traducao_completa=False`` marca tradução da fonte que não casou
    linha a linha de forma inequívoca (timestamp sem original, duplicata
    ambígua): nesse caso campo e TTML saem só com o original, para não
    publicar tradução parcial como se fosse a tradução inteira -- a
    principal intercalada, que já tem tudo, não muda.
    """

    linhas: tuple[LinhaLetra, ...]
    idioma_original: str = ""
    idioma_traducao: str = ""
    tipo_traducao: str = ""  # "" | "humana" | "automatica"
    traducao_completa: bool = True
    agentes: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "idioma_original", normalizar_idioma(self.idioma_original))
        object.__setattr__(self, "idioma_traducao", normalizar_idioma(self.idioma_traducao))
        tipo = str(self.tipo_traducao or "").strip().lower()
        if tipo in ("automatica", "automática", "automatic"):
            tipo = "automatica"
        elif tipo:
            tipo = "humana"
        if not self.tem_traducao:
            tipo = ""
        object.__setattr__(self, "tipo_traducao", tipo)

    @property
    def tem_traducao(self) -> bool:
        return any(linha.traducao for linha in self.linhas)

    @property
    def bilingue(self) -> bool:
        return self.tem_traducao and self.traducao_completa

    @property
    def sincronizada(self) -> bool:
        return any(linha.inicio_ms is not None and linha.texto for linha in self.linhas)

    @property
    def campo_traducao(self) -> str | None:
        """Campo ``LYRICS-<LANG>`` aplicável, ou None sem tradução segura."""
        if not self.bilingue:
            return None
        return campo_traducao(self.idioma_traducao)

    def texto_traducao(self) -> str | None:
        """Só a tradução, nos mesmos timestamps da linha original.

        Sincronizada parcial mantém o alinhamento pelos timestamps.
        Sem sincronia não há campo: tradução plana nunca é gravada,
        em nenhuma hipótese.
        """
        if not self.bilingue or self.campo_traducao is None or not self.sincronizada:
            return None
        rows = [
            f"{_marca_lrc(linha.inicio_ms or 0)}{linha.traducao}"
            for linha in self.linhas
            if linha.traducao and linha.inicio_ms is not None
        ]
        return "\n".join(rows) if rows else None


def _marca_lrc(ms: int) -> str:
    ms = max(0, int(ms))
    minutos, resto = divmod(ms, 60000)
    return f"[{minutos:02d}:{resto / 1000:06.3f}]"


def _tempo_ttml(ms: int) -> str:
    """Tempo de relógio TTML válido (``00:00:01.500``), não número solto."""
    ms = max(0, int(ms))
    horas, resto = divmod(ms, 3600000)
    minutos, resto = divmod(resto, 60000)
    segundos, milis = divmod(resto, 1000)
    return f"{horas:02d}:{minutos:02d}:{segundos:02d}.{milis:03d}"


def _ms(minutos: str, segundos: str, fracao: str | None) -> int:
    return int(minutos) * 60000 + int(segundos) * 1000 + int((fracao or "0").ljust(3, "0")[:3])


def _palavras_de_lrc(texto: str) -> tuple[str, tuple[PalavraLetra, ...]]:
    """Texto visível + spans ``<mm:ss.mmm>frag`` de uma linha LRC estendida."""
    if not _TAG_PALAVRA_RE.search(texto):
        return texto.strip(), ()
    partes = _TAG_PALAVRA_RE.split(texto)
    # split com grupos: [antes, min, seg, fracao, frag, min, seg, fracao, frag...]
    visivel = partes[0]
    palavras: list[PalavraLetra] = []
    if visivel.strip():
        palavras.append(PalavraLetra(texto=visivel.strip(), espaco_apos=visivel.endswith((" ", "\t"))))
    indice = 1
    while indice + 3 < len(partes) + 1 and indice + 3 <= len(partes) - 1:
        inicio = _ms(partes[indice], partes[indice + 1], partes[indice + 2])
        fragmento = partes[indice + 3]
        visivel += fragmento
        if fragmento.strip() or fragmento:
            palavras.append(
                PalavraLetra(
                    texto=fragmento.strip(),
                    inicio_ms=inicio,
                    espaco_apos=fragmento.endswith((" ", "\t")),
                )
            )
        indice += 4
    palavras = [p for p in palavras if p.texto]
    return " ".join(visivel.split()), tuple(palavras)


@dataclass(frozen=True)
class _LinhaLrc:
    inicio_ms: int | None
    texto: str
    palavras: tuple[PalavraLetra, ...] = ()


def _analisar_lrc(texto: str) -> tuple[list[_LinhaLrc], bool]:
    """Linhas de um LRC (ou texto plano) + True se há offset não zero.

    Metadados ``[ti:]``/``[by:]``/``[la:]`` saem; várias tags na mesma
    linha viram uma linha por timestamp (refrão repetido). Linha só com
    horário é pausa e fica (texto vazio). Sem nenhum timestamp, o texto
    é plano: uma linha por verso não vazio.
    """
    linhas: list[_LinhaLrc] = []
    offset = False
    tem_timestamp = False
    planas: list[str] = []
    for bruta in str(texto or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        linha = bruta.strip().lstrip("\ufeff").strip()
        casamento_offset = _OFFSET_RE.match(linha)
        if casamento_offset:
            offset = offset or int(casamento_offset.group(1)) != 0
            continue
        tags = list(_TAG_LRC_RE.finditer(linha))
        if tags and linha.startswith("["):
            tem_timestamp = True
            resto = _TAG_LRC_RE.sub("", linha).strip()
            visivel, palavras = _palavras_de_lrc(resto)
            for tag in tags:
                linhas.append(
                    _LinhaLrc(
                        inicio_ms=_ms(tag.group(1), tag.group(2), tag.group(3)),
                        texto=visivel,
                        palavras=palavras,
                    )
                )
            continue
        if _METADADO_LRC_RE.match(linha):
            continue
        if linha:
            planas.append(linha)
    if tem_timestamp:
        return linhas, offset
    return [_LinhaLrc(inicio_ms=None, texto=plana) for plana in planas], offset


def _parear_traducao(
    originais: list[_LinhaLrc],
    traducoes: list[_LinhaLrc],
    *,
    por_posicao: bool = False,
) -> tuple[list[LinhaLetra], bool]:
    """Casa tradução com original pelo timestamp exato (ou posição, plana).

    Completa só quando toda linha traduzida casou de forma inequívoca:
    mesmo timestamp com contagens iguais casa em ordem; tradução a menos
    num timestamp com vários originais é ambígua e marca incompleta.
    ``por_posicao`` (conversão local do ``--force``): timestamps
    diferentes entre original e tradução casam pela ordem quando as
    contagens de versos úteis são iguais -- a tradução sai no timestamp
    do original (iguais, como o Neutron espera). Contagem diferente
    continua ambígua e não casa nada a mais.
    """
    if not traducoes:
        return (
            [LinhaLetra(texto=o.texto, inicio_ms=o.inicio_ms, palavras=o.palavras) for o in originais],
            True,
        )
    sincronizada = any(o.inicio_ms is not None for o in originais)
    if not sincronizada:
        if len(traducoes) != len(originais):
            return (
                [LinhaLetra(texto=o.texto) for o in originais],
                False,
            )
        return (
            [
                LinhaLetra(texto=o.texto, traducao=t.texto or None)
                for o, t in zip(originais, traducoes, strict=True)
            ],
            True,
        )
    por_tempo: dict[int, list[int]] = {}
    for indice, original in enumerate(originais):
        if original.inicio_ms is not None:
            por_tempo.setdefault(original.inicio_ms, []).append(indice)
    traducao_por_tempo: dict[int, list[str]] = {}
    completa = True
    for traducao in traducoes:
        if traducao.texto == _PAUSA:
            continue  # pausa comum (Qobuz marca nos dois lados) não é verso
        if traducao.inicio_ms is None or not traducao.texto:
            completa = False
            continue
        traducao_por_tempo.setdefault(traducao.inicio_ms, []).append(traducao.texto)
    casadas: dict[int, str] = {}
    for tempo, textos in traducao_por_tempo.items():
        indices = por_tempo.get(tempo, [])
        # Pausa (texto vazio/símbolo) não recebe tradução.
        uteis = [i for i in indices if originais[i].texto and originais[i].texto != _PAUSA]
        if len(textos) != len(uteis):
            completa = False
            continue
        for indice, texto in zip(uteis, textos, strict=True):
            casadas[indice] = texto
    if por_posicao and not completa:
        uteis = [
            indice
            for indice, o in enumerate(originais)
            if o.inicio_ms is not None and o.texto and o.texto != _PAUSA
        ]
        textos = [t.texto for t in traducoes if t.texto and t.texto != _PAUSA]
        if textos and len(textos) == len(uteis):
            casadas = dict(zip(uteis, textos, strict=True))
            completa = True
    linhas = [
        LinhaLetra(
            texto=o.texto,
            inicio_ms=o.inicio_ms,
            traducao=casadas.get(indice),
            palavras=o.palavras,
        )
        for indice, o in enumerate(originais)
    ]
    return linhas, completa


def letra_de_lrcs(
    original: str,
    traducao: str | None = None,
    *,
    idioma_original: object = "",
    idioma_traducao: object = "",
    tipo_traducao: str = "",
    parear_por_posicao: bool = False,
) -> LetraEstruturada | None:
    """Estruturada a partir do LRC original e do LRC só da tradução.

    ``None`` sem linha original aproveitável ou com ``[offset:]`` não
    zero (o deslocamento tornaria os tempos do TTML uma adivinhação).
    """
    originais, offset = _analisar_lrc(original)
    if offset or not any(o.texto for o in originais):
        return None
    traducoes: list[_LinhaLrc] = []
    if traducao:
        traducoes, offset_traducao = _analisar_lrc(traducao)
        if offset_traducao:
            traducoes = []
            linhas, _ = _parear_traducao(originais, [])
            return LetraEstruturada(
                linhas=tuple(linhas),
                idioma_original=str(idioma_original or ""),
                idioma_traducao=str(idioma_traducao or ""),
                tipo_traducao=tipo_traducao,
                traducao_completa=False,
            )
    linhas, completa = _parear_traducao(originais, traducoes, por_posicao=parear_por_posicao)
    return LetraEstruturada(
        linhas=tuple(linhas),
        idioma_original=str(idioma_original or ""),
        idioma_traducao=str(idioma_traducao or ""),
        tipo_traducao=tipo_traducao,
        traducao_completa=completa,
    )


def remover_sincronizacao_palavra_lrc(texto: str) -> str:
    """LRC linha por linha: remove tags ``<mm:ss.mmm>`` de palavra/letra.

    O Neutron só mostra LRC linha por linha; sincronização por
    palavra/letra só fica com ``lyrics_word_sync=true`` explícito.
    Timestamps de linha, pausas e o texto visível ficam intactos.
    """
    return _TAG_PALAVRA_RE.sub("", str(texto or "").lstrip("\ufeff"))


def sem_sincronizacao_palavra(letra: LetraEstruturada) -> LetraEstruturada:
    """Mesma estruturada só por linha (``lyrics_word_sync=false``).

    Spans de palavra saem; timestamp/fim da linha, tradução (no mesmo
    timestamp), agente e seção ficam. Sem span temporizado, devolve a
    própria letra (idempotente, sem cópia à toa).
    """
    if not any(palavra.inicio_ms is not None for linha in letra.linhas for palavra in linha.palavras):
        return letra
    return LetraEstruturada(
        linhas=tuple(
            LinhaLetra(
                texto=linha.texto,
                inicio_ms=linha.inicio_ms,
                fim_ms=linha.fim_ms,
                traducao=linha.traducao,
                agente=linha.agente,
                secao=linha.secao,
            )
            for linha in letra.linhas
        ),
        idioma_original=letra.idioma_original,
        idioma_traducao=letra.idioma_traducao,
        tipo_traducao=letra.tipo_traducao,
        traducao_completa=letra.traducao_completa,
        agentes=dict(letra.agentes),
    )


def texto_lrc_sincronizado_valido(texto: object) -> bool:
    """LRC sincronizado de verdade: timestamp com verso (não só pausa).

    Barreira compartilhada de gravação (tags/sessão/motor): plana,
    timestamp vazio e só ``♪ ♪ ♪`` não são letra sincronizada.
    """
    for linha in str(texto or "").splitlines():
        if not _TAG_LRC_RE.search(linha):
            continue
        resto = _TAG_PALAVRA_RE.sub("", _TAG_LRC_RE.sub("", linha)).strip()
        if resto and resto != _PAUSA:
            return True
    return False


def ttml_sincronizado_valido(texto: object) -> bool:
    """TTML com tempos de linha e verso; sem tempos/ilegível é recusado."""
    if not str(texto or "").strip():
        return False
    try:
        estruturada = letra_de_ttml(str(texto))
    except Exception:
        return False
    return bool(estruturada is not None and estruturada.sincronizada)


def ttml_sem_sincronizacao_palavra(texto: object, fonte: str = "") -> str | None:
    """TTML por palavra convertido p/ linha; None se sem tempos.

    Sem tempos por palavra, o XML original volta byte a byte --
    reconstruir pelo modelo apagaria traduções de outros idiomas.
    Com palavra, só os spans temporizados saem do próprio XML:
    traduções (todas), referências ``for``/``xml:id``, agentes e a
    marca de fonte ficam. ``fonte`` só entra sem marca gravada.
    """
    bruto = str(texto or "")
    if not bruto.strip():
        return None
    try:
        estruturada = letra_de_ttml(bruto)
    except Exception:
        return None
    if estruturada is None or not estruturada.sincronizada:
        return None
    tem_palavra = any(
        palavra.inicio_ms is not None for linha in estruturada.linhas for palavra in linha.palavras
    )
    marca = re.search(r"<!--\s*ultra-core:fonte=(.*?)\s*-->", bruto)
    if not tem_palavra:
        if marca or not fonte:
            return bruto
        return re.sub(
            r"(<head><metadata>|<metadata>|<tt\b[^>]*>)",
            lambda m: m.group(1) + f"<!-- ultra-core:fonte={fonte.replace('--', '-')} -->",
            bruto,
            count=1,
        )
    try:
        import io

        for _evento, (prefixo, uri) in ET.iterparse(io.StringIO(bruto), events=("start-ns",)):
            if re.fullmatch(r"ns\d+", prefixo or ""):
                continue  # prefixo reservado do ElementTree: ele atribui
            try:
                ET.register_namespace(prefixo, uri)
            except ValueError:
                continue
        raiz = ET.fromstring(bruto, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    except Exception:
        return None

    def _local(tag: object) -> str:
        return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""

    for elemento in raiz.iter():
        for chave in list(elemento.attrib):
            if chave.rsplit("}", 1)[-1] == "timing":
                elemento.attrib[chave] = "Line"
        if _local(elemento.tag) != "p":
            continue
        anterior = None
        for filho in list(elemento):
            if _local(filho.tag) != "span":
                anterior = filho
                continue
            papel = next(
                (valor for chave, valor in filho.attrib.items() if chave.rsplit("}", 1)[-1] == "role"),
                "",
            )
            if papel in {"x-translation", "x-roman"}:
                # Tradução/romanização inline: elemento fica, só a
                # temporização de palavra sai.
                for chave in list(filho.attrib):
                    if chave.rsplit("}", 1)[-1] in {"begin", "end", "dur"}:
                        del filho.attrib[chave]
                anterior = filho
                continue
            texto_filho = "".join(filho.itertext()) + (filho.tail or "")
            elemento.remove(filho)
            if anterior is None:
                elemento.text = (elemento.text or "") + texto_filho
            else:
                anterior.tail = (anterior.tail or "") + texto_filho
    convertido = ET.tostring(raiz, encoding="unicode", xml_declaration=True)
    if not marca and fonte:
        convertido = re.sub(
            r"(<head><metadata>|<metadata>|<tt\b[^>]*>)",
            lambda m: m.group(1) + f"<!-- ultra-core:fonte={fonte.replace('--', '-')} -->",
            convertido,
            count=1,
        )
    return convertido + ("\n" if bruto.endswith("\n") else "")


def _palavras_reconstroem_texto(palavras: list[PalavraLetra], texto: str) -> bool:
    """True se os fragmentos, na ordem, remontam o verso inteiro.

    Span parcial (só parte do verso temporizada, sem os trechos de
    fora) não reconstrói: renderizar só os fragmentos omitiria
    texto, então o verso sai inteiro no tempo da linha.
    """
    reconstruido = "".join(
        palavra.texto + (" " if palavra.espaco_apos and posicao < len(palavras) - 1 else "")
        for posicao, palavra in enumerate(palavras)
    )
    return " ".join(reconstruido.split()) == " ".join(texto.split())


def texto_original_lrc(letra: LetraEstruturada, *, com_palavras: bool = False) -> str:
    """Só o original sincronizado (representação separada em ``LYRICS``)."""
    if not letra.sincronizada:
        return ""
    linhas: list[str] = []
    for linha in letra.linhas:
        marca = _marca_lrc(linha.inicio_ms) if linha.inicio_ms is not None else ""
        if not linha.texto:
            if marca:
                linhas.append(marca)  # pausa temporizada fica
            continue
        texto = linha.texto
        palavras = [palavra for palavra in linha.palavras if palavra.texto]
        if (
            com_palavras
            and any(palavra.inicio_ms is not None for palavra in palavras)
            and _palavras_reconstroem_texto(palavras, linha.texto)
        ):
            pedacos: list[str] = []
            for posicao, palavra in enumerate(palavras):
                if palavra.inicio_ms is not None:
                    pedacos.append(f"<{_marca_lrc(palavra.inicio_ms)[1:-1]}>{palavra.texto}")
                else:
                    pedacos.append(palavra.texto)
                if palavra.espaco_apos and posicao < len(palavras) - 1:
                    pedacos.append(" ")
            texto = "".join(pedacos)
        linhas.append(f"{marca}{texto}")
    return "\n".join(linhas)


def texto_principal_lrc(
    letra: LetraEstruturada, *, separada: bool = False, com_palavras: bool = False
) -> str:
    """Principal LRC conforme a representação escolhida.

    ``separada=False`` (padrão, juntas): original e tradução
    intercalados no mesmo timestamp. ``separada=True``: só o original
    (a tradução vai só no campo ``LYRICS-<LANG>``). Sem sincronia
    devolve vazio: principal plana nunca é produzida para gravação.
    ``com_palavras`` (só com ``lyrics_word_sync=true``) renderiza os
    spans temporizados como LRC estendido (``<mm:ss.mmm>frag``); sem
    ele, linha por linha (padrão Neutron).
    """
    if separada and letra.bilingue:
        return texto_original_lrc(letra, com_palavras=com_palavras)
    if not letra.sincronizada:
        return ""
    linhas: list[str] = []
    for linha in letra.linhas:
        marca = _marca_lrc(linha.inicio_ms) if linha.inicio_ms is not None else ""
        if not linha.texto:
            if marca:
                linhas.append(marca)  # pausa temporizada fica
            continue
        texto = linha.texto
        palavras = [palavra for palavra in linha.palavras if palavra.texto]
        if (
            com_palavras
            and any(palavra.inicio_ms is not None for palavra in palavras)
            and _palavras_reconstroem_texto(palavras, linha.texto)
        ):
            pedacos: list[str] = []
            for posicao, palavra in enumerate(palavras):
                if palavra.inicio_ms is not None:
                    pedacos.append(f"<{_marca_lrc(palavra.inicio_ms)[1:-1]}>{palavra.texto}")
                else:
                    pedacos.append(palavra.texto)
                if palavra.espaco_apos and posicao < len(palavras) - 1:
                    pedacos.append(" ")
            texto = "".join(pedacos)
        linhas.append(f"{marca}{texto}")
        if linha.traducao and letra.bilingue:
            linhas.append(f"{marca}{linha.traducao}")
    return "\n".join(linhas)


def separar_principal_intercalada(
    principal: object,
    *,
    idioma: object = "",
    tipo_traducao: str = "",
    campo_explicito: object = None,
    texto_traducao_explicito: object = None,
) -> tuple[str, str, str] | None:
    """(original, campo, tradução) sem duplicar, ou ``None`` se ambíguo.

    Representação separada (``lyrics_separate_translation=true``):
    principal juntas inequívoca vira original em ``LYRICS`` + tradução
    em ``LYRICS-<LANG>``, preservando as linhas brutas (word tags e
    pausas). Principal já só original + campo explícito sincronizado
    volta como está. Tradução explícita diferente da intercalada é
    alternativa: devolve ``None`` para o chamador preservar as duas
    em vez de descartar uma. Sem idioma da tradução conhecido e sem
    campo explícito que case com a segunda linha de cada par, não
    adivinha o campo.
    """
    texto = str(principal or "")
    if not texto_lrc_sincronizado_valido(texto):
        return None
    campo = str(campo_explicito or "").strip().upper() or None
    traducao_explicita = str(texto_traducao_explicito or "")
    if campo is not None and not eh_campo_traducao(campo):
        campo = None
        traducao_explicita = ""
    if campo and not texto_lrc_sincronizado_valido(traducao_explicita):
        campo = None
        traducao_explicita = ""
    # Linhas brutas agrupadas por timestamp, na ordem gravada.
    grupos: dict[int, list[str]] = {}
    ordem: list[int] = []
    metadados: list[str] = []
    for bruta in texto.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        linha = bruta.strip().lstrip("\ufeff").strip()
        if not linha:
            continue
        offset = _OFFSET_RE.match(linha)
        if _METADADO_LRC_RE.match(linha) or offset:
            if offset is not None and int(offset.group(1)) != 0:
                return None
            metadados.append(linha)
            continue
        tags = list(_TAG_LRC_RE.finditer(linha))
        if not tags or not linha.startswith("["):
            return None  # verso plano misturado: ambíguo
        resto = _TAG_LRC_RE.sub("", linha).strip()
        for tag in tags:
            tempo = _ms(tag.group(1), tag.group(2), tag.group(3))
            if tempo not in grupos:
                grupos[tempo] = []
                ordem.append(tempo)
            grupos[tempo].append(f"{_marca_lrc(tempo)}{resto}" if resto else _marca_lrc(tempo))
    if any(len(grupo) > 2 for grupo in grupos.values()):
        return None
    pares = [(tempo, grupo) for tempo, grupo in ((t, grupos[t]) for t in ordem) if len(grupo) == 2]
    if not pares:
        # Já separada (só original) + campo explícito: nada a mover.
        if campo and traducao_explicita:
            return texto.strip(), campo, traducao_explicita.strip()
        return None
    # Par precisa ser original+tradução inequívoco (mesma regra da
    # derivação): textos visíveis diferentes, sem pausa como verso.
    for _tempo, grupo in pares:
        visiveis = [_palavras_de_lrc(_TAG_LRC_RE.sub("", linha).strip())[0] for linha in grupo]
        if not all(visiveis) or visiveis[0] == visiveis[1] or _PAUSA in visiveis:
            return None
    original = "\n".join([*metadados, *(grupos[tempo][0] for tempo in ordem)])
    traducao_derivada = "\n".join(grupo[1] for _tempo, grupo in pares)
    if campo and traducao_explicita:
        # Explícita só separa se for a mesma tradução intercalada
        # (verso/tempo); diferente é alternativa e fica preservada.
        recebida = [
            (linha.inicio_ms, linha.texto) for linha in _analisar_lrc(traducao_explicita)[0] if linha.texto
        ]
        esperada = [
            (linha.inicio_ms, linha.texto) for linha in _analisar_lrc(traducao_derivada)[0] if linha.texto
        ]
        if recebida != esperada:
            return None
        # Mesmos versos/tempos de linha: fica a versão com tempos
        # por palavra; as duas com marcas divergentes é ambíguo.
        explicita_tem_palavra = bool(_TAG_PALAVRA_RE.search(traducao_explicita))
        derivada_tem_palavra = bool(_TAG_PALAVRA_RE.search(traducao_derivada))
        if explicita_tem_palavra and derivada_tem_palavra:
            # Compara palavras/tempos interpretados: precisão do
            # timestamp ([00:01.00] x [00:01.000]) não é divergência.
            def _assinatura(texto_traducao: str) -> list[tuple[object, ...]]:
                return [
                    (
                        linha.inicio_ms,
                        linha.texto,
                        tuple((palavra.texto, palavra.inicio_ms) for palavra in linha.palavras),
                    )
                    for linha in _analisar_lrc(texto_traducao)[0]
                    if linha.texto
                ]

            if _assinatura(traducao_explicita) != _assinatura(traducao_derivada):
                return None
            return original, campo, traducao_explicita.strip()
        if derivada_tem_palavra:
            return original, campo, traducao_derivada
        return original, campo, traducao_explicita.strip()
    derivada = derivar_de_principal(texto, idioma=idioma, tipo_traducao=tipo_traducao)
    if derivada is None or not derivada.bilingue or derivada.campo_traducao is None:
        return None
    return original, derivada.campo_traducao, traducao_derivada


def com_traducao(
    letra: LetraEstruturada,
    traducao: str,
    *,
    idioma_traducao: object = "",
    tipo_traducao: str = "",
) -> LetraEstruturada | None:
    """Mesma estruturada + tradução pareada, sem perder spans/fins/agentes.

    Usado pela tradução automática: a candidata da fonte já traz tempos
    por palavra e fins conhecidos que o LRC principal (por linha) não
    carrega. ``None`` se a tradução não casa de forma inequívoca.
    """
    traducoes, offset = _analisar_lrc(traducao)
    if offset or not traducoes:
        return None
    sincronizada = any(linha.inicio_ms is not None for linha in letra.linhas)
    casadas: dict[int, str] = {}
    if sincronizada:
        por_tempo: dict[int, list[str]] = {}
        for item in traducoes:
            if item.texto == _PAUSA:
                continue
            if item.inicio_ms is None or not item.texto:
                return None
            por_tempo.setdefault(item.inicio_ms, []).append(item.texto)
        uteis_por_tempo: dict[int, list[int]] = {}
        for indice, linha in enumerate(letra.linhas):
            if linha.inicio_ms is not None and linha.texto and linha.texto != _PAUSA:
                uteis_por_tempo.setdefault(linha.inicio_ms, []).append(indice)
        for tempo, textos in por_tempo.items():
            indices = uteis_por_tempo.get(tempo, [])
            if len(textos) != len(indices):
                return None
            for indice, texto in zip(indices, textos, strict=True):
                casadas[indice] = texto
    else:
        textos = [item.texto for item in traducoes if item.texto]
        uteis = [i for i, linha in enumerate(letra.linhas) if linha.texto]
        if len(textos) != len(uteis):
            return None
        casadas = dict(zip(uteis, textos, strict=True))
    if not casadas:
        return None
    linhas = tuple(
        LinhaLetra(
            texto=linha.texto,
            inicio_ms=linha.inicio_ms,
            fim_ms=linha.fim_ms,
            traducao=casadas.get(indice, linha.traducao),
            palavras=linha.palavras,
            agente=linha.agente,
            secao=linha.secao,
        )
        for indice, linha in enumerate(letra.linhas)
    )
    return LetraEstruturada(
        linhas=linhas,
        idioma_original=letra.idioma_original,
        idioma_traducao=str(idioma_traducao or ""),
        tipo_traducao=tipo_traducao,
        traducao_completa=True,
        agentes=dict(letra.agentes),
    )


def letra_de_ttml(
    documento: binilyrics.TTMLDocument | str | bytes,
    *,
    idioma_traducao: object = "",
    tipo_traducao: str = "",
) -> LetraEstruturada | None:
    """Estruturada de um TTML da fonte, preservando spans/agentes/seções.

    Só entra a tradução do idioma escolhido (a mesma que foi para a
    principal); sem escolha, nenhuma tradução entra -- outra língua não
    substitui a pedida. O tipo (humana/automática) vem da marca do
    próprio TTML quando quem chama não informa.
    """
    doc = documento if isinstance(documento, binilyrics.TTMLDocument) else binilyrics.parse_ttml(documento)
    escolhido = str(idioma_traducao or "")
    textos = doc.translations.get(escolhido, {}) if escolhido else {}
    if not escolhido and len(doc.translations) == 1:
        # Única tradução presente é inequívoca mesmo sem indicação.
        escolhido, textos = next(iter(doc.translations.items()))
    if escolhido and not textos:
        # pt casa pt-BR (e vice-versa) pela base; outra língua, nunca.
        base = normalizar_idioma(escolhido).split("-")[0]
        for idioma_doc, bucket in doc.translations.items():
            if normalizar_idioma(idioma_doc).split("-")[0] == base and bucket:
                escolhido = idioma_doc
                textos = bucket
                break
    linhas: list[LinhaLetra] = []
    for linha in doc.lines:
        if not linha.text:
            continue
        palavras = tuple(
            PalavraLetra(
                texto=span.text,
                inicio_ms=span.begin,
                fim_ms=span.end,
                espaco_apos=span.space_after,
            )
            for span in linha.spans
            if span.text
        )
        linhas.append(
            LinhaLetra(
                texto=linha.text,
                inicio_ms=linha.begin,
                fim_ms=linha.end,
                traducao=textos.get(linha.id) or None,
                palavras=palavras,
                agente=linha.agent,
                secao=linha.section,
            )
        )
    if not linhas:
        return None
    tipo = tipo_traducao
    if escolhido and textos and not tipo:
        tipo = "automatica" if binilyrics.translation_is_automatic(doc, escolhido) else "humana"
    return LetraEstruturada(
        linhas=tuple(linhas),
        idioma_original=doc.language or "",
        idioma_traducao=escolhido if textos else "",
        tipo_traducao=tipo,
        traducao_completa=True,
        agentes=dict(doc.agents),
    )


def reconciliar_idioma_estruturada(letra: LetraEstruturada) -> LetraEstruturada:
    """Idiomas da estruturada reconciliados com os versos (motor e retroativo).

    Detecção confiante pelo texto (palavras comuns, evidência mínima
    do ``mxm_traducao``) vence o rótulo da fonte, no original e na
    tradução separados: tradução EN rotulada PT vira EN antes de
    qualquer comparação de classe, e PT rotulada EN vira PT. Mesma
    base detectada preserva a região do rótulo (pt-BR); sem evidência
    suficiente, o rótulo fica como veio -- nada é inventado.
    """
    detectado_original = mxm_traducao.detectar_idioma_confiante(
        [linha.texto for linha in letra.linhas if linha.texto]
    )
    detectado_traducao = mxm_traducao.detectar_idioma_confiante(
        [linha.traducao for linha in letra.linhas if linha.traducao]
    )
    idioma_original = letra.idioma_original
    if detectado_original and mxm_traducao.lang_base(idioma_original) != detectado_original:
        idioma_original = detectado_original
    idioma_traducao = letra.idioma_traducao
    if detectado_traducao and mxm_traducao.lang_base(idioma_traducao) != detectado_traducao:
        idioma_traducao = detectado_traducao
    if idioma_original == letra.idioma_original and idioma_traducao == letra.idioma_traducao:
        return letra
    return replace(letra, idioma_original=idioma_original, idioma_traducao=idioma_traducao)


def reconciliar_idiomas_ttml(doc: binilyrics.TTMLDocument) -> binilyrics.TTMLDocument:
    """Rótulos ``xml:lang`` do TTML reconciliados com os versos.

    Vale antes de escolher a tradução e de comparar classes: raiz
    rotulada PT com versos EN não bloqueia a tradução, e tradução EN
    rotulada PT não ganha a prioridade do alvo. Mesma base detectada
    preserva o rótulo (região); colisão de duas traduções no mesmo
    idioma reconciliado fica com a humana (antes de cobertura/rótulo),
    sem misturar versos das duas.
    """
    detectado_raiz = mxm_traducao.detectar_idioma_confiante([linha.text for linha in doc.lines if linha.text])
    language = doc.language
    if detectado_raiz and mxm_traducao.lang_base(language) != detectado_raiz:
        language = detectado_raiz
    translations: dict[str, dict[str, str]] = {}
    translation_meta: dict[str, dict[str, bool]] = {}
    # Colisão no mesmo idioma reconciliado: humana vence automática
    # antes de cobertura/rótulo (como o parser já faz com rótulos
    # iguais); depois maior cobertura, empate o rótulo certo.
    forca_escolhida: dict[str, tuple[bool, int, bool]] = {}
    ids_linhas = {linha.id for linha in doc.lines if linha.text}
    for idioma_rotulo, textos in doc.translations.items():
        # Bloco sem versos não vazios de linhas utilizáveis não
        # elimina tradução preenchida na colisão (humana vazia não
        # vence automática com versos).
        textos = {chave: valor for chave, valor in textos.items() if valor.strip() and chave in ids_linhas}
        if not textos:
            continue
        detectado = mxm_traducao.detectar_idioma_confiante(list(textos.values()))
        idioma_final = idioma_rotulo
        if detectado and mxm_traducao.lang_base(idioma_rotulo) != detectado:
            idioma_final = detectado
        certo = mxm_traducao.lang_base(idioma_rotulo) == mxm_traducao.lang_base(idioma_final)
        automatica = binilyrics.translation_is_automatic(doc, idioma_rotulo)
        forca = (not automatica, len(textos), certo)
        if idioma_final in translations and forca_escolhida[idioma_final] >= forca:
            continue
        translations[idioma_final] = textos
        forca_escolhida[idioma_final] = forca
        meta = doc.translation_meta.get(idioma_rotulo)
        if meta is not None:
            translation_meta[idioma_final] = meta
        else:
            translation_meta.pop(idioma_final, None)
    # Versos herdados de contêiner (raiz/body/div) são corrigidos por
    # grupo de declaração: só troca o rótulo quando o texto daquele
    # grupo sustenta outro idioma. Refrão PT declarado no div fica PT
    # mesmo com o conjunto predominantemente EN; body inteiro com
    # rótulo errado vira o idioma detectado. Declaração no próprio
    # verso nunca é corrigida por grupo.
    grupos: dict[str, list] = {}
    for linha in doc.lines:
        if linha.text and linha.idioma_origem and linha.idioma_origem != "verso":
            grupos.setdefault(linha.idioma_origem, []).append(linha)
    correcao: dict[str, str] = {}
    inconclusivos: dict[str, list[str]] = {}
    for origem, linhas_grupo in grupos.items():
        rotulo = linhas_grupo[0].idioma
        detectado_grupo = mxm_traducao.detectar_idioma_confiante([linha.text for linha in linhas_grupo])
        if detectado_grupo and mxm_traducao.lang_base(rotulo) != detectado_grupo:
            correcao[origem] = detectado_grupo
        elif not detectado_grupo:
            inconclusivos.setdefault(mxm_traducao.lang_base(rotulo), []).append(origem)
    # Seções curtas inconclusivas com o mesmo rótulo herdado: a
    # evidência agregada reforça a local, sem substituí-la. Grupo
    # cuja evidência local já aponta p/ o rótulo declarado (refrão
    # PT curto) fica fora do agregado e preserva o rótulo.
    for base_rotulo, origens in inconclusivos.items():
        candidatas = []
        for origem in origens:
            # Seção só de vocalização não tem texto p/ sustentar
            # troca de rótulo: preserva o declarado.
            textos_grupo = [
                linha.text for linha in grupos[origem] if not mxm_traducao.is_vocable_only(linha.text)
            ]
            if textos_grupo and mxm_traducao.detect_language(textos_grupo)[0] != base_rotulo:
                candidatas.append(origem)
        if len(candidatas) < 2:
            continue
        detectado_agregado = mxm_traducao.detectar_idioma_confiante(
            [linha.text for origem in candidatas for linha in grupos[origem]]
        )
        if detectado_agregado and detectado_agregado != base_rotulo:
            for origem in candidatas:
                correcao[origem] = detectado_agregado
    linhas = [
        replace(linha, idioma=correcao[linha.idioma_origem]) if linha.idioma_origem in correcao else linha
        for linha in doc.lines
    ]
    if language == doc.language and translations == doc.translations and linhas == doc.lines:
        return doc
    return replace(
        doc, language=language, lines=linhas, translations=translations, translation_meta=translation_meta
    )


def _texto_xml(texto: str) -> str:
    limpo = "".join(c for c in str(texto) if c in "\t\n" or ord(c) >= 0x20)
    return escape(" ".join(limpo.split()))


def _fim_linha(linhas: tuple[LinhaLetra, ...], indice: int) -> int | None:
    linha = linhas[indice]
    if linha.inicio_ms is None:
        return None
    if linha.fim_ms is not None and linha.fim_ms > linha.inicio_ms:
        return linha.fim_ms
    for proxima in linhas[indice + 1 :]:
        if proxima.inicio_ms is not None:
            return proxima.inicio_ms if proxima.inicio_ms > linha.inicio_ms else None
    return None


def _render_linha(letra: LetraEstruturada, indice: int) -> str:
    linha = letra.linhas[indice]
    atributos = [f'xml:id="L{indice + 1}"', f'itunes:key="L{indice + 1}"']
    if linha.inicio_ms is not None:
        atributos.append(f'begin="{_tempo_ttml(linha.inicio_ms)}"')
        fim = _fim_linha(letra.linhas, indice)
        if fim is not None:
            atributos.append(f'end="{_tempo_ttml(fim)}"')
    if linha.agente:
        atributos.append(f"ttm:agent={quoteattr(linha.agente)}")
    abertura = f"<p {' '.join(atributos)}>"
    palavras = [p for p in linha.palavras if p.texto]
    if not any(p.inicio_ms is not None for p in palavras):
        return f"{abertura}{_texto_xml(linha.texto)}</p>"
    fim_linha = _fim_linha(letra.linhas, indice)
    pedacos: list[str] = []
    for posicao, palavra in enumerate(palavras):
        if palavra.inicio_ms is None:
            pedacos.append(f"<span>{_texto_xml(palavra.texto)}</span>")
        else:
            fim = (
                palavra.fim_ms if palavra.fim_ms is not None and palavra.fim_ms > palavra.inicio_ms else None
            )
            if fim is None:
                for proxima in palavras[posicao + 1 :]:
                    if proxima.inicio_ms is not None:
                        fim = proxima.inicio_ms if proxima.inicio_ms > palavra.inicio_ms else None
                        break
                else:
                    fim = fim_linha if fim_linha is not None and fim_linha > palavra.inicio_ms else None
            attrs = f'begin="{_tempo_ttml(palavra.inicio_ms)}"'
            if fim is not None:
                attrs += f' end="{_tempo_ttml(fim)}"'
            pedacos.append(f"<span {attrs}>{_texto_xml(palavra.texto)}</span>")
        if palavra.espaco_apos and posicao < len(palavras) - 1:
            pedacos.append(" ")
    return f"{abertura}{''.join(pedacos)}</p>"


def _idioma_xml_do_texto(idioma: str, textos: list[str]) -> str:
    """``xml:lang`` reconciliado com o texto que vai no TTML.

    Detecção confiante (evidência mínima) vence o rótulo do
    provedor: letra em português com ``idioma_original="en"`` sai
    ``pt-BR``, nunca ``en``. Sem evidência, vale o rótulo como veio
    (desconhecido continua sem ``xml:lang``, sem chute).
    """
    detectado = mxm_traducao.detectar_idioma_confiante(textos)
    if detectado and mxm_traducao.lang_base(idioma) != detectado:
        return idioma_para_xml(detectado)
    return idioma_para_xml(idioma)


def renderizar_ttml(letra: LetraEstruturada, fonte: str = "") -> str:
    """TTML do modelo: raiz no idioma original, tradução no ``<head>``.

    Tradução incompleta/ambígua não entra (só o original); tradução
    parcial completa entra só nas linhas que a têm (``for`` aponta a
    linha certa). Determinístico: mesma entrada, mesmo arquivo
    (idempotência do retroativo e do sidecar). O ``xml:lang`` da
    raiz e da tradução é reconciliado com o texto (PT rotulada EN
    sai ``pt-BR``; bilíngue detecta original e tradução separados).
    """
    if any(p.inicio_ms is not None for linha in letra.linhas for p in linha.palavras):
        timing = "Word"
    elif letra.sincronizada:
        timing = "Line"
    else:
        timing = "None"
    idioma_raiz = _idioma_xml_do_texto(
        letra.idioma_original, [linha.texto for linha in letra.linhas if linha.texto]
    )
    raiz = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" '
        'xmlns:ttm="http://www.w3.org/ns/ttml#metadata" '
        f'itunes:timing="{timing}"'
    )
    if idioma_raiz:
        raiz += f' xml:lang="{idioma_raiz}"'
    raiz += ">"
    partes = ['<?xml version="1.0" encoding="UTF-8"?>', raiz, "<head><metadata>"]
    if str(fonte or "").strip():
        # Fonte do sidecar (comentário XML, player ignora): sem ela a
        # próxima atualização não sabe o rank e bloqueia tudo.
        fonte_limpa = str(fonte).replace("--", "-").strip()
        partes.append(f"<!-- ultra-core:fonte={fonte_limpa} -->")
    for agente_id, tipo in sorted(letra.agentes.items()):
        partes.append(f"<ttm:agent type={quoteattr(tipo or 'person')} xml:id={quoteattr(agente_id)}/>")
    idioma_traducao_xml = _idioma_xml_do_texto(
        letra.idioma_traducao, [linha.traducao for linha in letra.linhas if linha.traducao]
    )
    if letra.bilingue and idioma_traducao_xml:
        automatica = "true" if letra.tipo_traducao == "automatica" else "false"
        partes.append(
            f'<ttm:translation type="subtitle" '
            f'xml:lang="{idioma_traducao_xml}" '
            f'automaticallyCreated="{automatica}">'
        )
        for indice, linha in enumerate(letra.linhas):
            if linha.traducao:
                partes.append(f'<text for="L{indice + 1}">{_texto_xml(linha.traducao)}</text>')
        partes.append("</ttm:translation>")
    partes.append("</metadata></head><body>")
    secao_atual: str | None = None
    div_aberta = False
    for indice, linha in enumerate(letra.linhas):
        if not div_aberta or linha.secao != secao_atual:
            if div_aberta:
                partes.append("</div>")
            secao_atual = linha.secao
            div_aberta = True
            if secao_atual:
                partes.append(f"<div itunes:song-part={quoteattr(secao_atual)}>")
            else:
                partes.append("<div>")
        partes.append(_render_linha(letra, indice))
    if div_aberta:
        partes.append("</div>")
    partes.append("</body></tt>")
    return "\n".join(partes) + "\n"


def caminho_sidecar(caminho_audio: str | os.PathLike[str], extensao: str = ".ttml") -> Path:
    """``Faixa.flac`` -> ``Faixa.ttml`` (mesma pasta, mesmo stem)."""
    ext = extensao if extensao.startswith(".") else f".{extensao}"
    return Path(caminho_audio).with_suffix(ext.lower())


def relacionados_letra(caminho_audio: str | os.PathLike[str]) -> tuple[Path, ...]:
    """Sidecars de letra existentes ao lado do áudio (``.lrc``/``.ttml``).

    Primitiva do ``organize`` dos programas: o que esta função devolve
    acompanha a faixa quando ela muda de pasta/nome; nada aqui apaga ou
    move arquivo.
    """
    return tuple(
        caminho
        for extensao in EXTENSOES_SIDECAR_LETRA
        if (caminho := caminho_sidecar(caminho_audio, extensao)).is_file()
    )


def destino_relacionado(
    relacionado: str | os.PathLike[str],
    destino_audio: str | os.PathLike[str],
) -> Path:
    """Destino de um relacionado quando o áudio vai para ``destino_audio``."""
    return caminho_sidecar(destino_audio, Path(relacionado).suffix)


def gravar_sidecar_ttml(
    caminho_audio: str | os.PathLike[str],
    letra: LetraEstruturada,
    *,
    substituir: bool = True,
    only_synced_lyrics: bool = True,
    fonte: str = "",
    lyrics_word_sync: bool = False,
) -> bool:
    """Grava o ``.ttml`` ao lado do áudio (escrita atômica do núcleo).

    ``substituir=False`` é o retroativo: arquivo existente nunca é
    apagado nem sobrescrito, devolve False sem tocar nele. Conteúdo
    idêntico também não reescreve (idempotência). Falha de disco
    devolve False -- sidecar opcional nunca derruba a letra principal.
    Só sincronizada, em qualquer hipótese: letra sem tempos não vira
    sidecar TTML e o existente fica -- ``only_synced_lyrics=False``
    antigo é aceito por compatibilidade e não reabre a plana.
    ``lyrics_word_sync=False`` (padrão) grava por linha; só ``True``
    mantém os spans de palavra.
    """
    del only_synced_lyrics  # regra absoluta: parâmetro legado não libera plana
    if not letra.sincronizada:
        return False
    if not lyrics_word_sync:
        letra = sem_sincronizacao_palavra(letra)
    destino = caminho_sidecar(caminho_audio)
    conteudo = renderizar_ttml(letra, fonte=fonte)
    try:
        if destino.is_file():
            if not substituir:
                return False
            if destino.read_text(encoding="utf-8", errors="replace") == conteudo:
                return True
        from ultra_core.auxiliares.arquivos import atomic_write_text

        atomic_write_text(str(destino), conteudo)
        return True
    except OSError:
        return False


def _idiomas_da_principal(idioma: object) -> tuple[str, str]:
    texto = str(idioma or "").strip().lower()
    if "+" in texto:
        original, _, traducao = texto.partition("+")
        return normalizar_idioma(original), normalizar_idioma(traducao)
    return normalizar_idioma(texto), ""


def derivar_de_principal(
    principal: str,
    *,
    idioma: object = "",
    tipo_traducao: str = "",
    traducao: str | None = None,
    idioma_traducao: object = "",
    parear_por_posicao: bool = False,
) -> LetraEstruturada | None:
    """Deriva a estruturada do que já está gravado, só se inequívoco.

    Sem rede e sem Google. Casos aceitos:

    - principal só original + campo de tradução: pareia pelo timestamp
      exato (plana só com o mesmo número de linhas);
    - principal bilíngue intercalada (``idioma="en+pt"``): em cada
      timestamp, uma linha é original sem tradução e duas são
      original+tradução; três ou mais, par de textos iguais ou offset
      não zero são ambíguos e devolvem ``None``;
    - pares sincronizados sem idioma da tradução declarado (ex.:
      ``.lrc`` bilíngue sem ``[la:]``): bilíngue de classe incerta
      (``idioma_traducao=""``), nunca monolíngue -- pode já ser PT e
      a tradução não é apagada por classe pior;
    - principal só original: estruturada sem tradução (serve ao TTML).

    Com campo de tradução E principal intercalada, os dois precisam
    concordar; divergência é ambiguidade (``None``), nunca escolha
    silenciosa -- e tradução humana gravada nunca é trocada por
    derivação automática aqui (isto só acrescenta).
    """
    if not str(principal or "").strip():
        return None
    original_idioma, traducao_idioma = _idiomas_da_principal(idioma)
    traducao_idioma = normalizar_idioma(idioma_traducao) or traducao_idioma
    linhas, offset = _analisar_lrc(principal)
    if offset or not any(linha.texto for linha in linhas):
        return None
    sincronizada = any(linha.inicio_ms is not None for linha in linhas)
    if traducao:
        if sincronizada and not texto_lrc_sincronizado_valido(traducao):
            # Campo plano não completa: com principal sincronizada e
            # mesmo número de versos, pareia por posição e a tradução
            # sobe para os timestamps do original (upgrade seguro).
            # Contagem diferente é ambiguidade: nada casa.
            if "+" in str(idioma or ""):
                intercalada = _derivar_intercalada(linhas, original_idioma, traducao_idioma, tipo_traducao)
                if intercalada is not None and intercalada.bilingue:
                    campo_linhas, campo_offset = _analisar_lrc(traducao)
                    if campo_offset:
                        return None
                    textos_campo = [linha.texto for linha in campo_linhas if linha.texto]
                    esperado = [linha.traducao for linha in intercalada.linhas if linha.traducao]
                    if textos_campo == esperado:
                        return intercalada
            candidata_plana = letra_de_lrcs(
                principal,
                traducao,
                idioma_original=original_idioma,
                idioma_traducao=traducao_idioma,
                tipo_traducao=tipo_traducao,
                parear_por_posicao=True,
            )
            return candidata_plana if candidata_plana is not None and candidata_plana.bilingue else None
        # Principal declarada bilíngue (en+pt) lê-se intercalada; o
        # campo existente precisa concordar com essa leitura.
        if "+" in str(idioma or "") and sincronizada:
            intercalada = _derivar_intercalada(linhas, original_idioma, traducao_idioma, tipo_traducao)
            if intercalada is not None:
                campo_linhas, campo_offset = _analisar_lrc(traducao)
                if campo_offset:
                    return None
                esperado_campo = [
                    (linha.inicio_ms, linha.traducao) for linha in intercalada.linhas if linha.traducao
                ]
                recebido = [(linha.inicio_ms, linha.texto) for linha in campo_linhas if linha.texto]
                return intercalada if recebido == esperado_campo else None
        # Principal como original puro + campo: pareamento exato.
        candidata = letra_de_lrcs(
            principal,
            traducao,
            idioma_original=original_idioma,
            idioma_traducao=traducao_idioma,
            tipo_traducao=tipo_traducao,
            parear_por_posicao=parear_por_posicao,
        )
        if candidata is not None and candidata.bilingue:
            return candidata
        return None
    if sincronizada:
        # Pares inequívocos são bilíngue mesmo sem idioma da tradução
        # declarado (classe incerta protegida); sem pares, monolíngue.
        intercalada = _derivar_intercalada(linhas, original_idioma, traducao_idioma, tipo_traducao)
        if intercalada is not None:
            if original_idioma and not traducao_idioma:
                # Dueto/versos simultâneos no idioma declarado único:
                # evidência confiante dos dois conjuntos nesse idioma
                # descarta os pares como tradução (monolíngue); sem
                # evidência, classe incerta protegida continua.
                base_declarada = mxm_traducao.lang_base(original_idioma)
                detectado_original = mxm_traducao.detectar_idioma_confiante(
                    [linha.texto for linha in intercalada.linhas if linha.texto]
                )
                detectado_segundo = mxm_traducao.detectar_idioma_confiante(
                    [linha.traducao for linha in intercalada.linhas if linha.traducao]
                )
                if detectado_original == base_declarada and detectado_segundo == base_declarada:
                    return letra_de_lrcs(principal, idioma_original=original_idioma)
            return intercalada
        if not traducao_idioma and "+" not in str(idioma or ""):
            return letra_de_lrcs(principal, idioma_original=original_idioma)
        if not parear_por_posicao:
            return None
        # --force: bilíngue declarada alternando original/tradução com
        # timestamps diferentes vira pares no timestamp do original.
        # Só com contagem par, todos os versos úteis e tempos em ordem.
        uteis = [linha for linha in linhas if linha.texto and linha.texto != _PAUSA]
        tempos = [linha.inicio_ms for linha in uteis]
        tempos_validos = [tempo for tempo in tempos if tempo is not None]
        if (
            len(uteis) >= 2
            and len(uteis) % 2 == 0
            and len(tempos_validos) == len(tempos)
            and tempos_validos == sorted(tempos_validos)
            and all(uteis[i].texto != uteis[i + 1].texto for i in range(0, len(uteis), 2))
        ):
            return LetraEstruturada(
                linhas=tuple(
                    LinhaLetra(
                        texto=uteis[i].texto,
                        inicio_ms=uteis[i].inicio_ms,
                        traducao=uteis[i + 1].texto,
                        palavras=uteis[i].palavras,
                    )
                    for i in range(0, len(uteis), 2)
                ),
                idioma_original=original_idioma,
                idioma_traducao=traducao_idioma,
                tipo_traducao=tipo_traducao,
                traducao_completa=True,
            )
        return None
    if traducao_idioma and not sincronizada:
        return None  # plana bilíngue intercalada não se separa sem adivinhar
    return letra_de_lrcs(principal, idioma_original=original_idioma)


def _derivar_intercalada(
    linhas: list[_LinhaLrc],
    idioma_original: str,
    idioma_traducao: str,
    tipo_traducao: str,
) -> LetraEstruturada | None:
    grupos: dict[int, list[_LinhaLrc]] = {}
    ordem: list[int] = []
    for linha in linhas:
        if linha.inicio_ms is None:
            return None
        if linha.inicio_ms not in grupos:
            grupos[linha.inicio_ms] = []
            ordem.append(linha.inicio_ms)
        grupos[linha.inicio_ms].append(linha)
    estruturadas: list[LinhaLetra] = []
    pares = 0
    for tempo in ordem:
        grupo = grupos[tempo]
        if len(grupo) == 1:
            unica = grupo[0]
            estruturadas.append(LinhaLetra(texto=unica.texto, inicio_ms=tempo, palavras=unica.palavras))
        elif len(grupo) == 2:
            original, traducao = grupo
            if not original.texto or not traducao.texto or original.texto == traducao.texto:
                return None
            if original.texto == _PAUSA or traducao.texto == _PAUSA:
                return None
            pares += 1
            estruturadas.append(
                LinhaLetra(
                    texto=original.texto,
                    inicio_ms=tempo,
                    traducao=traducao.texto,
                    palavras=original.palavras,
                )
            )
        else:
            return None
    if not pares:
        return None
    return LetraEstruturada(
        linhas=tuple(estruturadas),
        idioma_original=idioma_original,
        idioma_traducao=idioma_traducao,
        tipo_traducao=tipo_traducao,
        traducao_completa=True,
    )


def pares_sincronizados_lrc(texto: str) -> bool:
    """True se o LRC tem pares de versos distintos no mesmo timestamp.

    É a evidência bruta de dueto/bilíngue intercalado, sem decidir o
    idioma dos conjuntos: quem classifica como monolíngue (dueto nos
    dois conjuntos no mesmo idioma) usa isto p/ proteger o destino,
    pois sobrescrever apagaria os versos exclusivos da segunda voz.
    """
    linhas, offset = _analisar_lrc(str(texto or ""))
    return bool(not offset and _derivar_intercalada(linhas, "", "", "") is not None)


def idioma_do_campo(campo: str) -> str:
    """``LYRICS-PT`` -> ``pt``; ``LYRICS-ZH-HANS`` -> ``zh-hans``."""
    casamento = _CAMPO_TRADUCAO_RE.fullmatch(str(campo or "").strip().upper())
    return casamento.group(1).lower() if casamento else ""


def candidata_campo_alternativo(
    principal: str,
    idioma_principal: object = "",
    tipo_principal: str = "",
    campo: object = "",
    texto_campo: object = "",
    *,
    tipo_campo: str = "humana",
) -> LetraEstruturada | None:
    """Candidata independente do campo separado sobre a principal.

    Principal bilíngue ``es+en`` + ``LYRICS-PT`` alternativo: o campo
    não é a tradução intercalada, mas pareia com as linhas originais
    pelos timestamps. Só entra com pareamento inequívoco e completo:
    campo sincronizado, mesmos timestamps e contagens por timestamp
    dos versos úteis do original, sem offset nem verso plano -- campo
    parcial/ambíguo não vira candidata e fica preservado como está.
    A classe dela (ex.: es+pt humana) compete com a da principal na
    hierarquia do alvo; quem decide a principal é a classe, e o
    campo em si nunca é apagado por esta derivação. Campo que já é
    exatamente a tradução intercalada não é alternativa (``None``:
    a candidata da principal já a representa).
    """
    idioma_campo = idioma_do_campo(str(campo or ""))
    texto = str(texto_campo or "")
    if not idioma_campo or not texto.strip() or not texto_lrc_sincronizado_valido(texto):
        return None
    if campo_eh_traducao_exata_da_principal(principal, campo, texto, idioma_principal):
        return None
    base = derivar_de_principal(principal, idioma=idioma_principal, tipo_traducao=tipo_principal)
    if base is None or not base.sincronizada:
        return None
    if base.idioma_original and base.idioma_original.split("-")[0] == idioma_campo.split("-")[0]:
        return None  # campo no idioma do original não é tradução dele
    for bruta in texto.splitlines():
        linha_campo = bruta.strip().lstrip("\ufeff").strip()
        if linha_campo and not _TAG_LRC_RE.match(linha_campo) and not _METADADO_LRC_RE.match(linha_campo):
            return None  # verso plano no campo: pareamento não é inequívoco
    linhas_campo, offset_campo = _analisar_lrc(texto)
    if offset_campo:
        return None
    traducao_por_tempo: dict[int, list[str]] = {}
    for linha in linhas_campo:
        if not linha.texto or linha.texto == _PAUSA:
            continue
        if linha.inicio_ms is None:
            return None
        traducao_por_tempo.setdefault(linha.inicio_ms, []).append(linha.texto)
    uteis_por_tempo: dict[int, list[int]] = {}
    for indice, linha_base in enumerate(base.linhas):
        if linha_base.inicio_ms is not None and linha_base.texto and linha_base.texto != _PAUSA:
            uteis_por_tempo.setdefault(linha_base.inicio_ms, []).append(indice)
    if not uteis_por_tempo or set(traducao_por_tempo) != set(uteis_por_tempo):
        return None
    casadas: dict[int, str] = {}
    for tempo, textos in traducao_por_tempo.items():
        indices = uteis_por_tempo[tempo]
        if len(textos) != len(indices):
            return None
        for indice, texto_traducao in zip(indices, textos, strict=True):
            if texto_traducao == base.linhas[indice].texto:
                return None  # cópia do original não é tradução
            casadas[indice] = texto_traducao
    return LetraEstruturada(
        linhas=tuple(
            LinhaLetra(
                texto=linha_base.texto,
                inicio_ms=linha_base.inicio_ms,
                fim_ms=linha_base.fim_ms,
                traducao=casadas.get(indice),
                palavras=linha_base.palavras,
                agente=linha_base.agente,
                secao=linha_base.secao,
            )
            for indice, linha_base in enumerate(base.linhas)
        ),
        idioma_original=base.idioma_original,
        idioma_traducao=idioma_campo,
        tipo_traducao=tipo_campo,
        traducao_completa=True,
        agentes=dict(base.agentes),
    )


def campo_eh_traducao_exata_da_principal(
    principal: object,
    campo: object,
    texto_campo: object,
    idioma: object = "",
) -> bool:
    """True só se o campo é exatamente a tradução já intercalada.

    Exato é verso a verso: mesmos timestamps, mesmos textos visíveis e
    mesmas tags de palavra da segunda linha de cada par da principal
    bilíngue inequívoca, no idioma do campo (``LYRICS-PT`` só casa com
    tradução declarada PT quando ``idioma`` traz o par ``en+pt``).
    Campo com metadado/offset/linha plana/pausa a mais, principal
    ambígua (três linhas no mesmo tempo, par de textos iguais) ou
    qualquer divergência devolve ``False``: é alternativa e fica.
    """
    nome = str(campo or "").strip().upper()
    if not eh_campo_traducao(nome):
        return False
    _original, idioma_traducao = _idiomas_da_principal(idioma)
    # Sem idioma de tradução confirmado na principal, coincidência de
    # texto não prova duplicata: campo de outro idioma fica.
    if campo_traducao(idioma_traducao) != nome:
        return False
    texto = str(texto_campo or "")
    if not texto.strip():
        return False
    # Toda linha não vazia do campo precisa ser verso sincronizado:
    # verso plano/metadado que o parser descartaria é conteúdo a mais
    # do campo (alternativa), nunca duplicata exata.
    for bruta in texto.splitlines():
        linha_campo = bruta.strip().lstrip("\ufeff").strip()
        if linha_campo and not _TAG_LRC_RE.match(linha_campo):
            return False
    linhas_campo, offset_campo = _analisar_lrc(texto)
    if offset_campo or not linhas_campo:
        return False
    if any(linha.inicio_ms is None or not linha.texto for linha in linhas_campo):
        return False
    linhas_principal, offset_principal = _analisar_lrc(str(principal or ""))
    if offset_principal or not linhas_principal:
        return False
    grupos: dict[int, list[_LinhaLrc]] = {}
    ordem: list[int] = []
    for linha in linhas_principal:
        if linha.inicio_ms is None:
            return False
        if linha.inicio_ms not in grupos:
            grupos[linha.inicio_ms] = []
            ordem.append(linha.inicio_ms)
        grupos[linha.inicio_ms].append(linha)
    esperadas: list[tuple[int, str, tuple[PalavraLetra, ...]]] = []
    for tempo in ordem:
        grupo = grupos[tempo]
        if len(grupo) == 1:
            continue
        if len(grupo) != 2:
            return False
        original, traducao = grupo
        if not original.texto or not traducao.texto or original.texto == traducao.texto:
            return False
        if original.texto == _PAUSA or traducao.texto == _PAUSA:
            return False
        esperadas.append((tempo, traducao.texto, traducao.palavras))
    if not esperadas:
        return False
    recebidas = [(linha.inicio_ms, linha.texto, linha.palavras) for linha in linhas_campo]
    return recebidas == esperadas


def plano_remocao_campo_exato(
    campos: object,
    principal: object,
    idioma: object = "",
) -> dict[str, list[str]]:
    """``{campo: valores_restantes}`` só dos campos com duplicata exata.

    Valor exatamente igual à tradução já na principal sai do plano;
    alternativa diferente no mesmo campo (multivalor) ou em outro
    campo fica na lista de restantes. Campo sem duplicata exata não
    entra no plano (nada a remover nele).
    """
    plano: dict[str, list[str]] = {}
    if not isinstance(campos, dict):
        return plano
    for campo, valores in campos.items():
        nome = str(campo or "").strip().upper()
        if not eh_campo_traducao(nome):
            continue
        lista = [str(v) for v in valores] if isinstance(valores, (list, tuple)) else [str(valores)]
        restantes = [
            valor
            for valor in lista
            if not campo_eh_traducao_exata_da_principal(principal, nome, valor, idioma)
        ]
        if len(restantes) != len(lista):
            plano[nome] = restantes
    return plano


def lang_uslt_traducao(idioma: object) -> str:
    """ISO 639-2 do idioma da tradução (leitura de USLT múltiplo)."""
    return uslt_lang(normalizar_idioma(idioma) or None)


@dataclass(frozen=True)
class ResultadoDerivadosLetra:
    """O que o retroativo acrescentou/subiu (sem rebaixar nada)."""

    campo_traducao: str | None = None  # campo presente ao fim (novo ou já existente)
    campo_acrescentado: bool = False
    ttml: str | None = None  # caminho do sidecar presente ao fim
    ttml_acrescentado: bool = False
    comentario_atualizado: bool = False
    motivo: str = ""  # por que nada/parte não entrou ("" = tudo que dava)
    ttml_embutido: bool = False  # LYRICS_TTML presente ao fim
    ttml_embutido_acrescentado: bool = False
    lrc: str | None = None  # caminho do .lrc presente ao fim
    lrc_acrescentado: bool = False
    principal_acrescentada: bool = False
    # Upgrade sem rebaixar: principal/sidecar monolíngue (ou plana)
    # substituída pela bilíngue intercalada de timestamps iguais
    # derivada localmente (campo/TTML/sidecar já gravados).
    principal_atualizada: bool = False
    lrc_atualizado: bool = False
    bilingue: bool = False  # estruturada usada é bilíngue completa
    sincronizada: bool = False
    fonte: str = ""  # fonte conhecida da estruturada usada
    idioma: str = ""  # idioma da estruturada usada ("en+pt-br"/"pt")
    tipo_traducao: str = ""  # tipo da tradução da estruturada usada
    # Destino plano (ou por palavra com word-sync desligado) subido
    # para sincronizado/linha a partir de fonte local sincronizada.
    campo_atualizado: bool = False
    # --force nas juntas (lyrics_separate_translation=false) removeu campo
    # antigo exatamente igual à tradução já na principal (alternativa
    # diferente nunca sai por aqui).
    campo_removido: bool = False
    ttml_atualizado: bool = False
    ttml_embutido_atualizado: bool = False
    # UNSYNCEDLYRICS removido só ao lado de principal sincronizada
    # válida (upgrade seguro; sem sincronizada, o existente fica).
    unsynced_removido: bool = False

    @property
    def alterou(self) -> bool:
        return bool(
            self.campo_acrescentado
            or self.campo_atualizado
            or self.campo_removido
            or self.ttml_acrescentado
            or self.ttml_atualizado
            or self.ttml_embutido_acrescentado
            or self.ttml_embutido_atualizado
            or self.lrc_acrescentado
            or self.lrc_atualizado
            or self.principal_acrescentada
            or self.principal_atualizada
            or self.comentario_atualizado
            or self.unsynced_removido
        )


def _intervalo_classe_local(
    idioma_original: object,
    idioma_traducao: object,
    bilingue: bool,
    tipo_traducao: object,
    idioma_alvo: object,
    *,
    promover_automatica: bool = True,
) -> tuple[int, int]:
    """Intervalo (melhor, pior) de classe na hierarquia do alvo.

    Espelha `engine._intervalo_classe` sem importar o motor (ele
    importa este módulo): PT humana 0 > PT automática opt-in 1 >
    humana fora do alvo 2 > monolíngue 3. Bilíngue com um lado
    desconhecido pode já estar no alvo -- intervalo (0, 2) humana,
    (1, 3) automática -- e classe não comprovada nunca é apagada
    por automática/fora do alvo. Automática no alvo sem opt-in
    (`promover_automatica=False`) é avaliada pelo original (3) na
    promoção; já gravada, continua protegida pelo intervalo real.
    """
    alvo = normalizar_idioma(idioma_alvo).split("-")[0] if str(idioma_alvo or "").strip() else ""
    original = normalizar_idioma(idioma_original).split("-")[0]
    traducao = normalizar_idioma(idioma_traducao).split("-")[0]
    tipo = str(tipo_traducao or "").strip().lower()
    tipo = "automatica" if tipo in ("automatica", "automática", "automatic") else "humana" if bilingue else ""
    if not alvo:
        if bilingue:
            classe = 1 if tipo == "automatica" else 0
            return (classe, classe)
        return (2, 2)
    if original == alvo:
        return (0, 0)
    if bilingue and traducao == alvo:
        if tipo == "automatica":
            return (1, 1) if promover_automatica else (3, 3)
        return (0, 0)
    if bilingue and (not original or not traducao):
        return (1, 3) if tipo == "automatica" else (0, 2)
    if bilingue and tipo == "humana":
        return (2, 2)
    return (3, 3)


def aplicar_derivados_letra(
    caminho_audio: str | os.PathLike[str],
    *,
    gravar_ttml: bool = False,
    campo_traducao_padrao: bool | None = None,
    lyrics_separate_translation: bool | None = None,
    formato: object = None,
    local: object = None,
    only_synced_lyrics: bool = True,
    forcar: bool = False,
    destinos_exatos: DestinosLetra | None = None,
    lyrics_word_sync: bool = False,
    duracao: float | int | str | None = None,
    idioma_alvo: object = "pt-BR",
    traducao_automatica: bool = False,
) -> ResultadoDerivadosLetra:
    """Retroativo sem rede: completa/converte destinos formato x local.

    Com ``formato``/``local`` (lyrics_format/lyrics_location), só
    acrescenta o que a matriz pede e ainda não existe: LYRICS_TTML
    (TTML embutido), ``.lrc``/``.ttml`` sidecars e a principal LRC
    derivada de TTML/campo/sidecar já gravados. Representação da
    tradução: ``lyrics_separate_translation=False`` (padrão, juntas)
    principal intercalada com timestamps iguais, sem campo;
    ``True`` (separadas, só com LRC embutida) original em ``LYRICS``
    e tradução em ``LYRICS-<LANG>``, sem duplicar. Sem formato/local,
    legado exato de destinos, juntas por padrão.
    ``destinos_exatos`` (objeto com os quatro destinos booleanos) vence
    formato/local, para o legado exato do motor.

    Fontes locais, nesta ordem de preferência em empate: principal +
    campo de tradução, TTML embutido, sidecar ``.ttml`` e sidecar
    ``.lrc`` (cabeçalhos ``[by:]``/``[la:]``/``[tr:]``). A melhor
    estruturada é a sincronizada de melhor classe de idioma do alvo
    (``idioma_alvo``, padrão pt-BR; explícito vazio preservado):
    PT humana > PT automática com opt-in (``traducao_automatica``) >
    humana fora do alvo > monolíngue. Sidecar PT humana vence
    principal EN/fora do alvo sem rede e sem ``--force``, só nos
    destinos da matriz e só com substituta sincronizada; automática
    PT sem opt-in não promove sobre humana fora do alvo, e bilíngue
    com tradução desconhecida (pode já ser PT) não é apagada.
    Completa o destino que falta e sobe principal/sidecar
    monolíngue, plano ou de classe pior para a representação
    escolhida (juntas intercalada de timestamps iguais ou separadas
    original+campo), sem rebaixar classe igual/melhor. Migração de
    representação já gravada é só com ``forcar``: juntas ->
    separadas separa a principal e cria/mantém o campo; separadas
    -> juntas intercala e remove o campo exato. Sem ``forcar``,
    juntas existente fica juntas (campo novo não duplica) e
    separadas existente fica separada. ``forcar`` (``--force``) também
    converte localmente campo/intercalada com timestamps diferentes,
    pareando pela ordem quando as contagens casam. Sincronização por
    palavra/letra é removida na conversão (Neutron é linha por linha);
    só ``lyrics_word_sync=True`` explícito a preserva. Destino fora da
    matriz nunca é escrito nem apagado: sidecar existente com local
    ``embutida`` serve de fonte e fica intacto; com local
    ``arquivo``/``ambos`` ele é completado/subido conforme o destino.

    Regras de preservação:

    - campo ``LYRICS-<LANG>`` só nasce/sobe nas separadas
      (``lyrics_separate_translation=True`` e LRC embutida na matriz),
      sempre com a principal só original; nas juntas (padrão), campo
      existente fica intacto, salvo
      ``forcar=True`` removendo só o valor exatamente igual à
      tradução já intercalada na principal final -- alternativa
      diferente (mesmo campo multivalor ou outro idioma) é preservada
      e bloqueia a migração sem perda; nas separadas, campo
      sincronizado existente só é substituído por
      classe provada estritamente melhor no mesmo campo (humana PT
      sobre automática PT, preservando alternativas multivalor) e
      classe melhor em outro idioma acrescenta o campo novo sem
      apagar o antigo; humana existente vence derivação automática
      sem opt-in, na dúvida fica, e campo plano, ou por palavra com
      ``lyrics_word_sync=False``, sobe para o sincronizado/linha
      derivado;
    - ``.ttml``/``LYRICS_TTML`` sincronizado existente só é
      sobrescrito por classe provada estritamente melhor no destino
      pedido (automática PT gravada fica protegida de humana fora
      do alvo); o plano (ou por palavra com word-sync desligado)
      sobe do mesmo jeito, só no destino pedido;
    - COMMENT (fora o sufixo do slot 07) e demais tags ficam como
      estão; valor vazio nunca apaga valor existente;
    - segunda execução sobre o mesmo arquivo não altera nada
      (idempotência), inclusive o COMMENT.

    ``gravar_ttml`` segue o opt-in ``lyrics_ttml`` de quem chama; a
    representação segue ``lyrics_separate_translation`` (padrão
    ``False`` juntas; ``True`` separadas).
    ``campo_traducao_padrao=True`` explícito é o nome legado das
    separadas; ``lyrics_separate_translation`` vence quando os dois vêm.
    Sem principal ou com derivação ambígua, devolve o motivo e não
    toca no arquivo -- exceto a remoção exata do ``--force`` acima,
    que só depende da principal já gravada.
    Só sincronizada, em qualquer hipótese: principal/TTML existente
    sem tempos não gera derivado novo e nada existente é apagado sem
    substituto sincronizado; ``only_synced_lyrics=False`` antigo é
    aceito por compatibilidade e não reabre a plana. Existente plana
    não conta como completa (``sincronizada=False`` no resultado).
    """
    from ultra_core.letras import comentario as letra_comentario
    from ultra_core.letras.provedores import destinos_letra
    from ultra_core.tags.escrita import OpcoesTags, gravar_tags, ler_tags

    del only_synced_lyrics  # regra absoluta: parâmetro legado não libera plana

    caminho = str(caminho_audio)
    destino_ttml = caminho_sidecar(caminho)
    destino_lrc = caminho_sidecar(caminho, ".lrc")
    ttml_existente = str(destino_ttml) if destino_ttml.is_file() else None
    lrc_existente = str(destino_lrc) if destino_lrc.is_file() else None
    destinos = destinos_exatos
    if destinos is None and (formato is not None or local is not None):
        destinos = destinos_letra(formato, local)
    if lyrics_separate_translation is not None:
        traducao_separada = bool(lyrics_separate_translation)
    elif campo_traducao_padrao is not None:
        traducao_separada = bool(campo_traducao_padrao)
    else:
        traducao_separada = bool(getattr(destinos, "traducao_separada", False))
    try:
        tags = ler_tags(caminho)
    except Exception as erro:  # arquivo ilegível: retroativo não derruba o lote
        return ResultadoDerivadosLetra(
            ttml=ttml_existente, lrc=lrc_existente, motivo=f"tags ilegíveis: {erro}"
        )
    principal = next((v for v in tags.get("LYRICS", []) if v.strip()), "")
    ttml_embutido_valores = [v for v in tags.get("LYRICS_TTML", []) if v.strip()]
    # Multivalor: o sincronizado manda (plano na frente não esconde
    # nem é exportado); sem sincronizado, o primeiro é o existente.
    try:
        _duracao_s = float(duracao) if duracao is not None else 0.0
    except (TypeError, ValueError):
        _duracao_s = 0.0

    def _ttml_cabe_duracao(valor: str) -> bool:
        if _duracao_s <= 0:
            return True
        try:
            estruturada_valor = letra_de_ttml(valor)
        except Exception:
            return False
        if estruturada_valor is None:
            return False
        ultimo = max((linha.inicio_ms or 0) for linha in estruturada_valor.linhas if linha.texto)
        return ultimo <= (_duracao_s + 5) * 1000

    ttml_embutido_existente = next(
        (v for v in ttml_embutido_valores if ttml_sincronizado_valido(v) and _ttml_cabe_duracao(v)),
        next(
            (v for v in ttml_embutido_valores if ttml_sincronizado_valido(v)),
            ttml_embutido_valores[0] if ttml_embutido_valores else "",
        ),
    )

    def _ler_sidecar(destino: Path) -> str:
        try:
            return destino.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    sidecar_lrc_bruto = _ler_sidecar(destino_lrc) if lrc_existente else ""
    sidecar_ttml_bruto = _ler_sidecar(destino_ttml) if ttml_existente else ""
    if (
        not principal
        and not ttml_embutido_existente
        and not sidecar_lrc_bruto.strip()
        and not sidecar_ttml_bruto.strip()
    ):
        return ResultadoDerivadosLetra(
            ttml=ttml_existente, lrc=lrc_existente, motivo="sem letra principal gravada"
        )
    idioma = next((v for v in tags.get("LYRICS_LANG", []) if v.strip()), "")
    comentario = tags.get("COMMENT", [])
    # Sem LYRICS_LANG, o idioma da linha 07 do COMMENT é a prova da
    # existente (mesmo fallback do motor): seleção da candidata e
    # proteção do destino usam a mesma resolução -- original PT só
    # no comentário não é tratado como fora do alvo.
    idioma = idioma or letra_comentario.idioma_da_linha(comentario)
    tipo = letra_comentario.tipo_traducao_da_linha(comentario)
    campos_existentes = {
        chave: next((v for v in valores if v.strip()), "")
        for chave, valores in tags.items()
        if eh_campo_traducao(chave) and any(v.strip() for v in valores)
    }
    campos_valores_existentes = {
        chave: [v for v in valores if v.strip()]
        for chave, valores in tags.items()
        if eh_campo_traducao(chave) and any(v.strip() for v in valores)
    }
    campo_existente = next(iter(campos_existentes), None)
    valores_campo_existente = [v for v in tags.get(campo_existente or "", []) if v.strip()]
    # Multivalor (ex.: TXXX plano + USLT sincronizado no MP3): quem
    # representa o campo no pareamento é o valor que a derivação
    # confirma contra a principal -- sincronizado divergente não
    # bloqueia o plano que confirma, e vice-versa.
    traducao_existente = None
    melhor_forca = (0, 0)
    for valor_campo in valores_campo_existente:
        confirmada = derivar_de_principal(
            principal,
            idioma=idioma,
            tipo_traducao=tipo,
            traducao=valor_campo,
            idioma_traducao=idioma_do_campo(campo_existente or ""),
            parear_por_posicao=forcar,
        )
        if confirmada is None or not confirmada.bilingue:
            continue
        # Força da evidência: concordância de conteúdo/tempos com a
        # principal (3) > sincronizada pareada (2) > plana só por
        # posição (1). Alternativa plana nunca toma o lugar da
        # tradução já alinhada.
        linhas_valor = [linha for linha in _analisar_lrc(valor_campo)[0] if linha.texto]
        versos_valor = [linha.texto for linha in linhas_valor if linha.texto != _PAUSA]
        versos_confirmada = [linha.traducao for linha in confirmada.linhas if linha.traducao]
        tempos_valor = [
            linha.inicio_ms for linha in linhas_valor if linha.texto != _PAUSA and linha.inicio_ms is not None
        ]
        tempos_confirmada = [
            linha.inicio_ms for linha in confirmada.linhas if linha.traducao and linha.inicio_ms is not None
        ]
        if versos_valor == versos_confirmada and (
            (texto_lrc_sincronizado_valido(valor_campo) and tempos_valor == tempos_confirmada)
            or ("+" in idioma and not texto_lrc_sincronizado_valido(valor_campo))
        ):
            forca = 3
        elif texto_lrc_sincronizado_valido(valor_campo) and tempos_valor == tempos_confirmada:
            forca = 2
        else:
            forca = 1
        # Cobertura desempata: completa vence parcial da mesma força.
        pontuacao = (forca, len(versos_confirmada))
        if pontuacao > melhor_forca:
            melhor_forca = pontuacao
            traducao_existente = valor_campo
    if traducao_existente is None:
        traducao_existente = (
            next((v for v in valores_campo_existente if texto_lrc_sincronizado_valido(v)), None)
            or campos_existentes.get(campo_existente or "", "")
            or None
        )
    fonte_tags = next((v for v in tags.get("LYRICS_SOURCE", []) if v.strip()), "") or (
        letra_comentario.source_from_comment(comentario) or ""
    )
    destino_idioma = idioma.split("+")[-1] if "+" in idioma else idioma_do_campo(campo_existente or "")
    alvo_local = str(idioma_alvo or "").strip()

    def _estruturada_ttml_local(bruto: str) -> LetraEstruturada | None:
        """Estruturada de um TTML local com a tradução da hierarquia.

        Com alvo, a escolha é a dos adaptadores (humana no alvo >
        automática opt-in > humana fora do alvo reserva > automática
        sem opt-in último recurso); sem alvo, o idioma já gravado/
        tradução única, como antes. O tipo vem da marca do próprio
        TTML, nunca do COMMENT da principal independente. Rótulos
        ``xml:lang`` são reconciliados com os versos antes da escolha
        e da classe (mesma reconciliação do motor): tradução EN
        rotulada PT não ganha a prioridade do alvo.
        """
        try:
            doc = reconciliar_idiomas_ttml(binilyrics.parse_ttml(bruto))
            if alvo_local:
                escolhido = binilyrics.pick_translation_lang(
                    doc, alvo_local, automatica_optin=bool(traducao_automatica)
                )
                return letra_de_ttml(doc, idioma_traducao=escolhido or "zxx")
            return letra_de_ttml(doc, idioma_traducao=destino_idioma)
        except Exception:
            return None  # TTML inválido não bloqueia as outras fontes

    def _remover_campo_exato_cedo(motivo: str) -> ResultadoDerivadosLetra | None:
        """--force sem campo separado: só a duplicata exata sai.

        Vale mesmo quando nenhuma derivação nova entra (ambígua,
        humana preservada, duração): a prova é a principal já
        gravada. Fora da matriz LRC embutida, campo existente é
        destino fora da matriz e fica intacto.
        """
        if traducao_separada or not forcar or not principal:
            return None
        if destinos is not None and not destinos.lrc_embutida:
            return None
        plano = plano_remocao_campo_exato(campos_valores_existentes, principal, idioma)
        if not plano:
            return None
        restantes_todos = {
            chave: plano.get(chave, valores) for chave, valores in campos_valores_existentes.items()
        }
        campo_restante = next((chave for chave, valores in restantes_todos.items() if valores), None)
        novas: dict[str, str | list[str]] = {chave: valores for chave, valores in plano.items() if valores}
        remover = {chave for chave, valores in plano.items() if not valores}
        comentario_atualizado = False
        if comentario and campo_restante is None:
            texto_comentario = "\n".join(comentario)
            sem_campo = texto_comentario
            for chave in plano:
                sem_campo = letra_comentario.remover_campo_da_linha(sem_campo, chave)
            if sem_campo != texto_comentario:
                novas["COMMENT"] = sem_campo
                comentario_atualizado = True
        gravar_tags(
            caminho,
            novas,
            opcoes=OpcoesTags(
                remover_chaves=remover,
                lyrics_word_sync=bool(lyrics_word_sync),
                lyrics_separate_translation=True,
                lyrics_preserve_field_values=True,
            ),
        )
        return ResultadoDerivadosLetra(
            campo_traducao=campo_restante,
            campo_removido=True,
            ttml=ttml_existente,
            ttml_embutido=bool(ttml_embutido_existente),
            lrc=lrc_existente,
            motivo=motivo,
            bilingue="+" in idioma,
            sincronizada=texto_lrc_sincronizado_valido(principal),
            fonte=fonte_tags,
            comentario_atualizado=comentario_atualizado,
        )

    # Candidatas locais: (estruturada, fonte, veio_da_principal,
    # campo_alternativo_de_origem). O campo de origem é preservado:
    # promover a alternativa dele à principal não o apaga.
    candidatas: list[tuple[LetraEstruturada, str, bool, str | None]] = []

    def _acrescentar(
        estruturada: LetraEstruturada | None,
        fonte: str,
        da_principal: bool,
        campo_origem: str | None = None,
    ) -> None:
        if estruturada is not None and any(linha.texto for linha in estruturada.linhas):
            candidatas.append((estruturada, fonte, da_principal, campo_origem))

    if principal:
        principal_com_campo = derivar_de_principal(
            principal,
            idioma=idioma,
            tipo_traducao=tipo,
            traducao=traducao_existente,
            idioma_traducao=idioma_do_campo(campo_existente or ""),
            parear_por_posicao=forcar,
        )
        _acrescentar(principal_com_campo, fonte_tags, True)
        # Campo separado alternativo (ex.: principal es+en +
        # LYRICS-PT) é candidata independente: pareia com o original
        # pelos timestamps e a classe decide a principal, sem apagar
        # o campo. A principal sozinha também compete -- campo
        # divergente não é mais ambiguidade que bloqueia tudo.
        alternativas: list[tuple[LetraEstruturada, str]] = []
        for nome_campo, valores_campo in campos_valores_existentes.items():
            for valor_campo in valores_campo:
                alternativa = candidata_campo_alternativo(
                    principal,
                    idioma,
                    tipo,
                    nome_campo,
                    valor_campo,
                    # Marca automática do COMMENT é ambígua entre a
                    # tradução da principal e a do campo: conservador,
                    # o campo conta automática (só promove com opt-in).
                    tipo_campo="automatica" if tipo == "automatica" else "humana",
                )
                if alternativa is not None:
                    alternativas.append((alternativa, nome_campo))
        if alternativas and principal_com_campo is None:
            _acrescentar(
                derivar_de_principal(principal, idioma=idioma, tipo_traducao=tipo),
                fonte_tags,
                True,
            )
        for alternativa, nome_campo in alternativas:
            _acrescentar(alternativa, fonte_tags, False, nome_campo)
        if traducao_existente and forcar and not candidatas:
            # --force: principal intercalada com timestamps diferentes
            # + campo que não casa: converte a principal sozinha; o
            # campo existente fica intacto. Sem force, campo divergente
            # sem pareamento inequívoco continua ambiguidade.
            _acrescentar(
                derivar_de_principal(principal, idioma=idioma, tipo_traducao=tipo, parear_por_posicao=True),
                fonte_tags,
                True,
            )
    ttml_embutido_estruturadas: list[LetraEstruturada] = []
    sidecar_ttml_estruturada: LetraEstruturada | None = None
    for bruto_ttml, fonte_ttml, eh_sidecar in [
        *((valor, fonte_tags, False) for valor in ttml_embutido_valores),
        (sidecar_ttml_bruto, "", True),
    ]:
        if not bruto_ttml.strip():
            continue
        marca_fonte = re.search(r"<!--\s*ultra-core:fonte=(.*?)\s*-->", bruto_ttml)
        de_ttml = _estruturada_ttml_local(bruto_ttml)
        if de_ttml is not None:
            if eh_sidecar:
                sidecar_ttml_estruturada = de_ttml
            else:
                ttml_embutido_estruturadas.append(de_ttml)
        _acrescentar(de_ttml, marca_fonte.group(1).strip() if marca_fonte else fonte_ttml, False)
    sidecar_texto = ""
    sidecar_idioma = ""
    sidecar_fonte = ""
    sidecar_tipo = ""
    tipo_sidecar_efetivo = ""
    sidecar_pares_bilingue = False
    sidecar_dueto = False
    if sidecar_lrc_bruto.strip():
        linhas_sidecar = []
        for linha in sidecar_lrc_bruto.splitlines():
            marca_by = re.match(r"\[by:(.*)\]\s*$", linha.strip(), re.IGNORECASE)
            marca_la = re.match(r"\[la:(.*)\]\s*$", linha.strip(), re.IGNORECASE)
            marca_tr = re.match(r"\[tr:(.*)\]\s*$", linha.strip(), re.IGNORECASE)
            if marca_by:
                sidecar_fonte = marca_by.group(1).strip()
            elif marca_la:
                sidecar_idioma = marca_la.group(1).strip()
            elif marca_tr:
                if marca_tr.group(1).strip().lower() in {"automatica", "automática"}:
                    sidecar_tipo = "automatica"
            else:
                linhas_sidecar.append(linha)
        sidecar_texto = "\n".join(linhas_sidecar).strip()
        if sidecar_texto:
            # Tipo da principal só herda cópia idêntica dela; sidecar
            # independente sem [tr:] é humana, como no motor -- a
            # marca automática da principal não rebaixa PT humana do
            # sidecar (nem o contrário).
            tipo_sidecar_efetivo = sidecar_tipo or (tipo if sidecar_texto == principal.strip() else "")
            # Idioma da principal só herda cópia idêntica dela: sidecar
            # independente sem [la:] com pares é bilíngue de classe
            # incerta (tradução desconhecida), não es+en da principal
            # nem monolíngue que a principal sobrescreve.
            idioma_sidecar_candidata = sidecar_idioma or (
                idioma if sidecar_texto == principal.strip() else ""
            )
            base_sidecar = derivar_de_principal(
                sidecar_texto,
                idioma=idioma_sidecar_candidata,
                tipo_traducao=tipo_sidecar_efetivo,
                parear_por_posicao=forcar,
            )
            sidecar_pares_bilingue = bool(
                base_sidecar is not None and base_sidecar.bilingue and "+" not in sidecar_idioma
            )
            # Dueto monolíngue ([la:en] com pares nos dois conjuntos
            # em EN): classificação é monolíngue, mas o destino fica
            # protegido como incerta -- sobrescrever apagaria os
            # versos exclusivos da segunda voz.
            if (
                base_sidecar is not None
                and not base_sidecar.bilingue
                and sidecar_idioma
                and "+" not in sidecar_idioma
            ):
                sidecar_dueto = pares_sincronizados_lrc(sidecar_texto)
            if base_sidecar is not None and (base_sidecar.bilingue or not traducao_existente):
                _acrescentar(base_sidecar, sidecar_fonte, False)
            else:
                _acrescentar(
                    derivar_de_principal(
                        sidecar_texto,
                        idioma=idioma_sidecar_candidata,
                        tipo_traducao=tipo_sidecar_efetivo,
                        traducao=traducao_existente,
                        idioma_traducao=idioma_do_campo(campo_existente or ""),
                        parear_por_posicao=forcar,
                    ),
                    sidecar_fonte,
                    False,
                )
    if not candidatas:
        motivo_ambiguo = "derivação ambígua: principal/campo não casam de forma inequívoca"
        removido_cedo = _remover_campo_exato_cedo(motivo_ambiguo)
        if removido_cedo is not None:
            return removido_cedo
        return ResultadoDerivadosLetra(
            campo_traducao=campo_existente,
            ttml=ttml_existente,
            ttml_embutido=bool(ttml_embutido_existente),
            lrc=lrc_existente,
            motivo=motivo_ambiguo,
        )

    def _intervalo_estruturada(estruturada_c: LetraEstruturada) -> tuple[int, int]:
        return _intervalo_classe_local(
            estruturada_c.idioma_original,
            estruturada_c.idioma_traducao,
            estruturada_c.bilingue,
            estruturada_c.tipo_traducao,
            alvo_local,
            promover_automatica=bool(traducao_automatica),
        )

    def _chave_candidata(item: tuple[LetraEstruturada, str, bool, str | None]) -> tuple:
        estruturada_c = item[0]
        ultimo_c = max((linha.inicio_ms or 0) for linha in estruturada_c.linhas if linha.texto)
        cabe = _duracao_s <= 0 or ultimo_c <= (_duracao_s + 5) * 1000
        melhor_classe, pior_classe = _intervalo_estruturada(estruturada_c)
        # Sincronia manda primeiro (plana nunca vence sincronizada);
        # depois classe de idioma: pior caso menor vence, e no
        # empate de pior caso o melhor caso menor (en+unknown humana
        # (0, 2) sobre humana fora do alvo (2, 2), abaixo de
        # automática opt-in (1, 1) e de PT humana provada (0, 0)).
        return (
            cabe,
            estruturada_c.sincronizada,
            -pior_classe,
            -melhor_classe,
            estruturada_c.bilingue,
            estruturada_c.traducao_completa,
            sum(1 for linha in estruturada_c.linhas if linha.traducao),
        )

    # Melhor primeiro; empate fica com a fonte mais cedo da lista
    # (principal+campo vence TTML/sidecar equivalentes).
    estruturada, fonte_estruturada, estruturada_da_principal, campo_origem_escolhida = max(
        candidatas, key=_chave_candidata
    )
    classe_escolhida = _intervalo_estruturada(estruturada)

    def _resultado_sem_tocar(motivo: str) -> ResultadoDerivadosLetra:
        removido_cedo = _remover_campo_exato_cedo(motivo)
        if removido_cedo is not None:
            return removido_cedo
        return ResultadoDerivadosLetra(
            campo_traducao=campo_existente,
            ttml=ttml_existente,
            ttml_embutido=bool(ttml_embutido_existente),
            lrc=lrc_existente,
            motivo=motivo,
            bilingue=estruturada.bilingue,
            sincronizada=estruturada.sincronizada,
            fonte=fonte_estruturada or fonte_tags,
            idioma=(
                f"{estruturada.idioma_original}+{estruturada.idioma_traducao}"
                if estruturada.bilingue and estruturada.idioma_original and estruturada.idioma_traducao
                else estruturada.idioma_original
            ),
            tipo_traducao=estruturada.tipo_traducao,
        )

    def _intercalada_timestamps_iguais(texto: str) -> bool:
        """Principal já bilíngue intercalada com timestamps iguais."""
        linhas_texto, offset_texto = _analisar_lrc(texto)
        if offset_texto:
            return False
        grupos: dict[int, list[str]] = {}
        for linha_texto in linhas_texto:
            if linha_texto.inicio_ms is not None and linha_texto.texto and linha_texto.texto != _PAUSA:
                grupos.setdefault(linha_texto.inicio_ms, []).append(linha_texto.texto)
        return any(len(grupo) == 2 and grupo[0] != grupo[1] for grupo in grupos.values()) and all(
            len(grupo) <= 2 for grupo in grupos.values()
        )

    # Tradução humana já gravada (campo ou intercalada, sem marca de
    # automática) nunca é substituída/completada por automática de
    # outro formato sem opt-in, nem sem --force. Com opt-in, PT
    # automática (classe 1) promove sobre humana fora do alvo
    # (classe 2) destino a destino, sem tocar classe 0/1 gravada.
    humana_existente = bool(
        (
            tipo != "automatica"
            and (campo_existente or "+" in idioma or _intercalada_timestamps_iguais(principal))
        )
        or (tipo_sidecar_efetivo != "automatica" and ("+" in sidecar_idioma or sidecar_pares_bilingue))
    )
    if (
        estruturada.tipo_traducao == "automatica"
        and humana_existente
        and not (traducao_automatica and classe_escolhida == (1, 1))
    ):
        return _resultado_sem_tocar("tradução humana existente preservada (automática não substitui)")
    # Verso além do fim da faixa (+ folga de 5 s, mesma da cascata) é
    # versão errada: conversão local não importa alinhamento inválido.
    duracao_s = _duracao_s
    if duracao_s > 0 and estruturada.linhas:
        ultimo_ms = max((linha.inicio_ms or 0) for linha in estruturada.linhas if linha.texto)
        if ultimo_ms > (duracao_s + 5) * 1000 and fonte_estruturada.lower() != "lrcred":
            return _resultado_sem_tocar("letra local além da duração da faixa (versão errada)")

    def _tem_verso_sincronizado(texto: str) -> bool:
        linhas_texto, _offset = _analisar_lrc(texto)
        return any(linha_texto.inicio_ms is not None and linha_texto.texto for linha_texto in linhas_texto)

    def _intercalar_preservando(texto_existente: str) -> str:
        """Intercala a tradução preservando as linhas já gravadas.

        Tempos por palavra (LRC estendido) e marcas de pausa do texto
        existente ficam byte a byte; só a linha da tradução entra,
        no timestamp do original. Texto existente já bilíngue (ex.:
        principal es+en promovida pelo ``LYRICS-PT``) intercala sobre
        os originais pareados: a tradução antiga sai e a da candidata
        entra no lugar, sem perder os tempos por palavra do original.
        Sem correspondência verso a verso com a estruturada, cai no
        texto derivado renderizando as palavras da candidata.
        """
        if not estruturada.bilingue or not lyrics_word_sync:
            # Padrão Neutron: linha por linha, sem word-sync. Pausas
            # temporizadas e timestamps iguais ficam.
            return texto_principal_lrc(estruturada)
        if not texto_existente.strip():
            return texto_principal_lrc(estruturada, com_palavras=True)
        linhas_existentes, offset_existente = _analisar_lrc(texto_existente)
        if offset_existente:
            return texto_principal_lrc(estruturada, com_palavras=True)
        uteis_existentes = [
            linha.texto
            for linha in linhas_existentes
            if linha.inicio_ms is not None and linha.texto and linha.texto != _PAUSA
        ]
        originais = [linha.texto for linha in estruturada.linhas if linha.texto and linha.texto != _PAUSA]
        # Índices (em ``linhas_existentes``) da tradução antiga de uma
        # bilíngue já intercalada: segunda linha de cada timestamp
        # pareado. Comparar o texto completo com os originais da
        # candidata nunca casava e o fallback apagava o word-sync.
        traducoes_antigas: set[int] = set()
        if uteis_existentes != originais:
            derivada_antiga = _derivar_intercalada(linhas_existentes, "", "", "")
            pareados = (
                [linha.texto for linha in derivada_antiga.linhas if linha.texto and linha.texto != _PAUSA]
                if derivada_antiga is not None
                else []
            )
            if pareados != originais:
                return texto_principal_lrc(estruturada, com_palavras=True)
            tempos_vistos: set[int] = set()
            for indice_existente, linha_existente in enumerate(linhas_existentes):
                tempo_existente = linha_existente.inicio_ms
                if tempo_existente is None:
                    continue
                if tempo_existente in tempos_vistos:
                    traducoes_antigas.add(indice_existente)
                else:
                    tempos_vistos.add(tempo_existente)
        # Versos conferidos um a um acima: tradução casa pela posição,
        # mesmo se a fonte bilíngue usa timestamps diferentes dos da
        # linha existente (procurar pelo tempo omitia/trocava versos).
        fila_posicional: list[str | None] = [
            linha_estruturada.traducao
            for linha_estruturada in estruturada.linhas
            if linha_estruturada.texto and linha_estruturada.texto != _PAUSA
        ]
        saida: list[str] = []
        # Cada tag de tempo da varredura bruta é, em ordem, uma linha
        # de ``linhas_existentes`` (mesma leitura de ``_analisar_lrc``):
        # é assim que a tradução antiga pareada é pulada sem tocar no
        # original bruto (word tags/pausas byte a byte).
        indice_existente = 0
        for bruta in texto_existente.splitlines():
            linha_bruta = bruta.strip().lstrip("\ufeff").strip()
            marcas = list(_TAG_LRC_RE.finditer(linha_bruta))
            if not marcas or not linha_bruta.startswith("["):
                if linha_bruta:
                    saida.append(linha_bruta)
                continue
            resto = _TAG_LRC_RE.sub("", linha_bruta).strip()
            visivel, _palavras = _palavras_de_lrc(resto)
            for tag in marcas:
                eh_traducao_antiga = indice_existente in traducoes_antigas
                indice_existente += 1
                if eh_traducao_antiga:
                    continue
                tempo = _ms(tag.group(1), tag.group(2), tag.group(3))
                saida.append(f"{_marca_lrc(tempo)}{resto}" if resto else _marca_lrc(tempo))
                if not visivel or visivel == _PAUSA:
                    continue
                if fila_posicional:
                    traducao_linha = fila_posicional.pop(0)
                    if traducao_linha:
                        saida.append(f"{_marca_lrc(tempo)}{traducao_linha}")
        return "\n".join(saida)

    # Principal bilíngue intercalada é a única tradução: fonte
    # monolíngue válida reaproveita as traduções dela quando os
    # originais correspondem; sem correspondência, não sobrescreve.
    principal_traducao_sem_par = False
    if (
        principal
        and not campo_existente
        and _intercalada_timestamps_iguais(principal)
        and estruturada.sincronizada
        and not estruturada.bilingue
    ):
        derivada_principal = derivar_de_principal(
            principal,
            idioma=idioma,
            tipo_traducao=tipo,
            traducao=traducao_existente,
            idioma_traducao=idioma_do_campo(campo_existente or ""),
            parear_por_posicao=forcar,
        )
        if derivada_principal is not None and derivada_principal.bilingue:
            originais_estruturada = [
                linha.texto for linha in estruturada.linhas if linha.texto and linha.texto != _PAUSA
            ]
            originais_principal = [
                linha.texto for linha in derivada_principal.linhas if linha.texto and linha.texto != _PAUSA
            ]
            traducoes_principal = [
                linha.traducao for linha in derivada_principal.linhas if linha.texto and linha.texto != _PAUSA
            ]
            if originais_estruturada == originais_principal and any(traducoes_principal):
                fila_traducoes = iter(traducoes_principal)
                estruturada = LetraEstruturada(
                    linhas=tuple(
                        LinhaLetra(
                            texto=linha.texto,
                            inicio_ms=linha.inicio_ms,
                            fim_ms=linha.fim_ms,
                            traducao=next(fila_traducoes)
                            if linha.texto and linha.texto != _PAUSA
                            else linha.traducao,
                            palavras=linha.palavras,
                            agente=linha.agente,
                            secao=linha.secao,
                        )
                        for linha in estruturada.linhas
                    ),
                    idioma_original=estruturada.idioma_original or derivada_principal.idioma_original,
                    idioma_traducao=derivada_principal.idioma_traducao,
                    tipo_traducao=derivada_principal.tipo_traducao,
                    traducao_completa=derivada_principal.traducao_completa,
                    agentes=dict(estruturada.agentes),
                )
            else:
                principal_traducao_sem_par = True
        else:
            principal_traducao_sem_par = True

    principal_intercalada = bool(principal and _intercalada_timestamps_iguais(principal))
    # Separadas já corretas (original + campo sincronizado): não
    # voltar a juntas nem reescrever a principal.
    separada_existente = bool(
        principal
        and not principal_intercalada
        and campo_existente
        and traducao_existente
        and texto_lrc_sincronizado_valido(traducao_existente)
        and estruturada.bilingue
    )
    # Já separada sem --force fica separada mesmo voltando a juntas
    # na config (migração é só com --force, nos dois sentidos).
    # Separada de verdade declara o par de idiomas do campo
    # (LYRICS_LANG=en+pt + LYRICS-PT, como o motor grava).
    # Monolíngue + campo legado (LYRICS_LANG=en) não é representação
    # separada: sem --force completa juntas e preserva o campo.
    separada_declarada = bool(
        separada_existente and "+" in idioma and campo_traducao(idioma.split("+")[-1]) == campo_existente
    )
    separada_preservada = separada_declarada and not forcar
    principal_separada_ok = separada_existente and (traducao_separada or separada_preservada)
    # Alternativa diferente no campo bloqueia migrar juntas ->
    # separadas sem perda (a tradução intercalada não some), com ou
    # sem --force: conversão por linha/tempos não pode descartá-la.
    alternativa_bloqueia_migracao = bool(
        traducao_separada
        and principal_intercalada
        and campo_existente
        and traducao_existente
        and texto_lrc_sincronizado_valido(traducao_existente)
        and not campo_eh_traducao_exata_da_principal(principal, campo_existente, traducao_existente, idioma)
        and (
            lyrics_word_sync
            or not campo_eh_traducao_exata_da_principal(
                remover_sincronizacao_palavra_lrc(principal),
                campo_existente,
                remover_sincronizacao_palavra_lrc(traducao_existente),
                idioma,
            )
        )
    )
    classe_escolhida = _intervalo_estruturada(estruturada)
    quer_campo = (traducao_separada or separada_preservada) and (destinos is None or destinos.lrc_embutida)
    migracao_separada_pendente = False
    quer_ttml_arquivo = gravar_ttml if destinos is None else destinos.ttml_arquivo
    quer_ttml_embutido = bool(destinos and destinos.ttml_embutida)
    quer_lrc_arquivo = bool(destinos and destinos.lrc_arquivo)
    # Principal: completa a faltante e sobe a monolíngue/plana para a
    # bilíngue intercalada (ou sincronizada) derivada localmente, sem
    # rebaixar a que já está intercalada com timestamps iguais.
    principal_cabe = bool(
        duracao_s <= 0
        or fonte_tags.lower() == "lrcred"
        or (
            texto_lrc_sincronizado_valido(principal)
            and max(
                (
                    (linha.inicio_ms or 0)
                    for linha in _analisar_lrc(principal)[0]
                    if linha.texto and linha.texto != _PAUSA
                ),
                default=0,
            )
            <= (duracao_s + 5) * 1000
        )
    )
    so_remover_palavra_possivel = bool(
        principal and principal_cabe and not lyrics_word_sync and _TAG_PALAVRA_RE.search(principal)
    )
    # Classe de cada destino já gravado (intervalo real, automática
    # gravada protegida): destino sincronizado só é sobrescrito por
    # classe provada estritamente melhor -- sidecar PT humana sobre
    # principal EN/fora do alvo, sem rede/force; en+unknown humana
    # (0, 2) não cai p/ automática PT nem humana fora do alvo.
    if campo_existente and "+" not in idioma:
        _orig_principal, _trad_principal = idioma, idioma_do_campo(campo_existente)
        _bilingue_principal = True
    elif "+" in idioma:
        _orig_principal, _, _trad_principal = idioma.partition("+")
        _bilingue_principal = True
    elif principal and _intercalada_timestamps_iguais(principal):
        _orig_principal, _trad_principal, _bilingue_principal = idioma, "", True
    else:
        _orig_principal, _trad_principal, _bilingue_principal = idioma, "", False
    classe_principal = _intervalo_classe_local(
        _orig_principal,
        _trad_principal,
        _bilingue_principal,
        tipo or ("humana" if _bilingue_principal else ""),
        alvo_local,
    )
    principal_upgrade_classe = bool(
        principal
        and _tem_verso_sincronizado(principal)
        and estruturada.sincronizada
        and classe_escolhida[1] < classe_principal[0]
    )
    # Alternativa vencedora só libera a migração separadas sem
    # preservar a intercalada antiga com classe comprovadamente
    # superior (PT sobre EN); mesma classe mais completa divergente
    # mantém o bloqueio e nada some.
    if campo_origem_escolhida == campo_existente and principal_upgrade_classe:
        alternativa_bloqueia_migracao = False
    _orig_sidecar, _, _trad_sidecar = sidecar_idioma.partition("+")
    # Pares sincronizados sem [la:] (ou só com o original): bilíngue
    # de classe incerta protegida, nunca monolíngue sobrescrevível.
    _bilingue_sidecar = "+" in sidecar_idioma or sidecar_pares_bilingue or sidecar_dueto
    classe_sidecar_lrc = _intervalo_classe_local(
        _orig_sidecar,
        _trad_sidecar,
        _bilingue_sidecar,
        tipo_sidecar_efetivo or ("humana" if _bilingue_sidecar else ""),
        alvo_local,
    )
    sidecar_lrc_upgrade_classe = bool(
        sidecar_texto
        and _tem_verso_sincronizado(sidecar_texto)
        and estruturada.sincronizada
        and classe_escolhida[1] < classe_sidecar_lrc[0]
    )

    def _upgrade_sobre_ttml(estruturadas_destino: list[LetraEstruturada]) -> bool:
        sincronizadas_destino = [e for e in estruturadas_destino if e.sincronizada]
        return bool(
            sincronizadas_destino
            and estruturada.sincronizada
            and classe_escolhida[1]
            < min(
                _intervalo_classe_local(
                    e.idioma_original, e.idioma_traducao, e.bilingue, e.tipo_traducao, alvo_local
                )[0]
                for e in sincronizadas_destino
            )
        )

    ttml_embutido_upgrade_classe = _upgrade_sobre_ttml(ttml_embutido_estruturadas)
    sidecar_ttml_upgrade_classe = _upgrade_sobre_ttml(
        [sidecar_ttml_estruturada] if sidecar_ttml_estruturada is not None else []
    )
    principal_protegida_classe = bool(
        principal and _tem_verso_sincronizado(principal) and classe_principal[0] < classe_escolhida[1]
    )
    # Representação resolvida antes de gravar: upgrade de classe
    # sobre juntas existente sem --force fica juntas (troca só a
    # tradução vencedora, campo novo não duplica nem a intercalada
    # some); sem upgrade, a conversão que já reescreve a principal
    # (word->linha, tempos corrigidos) separa como antes. Separadas
    # só separa com campo aplicável p/ a vencedora (tradução de
    # idioma desconhecido sem campo fica juntas, nunca some).
    separacao_sem_campo = bool(traducao_separada and estruturada.bilingue and not estruturada.campo_traducao)
    preservar_juntas = bool(
        traducao_separada
        and principal_intercalada
        and (separacao_sem_campo or (not forcar and principal_upgrade_classe))
    )
    separar_principal = bool(
        (traducao_separada or separada_preservada) and not preservar_juntas and not separacao_sem_campo
    )
    quer_principal = bool(
        (
            (destinos and destinos.lrc_embutida)
            or (
                destinos is None
                and forcar
                and (
                    (separar_principal and principal_intercalada)
                    or (not traducao_separada and campo_existente and not principal_intercalada)
                )
            )
        )
        and estruturada.sincronizada
        and not (principal_protegida_classe and not so_remover_palavra_possivel)
        and not (
            principal_traducao_sem_par and fonte_tags.lower() != "lrcred" and not so_remover_palavra_possivel
        )
        and (
            not principal
            or not _tem_verso_sincronizado(principal)
            or principal_upgrade_classe
            or (
                estruturada.bilingue
                and not _intercalada_timestamps_iguais(principal)
                and not principal_separada_ok
            )
            or (
                separar_principal
                and forcar
                and estruturada.bilingue
                and principal_intercalada
                and not alternativa_bloqueia_migracao
            )
            or (not lyrics_word_sync and _TAG_PALAVRA_RE.search(principal))
            or (
                principal
                and _tem_verso_sincronizado(principal)
                and not principal_cabe
                and estruturada.bilingue
            )
        )
    )
    # Juntas existente sem --force fica juntas (preservar_juntas):
    # campo novo duplicaria a tradução intercalada, mesmo quando a
    # principal é reescrita pelo upgrade de classe/word -- ela sai
    # juntas com a tradução vencedora. Campo já existente continua
    # mantido/completado (não é campo novo).
    migracao_separada_pendente = bool(
        quer_campo
        and not campo_existente
        and (preservar_juntas or (principal_intercalada and not forcar and not quer_principal))
    )
    if migracao_separada_pendente:
        quer_campo = False
    # Só sincronizada, sempre: sem tempos, nenhum derivado novo de
    # TTML/campo nasce da plana já gravada -- e ela fica intacta.
    # Exceção por destino: copiar o TTML embutido sincronizado para
    # arquivo continua valendo mesmo com principal plana (a fonte
    # desse destino é o próprio TTML, que tem tempos).
    embutido_sincronizado = any(ttml_sincronizado_valido(v) for v in ttml_embutido_valores)
    marca_embutido = re.search(r"<!--\s*ultra-core:fonte=(.*?)\s*-->", ttml_embutido_existente)
    fonte_embutido = marca_embutido.group(1).strip() if marca_embutido else fonte_tags
    embutido_copiavel = bool(
        embutido_sincronizado
        and (_ttml_cabe_duracao(ttml_embutido_existente) or fonte_embutido.lower() == "lrcred")
    )
    derivados_bloqueados = bool(
        not estruturada.sincronizada and (quer_campo or quer_ttml_arquivo or quer_ttml_embutido)
    )
    if derivados_bloqueados:
        quer_campo = False
        quer_ttml_embutido = False
        if not embutido_copiavel:
            quer_ttml_arquivo = False
    # Bilíngue de classe incerta (tradução sem idioma conhecido) não
    # vira TTML derivado: sem xml:lang da tradução, o TTML sairia só
    # com o original e a tradução sumiria desse destino. Idioma
    # detectável pelo texto (mesma resolução do renderizador) libera
    # a exportação sem promover a classe p/ outros destinos. Copiar o
    # TTML embutido já gravado continua valendo.
    _reconciliada_ttml = reconciliar_idioma_estruturada(estruturada)

    def _escrita(idioma: str) -> str:
        return next(
            (
                parte
                for parte in normalizar_idioma(idioma).split("-")[1:]
                if len(parte) == 4 and parte.isalpha()
            ),
            "",
        )

    # Escritas distintas declaradas (zh-Hant+zh-Hans) não são dueto:
    # o TTML preserva os dois xml:lang e os dois conjuntos de versos.
    _escritas_distintas = bool(
        _escrita(_reconciliada_ttml.idioma_original)
        and _escrita(_reconciliada_ttml.idioma_traducao)
        and _escrita(_reconciliada_ttml.idioma_original) != _escrita(_reconciliada_ttml.idioma_traducao)
    )
    ttml_sem_idioma_bloqueado = bool(
        estruturada.bilingue
        and (
            not _reconciliada_ttml.idioma_traducao
            # Segunda voz no mesmo idioma do original (dueto sem
            # [la:]): virar legenda omitiria a voz na leitura local.
            or (
                _reconciliada_ttml.idioma_original
                and not _escritas_distintas
                and mxm_traducao.lang_base(_reconciliada_ttml.idioma_traducao)
                == mxm_traducao.lang_base(_reconciliada_ttml.idioma_original)
            )
        )
        and (quer_ttml_arquivo or quer_ttml_embutido)
    )
    if ttml_sem_idioma_bloqueado:
        quer_ttml_embutido = False
        if not embutido_copiavel:
            quer_ttml_arquivo = False
    # TTML gravado segue o word-sync da configuração: desligado, a
    # estruturada vira linha por linha antes de renderizar.
    estruturada_ttml = estruturada if lyrics_word_sync else sem_sincronizacao_palavra(estruturada)
    campo = campo_existente
    campo_acrescentado = False
    campo_atualizado = False
    novas_tags: dict[str, str | list[str]] = {}
    principal_acrescentada = False
    principal_atualizada = False
    principal_tempos_corrigidos = False
    traducao_separada_local: str | None = None
    campo_separada_local: str | None = None
    if quer_principal:
        principal_bilingue = bool(
            _intercalada_timestamps_iguais(principal) or "+" in idioma or campo_existente
        )
        so_remover_palavra = bool(
            principal
            and _tem_verso_sincronizado(principal)
            and principal_cabe
            and not principal_upgrade_classe
            and not lyrics_word_sync
            and _TAG_PALAVRA_RE.search(principal)
            and (principal_bilingue or not estruturada.bilingue)
        )
        if separar_principal and estruturada.bilingue and not alternativa_bloqueia_migracao:
            # Separadas: principal só original, sem duplicar a
            # tradução (que fica só no campo). Linhas brutas da
            # principal juntas são preservadas ao separar.
            # Conversão por linha: separador recebe os mesmos
            # valores normalizados que liberaram a migração (word
            # divergente não rejeita nem troca os tempos de linha).
            principal_para_separar = (
                principal if lyrics_word_sync else remover_sincronizacao_palavra_lrc(principal)
            )
            traducao_para_separar = (
                traducao_existente
                if lyrics_word_sync or not traducao_existente
                else remover_sincronizacao_palavra_lrc(traducao_existente)
            )
            separada_local = None
            if principal_intercalada and principal_cabe:
                # Original primeiro (espaços normalizados pelo parser
                # de palavras); sem marcas só como segunda tentativa.
                separada_local = separar_principal_intercalada(
                    principal,
                    idioma=idioma,
                    tipo_traducao=tipo,
                    campo_explicito=campo_existente,
                    texto_traducao_explicito=traducao_existente,
                )
                if separada_local is None and not lyrics_word_sync:
                    separada_local = separar_principal_intercalada(
                        principal_para_separar,
                        idioma=idioma,
                        tipo_traducao=tipo,
                        campo_explicito=campo_existente,
                        texto_traducao_explicito=traducao_para_separar,
                    )
                if separada_local is None and campo_origem_escolhida == campo_existente:
                    # Campo alternativo é a vencedora: separa a antiga
                    # intercalada sem o campo explícito divergente --
                    # o original sai e a vencedora já está no campo.
                    separada_local = separar_principal_intercalada(
                        principal, idioma=idioma, tipo_traducao=tipo
                    ) or (
                        separar_principal_intercalada(
                            principal_para_separar, idioma=idioma, tipo_traducao=tipo
                        )
                        if not lyrics_word_sync
                        else None
                    )
            if separada_local:
                texto_principal = separada_local[0]
                traducao_separada_local = separada_local[2]
                campo_separada_local = separada_local[1]
                # A tradução antiga intercalada só vira campo se for a
                # vencedora (mesmo campo e versos dela) ou parcial do
                # mesmo campo (base local preservada, lacunas da
                # vencedora completa preenchem): upgrade PT sobre
                # juntas es+en grava a PT vencedora nos tempos do
                # original final, nunca a EN antiga; antiga automática
                # completa/parcial cede à vencedora humana.
                versos_antiga = [
                    linha.texto
                    for linha in _analisar_lrc(traducao_separada_local)[0]
                    if linha.texto and linha.texto != _PAUSA
                ]
                versos_vencedora = [linha.traducao for linha in estruturada.linhas if linha.traducao]
                restantes_vencedora = list(versos_vencedora)
                antiga_vencedora = bool(
                    campo_separada_local
                    and campo_separada_local == estruturada.campo_traducao
                    and versos_antiga
                    and not (tipo == "automatica" and estruturada.tipo_traducao == "humana")
                )
                if antiga_vencedora and len(versos_antiga) >= len(versos_vencedora):
                    for verso_antiga in versos_antiga:
                        if verso_antiga in restantes_vencedora:
                            restantes_vencedora.remove(verso_antiga)
                        else:
                            antiga_vencedora = False
                            break
                if not antiga_vencedora:
                    traducao_separada_local = None
                    campo_separada_local = None
                # Original final é o da vencedora: versos originais
                # divergentes da antiga não desalinham do campo novo.
                versos_original_final = [
                    linha.texto
                    for linha in _analisar_lrc(texto_principal)[0]
                    if linha.texto and linha.texto != _PAUSA
                ]
                if versos_original_final != [
                    linha.texto for linha in estruturada.linhas if linha.texto and linha.texto != _PAUSA
                ]:
                    texto_principal = texto_original_lrc(estruturada, com_palavras=lyrics_word_sync)
                    traducao_separada_local = None
                    campo_separada_local = None
            elif (
                principal
                and principal_cabe
                and not principal_intercalada
                and _tem_verso_sincronizado(principal)
                and [
                    linha.texto
                    for linha in _analisar_lrc(principal)[0]
                    if linha.texto and linha.texto != _PAUSA
                ]
                == [linha.texto for linha in estruturada.linhas if linha.texto and linha.texto != _PAUSA]
            ):
                # Principal já é o original (word tags/tempos dela):
                # separadas preserva byte a byte; campo acompanha.
                texto_principal = principal.lstrip("\ufeff")
            elif principal_intercalada and campo_existente and principal_cabe:
                # Separação falhou com campo existente: não trocar só
                # o original por outra fonte (desalinharia do campo);
                # juntas preservada, convertida por linha se for o caso.
                texto_principal = (
                    remover_sincronizacao_palavra_lrc(principal) if not lyrics_word_sync else principal
                )
            else:
                texto_principal = texto_original_lrc(estruturada, com_palavras=lyrics_word_sync)
            if so_remover_palavra and not lyrics_word_sync:
                texto_principal = remover_sincronizacao_palavra_lrc(texto_principal)
        else:
            texto_principal = (
                remover_sincronizacao_palavra_lrc(principal)
                if so_remover_palavra
                # Principal além da duração não é reutilizada nem com
                # word-sync: a candidata válida renderiza com os
                # tempos próprios.
                else _intercalar_preservando(principal if principal_cabe else "")
            )
        if texto_principal and texto_principal.strip() != principal.strip():
            novas_tags["LYRICS"] = texto_principal
            principal_acrescentada = not principal
            principal_atualizada = bool(principal)
            principal_tempos_corrigidos = bool(principal and not so_remover_palavra)
            if not so_remover_palavra:
                novas_tags["LYRICS_BILINGUAL"] = "1" if estruturada.bilingue else "0"
                if estruturada.idioma_original and estruturada.idioma_traducao and estruturada.bilingue:
                    idioma_traducao_final = (
                        idioma_do_campo(campo_separada_local)
                        if campo_separada_local and campo_separada_local != estruturada.campo_traducao
                        else estruturada.idioma_traducao
                    )
                    novas_tags["LYRICS_LANG"] = f"{estruturada.idioma_original}+{idioma_traducao_final}"
                elif estruturada.idioma_original and (not idioma or principal_upgrade_classe):
                    novas_tags["LYRICS_LANG"] = estruturada.idioma_original
                if fonte_estruturada and (not fonte_tags or principal_upgrade_classe):
                    novas_tags["LYRICS_SOURCE"] = fonte_estruturada
    ttml_embutido = bool(ttml_embutido_existente)
    ttml_embutido_acrescentado = False
    ttml_embutido_atualizado = False
    if quer_ttml_embutido and estruturada.sincronizada:
        if not ttml_embutido:
            novas_tags["LYRICS_TTML"] = renderizar_ttml(estruturada_ttml)
            ttml_embutido = True
            ttml_embutido_acrescentado = True
        elif not embutido_sincronizado or ttml_embutido_upgrade_classe:
            # Upgrade seguro: TTML embutido plano sobe para o
            # sincronizado derivado, e sincronizado de classe pior
            # sobe p/ classe provada melhor (PT humana local sobre
            # EN/fora do alvo); classe igual/melhor fica.
            novas_tags["LYRICS_TTML"] = renderizar_ttml(estruturada_ttml)
            ttml_embutido_atualizado = True
        elif len(ttml_embutido_valores) > 1 or not lyrics_word_sync:
            # Multivalor: todos os sincronizados ficam (convertidos
            # p/ linha se word desligado); só plano/inválido sai.
            sincronizados = [v for v in ttml_embutido_valores if ttml_sincronizado_valido(v)]
            convertidos: list[str] = []
            for valor_sincronizado in sincronizados:
                convertido_valor = (
                    ttml_sem_sincronizacao_palavra(valor_sincronizado)
                    if not lyrics_word_sync
                    else valor_sincronizado
                )
                if convertido_valor:
                    convertidos.append(convertido_valor)
            if (
                len(convertidos) == len(sincronizados)
                and convertidos
                and convertidos != ttml_embutido_valores
            ):
                novas_tags["LYRICS_TTML"] = convertidos[0] if len(convertidos) == 1 else convertidos
                ttml_embutido_atualizado = True
    # Campo existente plano não completa: sobe para a tradução
    # sincronizada derivada (mesmo campo); campo por palavra com
    # word-sync desligado vira linha, timestamps intactos. Campo
    # sincronizado existente só cede p/ classe provada melhor:
    # mesmo campo substitui, outro idioma acrescenta sem apagar.
    classe_campo_existente = (
        _intervalo_classe_local("zz", idioma_do_campo(campo or ""), True, tipo or "humana", alvo_local)
        if campo
        else (3, 3)
    )
    campo_upgrade_classe = bool(
        quer_campo
        and campo is not None
        and traducao_existente
        and texto_lrc_sincronizado_valido(traducao_existente)
        and estruturada.sincronizada
        and estruturada.texto_traducao()
        and classe_escolhida[1] < classe_campo_existente[0]
        and estruturada.texto_traducao() != traducao_existente
        and not (estruturada.campo_traducao != campo and estruturada.campo_traducao in campos_existentes)
    )
    if campo_upgrade_classe and campo is not None and estruturada.campo_traducao == campo:
        # Classe melhor entra primeiro; alternativas multivalor do
        # mesmo campo ficam preservadas depois dela.
        texto_novo_campo = estruturada.texto_traducao() or ""
        valores_novos = [texto_novo_campo] + [v for v in valores_campo_existente if v != texto_novo_campo]
        novas_tags[campo] = valores_novos[0] if len(valores_novos) == 1 else valores_novos
        campo_atualizado = True
    if quer_campo and campo is not None and traducao_existente and not campo_upgrade_classe:
        sincronizados_campo = [
            v if lyrics_word_sync else remover_sincronizacao_palavra_lrc(v)
            for v in valores_campo_existente
            if texto_lrc_sincronizado_valido(v)
        ]
        if sincronizados_campo and len(sincronizados_campo) != len(valores_campo_existente):
            # Plano ao lado de sincronizado: só sai o plano que é
            # duplicata confirmada (mesmos versos) do sincronizado;
            # alternativa plana diferente fica preservada. O
            # sincronizado entra no campo canônico (TXXX no MP3) e
            # realinha se a principal foi corrigida na operação.
            versos_sync = [
                [linha.texto for linha in _analisar_lrc(v)[0] if linha.texto] for v in sincronizados_campo
            ]
            planas_alternativas = [
                v
                for v in valores_campo_existente
                if not texto_lrc_sincronizado_valido(v)
                and [linha.texto for linha in _analisar_lrc(v)[0] if linha.texto] not in versos_sync
            ]
            finais_campo = list(sincronizados_campo)
            texto_campo_novo = estruturada.texto_traducao()
            if (
                principal_tempos_corrigidos
                and duracao_s > 0
                and texto_campo_novo
                and estruturada.bilingue
                and estruturada.campo_traducao == campo
            ):
                corrigido = (
                    texto_campo_novo
                    if lyrics_word_sync
                    else remover_sincronizacao_palavra_lrc(texto_campo_novo)
                )
                versos_novos = [linha.texto for linha in _analisar_lrc(corrigido)[0] if linha.texto]
                finais_campo = [
                    corrigido
                    if [linha.texto for linha in _analisar_lrc(v)[0] if linha.texto] == versos_novos
                    and max(
                        (linha.inicio_ms or 0 for linha in _analisar_lrc(v)[0] if linha.texto),
                        default=0,
                    )
                    > (duracao_s + 5) * 1000
                    else v
                    for v in finais_campo
                ]
            finais_campo.extend(planas_alternativas)
            if finais_campo == valores_campo_existente and Path(caminho).suffix.lower() == ".mp3":
                # Valores iguais podem viver só em USLT: com opt-in,
                # o campo canônico é o TXXX -- sem ele, grava.
                try:
                    import mutagen.id3 as _id3

                    tem_txxx = any(
                        str(f.desc or "").strip().upper() == campo
                        and [str(v) for v in f.text] == finais_campo[: len(f.text)]
                        and str(f.text[0]) == finais_campo[0]
                        for f in _id3.ID3(str(caminho)).getall("TXXX")
                        if f.text
                    )
                except Exception:
                    tem_txxx = True
                if not tem_txxx:
                    novas_tags[campo] = finais_campo[0] if len(finais_campo) == 1 else finais_campo
                    campo_atualizado = True
            if finais_campo != valores_campo_existente:
                novas_tags[campo] = finais_campo[0] if len(finais_campo) == 1 else finais_campo
                campo_atualizado = True
        elif (
            lyrics_word_sync
            and traducao_separada_local
            and _TAG_PALAVRA_RE.search(traducao_separada_local)
            and [
                (linha.inicio_ms, linha.texto)
                for linha in _analisar_lrc(traducao_separada_local)[0]
                if linha.texto
            ]
            == [
                (linha.inicio_ms, linha.texto)
                for linha in _analisar_lrc(traducao_existente)[0]
                if linha.texto
            ]
            and traducao_separada_local.strip() != traducao_existente.strip()
        ):
            # Campo exato por linha + principal juntas por palavra:
            # migração separadas preserva os tempos por palavra da
            # tradução (alternativas multivalor ficam).
            valores_finais = [
                traducao_separada_local if valor.strip() == traducao_existente.strip() else valor
                for valor in valores_campo_existente
            ]
            novas_tags[campo] = valores_finais[0] if len(valores_finais) == 1 else valores_finais
            campo_atualizado = True
        elif not texto_lrc_sincronizado_valido(traducao_existente):
            texto_campo_novo = estruturada.texto_traducao()
            if texto_campo_novo and estruturada.campo_traducao == campo:
                novas_tags[campo] = texto_campo_novo
                campo_atualizado = True
        elif not lyrics_word_sync and _TAG_PALAVRA_RE.search(traducao_existente):
            novas_tags[campo] = remover_sincronizacao_palavra_lrc(traducao_existente)
            campo_atualizado = True
        elif (
            principal_tempos_corrigidos
            and duracao_s > 0
            and max(
                (
                    (linha.inicio_ms or 0)
                    for linha in _analisar_lrc(traducao_existente)[0]
                    if linha.texto and linha.texto != _PAUSA
                ),
                default=0,
            )
            > (duracao_s + 5) * 1000
            and estruturada.bilingue
            and estruturada.campo_traducao == campo
        ):
            # Principal corrigida na mesma operação: campo com os
            # mesmos textos traduzidos realinha p/ os tempos novos,
            # sem trocar texto; divergente fica como está.
            texto_campo_novo = estruturada.texto_traducao()
            textos_campo = [
                linha.texto
                for linha in _analisar_lrc(traducao_existente)[0]
                if linha.texto and linha.texto != _PAUSA
            ]
            textos_estruturada = [
                linha.traducao
                for linha in estruturada.linhas
                if linha.texto and linha.texto != _PAUSA and linha.traducao
            ]
            textos_gerados = [
                linha.texto
                for linha in _analisar_lrc(texto_campo_novo or "")[0]
                if linha.texto and linha.texto != _PAUSA
            ]
            if (
                texto_campo_novo
                and textos_campo == textos_estruturada == textos_gerados
                and texto_campo_novo != traducao_existente
            ):
                valor_corrigido = (
                    texto_campo_novo
                    if lyrics_word_sync
                    else remover_sincronizacao_palavra_lrc(texto_campo_novo)
                )
                outros_sincronizados = [
                    v if lyrics_word_sync else remover_sincronizacao_palavra_lrc(v)
                    for v in valores_campo_existente[1:]
                    if texto_lrc_sincronizado_valido(v)
                ]
                valores_finais = [valor_corrigido, *outros_sincronizados]
                novas_tags[campo] = valores_finais[0] if len(valores_finais) == 1 else valores_finais
                campo_atualizado = True
    if (
        quer_campo
        and not preservar_juntas
        and not separacao_sem_campo
        and (campo is None or (campo_upgrade_classe and estruturada.campo_traducao != campo))
    ):
        # Separação local preserva word tags da tradução; sem
        # word-sync, vira linha como o resto.
        texto_traducao = (traducao_separada_local if campo is None else None) or estruturada.texto_traducao()
        if (
            traducao_separada_local
            and estruturada.texto_traducao()
            and estruturada.campo_traducao == campo_separada_local
        ):
            # Intercalada parcial + fonte (TTML) completa: base é a
            # tradução LOCAL (versos/word dela ficam); lacunas só
            # preenchem com pareamento inequívoco de original, nos
            # tempos da principal final.
            linhas_locais = [linha for linha in _analisar_lrc(traducao_separada_local)[0] if linha.texto]
            principal_final_local = novas_tags.get("LYRICS")
            if not isinstance(principal_final_local, str) or not principal_final_local:
                principal_final_local = principal
            versos_finais = [
                linha
                for linha in _analisar_lrc(principal_final_local)[0]
                if linha.texto and linha.texto != _PAUSA
            ]
            originais_fonte = [linha for linha in estruturada.linhas if linha.texto and linha.texto != _PAUSA]
            if len([linha for linha in originais_fonte if linha.traducao]) > len(linhas_locais):
                brutas_locais = {
                    linha.inicio_ms: bruta.strip()
                    for bruta in traducao_separada_local.splitlines()
                    for linha in _analisar_lrc(bruta)[0]
                    if linha.texto
                }
                # Pareamento fonte->final: posição se sequências
                # iguais; senão texto original único dos dois lados.
                traducao_por_tempo_final: dict[int, str] = {}
                if [linha.texto for linha in originais_fonte] == [linha.texto for linha in versos_finais]:
                    for linha_fonte, linha_final in zip(originais_fonte, versos_finais, strict=True):
                        if linha_fonte.traducao and linha_final.inicio_ms is not None:
                            traducao_por_tempo_final[linha_final.inicio_ms] = linha_fonte.traducao
                else:
                    textos_finais = [linha.texto for linha in versos_finais]
                    textos_fonte = [linha.texto for linha in originais_fonte]
                    for linha_fonte in originais_fonte:
                        if (
                            linha_fonte.traducao
                            and textos_fonte.count(linha_fonte.texto) == 1
                            and textos_finais.count(linha_fonte.texto) == 1
                        ):
                            tempo_final = versos_finais[textos_finais.index(linha_fonte.texto)].inicio_ms
                            if tempo_final is not None:
                                traducao_por_tempo_final[tempo_final] = linha_fonte.traducao
                linhas_completas: list[str] = []
                for linha_final in versos_finais:
                    tempo = linha_final.inicio_ms
                    if tempo is None:
                        continue
                    if tempo in brutas_locais:
                        linhas_completas.append(brutas_locais[tempo])
                    elif tempo in traducao_por_tempo_final:
                        linhas_completas.append(f"{_marca_lrc(tempo)}{traducao_por_tempo_final[tempo]}")
                if len(linhas_completas) > len(linhas_locais):
                    texto_traducao = "\n".join(linhas_completas)
        if texto_traducao and traducao_separada_local and not lyrics_word_sync:
            texto_traducao = remover_sincronizacao_palavra_lrc(texto_traducao)
        if (
            texto_traducao
            and principal
            and ((lyrics_word_sync and novas_tags.get("LYRICS")) or separar_principal)
            and not traducao_separada_local
        ):
            # Campo nos mesmos timestamps da principal gravada, mesmo
            # quando a fonte bilíngue usava tempos diferentes dos dela
            # -- só quando a principal nova preservou esses tempos
            # (intercalou sobre ela); principal substituída pela
            # fonte mantém os tempos da fonte no campo também.
            # Os pares vêm da estruturada (nunca deduzidos de versos
            # simultâneos na principal relida): só o tempo é ajustado,
            # pela posição do verso original correspondente.
            # Tempos da principal FINAL (corrigida), nunca da antiga
            # substituída; versos precisam corresponder um a um.
            principal_final_campo = novas_tags.get("LYRICS")
            if not isinstance(principal_final_campo, str) or not principal_final_campo:
                principal_final_campo = principal
            linhas_principal, _offset_principal = _analisar_lrc(principal_final_campo)
            tempos_principal = [
                linha.inicio_ms
                for linha in linhas_principal
                if linha.inicio_ms is not None and linha.texto and linha.texto != _PAUSA
            ]
            versos_principal_final = [
                linha.texto for linha in linhas_principal if linha.texto and linha.texto != _PAUSA
            ]
            originais_campo = [linha for linha in estruturada.linhas if linha.texto and linha.texto != _PAUSA]
            if len(tempos_principal) == len(originais_campo) and versos_principal_final == [
                linha.texto for linha in originais_campo
            ]:
                linhas_campo = [
                    f"{_marca_lrc(tempo)}{linha.traducao}"
                    for tempo, linha in zip(tempos_principal, originais_campo, strict=True)
                    if linha.traducao
                ]
                if linhas_campo:
                    texto_traducao = "\n".join(linhas_campo)
        campo_novo = campo_separada_local or estruturada.campo_traducao
        if campo_novo and texto_traducao:
            novas_tags[campo_novo] = texto_traducao
            campo = campo_novo
            campo_acrescentado = True

    ttml_presente = destino_ttml.is_file()
    ttml_acrescentado = False
    ttml_atualizado = False
    # Sidecar .ttml plano existente também sobe (upgrade seguro) e o
    # por palavra vira linha com word-sync desligado; sincronizado
    # por linha existente fica byte a byte.
    sidecar_ttml_sincronizado = bool(sidecar_ttml_bruto.strip()) and ttml_sincronizado_valido(
        sidecar_ttml_bruto
    )
    quer_subir_ttml = bool(
        quer_ttml_arquivo
        and ttml_presente
        and estruturada.sincronizada
        and (
            not sidecar_ttml_sincronizado
            or sidecar_ttml_upgrade_classe
            or (
                not lyrics_word_sync
                and ttml_sem_sincronizacao_palavra(sidecar_ttml_bruto) not in (None, sidecar_ttml_bruto)
            )
        )
    )
    if quer_ttml_arquivo and (not ttml_presente or quer_subir_ttml):
        from ultra_core.auxiliares.arquivos import atomic_write_text

        if (
            quer_subir_ttml
            and sidecar_ttml_sincronizado
            and not lyrics_word_sync
            and not sidecar_ttml_upgrade_classe
        ):
            convertido_sidecar = ttml_sem_sincronizacao_palavra(sidecar_ttml_bruto)
            try:
                if convertido_sidecar is None:
                    raise OSError("TTML sem tempos")
                atomic_write_text(str(destino_ttml), convertido_sidecar)
                ttml_atualizado = True
            except OSError:
                ttml_atualizado = False
        elif not ttml_presente and embutido_copiavel and not ttml_embutido_upgrade_classe:
            # Reaproveita o TTML embutido sincronizado (salvo classe
            # local melhor, que renderiza a escolhida); com word-sync
            # desligado, convertido para linha (tradução no mesmo
            # timestamp da linha).
            conteudo_embutido = ttml_embutido_existente
            if not lyrics_word_sync:
                convertido_embutido = ttml_sem_sincronizacao_palavra(ttml_embutido_existente)
                conteudo_embutido = "" if convertido_embutido is None else convertido_embutido
            try:
                if not conteudo_embutido:
                    raise OSError("TTML sem tempos")
                atomic_write_text(str(destino_ttml), conteudo_embutido)
                ttml_acrescentado = True
            except OSError:
                ttml_acrescentado = False
        else:
            gravou_sidecar = gravar_sidecar_ttml(
                caminho,
                estruturada,
                substituir=quer_subir_ttml,
                fonte=fonte_estruturada if quer_subir_ttml else "",
                lyrics_word_sync=lyrics_word_sync,
            )
            ttml_acrescentado = bool(gravou_sidecar and not ttml_presente)
            ttml_atualizado = bool(gravou_sidecar and ttml_presente)
        ttml_presente = ttml_presente or ttml_acrescentado
    lrc_presente = destino_lrc.is_file()
    lrc_acrescentado = False
    lrc_atualizado = False
    # Sidecar existente no destino arquivo/ambos também sobe:
    # monolíngue/plano vira bilíngue intercalada de timestamps iguais
    # (ou sincronizado) a partir da melhor fonte local, sem rebaixar
    # o que já está intercalado. Fora do destino, fica intacto.
    sidecar_lrc_protegida_classe = bool(
        sidecar_texto
        and _tem_verso_sincronizado(sidecar_texto)
        and classe_sidecar_lrc[0] < classe_escolhida[1]
    )
    quer_subir_lrc = bool(
        quer_lrc_arquivo
        and lrc_presente
        and estruturada.sincronizada
        and (
            (
                not sidecar_lrc_protegida_classe
                and (
                    not _tem_verso_sincronizado(sidecar_texto)
                    or sidecar_lrc_upgrade_classe
                    or (estruturada.bilingue and not _intercalada_timestamps_iguais(sidecar_texto))
                )
            )
            or (not lyrics_word_sync and _TAG_PALAVRA_RE.search(sidecar_texto))
        )
    )
    if quer_lrc_arquivo and (not lrc_presente or quer_subir_lrc):
        from ultra_core.auxiliares.arquivos import atomic_write_text

        # Sidecar protegido por classe só perde word-sync: cabeçalho
        # e corpo continuam os dele, não os da escolhida pior.
        so_palavra_sidecar = bool(quer_subir_lrc and sidecar_lrc_protegida_classe)
        # Campo separado confirmado: intercala no exportado; principal
        # já intercalada fica bruta (sintaxe de tempos preservada).
        # Subindo sidecar existente, o corpo é o intercalado de
        # timestamps iguais preservando word tags/pausas do sidecar.
        # O cabeçalho segue a origem do corpo: LRC criado de TTML
        # mono PT sai [la:pt] + fonte do TTML + corpo PT, sem herdar
        # idioma/fonte da principal preservada fora do destino --
        # dela, quando o corpo é o dela, só o corpo preservado entra.
        if so_palavra_sidecar:
            corpo = remover_sincronizacao_palavra_lrc(sidecar_texto)
            fonte_lrc, idioma_lrc, tipo_lrc = sidecar_fonte, sidecar_idioma, tipo_sidecar_efetivo
        elif quer_subir_lrc:
            corpo = _intercalar_preservando(sidecar_texto)
            fonte_lrc = fonte_estruturada or sidecar_fonte
            idioma_lrc = (
                f"{estruturada.idioma_original}+{estruturada.idioma_traducao}"
                if estruturada.bilingue and estruturada.idioma_original and estruturada.idioma_traducao
                else estruturada.idioma_original or sidecar_idioma
            )
            tipo_lrc = estruturada.tipo_traducao
        elif not principal or not estruturada_da_principal:
            corpo = texto_principal_lrc(estruturada, com_palavras=lyrics_word_sync)
            fonte_lrc = fonte_estruturada
            idioma_lrc = (
                f"{estruturada.idioma_original}+{estruturada.idioma_traducao}"
                if estruturada.bilingue and estruturada.idioma_original and estruturada.idioma_traducao
                else estruturada.idioma_original
            )
            tipo_lrc = estruturada.tipo_traducao
        else:
            if campo_existente and "+" not in idioma:
                # Intercala preservando as linhas da principal (word tags
                # só com escolha explícita; padrão é linha por linha).
                corpo = _intercalar_preservando(principal)
            elif _intercalada_timestamps_iguais(principal):
                # Já intercalada alinhada: exporta como está, removendo
                # word-sync no padrão Neutron.
                corpo = principal if lyrics_word_sync else remover_sincronizacao_palavra_lrc(principal)
            elif not estruturada.bilingue:
                # Monolíngue: exporta a principal como está (word-sync só
                # com escolha explícita; padrão remove).
                corpo = principal if lyrics_word_sync else remover_sincronizacao_palavra_lrc(principal)
            else:
                # Intercalada com timestamps diferentes (--force) ou outra
                # forma: exporta alinhada de timestamps iguais, nunca o
                # texto antigo desalinhado.
                corpo = _intercalar_preservando(principal)
            fonte_lrc = fonte_estruturada or fonte_tags
            idioma_lrc = (
                f"{estruturada.idioma_original}+{estruturada.idioma_traducao}"
                if estruturada.bilingue and estruturada.idioma_original and estruturada.idioma_traducao
                else estruturada.idioma_original or idioma
            )
            tipo_lrc = estruturada.tipo_traducao
        cabecalho = []
        if fonte_lrc:
            cabecalho.append(f"[by:{fonte_lrc}]")
        if idioma_lrc:
            cabecalho.append(f"[la:{idioma_lrc}]")
        if tipo_lrc == "automatica":
            cabecalho.append("[tr:automatica]")
        if not estruturada.sincronizada:
            corpo = ""
        try:
            if not corpo:
                raise OSError("sem fonte sincronizada para .lrc")
            atomic_write_text(str(destino_lrc), "\n".join([*cabecalho, corpo]) + "\n")
            lrc_acrescentado = not lrc_presente
            lrc_atualizado = bool(lrc_presente)
            lrc_presente = True
        except OSError:
            lrc_presente = destino_lrc.is_file()

    # --force sem campo separado: duplicata exata da tradução já na
    # principal final sai (inclusive quando a principal acabou de
    # subir de monolíngue+campo p/ intercalada); alternativa fica.
    # Fora da matriz LRC embutida, campo é destino fora e não sai.
    principal_nova_pre = novas_tags.get("LYRICS")
    principal_final_pre = (
        principal_nova_pre if isinstance(principal_nova_pre, str) and principal_nova_pre else principal
    )
    idioma_final_pre = novas_tags.get("LYRICS_LANG")
    if not isinstance(idioma_final_pre, str) or not idioma_final_pre:
        idioma_final_pre = (
            f"{estruturada.idioma_original}+{estruturada.idioma_traducao}"
            if estruturada.bilingue and estruturada.idioma_original and estruturada.idioma_traducao
            else idioma
        )
    campo_removido = False
    remover_campo_exato: set[str] = set()
    if (
        forcar
        and not traducao_separada
        and principal_final_pre
        and (destinos is None or destinos.lrc_embutida)
    ):
        # Campo alternativo que acabou de promover a principal é
        # preservado nesta operação, mesmo virando a tradução dela:
        # a remoção exata do --force não apaga a fonte da subida.
        campos_para_plano = {
            chave: valores
            for chave, valores in campos_valores_existentes.items()
            if chave != campo_origem_escolhida
        }
        plano_exato = plano_remocao_campo_exato(campos_para_plano, principal_final_pre, idioma_final_pre)
        if plano_exato:
            campo_removido = True
            restantes_todos = {
                chave: plano_exato.get(chave, valores) for chave, valores in campos_valores_existentes.items()
            }
            for chave, restantes in plano_exato.items():
                if restantes:
                    novas_tags[chave] = restantes
                else:
                    remover_campo_exato.add(chave)
            campo = next((chave for chave, valores in restantes_todos.items() if valores), None)
    # Sufixo do slot 07 só nomeia o que existe de fato ao fim; sem linha
    # de letra no COMMENT não se inventa fonte.
    comentario_atualizado = False
    fonte = (
        fonte_estruturada
        if principal_atualizada and principal_upgrade_classe and fonte_estruturada
        else letra_comentario.source_from_comment(comentario) or fonte_tags or fonte_estruturada
    )
    if fonte and (
        campo
        or campo_removido
        or ttml_presente
        or ttml_embutido
        or principal_atualizada
        or principal_acrescentada
    ):
        bilingue = bool(
            estruturada.bilingue
            or (
                not (principal_atualizada and principal_upgrade_classe)
                and (
                    next((v for v in tags.get("LYRICS_BILINGUAL", []) if v.strip()), "") == "1"
                    or "+" in idioma
                )
            )
        )
        idioma_linha = idioma
        if estruturada.bilingue and estruturada.idioma_original and estruturada.idioma_traducao:
            idioma_linha = f"{estruturada.idioma_original}+{estruturada.idioma_traducao}"
        elif principal_atualizada and principal_upgrade_classe and estruturada.idioma_original:
            idioma_linha = estruturada.idioma_original
        linha = letra_comentario.build_line(
            fonte,
            bilingual=bilingue,
            language=idioma_linha or None,
            translation_kind=(
                estruturada.tipo_traducao
                if principal_atualizada and principal_upgrade_classe
                else tipo or estruturada.tipo_traducao
            ),
            campo_traducao=campo,
            ttml_embutido=ttml_embutido,
            ttml_arquivo=ttml_presente,
        )
        atual = "\n".join(comentario)
        mesclado = (
            letra_comentario.merge_mp3(atual, linha)
            if Path(caminho).suffix.lower() == ".mp3"
            else letra_comentario.merge_flac(comentario, linha)
        )
        # Linha já certa não reescreve o COMMENT só para reordenar:
        # o retroativo acrescenta o sufixo, não reorganiza o resto.
        if linha not in letra_comentario.extract_flac_lines(comentario) and mesclado != atual:
            novas_tags["COMMENT"] = mesclado
            comentario_atualizado = True
    if campo_removido and campo is None and "COMMENT" not in novas_tags and comentario:
        texto_comentario = "\n".join(comentario)
        sem_campo = texto_comentario
        for chave_removida in remover_campo_exato:
            sem_campo = letra_comentario.remover_campo_da_linha(sem_campo, chave_removida)
        if sem_campo != texto_comentario:
            novas_tags["COMMENT"] = sem_campo
            comentario_atualizado = True
    # UNSYNCEDLYRICS ao lado de principal sincronizada válida sai no
    # upgrade (player não pode escolher a plana); sem sincronizada,
    # o existente fica intacto -- nada novo plano é gravado.
    principal_nova = novas_tags.get("LYRICS")
    principal_final = principal_nova if isinstance(principal_nova, str) and principal_nova else principal
    unsynced_removido = bool(
        any(v.strip() for v in tags.get("UNSYNCEDLYRICS", []))
        and texto_lrc_sincronizado_valido(principal_final)
        and (destinos is None or destinos.lrc_embutida)
    )
    remover_final = set(remover_campo_exato)
    if unsynced_removido:
        remover_final.add("UNSYNCEDLYRICS")
    if novas_tags or remover_final:
        gravar_tags(
            caminho,
            novas_tags,
            opcoes=OpcoesTags(
                remover_chaves=remover_final,
                lyrics_word_sync=bool(lyrics_word_sync),
                lyrics_separate_translation=bool(traducao_separada),
                lyrics_preserve_field_values=bool(campo_removido or campo_atualizado),
            ),
        )
    motivos = []
    if migracao_separada_pendente:
        motivos.append("principal juntas preservada sem --force (separadas migram com --force)")
    if alternativa_bloqueia_migracao:
        motivos.append("campo alternativo preservado: migração separadas sem perda não aplicada")
    if derivados_bloqueados:
        motivos.append("derivados sem tempos não gravados (only_synced_lyrics)")
    if ttml_sem_idioma_bloqueado:
        motivos.append("TTML não derivado de tradução sem idioma conhecido (classe incerta)")
    if quer_campo and campo is None and any(linha.traducao for linha in estruturada.linhas):
        motivos.append("tradução sem campo aplicável (idioma/plana parcial)")
    if quer_ttml_arquivo and not ttml_presente:
        motivos.append("sidecar .ttml não gravado (falha de disco)")
    if quer_lrc_arquivo and not lrc_presente:
        motivos.append(
            "sidecar .lrc não gravado (sem fonte sincronizada)"
            if not estruturada.sincronizada
            else "sidecar .lrc não gravado (falha de disco)"
        )
    if quer_principal and not principal_acrescentada and not estruturada.sincronizada:
        motivos.append("principal LRC não acrescentada (sem fonte sincronizada)")
    return ResultadoDerivadosLetra(
        campo_traducao=campo,
        campo_acrescentado=campo_acrescentado,
        ttml=str(destino_ttml) if ttml_presente else None,
        ttml_acrescentado=ttml_acrescentado,
        comentario_atualizado=comentario_atualizado,
        motivo="; ".join(motivos),
        ttml_embutido=ttml_embutido,
        ttml_embutido_acrescentado=ttml_embutido_acrescentado,
        lrc=str(destino_lrc) if lrc_presente else None,
        lrc_acrescentado=lrc_acrescentado,
        principal_acrescentada=principal_acrescentada,
        principal_atualizada=principal_atualizada,
        lrc_atualizado=lrc_atualizado,
        bilingue=estruturada.bilingue,
        sincronizada=estruturada.sincronizada,
        fonte=fonte_estruturada or fonte_tags,
        idioma=(
            f"{estruturada.idioma_original}+{estruturada.idioma_traducao}"
            if estruturada.bilingue and estruturada.idioma_original and estruturada.idioma_traducao
            else estruturada.idioma_original
        ),
        tipo_traducao=estruturada.tipo_traducao,
        campo_atualizado=campo_atualizado,
        campo_removido=campo_removido,
        ttml_atualizado=ttml_atualizado,
        ttml_embutido_atualizado=ttml_embutido_atualizado,
        unsynced_removido=unsynced_removido,
    )
