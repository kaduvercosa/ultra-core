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

- Chave com valor vazio (``""``/``[]``) remove aquela chave; chave ausente
  é preservada. São coisas diferentes de propósito.
- ``TRACKNUMBER``/``TRACKTOTAL`` (e ``DISCNUMBER``/``DISCTOTAL``) são um
  par: gravar um lado só preserva o outro lado já existente no arquivo.
- ``YEAR`` sem ``DATE`` vira TDRC/©day com o ano (e volta como ``DATE``);
  com ``DATE`` presente, ``YEAR`` é ignorado no MP3/M4A (a data completa
  já diz o ano). No FLAC os dois campos coexistem.
- ``LYRICS`` no MP3 substitui todos os frames USLT (o motor de letras
  grava a origem na descrição; manter o antigo duplicaria a letra), salvo
  o de descrição ``UNSYNCEDLYRICS``, que só sai se ``UNSYNCEDLYRICS``
  estiver no dicionário.
- Link derivado do COMMENT: se o COMMENT não estiver no dicionário, as
  tags de link são sincronizadas a partir do COMMENT já existente no
  arquivo; campo de link entregue explicitamente no dicionário vence a
  derivação.
- COMMENT entregue sai na ordem canônica do registro único
  (``ultra_core.comentario``: categorias 01--08, duplicata do mesmo
  serviço fica com a primeira ocorrência, excedente de outro serviço
  no mesmo slot -- biblioteca mista -- é preservado na 08 e continua
  alimentando a tag de link derivada dele, nota do usuário em 08,
  texto legado preservado). Quem chama monta/mescla com
  ``montar_comentario``/``mesclar_comentario``; aqui só se ordena o que
  foi entregue -- COMMENT ausente do dicionário continua preservado, e
  COMMENT vazio continua significando remover a chave.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import mutagen.id3 as id3
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3NoHeaderError
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm

from ultra_core.comentario import ordenar_comentario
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
    itens: Any = (audio.tags or {}).items()
    for chave, valores in itens:
        resultado[chave.upper()] = [str(v) for v in valores]
    return resultado


def _gravar_flac(
    caminho: str,
    novas: dict[str, list[str]],
    capa: bytes | None,
    opcoes: OpcoesTags,
    vocabulario: VocabularioServico | None,
    explicitas: set[str],
) -> None:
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
    audio.save()


def _comentario_fonte(
    novas: dict[str, list[str]], existentes: dict[str, list[str]]
) -> list[str]:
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


def _ler_id3(audio: id3.ID3, vocabulario: VocabularioServico | None) -> dict[str, list[str]]:
    resultado: dict[str, list[str]] = {}
    descricoes_link = {descricao: campo for _, campo, descricao in vocabulario.links} if vocabulario else {}
    for frame in audio.values():
        fid = frame.FrameID
        if fid == "APIC":
            continue
        if fid == "TXXX":
            chave = _MB_TXXX_INVERSO.get(frame.desc, frame.desc.upper())
            resultado[chave] = [str(v) for v in frame.text]
        elif fid == "WXXX":
            chave = descricoes_link.get(frame.desc, frame.desc.upper())
            resultado[chave] = [str(frame.url)]
        elif fid == "USLT":
            chave = "UNSYNCEDLYRICS" if frame.desc == "UNSYNCEDLYRICS" else "LYRICS"
            resultado[chave] = [str(frame.text)]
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
        for frame in list(audio.getall("USLT")):
            if frame.desc != "UNSYNCEDLYRICS":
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


def _gravar_id3(
    caminho: str,
    novas: dict[str, list[str]],
    capa: bytes | None,
    opcoes: OpcoesTags,
    vocabulario: VocabularioServico | None,
    explicitas: set[str],
) -> None:
    audio = _abrir_id3(caminho)
    existentes = _ler_id3(audio, vocabulario)
    if not opcoes.preservar_desconhecidas:
        for hashkey in list(audio.keys()):
            del audio[hashkey]
        existentes = {}
    _fundir_pares(novas, existentes)
    # YEAR só vira TDRC quando não há DATE (novo ou preservado).
    if novas.get("YEAR") and not (
        novas.get("DATE") or ("DATE" not in novas and existentes.get("DATE"))
    ):
        novas.setdefault("DATE", novas["YEAR"])
    for chave in opcoes.remover_chaves:
        if chave not in explicitas:
            _remover_chave_id3(audio, chave, vocabulario)
    for chave, valores in novas.items():
        if chave in ("TRACKNUMBER", "TRACKTOTAL", "DISCNUMBER", "DISCTOTAL", "YEAR"):
            continue  # pares e YEAR tratados à parte
        _remover_chave_id3(audio, chave, vocabulario)
        if not valores:
            continue
        if chave in _ID3_TEXTO:
            frame_cls = _ID3_TEXTO[chave]
            audio[frame_cls.__name__] = frame_cls(encoding=3, text=valores)
        elif chave == "COMMENT":
            audio.add(id3.COMM(encoding=3, lang="eng", desc="", text=valores))
        elif chave == "LYRICS":
            audio.add(id3.USLT(encoding=3, lang=opcoes.idioma_uslt, desc="", text=valores[0]))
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
    tem_multi = any(len(v) > 1 for v in novas.values())
    versao = opcoes.id3_v2_version or (4 if tem_multi else 3)
    audio.save(caminho, v2_version=versao)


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
            resultado[chave] = [bytes(v).decode("utf-8", "replace") for v in valores]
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
) -> None:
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
    if novas.get("YEAR") and not (
        novas.get("DATE") or ("DATE" not in novas and existentes.get("DATE"))
    ):
        novas.setdefault("DATE", novas["YEAR"])
    for chave in opcoes.remover_chaves:
        if chave not in explicitas:
            audio.pop(_atomo_m4a(chave), None)
    for chave, valores in novas.items():
        if chave in ("TRACKNUMBER", "TRACKTOTAL", "DISCNUMBER", "DISCTOTAL", "YEAR"):
            continue
        atomo = _atomo_m4a(chave)
        audio.pop(atomo, None)
        if not valores:
            continue
        if atomo == "tmpo":
            audio[atomo] = [_inteiro(valores[0])]
        elif atomo == "rtng":
            audio[atomo] = [_inteiro(valores[0], 1) or 1]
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


def gravar_tags(
    caminho: str | os.PathLike[str],
    tags: Mapping[str, str | Sequence[str]],
    capa: bytes | None = None,
    opcoes: OpcoesTags | None = None,
    vocabulario: VocabularioServico | None = None,
) -> None:
    """Grava ``tags`` (estilo Vorbis) no arquivo FLAC/MP3/M4A de ``caminho``.

    Preserva tags existentes fora do dicionário, salvo
    ``opcoes.preservar_desconhecidas=False`` (limpeza total). ``capa`` são
    os bytes da imagem (JPEG/PNG); ``None`` mantém a capa existente (ou a
    apaga, na limpeza total). Levanta ``ValueError`` para extensão sem
    suporte e propaga erros do mutagen -- quem chama decide.
    """
    opcoes = opcoes or OpcoesTags()
    novas = normalizar_tags(tags, opcoes)
    if novas.get("COMMENT"):
        valores_comentario = novas["COMMENT"]
        ordenado = ordenar_comentario(
            valores_comentario[0] if len(valores_comentario) == 1 else valores_comentario
        )
        novas["COMMENT"] = [ordenado] if ordenado else []
    explicitas = set(novas)
    # remover_chaves não ressuscita par número/total nem vence o dicionário.
    for chave in opcoes.remover_chaves:
        if chave not in explicitas:
            novas.setdefault(chave, [])
    destino = str(caminho)
    formato = _formato(destino)
    if formato == "flac":
        _gravar_flac(destino, novas, capa, opcoes, vocabulario, explicitas)
    elif formato == "mp3":
        _gravar_id3(destino, novas, capa, opcoes, vocabulario, explicitas)
    else:
        _gravar_m4a(destino, novas, capa, opcoes, vocabulario, explicitas)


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
        return _ler_flac(FLAC(origem))
    if formato == "mp3":
        try:
            audio = id3.ID3(origem)
        except ID3NoHeaderError:
            return {}
        return _ler_id3(audio, vocabulario)
    return _ler_m4a(MP4(origem))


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
