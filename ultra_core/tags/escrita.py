"""Gravar e ler tags (FLAC/MP3/M4A) a partir de um dicionário neutro.

O dicionário é estilo Vorbis (``{"TITLE": "...", "ARTIST": ["A", "B"]}``),
o mesmo formato que os dois programas já montam. Este módulo traduz para
cada contêiner:

- FLAC: campos Vorbis com o próprio nome; capa como Picture tipo 3.
- MP3: frames ID3 conhecidos (TIT2, TPE1, TPE2, TALB, TCON, TRCK
  número/total, TPOS, TDRC, TCOP, TBPM, TSRC, USLT com idioma, COMM, APIC,
  WXXX para links) e o resto em TXXX com a chave como descrição -- o
  mapeamento que o qobuz-dl-ultra já usa (``ID3_LEGEND``), completado com
  os frames de ordenação (TSOP/TSO2/TSOA/TSOT) e TCMP. IDs do MusicBrainz
  seguem o padrão do Picard (UFID + TXXX), como no qobuz.
- M4A: átomos conhecidos (©nam, ©ART, aART, ©alb, ©gen, ©day, cprt, ©lyr,
  ©wrt, ©cmt, tmpo, trkn, disk, cpil, rtng, ©too, ordenação soar/soaa/
  soal/sonm, covr) e o resto em freeform ``----:com.apple.iTunes:CHAVE``
  -- o mapeamento que o tidal-dl-ultra já usa, completado com ©cmt/©wrt/
  ©too/ordenação/cpil.

PRESERVAÇÃO (critério da fase): por padrão (``preservar_desconhecidas``),
``gravar_tags`` só mexe nas chaves do dicionário de entrada (mais
``remover_chaves`` e as tags de link do PRÓPRIO vocabulário, derivadas do
COMMENT). Tags existentes fora do dicionário -- desconhecidas ou de outro
vocabulário, ex.: um ID de outro serviço -- sobrevivem intactas, e a capa
existente fica se nenhuma nova for entregue. Com
``preservar_desconhecidas=False`` é limpeza total (o comportamento antigo
do tidal-dl-ultra): apaga todas as tags e, sem capa nova, também a capa.

Detalhes de ida-e-volta:

- Valor vazio (``""``/``[]``) nunca apaga: a chave existente fica.
  Remover é só ``remover_chaves`` (flag própria) ou a limpeza total
  explícita -- ``--force`` pela configuração atual não apaga com vazio.
- ``TRACKNUMBER``/``TRACKTOTAL`` (e ``DISCNUMBER``/``DISCTOTAL``) são um
  par: gravar um lado só preserva o outro lado já existente no arquivo.
- ``YEAR`` sem ``DATE`` vira TDRC/©day com o ano (e volta como ``DATE``);
  com ``DATE`` presente, ``YEAR`` é ignorado no MP3/M4A (a data completa
  já diz o ano). No FLAC os dois campos coexistem.
- Letra só sincronizada, em qualquer hipótese: ``LYRICS``/campo
  ``LYRICS-<LANG>`` planos, ``LYRICS_TTML`` sem tempos e
  ``UNSYNCEDLYRICS`` novo nunca são gravados (filtrar não apaga o
  existente correspondente); principal sincronizada gravada aposenta
  o ``UNSYNCEDLYRICS`` existente ao lado dela (upgrade seguro), e
  word-by-word só fica com ``lyrics_word_sync=True`` explícito
  (``OpcoesTags``/``LetraEmbutida``; ausência = ``false``), senão
  vira linha por linha.
- Representação da tradução pela opção
  ``lyrics_separate_translation``: ``false`` (padrão, juntas) grava
  original+tradução intercalados em ``LYRICS`` com timestamps iguais,
  sem campo novo; ``true`` (separadas) grava original só em ``LYRICS``
  e tradução só em ``LYRICS-<LANG>``, sem duplicar. Campo existente é
  preservado; ``forcar_letra=True`` com juntas remove só o valor
  exatamente igual à tradução já na principal final, preservando
  alternativa diferente. Chave de campo no dicionário de
  ``gravar_tags`` é pedido explícito de quem chama.
- ``LYRICS`` no MP3 substitui só o USLT principal (o primeiro que não
  é ``UNSYNCEDLYRICS``; o motor grava a origem na descrição dele). Os
  demais USLT são tradução de outro programa e não colapsam na leitura:
  voltam como ``LYRICS-<LANG>`` pelo idioma do frame (ou pela descrição,
  quando ela já é o campo), e só saem se esse campo estiver no
  dicionário/remover. O campo só da tradução que o núcleo grava é
  ``LYRICS-<LANG>`` (FLAC: campo Vorbis; MP3: TXXX com essa descrição,
  para nenhum player trocar a principal pelo segundo USLT; M4A:
  freeform); nas separadas, a principal é só o original.
- Link derivado do COMMENT: se o COMMENT não estiver no dicionário, as
  tags de link são sincronizadas a partir do COMMENT já existente no
  arquivo; campo de link entregue explicitamente no dicionário vence a
  derivação.
- Advisory de explícito é canônico nos três formatos, nas três
  chaves dos programas (``EXPLICIT``/``ITUNESADVISORY``/``RATING``):
  ``"true"/"sim"`` vira explícito, ``"false"/"0"`` continua nenhum
  e ``"clean"/2`` continua limpo (no M4A, o ``rtng`` com o número
  do iTunes; limpo/0 nunca vira 1). O ``TITLE``/``TITLESORT``
  entregue só tem o marcador final dedup (repetidos colapsam num
  ``🅴`` só): o núcleo não inventa nem tira marcador do título a
  partir do advisory -- quem monta o título usa
  ``titulo_com_marcador_explicito``. Remover o advisory
  (``remover_chaves`` -- o ``no_explicit_tag`` dos programas) apaga
  só as chaves de advisory: não tira o marcador do ``TITLE`` nem
  mexe em outra tag.
- COMMENT entregue sai na ordem canônica do registro único
  (``ultra_core.comentario``: categorias 01--08, duplicata do mesmo
  serviço fica com a primeira ocorrência, excedente de outro serviço
  no mesmo slot -- biblioteca mista -- é preservado na 08 e continua
  alimentando a tag de link derivada dele, nota do usuário em 08,
  texto legado preservado). Quem chama monta/mescla com
  ``montar_comentario``/``mesclar_comentario``; aqui só se ordena o que
  foi entregue -- COMMENT ausente ou vazio continua preservado;
  remover é ``remover_chaves``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import mutagen.id3 as id3
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3NoHeaderError
from mutagen.mp4 import MP4, AtomDataType, MP4Cover, MP4FreeForm

from ultra_core.comentario import ordenar_comentario
from ultra_core.explicito import (
    CHAVES_ADVISORY,
    advisory_canonico,
    advisory_itunes,
    titulo_com_marcador_explicito,
)
from ultra_core.letras import comentario as _letra_comentario
from ultra_core.letras.idiomas import base_do_uslt, uslt_lang
from ultra_core.letras.ttml import (
    campo_eh_traducao_exata_da_principal,
    eh_campo_traducao,
    plano_remocao_campo_exato,
    remover_sincronizacao_palavra_lrc,
    separar_principal_intercalada,
    texto_lrc_sincronizado_valido,
    ttml_sem_sincronizacao_palavra,
    ttml_sincronizado_valido,
)
from ultra_core.qualidade import QualidadeReal, qualidade_de_objeto
from ultra_core.tags.capa import image_mime
from ultra_core.tags.links import urls_do_comentario
from ultra_core.tags.modelo import OpcoesTags, VocabularioServico
from ultra_core.tags.valores import normalizar_tags, numero_e_total, separar_numero_total

# ---------------------------------------------------------------------------
# Mapeamentos
# ---------------------------------------------------------------------------

# Chave Vorbis -> frame ID3 de texto. TRCK/TPOS/USLT/COMM/APIC/WXXX e os
# pares número/total são tratados à parte.
_ID3_TEXTO: dict[str, type] = {
    "TITLE": id3.TIT2,
    "ARTIST": id3.TPE1,
    "ALBUMARTIST": id3.TPE2,
    "ALBUM": id3.TALB,
    "GENRE": id3.TCON,
    "DATE": id3.TDRC,
    "COPYRIGHT": id3.TCOP,
    "BPM": id3.TBPM,
    "ISRC": id3.TSRC,
    "COMPOSER": id3.TCOM,
    "LABEL": id3.TPUB,
    "CONDUCTOR": id3.TPE3,
    "LYRICIST": id3.TEXT,
    "PERFORMER": id3.TOPE,
    "WORK": id3.TIT1,
    "MEDIATYPE": id3.TMED,
    "ENCODER": id3.TENC,
    "LANGUAGE": id3.TLAN,
    "ARTISTSORT": id3.TSOP,
    "ALBUMARTISTSORT": id3.TSO2,
    "ALBUMSORT": id3.TSOA,
    "TITLESORT": id3.TSOT,
    "COMPILATION": id3.TCMP,
}
_ID3_TEXTO_INVERSO: dict[str, str] = {frame.__name__: chave for chave, frame in _ID3_TEXTO.items()}
# Frames de texto que voltam com o próprio nome quando lidos sem mapeamento
# (ex.: TPE4 de outro programa): gravar a chave "TPE4" recria o frame.
_ID3_FRAMES_TEXTO = {
    nome
    for nome in dir(id3)
    if len(nome) == 4
    and nome.isupper()
    and isinstance(getattr(id3, nome), type)
    and issubclass(getattr(id3, nome), id3.TextFrame)
}

# IDs do MusicBrainz no padrão do Picard (como o qobuz já grava no MP3).
_MB_TXXX: dict[str, str] = {
    "MUSICBRAINZ_ALBUMID": "MusicBrainz Album Id",
    "MUSICBRAINZ_ARTISTID": "MusicBrainz Artist Id",
}
_MB_TXXX_INVERSO = {desc: chave for chave, desc in _MB_TXXX.items()}
_MB_UFID_OWNER = "http://musicbrainz.org"

# Chave Vorbis -> átomo MP4 de texto. trkn/disk/tmpo/rtng/cpil/covr e os
# pares número/total são tratados à parte; o resto vai para freeform.
_M4A_TEXTO: dict[str, str] = {
    "TITLE": "\xa9nam",
    "ARTIST": "\xa9ART",
    "ALBUMARTIST": "aART",
    "ALBUM": "\xa9alb",
    "GENRE": "\xa9gen",
    "DATE": "\xa9day",
    "COPYRIGHT": "cprt",
    "LYRICS": "\xa9lyr",
    "COMPOSER": "\xa9wrt",
    "COMMENT": "\xa9cmt",
    "ENCODER": "\xa9too",
    "WORK": "\xa9wrk",
    "ARTISTSORT": "soar",
    "ALBUMARTISTSORT": "soaa",
    "ALBUMSORT": "soal",
    "TITLESORT": "sonm",
}
_M4A_TEXTO_INVERSO: dict[str, str] = {atomo: chave for chave, atomo in _M4A_TEXTO.items()}
_M4A_FREEFORM_PREFIXO = "----:com.apple.iTunes:"

_PARES_NUMERO = (
    ("TRACKNUMBER", "TRACKTOTAL"),
    ("DISCNUMBER", "DISCTOTAL"),
)


def _formato(caminho: str | os.PathLike[str]) -> str:
    ext = Path(caminho).suffix.lower()
    if ext == ".flac":
        return "flac"
    if ext == ".mp3":
        return "mp3"
    if ext in (".m4a", ".mp4"):
        return "m4a"
    raise ValueError(f"extensão sem suporte a tags: {ext or '(sem extensão)'}")


def _primeiro(valores: list[str] | None) -> str | None:
    return valores[0] if valores else None


def _fundir_pares(novas: dict[str, list[str]], existentes: dict[str, list[str]]) -> None:
    """Par número/total: lado ausente no dicionário herda o do arquivo.

    Vale também para remoção explícita de um lado (valor vazio): o outro
    lado existente é herdado para o par ser regravado sem ele.
    """
    for numero, total in _PARES_NUMERO:
        for lado, outro in ((numero, total), (total, numero)):
            if lado in novas and outro not in novas:
                herdado = existentes.get(outro)
                if herdado:
                    novas[outro] = list(herdado)


# ---------------------------------------------------------------------------
# FLAC
# ---------------------------------------------------------------------------


def _ler_flac(audio: FLAC) -> dict[str, list[str]]:
    resultado: dict[str, list[str]] = {}
    # mutagen não traz tipos: audio.tags é o dict de comentários ou
    # None; ligar como Any antes do .items() (o mypy com
    # check_untyped_defs infere a união interna do mutagen).
    tags_flac: Any = audio.tags or {}
    for chave, valores in tags_flac.items():
        resultado[chave.upper()] = [str(v) for v in valores]
    return resultado


def _gravar_flac(
    caminho: str,
    novas: dict[str, list[str]],
    capa: bytes | None,
    opcoes: OpcoesTags,
    vocabulario: VocabularioServico | None,
    explicitas: set[str],
    *,
    audio: FLAC | None = None,
    salvar: bool = True,
) -> None:
    if audio is None:
        audio = FLAC(caminho)
    existentes = _ler_flac(audio)
    if not opcoes.preservar_desconhecidas:
        audio.clear()
        existentes = {}
        if capa is None:
            audio.clear_pictures()
    _fundir_pares(novas, existentes)
    for chave in opcoes.remover_chaves:
        if chave not in explicitas and chave in audio:
            del audio[chave]
    for chave, valores in novas.items():
        if valores:
            audio[chave] = valores
        elif chave in audio:
            del audio[chave]
    _aplicar_links_flac(audio, novas, existentes, opcoes, vocabulario, explicitas)
    if capa:
        pic = Picture()
        pic.type = 3  # capa frontal
        pic.mime = image_mime(capa)
        pic.desc = "cover"
        pic.data = capa
        audio.clear_pictures()
        audio.add_picture(pic)
    if salvar:
        audio.save()


def _comentario_fonte(novas: dict[str, list[str]], existentes: dict[str, list[str]]) -> list[str]:
    """Valores do COMMENT do qual derivar os links: o novo, senão o existente.

    Sem fundir os valores: um valor legado de linha única ("Fonte:
    Qobuz | Faixa Qobuz: https://...") ao lado de outro valor só é
    reconhecido se o parser vir cada valor separado (devin-ai).
    """
    if "COMMENT" in novas:
        return list(novas["COMMENT"])
    return list(existentes.get("COMMENT", []))


def _aplicar_links_flac(
    audio: FLAC,
    novas: dict[str, list[str]],
    existentes: dict[str, list[str]],
    opcoes: OpcoesTags,
    vocabulario: VocabularioServico | None,
    explicitas: set[str],
) -> None:
    """Tags de link do vocabulário seguem o COMMENT (link que saiu, sai)."""
    if not opcoes.aplicar_link_tags or vocabulario is None or not vocabulario.links:
        return
    urls = urls_do_comentario(_comentario_fonte(novas, existentes), vocabulario)
    for campo in vocabulario.campos_link:
        if campo in explicitas or campo in opcoes.remover_chaves:
            continue
        if campo in urls:
            audio[campo] = [urls[campo]]
        elif campo in audio:
            del audio[campo]


# ---------------------------------------------------------------------------
# MP3 (ID3)
# ---------------------------------------------------------------------------


def _abrir_id3(caminho: str) -> id3.ID3:
    try:
        return id3.ID3(caminho)
    except ID3NoHeaderError:
        return id3.ID3()


def _numero_lyrics_main(desc: object) -> int | None:
    """n de ``LYRICS-MAIN``/``LYRICS-MAIN-<n>`` exatos; None p/ descrição livre."""
    texto = str(desc or "").strip().upper()
    if texto == "LYRICS-MAIN":
        return 1
    if texto.startswith("LYRICS-MAIN-") and texto[12:].isascii() and texto[12:].isdigit():
        return int(texto[12:])
    return None


def _principal_uslt(audio: id3.ID3) -> Any:
    """Frame USLT principal entre vários, sem confiar na ordem do arquivo.

    O mutagen reordena frames ao salvar, então "primeiro USLT" não é
    prova. Principal é, nesta ordem: descrição de fonte (não vazia,
    não campo/UNSYNCEDLYRICS -- o contrato do motor), idioma original
    declarado em ``LYRICS_LANG`` (``en+pt``), ``lang="xxx"`` (bilíngue
    do motor) e, por fim, o primeiro restante.
    """
    frames = [f for f in audio.getall("USLT") if f.desc != "UNSYNCEDLYRICS"]
    candidatos = [f for f in frames if not eh_campo_traducao(str(f.desc or "").strip().upper())]
    if not candidatos:
        return None
    # Principal gravada pelo núcleo ao lado de tradução USLT leva
    # descrição LYRICS-MAIN[-n] (chave livre); o maior n é a mais nova.
    principais = [f for f in candidatos if _numero_lyrics_main(f.desc) is not None]
    if principais:
        return max(principais, key=lambda f: _numero_lyrics_main(f.desc) or 0)
    for frame in candidatos:
        if str(frame.desc or "").strip().upper() == "LYRICS":
            return frame
    for frame in candidatos:
        if str(frame.desc or "").strip():
            return frame
    idioma = ""
    for frame in audio.getall("TXXX"):
        if frame.desc.upper() == "LYRICS_LANG" and frame.text:
            idioma = str(frame.text[0]).strip().lower()
            break
    if "+" in idioma:
        original = idioma.split("+")[0].split("-")[0]
        for frame in candidatos:
            if base_do_uslt(getattr(frame, "lang", "")) == original:
                return frame
    for frame in candidatos:
        if str(getattr(frame, "lang", "")).strip().lower() == "xxx":
            return frame
    return candidatos[0]


def _ler_id3(audio: id3.ID3, vocabulario: VocabularioServico | None) -> dict[str, list[str]]:
    resultado: dict[str, list[str]] = {}
    descricoes_link = {descricao: campo for _, campo, descricao in vocabulario.links} if vocabulario else {}
    principal_uslt = _principal_uslt(audio)
    for frame in audio.values():
        fid = frame.FrameID
        if fid == "APIC":
            continue
        if fid == "TXXX":
            chave = _MB_TXXX_INVERSO.get(frame.desc, str(frame.desc or "").strip().upper())
            if eh_campo_traducao(chave):
                # Campo pode viver em TXXX e USLT ao mesmo tempo:
                # acumula os dois (TXXX canônico primeiro), nunca um
                # apaga o outro na leitura.
                resultado[chave] = [str(v) for v in frame.text] + resultado.get(chave, [])
            else:
                resultado[chave] = [str(v) for v in frame.text]
        elif fid == "WXXX":
            chave = descricoes_link.get(frame.desc, frame.desc.upper())
            resultado[chave] = [str(frame.url)]
        elif fid == "USLT":
            if frame.desc == "UNSYNCEDLYRICS":
                resultado.setdefault("UNSYNCEDLYRICS", []).append(str(frame.text))
            elif frame is principal_uslt:
                # Sem sobrescrever USLT sem idioma já acumulado em
                # LYRICS: principal entra primeiro, resto fica.
                resultado.setdefault("LYRICS", []).insert(0, str(frame.text))
            else:
                # Segundo USLT em diante é tradução (outro programa):
                # não colapsa sobre a principal nem some -- volta no
                # campo LYRICS-<LANG> do idioma/descrição do frame.
                desc = str(frame.desc or "").strip().upper()
                base = base_do_uslt(getattr(frame, "lang", ""))
                if eh_campo_traducao(desc):
                    chave = desc
                elif base:
                    chave = f"LYRICS-{base.upper()}"
                else:
                    chave = "LYRICS"
                resultado.setdefault(chave, []).append(str(frame.text))
        elif fid == "COMM":
            # Só o comentário principal (desc vazia); outros COMM são de
            # outros programas e não viram COMMENT (mas são preservados).
            if not frame.desc:
                resultado["COMMENT"] = [str(v) for v in frame.text]
        elif fid == "UFID":
            if frame.owner == _MB_UFID_OWNER:
                resultado["MUSICBRAINZ_TRACKID"] = [frame.data.decode("ascii", "replace")]
        elif fid in ("TRCK", "TPOS"):
            numero, total = separar_numero_total(_primeiro([str(v) for v in frame.text]))
            nomes = _PARES_NUMERO[0] if fid == "TRCK" else _PARES_NUMERO[1]
            if numero:
                resultado[nomes[0]] = [numero]
            if total:
                resultado[nomes[1]] = [total]
        elif isinstance(frame, id3.TextFrame):
            chave = _ID3_TEXTO_INVERSO.get(fid, fid)
            resultado[chave] = [str(v) for v in getattr(frame, "text", [])]
    for chave in list(resultado):
        if eh_campo_traducao(chave):
            resultado[chave] = list(dict.fromkeys(resultado[chave]))
    return resultado


def _remover_chave_id3(audio: id3.ID3, chave: str, vocabulario: VocabularioServico | None) -> None:
    """Apaga do ID3 tudo o que representa ``chave`` (para remover/substituir)."""
    if chave in _ID3_TEXTO:
        audio.delall(_ID3_TEXTO[chave].__name__)
    elif chave in ("TRACKNUMBER", "TRACKTOTAL"):
        audio.delall("TRCK")
    elif chave in ("DISCNUMBER", "DISCTOTAL"):
        audio.delall("TPOS")
    elif chave == "COMMENT":
        for hashkey in [k for k in audio if k.startswith("COMM:") and k.split(":")[1] == ""]:
            del audio[hashkey]
    elif chave == "LYRICS":
        # Só o principal: tradução em USLT/TXXX de outro programa não
        # é apagada junto.
        principal = _principal_uslt(audio)
        if principal is not None:
            del audio[principal.HashKey]
    elif eh_campo_traducao(chave):
        # Campo só da tradução: TXXX do núcleo e/ou USLT de tradução
        # (descrição = campo ou idioma do frame = idioma do campo),
        # nunca o USLT principal (primeiro) nem o UNSYNCEDLYRICS.
        audio.delall(f"TXXX:{chave}")
        for frame in list(audio.getall("TXXX")):
            if frame.desc.upper() == chave:
                del audio[frame.HashKey]
        principal = _principal_uslt(audio)
        for frame in list(audio.getall("USLT")):
            if frame.desc == "UNSYNCEDLYRICS" or frame is principal:
                continue
            desc = str(frame.desc or "").strip().upper()
            base = base_do_uslt(getattr(frame, "lang", ""))
            # Descrição de campo explícita é identidade exata:
            # remover LYRICS-ZH não apaga LYRICS-ZH-HANT.
            campo_frame = desc if eh_campo_traducao(desc) else (f"LYRICS-{base.upper()}" if base else None)
            if campo_frame == chave:
                del audio[frame.HashKey]
    elif chave == "UNSYNCEDLYRICS":
        for frame in list(audio.getall("USLT")):
            if frame.desc == "UNSYNCEDLYRICS":
                del audio[frame.HashKey]
    elif chave == "MUSICBRAINZ_TRACKID":
        for frame in list(audio.getall("UFID")):
            if frame.owner == _MB_UFID_OWNER:
                del audio[frame.HashKey]
    elif chave in _MB_TXXX:
        audio.delall(f"TXXX:{_MB_TXXX[chave]}")
    elif vocabulario and chave in vocabulario.campos_link:
        descricao = next(d for _, c, d in vocabulario.links if c == chave)
        audio.delall(f"WXXX:{descricao}")
    elif chave in _ID3_FRAMES_TEXTO:
        audio.delall(chave)
    else:
        audio.delall(f"TXXX:{chave}")
        # A descrição pode ter sido gravada com outra caixa por outro programa.
        for frame in list(audio.getall("TXXX")):
            if frame.desc.upper() == chave:
                del audio[frame.HashKey]


def _filtrar_campo_id3(
    audio: id3.ID3, chave: str, valores: list[str], *, garantir_txxx: bool = False
) -> None:
    """Deixa no campo MP3 só os valores pedidos, frame a frame.

    USLT de tradução com valor restante fica como frame original;
    TXXX recebe os valores restantes que não estão num USLT mantido,
    na ordem pedida (tradução escolhida primeiro na leitura).
    """
    pendentes = list(valores)
    txxx_existentes = [
        str(v)
        for frame in audio.getall("TXXX")
        if str(frame.desc or "").strip().upper() == chave
        for v in frame.text
    ]
    principal = _principal_uslt(audio)
    for frame in list(audio.getall("USLT")):
        if frame.desc == "UNSYNCEDLYRICS" or frame is principal:
            continue
        desc = str(frame.desc or "").strip().upper()
        base = base_do_uslt(getattr(frame, "lang", ""))
        campo_frame = desc if eh_campo_traducao(desc) else (f"LYRICS-{base.upper()}" if base else None)
        if campo_frame != chave:
            continue
        texto = str(frame.text or "")
        if garantir_txxx and valores and texto == valores[0]:
            # Escrita explícita do campo (opt-in): o valor escolhido
            # vai no TXXX canônico sem apagar o USLT original (outros
            # leitores o usam); a leitura deduplica o texto repetido.
            pass
        elif texto in pendentes:
            # Valor também no TXXX: as duas representações ficam
            # (leitores diferentes); só consome o pendente quando o
            # USLT é a única representação dele.
            if texto not in txxx_existentes:
                pendentes.remove(texto)
        else:
            del audio[frame.HashKey]
    for frame in list(audio.getall("TXXX")):
        if str(frame.desc or "").strip().upper() == chave:
            del audio[frame.HashKey]
    if pendentes:
        audio.add(id3.TXXX(encoding=3, desc=chave, text=pendentes))


def _gravar_id3(
    caminho: str,
    novas: dict[str, list[str]],
    capa: bytes | None,
    opcoes: OpcoesTags,
    vocabulario: VocabularioServico | None,
    explicitas: set[str],
    *,
    audio: id3.ID3 | None = None,
    salvar: bool = True,
) -> int:
    if audio is None:
        audio = _abrir_id3(caminho)
    existentes = _ler_id3(audio, vocabulario)
    if not opcoes.preservar_desconhecidas:
        for hashkey in list(audio.keys()):
            del audio[hashkey]
        existentes = {}
    _fundir_pares(novas, existentes)
    # YEAR só vira TDRC quando não há DATE (novo ou preservado).
    if novas.get("YEAR") and not (novas.get("DATE") or ("DATE" not in novas and existentes.get("DATE"))):
        novas.setdefault("DATE", novas["YEAR"])
    for chave in opcoes.remover_chaves:
        if chave not in explicitas:
            _remover_chave_id3(audio, chave, vocabulario)
    for chave, valores in novas.items():
        if chave in ("TRACKNUMBER", "TRACKTOTAL", "DISCNUMBER", "DISCTOTAL", "YEAR"):
            continue  # pares e YEAR tratados à parte
        outros_uslt: list[Any] = []
        if chave == "LYRICS" and valores:
            # Tradução em USLT (outro programa) fica preservada; a
            # principal nova se identifica pela descrição vazia/idioma
            # (o mutagen reordena frames, posição não é contrato).
            principal_antigo = _principal_uslt(audio)
            outros_uslt = [
                f for f in audio.getall("USLT") if f.desc != "UNSYNCEDLYRICS" and f is not principal_antigo
            ]
        if eh_campo_traducao(chave):
            _filtrar_campo_id3(
                audio,
                chave.upper(),
                list(valores),
                garantir_txxx=bool(opcoes.lyrics_separate_translation),
            )
            continue
        _remover_chave_id3(audio, chave, vocabulario)
        if not valores:
            continue
        if chave in _ID3_TEXTO:
            frame_cls = _ID3_TEXTO[chave]
            audio[frame_cls.__name__] = frame_cls(encoding=3, text=valores)
        elif chave == "COMMENT":
            audio.add(id3.COMM(encoding=3, lang="eng", desc="", text=valores))
        elif chave == "LYRICS":
            # USLT se identifica por (descrição, idioma): principal
            # nova com a mesma chave da tradução existente a apagaria
            # no dicionário do mutagen. Colidindo, a principal vai com
            # idioma neutro (xxx) e, se ainda colidir, descrição LYRICS.
            lang = opcoes.idioma_uslt
            # Com tradução USLT preservada (descrição livre inclusive),
            # a principal se identifica de forma explícita e estável:
            # sem isso, a leitura seguinte tomaria a tradução descrita
            # como principal.
            desc = ""
            chaves_outros = {(str(f.desc or ""), str(getattr(f, "lang", ""))) for f in outros_uslt}
            if outros_uslt:
                # Chave (descrição, idioma) livre de verdade e
                # reconhecível na leitura (LYRICS-MAIN[-n], maior n =
                # mais nova): recolocar os preservados nunca pode
                # sobrescrever a principal nova, mesmo com vários
                # USLT descritos "LYRICS".
                # Maior que todo marcador preservado: a nova é a
                # principal na leitura, nunca a preservada antiga.
                numero = max((_numero_lyrics_main(f.desc) or 0 for f in outros_uslt), default=0) + 1
                while True:
                    base = "LYRICS-MAIN" if numero == 1 else f"LYRICS-MAIN-{numero}"
                    candidatas = [(base, lang), (base, "xxx")]
                    livre = next((c for c in candidatas if c not in chaves_outros), None)
                    if livre is not None:
                        desc, lang = livre
                        break
                    numero += 1
            audio.add(id3.USLT(encoding=3, lang=lang, desc=desc, text=valores[0]))
            for frame in outros_uslt:
                del audio[frame.HashKey]
                audio.add(frame)
        elif chave == "UNSYNCEDLYRICS":
            audio.add(
                id3.USLT(
                    encoding=3,
                    lang=opcoes.idioma_uslt,
                    desc="UNSYNCEDLYRICS",
                    text=valores[0],
                )
            )
        elif chave == "MUSICBRAINZ_TRACKID":
            audio.add(id3.UFID(owner=_MB_UFID_OWNER, data=valores[0].encode("ascii", "replace")))
        elif chave in _MB_TXXX:
            audio.add(id3.TXXX(encoding=3, desc=_MB_TXXX[chave], text=valores))
        elif chave in _ID3_FRAMES_TEXTO:
            frame_cls = getattr(id3, chave)
            audio[chave] = frame_cls(encoding=3, text=valores)
        else:
            audio.add(id3.TXXX(encoding=3, desc=chave, text=valores))
    for (nome_numero, nome_total), fid in zip(_PARES_NUMERO, ("TRCK", "TPOS"), strict=True):
        if nome_numero not in novas and nome_total not in novas:
            continue
        texto = numero_e_total(_primeiro(novas.get(nome_numero)), _primeiro(novas.get(nome_total)))
        if texto is None and _primeiro(novas.get(nome_total)):
            # Total sem número: "0/total" preserva o total no TRCK/TPOS.
            texto = f"0/{_primeiro(novas.get(nome_total))}"
        audio.delall(fid)
        if texto:
            frame_cls = getattr(id3, fid)
            audio[fid] = frame_cls(encoding=3, text=[texto])
    if "YEAR" in novas and not novas["YEAR"] and "DATE" not in explicitas:
        # Remover YEAR sem tocar DATE: só apaga TDRC se ele era só o ano.
        atual = existentes.get("DATE", [])
        if atual and len(atual[0]) == 4 and atual[0].isdigit():
            audio.delall("TDRC")
    _aplicar_links_id3(audio, novas, existentes, opcoes, vocabulario, explicitas)
    if capa:
        audio.delall("APIC")
        audio.add(id3.APIC(encoding=3, mime=image_mime(capa), type=3, desc="cover", data=capa))
    # Valor separado já existente também exige v2.4: salvar em v2.3
    # achataria artistas/valores múltiplos que esta escrita nem tocou.
    tem_multi = any(len(v) > 1 for v in novas.values()) or any(len(v) > 1 for v in existentes.values())
    versao = opcoes.id3_v2_version or (4 if tem_multi else 3)
    if salvar:
        audio.save(caminho, v2_version=versao)
    return versao


def _aplicar_links_id3(
    audio: id3.ID3,
    novas: dict[str, list[str]],
    existentes: dict[str, list[str]],
    opcoes: OpcoesTags,
    vocabulario: VocabularioServico | None,
    explicitas: set[str],
) -> None:
    if not opcoes.aplicar_link_tags or vocabulario is None or not vocabulario.links:
        return
    urls = urls_do_comentario(_comentario_fonte(novas, existentes), vocabulario)
    for _prefixo, campo, descricao in vocabulario.links:
        if campo in explicitas or campo in opcoes.remover_chaves:
            continue
        chave = f"WXXX:{descricao}"
        url = urls.get(campo)
        if url:
            try:
                url.encode("latin-1")  # o ID3 grava a URL em Latin-1
            except UnicodeEncodeError:
                url = None
        audio.pop(chave, None)
        if url:
            audio.add(id3.WXXX(encoding=3, desc=descricao, url=url))


# ---------------------------------------------------------------------------
# M4A (MP4)
# ---------------------------------------------------------------------------


def _texto_freeform_m4a(valor: object) -> str:
    """Texto de um freeform respeitando a codificação do átomo.

    UTF-16 (BE sem BOM, BOM respeitado) decodifica como UTF-16, não
    como UTF-8 com substituição; ilegível vira texto com substituição
    só para leitura/comparação, sem tocar o objeto original.
    """
    if not isinstance(valor, (bytes, bytearray)):
        return str(valor)
    bruto = bytes(valor)
    if getattr(valor, "dataformat", AtomDataType.UTF8) == AtomDataType.UTF16:
        if bruto[:2] == b"\xff\xfe":
            return bruto[2:].decode("utf-16-le", "replace")
        if bruto[:2] == b"\xfe\xff":
            return bruto[2:].decode("utf-16-be", "replace")
        return bruto.decode("utf-16-be", "replace")
    return bruto.decode("utf-8", "replace")


def _filtrar_campo_m4a(audio: MP4, chave: str, restantes: list[str]) -> None:
    """Deixa no campo só os valores restantes, na ordem pedida.

    Objeto original de cada valor é reaproveitado (codificação
    UTF-16 continua byte a byte); valor sem objeto correspondente
    entra como freeform UTF-8. O campo é remontado no namespace
    iTunes para a ordem pedida valer na leitura (tradução escolhida
    primeiro, alternativa depois).
    """
    objetos_por_texto: dict[str, list[Any]] = {}
    tags_audio: Any = audio.tags or {}
    for atomo in list(tags_audio.keys()):
        if not (atomo.startswith("----:") and atomo.rsplit(":", 1)[-1].upper() == chave):
            continue
        bruto: Any = tags_audio.get(atomo) or []
        for objeto in bruto if isinstance(bruto, list) else [bruto]:
            objetos_por_texto.setdefault(_texto_freeform_m4a(objeto), []).append(objeto)
        del audio[atomo]
    if restantes:
        objetos = []
        for valor in restantes:
            fila = objetos_por_texto.get(valor) or []
            objetos.append(fila.pop(0) if fila else MP4FreeForm(valor.encode("utf-8")))
        audio[f"{_M4A_FREEFORM_PREFIXO}{chave}"] = objetos


def _ler_m4a(audio: MP4) -> dict[str, list[str]]:
    resultado: dict[str, list[str]] = {}
    itens: Any = (audio.tags or {}).items()
    for atomo, bruto in itens:
        if atomo == "covr":
            continue
        # cpil volta como bool solto; o resto, como lista.
        valores = bruto if isinstance(bruto, list) else [bruto]
        if atomo in ("trkn", "disk"):
            numero, total = ([*list(valores[0]), 0, 0])[:2] if valores else (0, 0)
            nomes = _PARES_NUMERO[0] if atomo == "trkn" else _PARES_NUMERO[1]
            if numero:
                resultado[nomes[0]] = [str(numero)]
            if total:
                resultado[nomes[1]] = [str(total)]
        elif atomo == "tmpo":
            resultado["BPM"] = [str(v) for v in valores]
        elif atomo == "rtng":
            resultado["ITUNESADVISORY"] = [str(v) for v in valores]
        elif atomo == "cpil":
            resultado["COMPILATION"] = ["1" if v else "0" for v in valores]
        elif atomo.startswith("----:"):
            chave = atomo.rsplit(":", 1)[-1].upper()
            if eh_campo_traducao(chave):
                resultado.setdefault(chave, []).extend(_texto_freeform_m4a(v) for v in valores)
            else:
                resultado[chave] = [_texto_freeform_m4a(v) for v in valores]
        elif atomo in _M4A_TEXTO_INVERSO:
            resultado[_M4A_TEXTO_INVERSO[atomo]] = [str(v) for v in valores]
        else:
            # Átomo desconhecido volta com o próprio nome (preservação
            # visível; gravar a mesma chave recria o átomo).
            resultado[atomo] = [str(v) for v in valores]
    return resultado


def _atomo_m4a(chave: str) -> str:
    if chave in _M4A_TEXTO:
        return _M4A_TEXTO[chave]
    if chave in ("TRACKNUMBER", "TRACKTOTAL"):
        return "trkn"
    if chave in ("DISCNUMBER", "DISCTOTAL"):
        return "disk"
    if chave == "BPM":
        return "tmpo"
    if chave == "ITUNESADVISORY":
        return "rtng"
    if chave == "COMPILATION":
        return "cpil"
    if chave.startswith(("©", "----:")) or (chave.islower() and len(chave) == 4):
        return chave
    return f"{_M4A_FREEFORM_PREFIXO}{chave}"


def _inteiro(texto: str | None, padrao: int = 0) -> int:
    try:
        return int(float(str(texto)))
    except (TypeError, ValueError):
        return padrao


def _gravar_m4a(
    caminho: str,
    novas: dict[str, list[str]],
    capa: bytes | None,
    opcoes: OpcoesTags,
    vocabulario: VocabularioServico | None,
    explicitas: set[str],
    *,
    audio: MP4 | None = None,
    salvar: bool = True,
) -> None:
    if audio is None:
        audio = MP4(caminho)
    if audio.tags is None:
        audio.add_tags()
    existentes = _ler_m4a(audio)
    if not opcoes.preservar_desconhecidas:
        audio.delete()
        if audio.tags is None:
            audio.add_tags()
        existentes = {}
    _fundir_pares(novas, existentes)
    if novas.get("YEAR") and not (novas.get("DATE") or ("DATE" not in novas and existentes.get("DATE"))):
        novas.setdefault("DATE", novas["YEAR"])
    for chave in opcoes.remover_chaves:
        if chave not in explicitas:
            audio.pop(_atomo_m4a(chave), None)
    for chave, valores in novas.items():
        if chave in ("TRACKNUMBER", "TRACKTOTAL", "DISCNUMBER", "DISCTOTAL", "YEAR"):
            continue
        atomo = _atomo_m4a(chave)
        if eh_campo_traducao(chave):
            _filtrar_campo_m4a(audio, chave.upper(), list(valores))
            continue
        audio.pop(atomo, None)
        if not valores:
            continue
        if atomo == "tmpo":
            audio[atomo] = [_inteiro(valores[0])]
        elif atomo == "rtng":
            # Advisory canônico: 1 explícito, 2 limpo, 0 nenhum.
            # Limpo/0 nunca vira 1 (o antigo ``or 1`` fazia isso) e
            # código numérico desconhecido (rtng=4) fica como está.
            canonico = advisory_canonico("ITUNESADVISORY", valores[0])
            if canonico is not None and canonico.lstrip("-").isdigit():
                audio[atomo] = [int(canonico)]
            else:
                advisory = advisory_itunes(valores[0])
                audio[atomo] = [advisory if advisory is not None else 0]
        elif atomo == "cpil":
            audio[atomo] = [valores[0] not in ("0", "false", "False", "")]
        elif atomo.startswith("----:"):
            audio[atomo] = [MP4FreeForm(v.encode("utf-8")) for v in valores]
        else:
            audio[atomo] = valores
    for (nome_numero, nome_total), atomo in zip(_PARES_NUMERO, ("trkn", "disk"), strict=True):
        if nome_numero not in novas and nome_total not in novas:
            continue
        numero = _inteiro(_primeiro(novas.get(nome_numero)))
        total = _inteiro(_primeiro(novas.get(nome_total)))
        audio.pop(atomo, None)
        if numero or total:
            audio[atomo] = [(numero, total)]
    if "YEAR" in novas and not novas["YEAR"] and "DATE" not in explicitas:
        atual = existentes.get("DATE", [])
        if atual and len(atual[0]) == 4 and atual[0].isdigit():
            audio.pop("\xa9day", None)
    _aplicar_links_m4a(audio, novas, existentes, opcoes, vocabulario, explicitas)
    if capa:
        formato = MP4Cover.FORMAT_PNG if image_mime(capa) == "image/png" else MP4Cover.FORMAT_JPEG
        audio["covr"] = [MP4Cover(capa, imageformat=formato)]
    if salvar:
        audio.save()


def _aplicar_links_m4a(
    audio: MP4,
    novas: dict[str, list[str]],
    existentes: dict[str, list[str]],
    opcoes: OpcoesTags,
    vocabulario: VocabularioServico | None,
    explicitas: set[str],
) -> None:
    if not opcoes.aplicar_link_tags or vocabulario is None or not vocabulario.links:
        return
    urls = urls_do_comentario(_comentario_fonte(novas, existentes), vocabulario)
    for campo in vocabulario.campos_link:
        if campo in explicitas or campo in opcoes.remover_chaves:
            continue
        atomo = f"{_M4A_FREEFORM_PREFIXO}{campo}"
        audio.pop(atomo, None)
        if campo in urls:
            audio[atomo] = [MP4FreeForm(urls[campo].encode("utf-8"))]


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------


def _sem_valores_vazios(novas: dict[str, list[str]], opcoes: OpcoesTags) -> dict[str, list[str]]:
    """Valor vazio nunca apaga: chave só de vazios sai do dicionário.

    Remoção de verdade é ``opcoes.remover_chaves`` (flag própria);
    chave nomeada nela mantém a lista vazia que apaga. Valores em
    branco ao lado de valores reais são descartados.
    """
    resultado: dict[str, list[str]] = {}
    for chave, valores in novas.items():
        reais = [valor for valor in valores if str(valor).strip()]
        if reais:
            resultado[chave] = reais
        elif chave in opcoes.remover_chaves:
            resultado[chave] = []
    return resultado


def _chave_letra_efetiva(chave: str) -> str | None:
    """Chave de letra por trás de ``©lyr``/freeform, ou None."""
    if chave == "©lyr":
        return "LYRICS"
    nome = chave.rsplit(":", 1)[-1].upper() if chave.startswith("----:") else chave.upper()
    if nome in ("LYRICS", "LYRICS_TTML", "UNSYNCEDLYRICS") or eh_campo_traducao(nome):
        return nome
    return None


def _filtrar_letras_novas(
    novas: dict[str, list[str]], opcoes: OpcoesTags
) -> tuple[dict[str, list[str]], set[str]]:
    """Barreira absoluta nas tags novas: só letra sincronizada entra.

    Plana/TTML sem tempos/``UNSYNCEDLYRICS`` novo são descartados sem
    apagar o existente correspondente (a chave volta em
    ``bloqueadas`` para ``remover_chaves`` não ressuscitar a remoção
    por cima da tentativa). Principal sincronizada válida agenda a
    remoção do ``UNSYNCEDLYRICS`` existente (upgrade seguro).
    Word-by-word só com ``opcoes.lyrics_word_sync`` explícito;
    ausência/false converte LRC/campo/TTML para linha por linha.
    """
    resultado: dict[str, list[str]] = {}
    bloqueadas: set[str] = set()
    principal_valida = False
    for chave, valores in novas.items():
        efetiva = _chave_letra_efetiva(chave)
        if efetiva is None:
            resultado[chave] = valores
            continue
        if efetiva == "UNSYNCEDLYRICS":
            if valores:
                bloqueadas.update({chave, efetiva})
            else:
                resultado[chave] = []
            continue
        validos: list[str] = []
        for valor in valores:
            if eh_campo_traducao(efetiva) and opcoes.lyrics_preserve_field_values:
                # Restantes já existentes após remover a duplicata
                # exata: voltam como estão (plano/word inclusive),
                # senão a remoção perderia a alternativa.
                validos.append(valor)
            elif efetiva == "LYRICS_TTML":
                if not ttml_sincronizado_valido(valor):
                    continue
                if opcoes.lyrics_word_sync:
                    validos.append(valor)
                else:
                    convertido = ttml_sem_sincronizacao_palavra(valor)
                    if convertido:
                        validos.append(convertido)
            elif texto_lrc_sincronizado_valido(valor):
                validos.append(valor if opcoes.lyrics_word_sync else remover_sincronizacao_palavra_lrc(valor))
        if validos:
            resultado[chave] = validos
            principal_valida = principal_valida or efetiva == "LYRICS"
        elif valores:
            bloqueadas.update({chave, efetiva})
        else:
            resultado[chave] = []
    if principal_valida:
        resultado["UNSYNCEDLYRICS"] = []
        bloqueadas.discard("UNSYNCEDLYRICS")
    return resultado, bloqueadas


def _aplicar_plano_campo_exato(
    novas: dict[str, list[str]],
    existentes: dict[str, list[str]],
    entregues: dict[str, list[str]],
    opcoes: OpcoesTags,
) -> bool:
    """--force sem campo separado: duplicata exata sai, alternativa fica.

    Muta ``novas``: campo com duplicata vira os valores restantes
    (lista vazia apaga o campo nos escritores) e o COMMENT deixa de
    nomear campo removido quando nenhum campo resta. Devolve True se
    algum valor exato saiu. Principal/idioma/campo entregues no
    dicionário vencem os existentes (são o estado final).
    """
    if not opcoes.forcar_letra or opcoes.lyrics_separate_translation:
        return False

    def _primeiro_valor(chave: str) -> str:
        # Estado FINAL: o filtrado que será gravado (word-sync já
        # convertido p/ linha no padrão) vence o existente; o bruto
        # entregue não prova duplicata do que vai ficar no arquivo.
        # Chave filtrada vazia é remoção/recusa explícita: sem valor
        # final, nada é duplicata dela.
        if chave in novas:
            valores = [v for v in novas.get(chave, []) if str(v).strip()]
            if valores:
                return str(valores[0])
            if not any(str(v).strip() for v in entregues.get(chave, [])):
                return ""  # remoção explícita: sem valor final
            # Entregue mas recusado no filtro (plana): o existente é
            # o estado final e continua provando a duplicata.
        valores = [v for v in existentes.get(chave, []) if str(v).strip()]
        return str(valores[0]) if valores else ""

    principal = _primeiro_valor("LYRICS")
    if not principal:
        return False
    idioma = _primeiro_valor("LYRICS_LANG")
    campos_final: dict[str, list[str]] = {}
    for fonte in (existentes, novas):
        for chave, valores in fonte.items():
            if eh_campo_traducao(chave):
                campos_final[chave.upper()] = [str(v) for v in valores if str(v).strip()]
    plano = plano_remocao_campo_exato(campos_final, principal, idioma)
    if not plano:
        return False
    for chave, restantes in plano.items():
        novas[chave] = restantes
    restantes_todos = {chave: plano.get(chave, valores) for chave, valores in campos_final.items()}
    if not any(restantes_todos.values()):
        comentario_final = novas.get("COMMENT") or existentes.get("COMMENT") or []
        if comentario_final:
            texto = "\n".join(comentario_final)
            sem_campo = texto
            for chave in plano:
                sem_campo = _letra_comentario.remover_campo_da_linha(sem_campo, chave)
            if sem_campo != texto:
                novas["COMMENT"] = [sem_campo]
    return True


def _estado_advisory_entregue(novas: dict[str, list[str]]) -> bool | None:
    """Estado do advisory entregue: ``True``/``False``/``None``.

    Só vocabulário conhecido conta (``RATING="5"``/``rtng=4`` de
    outro programa não decide título nenhum). Evidência explícita
    em qualquer chave vence limpo/nenhum em outra -- nunca rebaixa.
    """
    limpo = False
    for chave in CHAVES_ADVISORY:
        for valor in novas.get(chave) or []:
            canonico = advisory_canonico(chave, valor)
            if canonico in ("1", "Explicit"):
                return True
            if canonico in ("0", "2", "Clean", "Not Explicit"):
                limpo = True
    return False if limpo else None


def _canonicalizar_advisory_e_titulo(novas: dict[str, list[str]]) -> None:
    """Advisory canônico nas três chaves e TITLE com 🅴 sempre no fim.

    ``EXPLICIT``/``ITUNESADVISORY``/``RATING`` entregues saem na
    forma canônica igual em FLAC/MP3/M4A (valor fora do vocabulário
    conhecido fica como entregue). ``TITLE``/``TITLESORT``: com
    advisory conhecido entregue, explícito põe exatamente um 🅴
    como último token (mesmo se o título veio sem marcador ou com
    ele antes da versão/sufixo) e limpo/nenhum tira o marcador de
    qualquer posição; sem advisory, o marcador do próprio título
    move para o fim e repetidos colapsam. Remover o advisory
    (``no_explicit_tag``) apaga só o advisory -- sem advisory
    entregue, o marcador do título fica, no fim.
    """
    estado = _estado_advisory_entregue(novas)
    for chave in CHAVES_ADVISORY:
        if novas.get(chave):
            # Valor a valor: lista entregue não perde item nenhum.
            novas[chave] = [advisory_canonico(chave, valor) or valor for valor in novas[chave]]
    for chave in ("TITLE", "TITLESORT"):
        if novas.get(chave):
            novas[chave] = [titulo_com_marcador_explicito(valor, estado) for valor in novas[chave]]
    # ALBUM/ALBUMSORT: marcador que já veio no texto move para o
    # fim e ``[E]`` legado nunca sai; advisory da faixa não inventa
    # marcador no álbum.
    for chave in ("ALBUM", "ALBUMSORT"):
        if novas.get(chave):
            novas[chave] = [titulo_com_marcador_explicito(valor) for valor in novas[chave]]


def _preparar_novas(
    tags: Mapping[str, str | Sequence[str]],
    opcoes: OpcoesTags,
) -> tuple[dict[str, list[str]], set[str], dict[str, list[str]]]:
    """Dicionário entregue -> (novas graváveis, explícitas, brutas).

    Único caminho de ``gravar_tags`` e da sessão: vazio nunca apaga,
    COMMENT ordenado, advisory/TITLE canônicos, barreira de letra só
    sincronizada e ``remover_chaves`` sem ressuscitar par, vencer o
    dicionário nem apagar letra existente por plana recusada.
    """
    brutas = normalizar_tags(tags, opcoes)
    # Chave entregue vazia continua explícita: não apaga o gravado e
    # também não libera a derivação de link do COMMENT por cima dele.
    explicitas = set(brutas)
    novas = _sem_valores_vazios(brutas, opcoes)
    if novas.get("COMMENT"):
        valores_comentario = novas["COMMENT"]
        ordenado = ordenar_comentario(
            valores_comentario[0] if len(valores_comentario) == 1 else valores_comentario
        )
        novas["COMMENT"] = [ordenado] if ordenado else []
    _canonicalizar_advisory_e_titulo(novas)
    novas, bloqueadas = _filtrar_letras_novas(novas, opcoes)
    # remover_chaves não ressuscita par número/total nem vence o dicionário
    # nem a barreira de letra plana recusada.
    for chave in opcoes.remover_chaves:
        if chave not in explicitas and chave not in bloqueadas:
            novas.setdefault(chave, [])
    return novas, explicitas, brutas


def gravar_tags(
    caminho: str | os.PathLike[str],
    tags: Mapping[str, str | Sequence[str]],
    capa: bytes | None = None,
    opcoes: OpcoesTags | None = None,
    vocabulario: VocabularioServico | None = None,
) -> None:
    """Grava ``tags`` (estilo Vorbis) no arquivo FLAC/MP3/M4A de ``caminho``.

    Preserva tags existentes fora do dicionário, salvo
    ``opcoes.preservar_desconhecidas=False`` (limpeza total, opção
    destrutiva explícita). Valor vazio nunca apaga tag existente:
    remover é só via ``opcoes.remover_chaves`` (flag própria), para
    ``--force`` pela configuração atual não apagar com vazio. Letra só
    sincronizada: plana/TTML sem tempos/``UNSYNCEDLYRICS`` novo são
    descartados sem apagar o existente; principal sincronizada
    aposenta o ``UNSYNCEDLYRICS`` ao lado dela; word-by-word só com
    ``opcoes.lyrics_word_sync=True`` explícito (ausência = false).
    ``opcoes.forcar_letra=True`` com
    ``lyrics_separate_translation=False`` (padrão) remove só campo
    exatamente igual à tradução já na principal final, preservando
    alternativa diferente; sem force, campo existente fica.
    ``capa`` são os bytes da imagem (JPEG/PNG); ``None`` mantém a capa
    existente (ou a apaga, na limpeza total). Levanta ``ValueError``
    para extensão sem suporte e propaga erros do mutagen.
    """
    opcoes = opcoes or OpcoesTags()
    novas, explicitas, brutas = _preparar_novas(tags, opcoes)
    destino = str(caminho)
    formato = _formato(destino)
    if opcoes.forcar_letra and not opcoes.lyrics_separate_translation:
        try:
            existentes_force = ler_tags(destino, vocabulario)
        except Exception:
            existentes_force = {}
        if _aplicar_plano_campo_exato(novas, existentes_force, brutas, opcoes):
            explicitas.update(chave for chave in novas if eh_campo_traducao(chave))
    if capa is None and not novas and explicitas and all(_chave_letra_efetiva(chave) for chave in explicitas):
        return  # só letra plana recusada: nada novo grava, arquivo intacto
    if formato == "flac":
        _gravar_flac(destino, novas, capa, opcoes, vocabulario, explicitas)
    elif formato == "mp3":
        _gravar_id3(destino, novas, capa, opcoes, vocabulario, explicitas)
    else:
        _gravar_m4a(destino, novas, capa, opcoes, vocabulario, explicitas)


def _advisory_canonico(tags: dict[str, list[str]]) -> dict[str, list[str]]:
    """Advisory lido na forma canônica, igual nos três formatos.

    Arquivo gravado por outro programa com ``EXPLICIT="true"``,
    ``ITUNESADVISORY="false"`` ou ``RATING="1"`` lê igual ao que o
    núcleo grava; valor fora do vocabulário conhecido (um ``RATING``
    de nota, por exemplo) e o resto das tags voltam como estão (o
    TITLE lido é o do arquivo, sem dedup na leitura).
    """
    resultado = tags
    for chave in CHAVES_ADVISORY:
        valores = resultado.get(chave)
        if valores:
            # Valor a valor: lista lida não perde item nenhum.
            canonicos = [advisory_canonico(chave, valor) or valor for valor in valores]
            if canonicos != valores:
                resultado = {**resultado, chave: canonicos}
    return resultado


def ler_tags(
    caminho: str | os.PathLike[str],
    vocabulario: VocabularioServico | None = None,
) -> dict[str, list[str]]:
    """Tags do arquivo como ``{CHAVE: [valores]}`` estilo Vorbis.

    Chaves desconhecidas e de outro vocabulário aparecem como estão
    (TXXX/freeform pelo nome; frame/átomo sem mapeamento pelo próprio
    nome). A capa não entra. ``vocabulario`` só serve para traduzir as
    descrições WXXX do MP3 de volta para os campos de link.
    """
    origem = str(caminho)
    formato = _formato(origem)
    if formato == "flac":
        return _advisory_canonico(_ler_flac(FLAC(origem)))
    if formato == "mp3":
        try:
            audio = id3.ID3(origem)
        except ID3NoHeaderError:
            return {}
        return _advisory_canonico(_ler_id3(audio, vocabulario))
    return _advisory_canonico(_ler_m4a(MP4(origem)))


def ler_capa(caminho: str | os.PathLike[str]) -> bytes | None:
    """Bytes da capa embutida (primeira imagem), ou ``None`` se não houver."""
    origem = str(caminho)
    formato = _formato(origem)
    if formato == "flac":
        pictures = FLAC(origem).pictures
        return bytes(pictures[0].data) if pictures else None
    if formato == "mp3":
        try:
            frames: list[Any] = id3.ID3(origem).getall("APIC")
        except ID3NoHeaderError:
            return None
        return bytes(frames[0].data) if frames else None
    tags_mp4: Any = MP4(origem).tags or {}
    capas = tags_mp4.get("covr") or []
    return bytes(capas[0]) if capas else None


# ---------------------------------------------------------------------------
# Sessão de arquivo: um parse, um save (tags + letra + capa)
# ---------------------------------------------------------------------------
# O caminho histórico abria o mesmo arquivo 3-4 vezes por faixa:
# ler_tags (retroativo/diff), sondar_qualidade (rótulo/pasta), duração
# e capa, depois gravar_tags e, por cima, o motor de letras reabria
# para injetar a letra -- cada abertura é um parse do contêiner e
# cada save reescreve o bloco de metadados (no FLAC/MP4 pode mover o
# áudio inteiro). A sessão abre UMA vez, devolve tags + qualidade
# real + duração + capa do mesmo objeto e grava tags + letra + capa
# num save só. API aditiva: gravar_tags/ler_tags/ler_capa e
# sondar_qualidade seguem como sempre para quem usa o núcleo
# publicado; os irmãos adotam a sessão nas fatias deles.


@dataclass(frozen=True)
class LetraEmbutida:
    """Letra sincronizada pronta para embutir, no contrato do motor.

    ``texto`` vazio nunca apaga a letra existente (vazio nunca
    apaga): a sessão simplesmente não aplica letra nenhuma.

    Representação da tradução: ``lyrics_separate_translation=False``
    (padrão, juntas) grava ``texto`` intercalado em ``LYRICS`` com
    timestamps iguais e ignora/deriva campo nenhum; ``True``
    (separadas) grava original só em ``LYRICS`` e tradução só em
    ``campo_traducao``/``texto_traducao`` (``LYRICS-PT``), separando
    ``texto`` juntas inequívoco sem duplicar. ``ttml_gravado`` só nomeia o sidecar no
    COMMENT (slot 07) quando ele foi gravado de fato por quem chama.
    Campo existente é preservado ao trocar a principal; com
    ``forcar=True`` e o opt-in desligado, só sai o valor exatamente
    igual à tradução já intercalada na principal nova -- alternativa
    diferente fica.
    """

    texto: str
    fonte: str | None = None
    idioma: str | None = None
    bilingue: bool = False
    tipo_traducao: str = ""
    campo_traducao: str | None = None
    texto_traducao: str | None = None
    ttml_gravado: bool = False  # legado: sidecar .ttml gravado
    # TTML embutido (campo LYRICS_TTML) e/ou arquivo, independentes do
    # LRC: texto vazio + texto_ttml grava só o TTML, sem apagar a
    # principal/campo existentes; texto_ttml vazio nunca apaga o campo.
    texto_ttml: str | None = None
    ttml_arquivo_gravado: bool = False
    # Word-by-word conforme a configuração: ausência/false (padrão)
    # converte LRC estendido/TTML por palavra p/ linha; só True
    # explícito mantém palavra.
    lyrics_word_sync: bool = False
    lyrics_separate_translation: bool = False
    forcar: bool = False


@dataclass(frozen=True)
class LeituraArquivo:
    """O que um parse só devolve: tags, qualidade real, duração, capa."""

    caminho: str
    formato: str
    tags: dict[str, list[str]]
    qualidade: QualidadeReal | None
    duracao_s: float | None
    capa: bytes | None
    # Valores crus do contêiner (info do mutagen), para quem já os
    # consumia assim (scan da biblioteca): NÃO são qualidade real --
    # AAC em MP4 declara 16/44,1 do contêiner; qualidade é o campo
    # acima, que nunca inventa bits/taxa para formato com perda.
    bits_amostra: int | None = None
    taxa_amostragem_hz: int | None = None
    # M4A: freeforms SÓ do namespace com.apple.iTunes, chave em
    # maiúsculas. A leitura genérica de tags remove o namespace de
    # todas as freeforms (outro programa pode ter TIDALALBUMID em
    # namespace próprio); quem decide identidade (scan) usa isto.
    freeforms_itunes: dict[str, list[str]] | None = None


def _letra_de(letra: LetraEmbutida | Mapping[str, Any] | str | None) -> LetraEmbutida | None:
    if letra is None:
        return None
    if isinstance(letra, LetraEmbutida):
        pronta = letra
    elif isinstance(letra, str):
        pronta = LetraEmbutida(texto=letra)
    else:
        pronta = LetraEmbutida(
            texto=str(letra.get("texto") or letra.get("text") or ""),
            fonte=letra.get("fonte") or letra.get("source"),
            idioma=letra.get("idioma") or letra.get("language"),
            bilingue=bool(letra.get("bilingue") or letra.get("bilingual")),
            tipo_traducao=str(letra.get("tipo_traducao") or letra.get("translation_kind") or ""),
            campo_traducao=letra.get("campo_traducao") or letra.get("translation_field"),
            texto_traducao=letra.get("texto_traducao") or letra.get("translation_text"),
            ttml_gravado=bool(letra.get("ttml_gravado") or letra.get("ttml_saved")),
            texto_ttml=letra.get("texto_ttml") or letra.get("ttml_text"),
            ttml_arquivo_gravado=bool(letra.get("ttml_arquivo_gravado") or letra.get("ttml_file_saved")),
            lyrics_word_sync=bool(letra.get("lyrics_word_sync") or letra.get("word_sync")),
            lyrics_separate_translation=bool(
                letra.get("lyrics_separate_translation") or letra.get("separate_translation")
            ),
            forcar=bool(letra.get("forcar") or letra.get("force")),
        )
    return _sanitizar_letra(pronta)


def _sanitizar_letra(letra: LetraEmbutida) -> LetraEmbutida | None:
    """Só sincronizada entra na sessão; plana é descartada, não gravada.

    Texto/TTML/campo planos saem da letra pronta (o existente no
    arquivo fica); sem nenhum destino sincronizado, nenhuma letra é
    aplicada. Word-by-word só com ``lyrics_word_sync=True`` explícito.
    """
    texto = letra.texto if texto_lrc_sincronizado_valido(letra.texto) else ""
    if texto and not letra.lyrics_word_sync:
        texto = remover_sincronizacao_palavra_lrc(texto)
    texto_ttml = letra.texto_ttml if ttml_sincronizado_valido(letra.texto_ttml) else None
    if texto_ttml and not letra.lyrics_word_sync:
        texto_ttml = ttml_sem_sincronizacao_palavra(texto_ttml, fonte=letra.fonte or "")
    campo = letra.campo_traducao
    texto_traducao = letra.texto_traducao
    if not (texto and campo and eh_campo_traducao(campo) and texto_lrc_sincronizado_valido(texto_traducao)):
        campo, texto_traducao = None, None
    elif texto_traducao and not letra.lyrics_word_sync:
        texto_traducao = remover_sincronizacao_palavra_lrc(texto_traducao)
    if not texto and not texto_ttml:
        return None
    return replace(
        letra,
        texto=texto,
        texto_ttml=texto_ttml,
        campo_traducao=campo,
        texto_traducao=texto_traducao,
    )


def _campo_traducao_efetivo(
    letra: LetraEmbutida, *, traducao_separada: bool | None = None
) -> tuple[str | None, str | None]:
    """(campo, texto) só da tradução: explícito ou derivado inequívoco.

    Só nas separadas (``lyrics_separate_translation=True`` na letra ou
    nas opções da sessão): juntas (padrão) não grava campo nenhum, nem
    o explícito, e a principal intercalada fica intacta. Sem
    principal LRC (só TTML embutido), campo não entra: a tradução
    já vai dentro do TTML (xml:lang) e o campo existente fica.
    """
    if traducao_separada is None:
        traducao_separada = bool(letra.lyrics_separate_translation)
    if not traducao_separada or not letra.texto.strip():
        return None, None
    if (
        letra.campo_traducao
        and eh_campo_traducao(letra.campo_traducao)
        and texto_lrc_sincronizado_valido(letra.texto_traducao)
    ):
        texto = str(letra.texto_traducao)
        if not letra.lyrics_word_sync:
            texto = remover_sincronizacao_palavra_lrc(texto)
        return str(letra.campo_traducao).strip().upper(), texto
    if letra.bilingue:
        from ultra_core.letras.ttml import derivar_de_principal

        estruturada = derivar_de_principal(
            letra.texto,
            idioma=letra.idioma or "",
            tipo_traducao=letra.tipo_traducao,
        )
        if estruturada is not None:
            texto_derivado = estruturada.texto_traducao()
            if texto_lrc_sincronizado_valido(texto_derivado):
                return estruturada.campo_traducao, texto_derivado
    return None, None


class SessaoArquivo:
    """Um arquivo aberto uma vez: ler tudo e gravar tudo num save só.

    Uso::

        sessao = SessaoArquivo(caminho, vocabulario)
        leitura = sessao.leitura()          # tags/qualidade/duração/capa
        sessao.gravar(tags, capa=capa, letra=LetraEmbutida(...))

    ``gravar`` aceita ``tags=None`` (só letra/capa) e ``letra`` como
    :class:`LetraEmbutida`, dict ou texto puro; a letra entra no
    contrato do motor de letras (``LYRICS_SOURCE``/USLT com a fonte
    na descrição/``©lyr`` + linha ``Letra:`` no COMMENT no slot
    07.1), aplicada sobre o COMMENT já gravado pelas tags -- o
    mesmo resultado de ``gravar_tags`` + injeção do motor, com um
    parse e um save. Depois de gravar, ``leitura()`` reflete o
    objeto em memória (sem reabrir). Erros do mutagen propagam,
    como em ``gravar_tags``; extensão sem suporte é ``ValueError``.
    """

    def __init__(
        self,
        caminho: str | os.PathLike[str],
        vocabulario: VocabularioServico | None = None,
    ) -> None:
        self.caminho = str(caminho)
        self.formato = _formato(self.caminho)
        self.vocabulario = vocabulario
        self._audio: Any = None
        self._id3: id3.ID3 | None = None
        if self.formato == "flac":
            self._audio = FLAC(self.caminho)
        elif self.formato == "m4a":
            self._audio = MP4(self.caminho)
            if self._audio.tags is None:
                self._audio.add_tags()
        else:
            # MP3 pelo objeto completo (info = bitrate/duração e
            # tags = ID3 no mesmo parse); sem cabeçalho/frames
            # legíveis, cai para o ID3 pelado de sempre, sem
            # qualidade/duração inventadas.
            try:
                from mutagen.mp3 import MP3

                self._audio = MP3(self.caminho)
            except Exception:
                self._audio = None
            if self._audio is not None and self._audio.tags is None:
                self._audio.add_tags()
            self._id3 = self._audio.tags if self._audio is not None else _abrir_id3(self.caminho)

    # -- leitura ------------------------------------------------------
    def _tags_atuais(self) -> dict[str, list[str]]:
        if self.formato == "flac":
            return _ler_flac(self._audio)
        if self.formato == "m4a":
            return _ler_m4a(self._audio)
        assert self._id3 is not None
        return _ler_id3(self._id3, self.vocabulario)

    def _capa_atual(self) -> bytes | None:
        if self.formato == "flac":
            pictures = self._audio.pictures
            return bytes(pictures[0].data) if pictures else None
        if self.formato == "m4a":
            capas = (self._audio.tags or {}).get("covr") or []
            return bytes(capas[0]) if capas else None
        assert self._id3 is not None
        frames = self._id3.getall("APIC")
        return bytes(frames[0].data) if frames else None

    def _freeforms_itunes(self) -> dict[str, list[str]] | None:
        if self.formato != "m4a":
            return None
        resultado: dict[str, list[str]] = {}
        for atomo, bruto in (self._audio.tags or {}).items():
            if not atomo.startswith(_M4A_FREEFORM_PREFIXO):
                continue
            chave = atomo[len(_M4A_FREEFORM_PREFIXO) :].upper()
            valores = bruto if isinstance(bruto, list) else [bruto]
            resultado[chave] = [_texto_freeform_m4a(v) for v in valores]
        return resultado

    def leitura(self) -> LeituraArquivo:
        """Tags + qualidade real + duração + capa, do objeto já aberto."""
        info = getattr(self._audio, "info", None)
        duracao = getattr(info, "length", None)
        bits = getattr(info, "bits_per_sample", None)
        taxa = getattr(info, "sample_rate", None)
        return LeituraArquivo(
            caminho=self.caminho,
            formato=self.formato,
            tags=_advisory_canonico(self._tags_atuais()),
            qualidade=qualidade_de_objeto(self._audio) if self._audio is not None else None,
            duracao_s=float(duracao) if isinstance(duracao, (int, float)) and duracao > 0 else None,
            capa=self._capa_atual(),
            bits_amostra=bits if isinstance(bits, int) and bits > 0 else None,
            taxa_amostragem_hz=taxa if isinstance(taxa, int) and taxa > 0 else None,
            freeforms_itunes=self._freeforms_itunes(),
        )

    # -- escrita ------------------------------------------------------
    def gravar(
        self,
        tags: Mapping[str, str | Sequence[str]] | None = None,
        *,
        capa: bytes | None = None,
        letra: LetraEmbutida | Mapping[str, Any] | str | None = None,
        opcoes: OpcoesTags | None = None,
        vocabulario: VocabularioServico | None = None,
    ) -> None:
        """Grava tags + letra + capa num save só (o que vier ``None`` fica).

        Semântica de ``tags``/``capa`` idêntica à de
        :func:`gravar_tags` (valor vazio nunca apaga; remoção só via
        ``remover_chaves``); ``letra`` vazia não apaga a
        existente. Nada para gravar = nenhum save (arquivo intacto).
        """
        opcoes = opcoes or OpcoesTags()
        vocabulario = vocabulario if vocabulario is not None else self.vocabulario
        letra_pronta = _letra_de(letra)
        traducao_separada = bool(opcoes.lyrics_separate_translation) or bool(
            letra_pronta and letra_pronta.lyrics_separate_translation
        )
        if traducao_separada and letra_pronta is not None and letra_pronta.texto.strip():
            # Separadas: tradução sai da principal e fica só no campo
            # (sem duplicar). Alternativa diferente/ambígua preserva
            # as duas como vieram.
            separada = separar_principal_intercalada(
                letra_pronta.texto,
                idioma=letra_pronta.idioma or "",
                tipo_traducao=letra_pronta.tipo_traducao,
                campo_explicito=letra_pronta.campo_traducao,
                texto_traducao_explicito=letra_pronta.texto_traducao,
            )
            if separada is not None:
                original, campo_sep, traducao_sep = separada
                letra_pronta = replace(
                    letra_pronta,
                    texto=original,
                    campo_traducao=campo_sep,
                    texto_traducao=traducao_sep,
                    bilingue=True,
                    lyrics_separate_translation=True,
                )
        forcar_letra = bool(opcoes.forcar_letra) or bool(letra_pronta and letra_pronta.forcar)
        plano_campo_aplicado = False
        if tags is None and capa is None and letra_pronta is None:
            return
        novas: dict[str, list[str]] = {}
        explicitas: set[str] = set()
        if tags is not None:
            novas, explicitas, brutas = _preparar_novas(tags, opcoes)
            if not (letra_pronta and letra_pronta.texto.strip()):
                # Sem principal nova da letra, o --force das tags
                # remove a duplicata exata sobre o estado final do
                # dicionário; com letra, quem aplica é _aplicar_letra_*.
                opcoes_force = replace(
                    opcoes,
                    lyrics_separate_translation=traducao_separada,
                    forcar_letra=forcar_letra,
                )
                plano_campo_aplicado = _aplicar_plano_campo_exato(
                    novas, self._tags_atuais(), brutas, opcoes_force
                )
                if plano_campo_aplicado:
                    explicitas.update(chave for chave in novas if eh_campo_traducao(chave))
        # Só letra (sem tags nem capa, ou tags só com letra plana
        # recusada): não passa pelo caminho de tags -- link tags e
        # preservação ficam intocados, só a letra entra, num save.
        so_letra = (
            capa is None
            and not plano_campo_aplicado
            and (
                tags is None
                or (
                    not novas
                    and bool(explicitas)
                    and all(_chave_letra_efetiva(chave) for chave in explicitas)
                )
            )
        )
        if so_letra and letra_pronta is None:
            return  # nada sincronizado p/ gravar: arquivo intacto
        # Só letra sem versão explícita: v2.4, como a injeção do
        # motor (ID3.save sem forçar v2.3). Forçar v2.3 achataria
        # campos multivalorados existentes (artistas separados
        # viram "Ana/Bia" num valor só ao serializar).
        versao_id3 = opcoes.id3_v2_version or 4
        if self.formato == "flac":
            if not so_letra:
                _gravar_flac(
                    self.caminho,
                    novas,
                    capa,
                    opcoes,
                    vocabulario,
                    explicitas,
                    audio=self._audio,
                    salvar=False,
                )
            if letra_pronta is not None:
                self._aplicar_letra_flac(
                    letra_pronta, traducao_separada=traducao_separada, forcar=forcar_letra
                )
            self._audio.save()
        elif self.formato == "m4a":
            if not so_letra:
                _gravar_m4a(
                    self.caminho,
                    novas,
                    capa,
                    opcoes,
                    vocabulario,
                    explicitas,
                    audio=self._audio,
                    salvar=False,
                )
            if letra_pronta is not None:
                self._aplicar_letra_m4a(
                    letra_pronta, traducao_separada=traducao_separada, forcar=forcar_letra
                )
            self._audio.save()
        else:
            assert self._id3 is not None
            if not so_letra:
                versao_id3 = _gravar_id3(
                    self.caminho,
                    novas,
                    capa,
                    opcoes,
                    vocabulario,
                    explicitas,
                    audio=self._id3,
                    salvar=False,
                )
            if letra_pronta is not None:
                self._aplicar_letra_id3(
                    letra_pronta, traducao_separada=traducao_separada, forcar=forcar_letra
                )
            if self._audio is not None:
                self._audio.save(self.caminho, v2_version=versao_id3)
            else:
                self._id3.save(self.caminho, v2_version=versao_id3)

    # Letra no contrato do motor (engine._inject_metadata), sobre o
    # objeto já aberto e já com as tags aplicadas.
    def _plano_campo_sessao(
        self, letra: LetraEmbutida, *, traducao_separada: bool, forcar: bool
    ) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
        """(campos existentes, plano de remoção exata) da sessão."""
        existentes = {
            chave: [v for v in valores if v.strip()]
            for chave, valores in self._tags_atuais().items()
            if eh_campo_traducao(chave) and any(v.strip() for v in valores)
        }
        plano: dict[str, list[str]] = {}
        if forcar and not traducao_separada and letra.texto.strip():
            plano = plano_remocao_campo_exato(existentes, letra.texto, letra.idioma or "")
        return existentes, plano

    @staticmethod
    def _campo_comentario(
        campo_novo: str | None,
        existentes: dict[str, list[str]],
        plano: dict[str, list[str]],
    ) -> str | None:
        if campo_novo:
            return campo_novo
        restantes = {chave: plano.get(chave, valores) for chave, valores in existentes.items()}
        return next((chave for chave, valores in restantes.items() if valores), None)

    def _aplicar_letra_flac(
        self, letra: LetraEmbutida, *, traducao_separada: bool = False, forcar: bool = False
    ) -> None:
        audio = self._audio
        campo, texto_traducao = _campo_traducao_efetivo(letra, traducao_separada=traducao_separada)
        existentes, plano = self._plano_campo_sessao(
            letra, traducao_separada=traducao_separada, forcar=forcar
        )
        campo_comentario = self._campo_comentario(campo, existentes, plano)
        if letra.texto.strip():
            audio["LYRICS"] = letra.texto
            for chave in list(audio.keys()):
                if chave.upper() == "UNSYNCEDLYRICS":
                    del audio[chave]
            # Campo existente fica; --force sem opt-in só tira a
            # duplicata exata, alternativa diferente é preservada.
            for chave, restantes in plano.items():
                if restantes:
                    audio[chave] = restantes
                elif chave in audio:
                    del audio[chave]
            if campo and texto_traducao:
                restantes = plano.get(campo, existentes.get(campo, []))
                audio[campo] = [texto_traducao, *[v for v in restantes if v != texto_traducao]]
        if (letra.texto_ttml or "").strip():
            audio["LYRICS_TTML"] = letra.texto_ttml
        preservar_meta = not letra.texto.strip() and bool(audio.get("LYRICS"))
        if not preservar_meta:
            if letra.fonte:
                audio["LYRICS_SOURCE"] = letra.fonte
            if letra.idioma:
                audio["LYRICS_LANG"] = letra.idioma
            audio["LYRICS_BILINGUAL"] = "1" if letra.bilingue else "0"
        if letra.fonte and not preservar_meta:
            audio["COMMENT"] = _letra_comentario.merge_flac(
                audio.get("COMMENT"),
                _letra_comentario.build_line(
                    letra.fonte,
                    bilingual=letra.bilingue,
                    language=letra.idioma,
                    translation_kind=letra.tipo_traducao,
                    campo_traducao=campo_comentario,
                    ttml_embutido=bool((letra.texto_ttml or "").strip()),
                    ttml_arquivo=letra.ttml_gravado or letra.ttml_arquivo_gravado,
                ),
            )
        elif plano and campo_comentario is None and audio.get("COMMENT"):
            texto = "\n".join(str(v) for v in audio.get("COMMENT") or [])
            sem_campo = texto
            for chave in plano:
                sem_campo = _letra_comentario.remover_campo_da_linha(sem_campo, chave)
            if sem_campo != texto:
                audio["COMMENT"] = sem_campo

    def _aplicar_letra_id3(
        self, letra: LetraEmbutida, *, traducao_separada: bool = False, forcar: bool = False
    ) -> None:
        audio = self._id3
        assert audio is not None
        campo, texto_traducao = _campo_traducao_efetivo(letra, traducao_separada=traducao_separada)
        existentes, plano = self._plano_campo_sessao(
            letra, traducao_separada=traducao_separada, forcar=forcar
        )
        campo_comentario = self._campo_comentario(campo, existentes, plano)
        if letra.texto.strip():
            # Principal sincronizada aposenta também o UNSYNCEDLYRICS;
            # tradução em USLT/TXXX existente fica, salvo duplicata
            # exata no --force sem opt-in (alternativa preservada).
            principal_antigo = _principal_uslt(audio)
            outros_uslt: list[Any] = []
            for frame in list(audio.getall("USLT")):
                if frame.desc == "UNSYNCEDLYRICS" or frame is principal_antigo:
                    del audio[frame.HashKey]
                    continue
                desc = str(frame.desc or "").strip().upper()
                base = base_do_uslt(getattr(frame, "lang", ""))
                campo_frame = (
                    desc if eh_campo_traducao(desc) else (f"LYRICS-{base.upper()}" if base else None)
                )
                if (
                    campo_frame
                    and forcar
                    and not traducao_separada
                    and campo_eh_traducao_exata_da_principal(
                        letra.texto, campo_frame, str(frame.text or ""), letra.idioma or ""
                    )
                ):
                    del audio[frame.HashKey]
                    continue
                if campo and campo_frame == campo and str(frame.text or "") == texto_traducao:
                    outros_uslt.append(frame)  # USLT original fica; leitura deduplica
                    continue
                outros_uslt.append(frame)
            for frame in list(audio.getall("TXXX")):
                if not eh_campo_traducao(frame.desc):
                    continue
                chave = str(frame.desc).strip().upper()
                valores = [str(v) for v in frame.text]
                if campo and chave == campo:
                    del audio[frame.HashKey]
                    restantes = [v for v in valores if v != texto_traducao]
                    audio.add(
                        id3.TXXX(
                            encoding=3,
                            desc=campo,
                            text=[texto_traducao, *restantes],
                        )
                    )
                elif chave in plano:
                    restantes_txxx = [
                        v
                        for v in valores
                        if not campo_eh_traducao_exata_da_principal(letra.texto, chave, v, letra.idioma or "")
                    ]
                    if restantes_txxx != valores:
                        del audio[frame.HashKey]
                        if restantes_txxx:
                            audio.add(id3.TXXX(encoding=3, desc=chave, text=restantes_txxx))
            if (
                campo
                and texto_traducao
                and not any(
                    eh_campo_traducao(f.desc) and str(f.desc).strip().upper() == campo
                    for f in audio.getall("TXXX")
                )
            ):
                # Campo só da tradução em TXXX, sem segundo USLT p/
                # player nenhum trocar pela principal do Neutron.
                audio.add(id3.TXXX(encoding=3, desc=campo, text=texto_traducao))
            lang = uslt_lang(letra.idioma, letra.bilingue)
            desc = letra.fonte or ""
            if outros_uslt:
                # USLT preservado: principal se identifica por
                # LYRICS-MAIN[-n] livre (maior n = mais nova), sem
                # colidir/sobrescrever a tradução preservada.
                numero = max((_numero_lyrics_main(f.desc) or 0 for f in outros_uslt), default=0) + 1
                chaves_outros = {(str(f.desc or ""), str(getattr(f, "lang", ""))) for f in outros_uslt}
                while True:
                    base_desc = "LYRICS-MAIN" if numero == 1 else f"LYRICS-MAIN-{numero}"
                    livre = next(
                        (c for c in [(base_desc, lang), (base_desc, "xxx")] if c not in chaves_outros),
                        None,
                    )
                    if livre is not None:
                        desc, lang = livre
                        break
                    numero += 1
            audio.add(id3.USLT(encoding=3, lang=lang, desc=desc, text=letra.texto))
            for frame in outros_uslt:
                del audio[frame.HashKey]
                audio.add(frame)
        if (letra.texto_ttml or "").strip():
            audio.delall("TXXX:LYRICS_TTML")
            audio.add(id3.TXXX(encoding=3, desc="LYRICS_TTML", text=letra.texto_ttml))
        if letra.idioma:
            audio.delall("TXXX:LYRICS_LANG")
            audio.add(id3.TXXX(encoding=3, desc="LYRICS_LANG", text=letra.idioma))
        audio.delall("TXXX:LYRICS_BILINGUAL")
        audio.add(id3.TXXX(encoding=3, desc="LYRICS_BILINGUAL", text="1" if letra.bilingue else "0"))
        if letra.fonte:
            linha = _letra_comentario.build_line(
                letra.fonte,
                bilingual=letra.bilingue,
                language=letra.idioma,
                translation_kind=letra.tipo_traducao,
                campo_traducao=campo_comentario,
                ttml_embutido=bool((letra.texto_ttml or "").strip()),
                ttml_arquivo=letra.ttml_gravado or letra.ttml_arquivo_gravado,
            )
            comm = next(
                (f for f in audio.getall("COMM") if any(str(t).strip() for t in (f.text or []))),
                None,
            )
            if comm is not None:
                atual = next((str(t) for t in comm.text if str(t).strip()), "")
                comm.text = [_letra_comentario.merge_mp3(atual, linha)]
            else:
                audio.add(id3.COMM(encoding=3, lang="eng", desc="", text=[linha]))
        elif plano and campo_comentario is None:
            comm = next(
                (f for f in audio.getall("COMM") if any(str(t).strip() for t in (f.text or []))),
                None,
            )
            if comm is not None:
                atual = next((str(t) for t in comm.text if str(t).strip()), "")
                sem_campo = atual
                for chave in plano:
                    sem_campo = _letra_comentario.remover_campo_da_linha(sem_campo, chave)
                if sem_campo != atual:
                    comm.text = [sem_campo]

    def _aplicar_letra_m4a(
        self, letra: LetraEmbutida, *, traducao_separada: bool = False, forcar: bool = False
    ) -> None:
        audio = self._audio

        def _freeform(chave: str, valor: Any) -> None:
            valores = valor if isinstance(valor, list) else [valor]
            audio[f"{_M4A_FREEFORM_PREFIXO}{chave}"] = [MP4FreeForm(str(v).encode("utf-8")) for v in valores]

        campo, texto_traducao = _campo_traducao_efetivo(letra, traducao_separada=traducao_separada)
        existentes, plano = self._plano_campo_sessao(
            letra, traducao_separada=traducao_separada, forcar=forcar
        )
        campo_comentario = self._campo_comentario(campo, existentes, plano)
        if letra.texto.strip():
            audio["©lyr"] = [letra.texto]
            for atomo in list((audio.tags or {}).keys()):
                if atomo.startswith("----:") and atomo.rsplit(":", 1)[-1].upper() == "UNSYNCEDLYRICS":
                    del audio[atomo]
            # Campo existente fica; --force sem opt-in só tira a
            # duplicata exata (qualquer namespace freeform).
            for chave, restantes in plano.items():
                _filtrar_campo_m4a(audio, chave, list(restantes))
            if campo and texto_traducao:
                restantes = plano.get(campo, existentes.get(campo, []))
                _filtrar_campo_m4a(
                    audio, campo, [texto_traducao, *[v for v in restantes if v != texto_traducao]]
                )
        if (letra.texto_ttml or "").strip():
            _freeform("LYRICS_TTML", letra.texto_ttml)
        if letra.fonte:
            _freeform("LYRICS_SOURCE", letra.fonte)
        if letra.idioma:
            _freeform("LYRICS_LANG", letra.idioma)
        _freeform("LYRICS_BILINGUAL", "1" if letra.bilingue else "0")
        if letra.fonte:
            audio["©cmt"] = [
                _letra_comentario.merge_flac(
                    audio.get("©cmt"),
                    _letra_comentario.build_line(
                        letra.fonte,
                        bilingual=letra.bilingue,
                        language=letra.idioma,
                        translation_kind=letra.tipo_traducao,
                        campo_traducao=campo_comentario,
                        ttml_embutido=bool((letra.texto_ttml or "").strip()),
                        ttml_arquivo=letra.ttml_gravado or letra.ttml_arquivo_gravado,
                    ),
                )
            ]
        elif plano and campo_comentario is None and audio.get("©cmt"):
            texto = "\n".join(str(v) for v in audio.get("©cmt") or [])
            sem_campo = texto
            for chave in plano:
                sem_campo = _letra_comentario.remover_campo_da_linha(sem_campo, chave)
            if sem_campo != texto:
                audio["©cmt"] = [sem_campo]


def ler_arquivo(
    caminho: str | os.PathLike[str],
    vocabulario: VocabularioServico | None = None,
) -> LeituraArquivo:
    """Um parse só: tags + qualidade real + duração + capa de ``caminho``."""
    return SessaoArquivo(caminho, vocabulario).leitura()


def gravar_tags_e_letra(
    caminho: str | os.PathLike[str],
    tags: Mapping[str, str | Sequence[str]] | None = None,
    *,
    capa: bytes | None = None,
    letra: LetraEmbutida | Mapping[str, Any] | str | None = None,
    opcoes: OpcoesTags | None = None,
    vocabulario: VocabularioServico | None = None,
) -> None:
    """Tags + letra + capa num parse e num save só (ver :class:`SessaoArquivo`)."""
    SessaoArquivo(caminho, vocabulario).gravar(
        tags, capa=capa, letra=letra, opcoes=opcoes, vocabulario=vocabulario
    )
