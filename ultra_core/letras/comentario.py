"""Linha "Letra: <origem> (...)" do COMMENT: de onde veio a letra gravada.

O motor de letras grava a letra num campo próprio (``LYRICS_SOURCE`` no FLAC, a
descrição do frame USLT no MP3, ``[by:...]`` no .lrc) e, além disso, deixa esta
linha no comentário do arquivo, para que quem abrir as tags veja a origem junto
com o Trk ID e a capa. Exemplos:

    Letra: Qobuz (sincronizada, bilíngue EN+PT)
    Letra: BiniLyrics (sincronizada, EN)
    Letra: LrcRed (sincronizada, bilíngue EN+PT, tradução automática)

No FLAC o COMMENT tem uma linha por item. No MP3 também é uma linha por item
(arquivos novos); os MP3 gravados antes dessa mudança têm uma linha única
separada por " | ", e continuam sendo lidos e preservados nesse formato. Por
isso o texto da linha nunca contém " | " nem quebra de linha.

A linha mora no slot 07.1 do registro único do COMMENT
(``ultra_core.comentario``): trocar a letra troca o slot no lugar, sem
descer para o fim absoluto nem passar da nota do usuário (categoria 08).

Este módulo não importa nada pesado (nem mutagen) de propósito: é usado pelo
motor de letras, pelo leitor de letras do `lyrics` e pelo gravador de tags
(`metadata`), que precisam preservar a linha quando reescrevem o COMMENT.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ultra_core.comentario import analisar_comentario, linhas_mescladas_comentario, mesclar_comentario

PREFIX = "Letra:"
_SEPARATOR = " | "  # formato antigo do MP3: tudo numa linha só
_SPLIT_RE = re.compile(r"\r?\n| \| ")
_SOURCE_RE = re.compile(r"Letra:\s*([^(|\n]+?)\s*(?:\(|\||$)")


def build_line(
    source: object,
    *,
    bilingual: bool = False,
    language: object = None,
    translation_kind: object = None,
    automatica: bool = False,
) -> str:
    """'Letra: Qobuz (sincronizada, bilíngue EN+PT)'.

    Tradução automática (``translation_kind="automatica"`` ou
    ``automatica=True``) é nomeada como tal, para ninguém confundir com
    tradução humana da fonte: 'Letra: LrcRed (sincronizada, bilíngue
    EN+PT, tradução automática)'. Sem ela, o formato é o de sempre.
    """
    idioma = str(language or "").strip()
    if idioma.lower() == "unknown":
        idioma = ""
    detalhes = ["sincronizada"]
    if bilingual:
        detalhes.append(f"bilíngue {idioma.upper()}" if idioma else "bilíngue")
    elif idioma:
        detalhes.append(idioma.upper())
    tipo = str(translation_kind or "").strip().lower()
    if automatica or tipo in {"automatica", "automática", "automatic"}:
        detalhes.append("tradução automática")
    return f"{PREFIX} {str(source).strip()} ({', '.join(detalhes)})"


def source_from_comment(
    text: str | Iterable[object] | None,
) -> str | None:
    """Origem escrita numa linha/comentário 'Letra: X (...)'; None se não houver."""
    if not text:
        return None
    if not isinstance(text, str):
        text = "\n".join(str(part) for part in text)
    match = _SOURCE_RE.search(text)
    return match.group(1).strip() if match else None


def extract_flac_lines(
    values: str | Iterable[object] | None,
) -> list[str]:
    """Linhas de origem da letra de um COMMENT Vorbis (str ou lista de str)."""
    linhas: list[str] = []
    for linha in analisar_comentario(values):
        if linha.slot == "letra" and linha.texto not in linhas:
            linhas.append(linha.texto)
    return linhas


def split_segments(text: str | Iterable[object] | None) -> list[str]:
    """Trechos de um COMM ID3, no formato novo (uma linha por item) ou no antigo
    (linha única separada por ' | '). Devolve os trechos sem espaços nas pontas e
    sem os vazios."""
    if not text:
        return []
    if not isinstance(text, str):
        text = "\n".join(str(part) for part in text)
    return [part.strip() for part in _SPLIT_RE.split(text) if part.strip()]


def separator_of(text: str | None) -> str:
    """Separador a usar ao reescrever um COMM existente.

    Mantém o formato que o arquivo já tem: quebra de linha no formato novo,
    ' | ' no antigo (e em comentários de outros programas, de uma linha só).
    """
    return "\n" if text and "\n" in text else _SEPARATOR


def extract_mp3_segments(
    text: str | Iterable[object] | None,
) -> list[str]:
    """Trechos de origem da letra de um COMM ID3 (formato novo ou antigo)."""
    return extract_flac_lines(text)


def merge_flac(
    values: str | Iterable[object] | None,
    line: str,
) -> str:
    """COMMENT Vorbis com a linha de letra trocada no slot 07.1.

    As demais linhas ficam nos endereços delas (ordem canônica do
    registro) e a nota do usuário continua na categoria 08, depois da
    letra -- nunca mais a letra anexada no fim absoluto.
    """
    return mesclar_comentario(values, {"letra": line})


def merge_mp3(text: str | Iterable[object] | None, line: str) -> str:
    """COMM ID3 com o trecho de letra trocado no slot 07.1.

    Preserva o formato do comentário: uma linha por item (novo) ou
    ' | ' (antigo), com as partes na ordem canônica e a nota em 08.
    Com nota do usuário sai uma linha por item mesmo no formato
    antigo: ``Letra: X | minha nota`` seria relido como valor da letra
    e a nota sumiria na troca seguinte (devin-ai).
    """
    texto = text if isinstance(text, str) else "\n".join(str(part) for part in text or [])
    linhas = linhas_mescladas_comentario(texto, {"letra": line})
    tem_nota = any(not linha.tecnica for linha in analisar_comentario(linhas))
    separador = "\n" if tem_nota else separator_of(texto)
    return separador.join(linhas)
