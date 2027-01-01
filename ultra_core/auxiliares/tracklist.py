"""``<Álbum> - Tracklist.txt`` (Digital Booklet) compartilhado.

Extraído do ``_generate_tracklist``/``_append_lyrics_to_booklet`` do
downloader do qobuz-dl-ultra: mesmo arquivo, mesmo texto, nos dois
programas. Quem chama monta o dict neutro do álbum a partir do modelo do
serviço (o que a plataforma não tem entra com o mesmo texto de ausência
que o qobuz já usava: "Unknown Artist", "Independent"...); aqui só mora
a geração. Desligar é decisão de quem chama (``no_credits``).
"""

from __future__ import annotations

import os
import re
import textwrap
import unicodedata
from collections.abc import Callable, Iterable
from typing import Any

from ultra_core.auxiliares.arquivos import anexar_texto, atomic_writer
from ultra_core.biblioteca.nomes import sanitizar_componente
from ultra_core.explicito import (
    MARCADOR_EXPLICITO,
    eh_explicito,
    tem_marcador_explicito,
    titulo_com_marcador_explicito,
    titulo_sem_marcador_explicito,
)
from ultra_core.plataforma import truncar_componente_bytes

Sanitizar = Callable[[str], str]


def _titulo_com_e(titulo: Any, dados: dict[str, Any]) -> str:
    """Título do Tracklist com ``🅴`` único e sempre no fim.

    A saída é sempre o símbolo ``🅴``, nunca ``[E]`` (decisão do
    dono: player que não aceita, ignora); ``[E]`` só entra como
    marcador legado de entrada, para dedup/mover/remover.
    ``explicito`` passa pelo parsing robusto (``"false"``/``"0"``
    não ganha ``🅴`` e tira o marcador de qualquer posição do
    título); sem ``explicito`` informado, o marcador do próprio
    título (qualquer posição) manda e move para o fim.
    """
    texto = str(titulo or "")
    informado = dados.get("explicito")
    explicito = eh_explicito(informado) if informado is not None else tem_marcador_explicito(texto)
    base = titulo_sem_marcador_explicito(texto)
    return f"{base} {MARCADOR_EXPLICITO}" if explicito and base else base


def caminho_tracklist(dirn: str, titulo_album: str, sanitizar: Sanitizar = sanitizar_componente) -> str:
    """``<pasta>/<Álbum> - Tracklist.txt`` (título sanitizado p/ nome de arquivo).

    Marcador no título do álbum sai de qualquer posição e volta um
    🅴 só no fim do título (antes do ``- Tracklist``); o nome do
    arquivo nunca sai com ``[E]`` legado.
    """
    titulo = titulo_com_marcador_explicito(titulo_album)
    nome_titulo = sanitizar(titulo)
    sufixo = " - Tracklist.txt"
    # Teto de 255 bytes do componente: trocar [E] por 🅴 não pode
    # estourar o nome; trunca o título preservando o marcador.
    orcamento = 255 - len(sufixo.encode("utf-8"))
    if len(nome_titulo.encode("utf-8")) > orcamento:
        if nome_titulo.endswith(f" {MARCADOR_EXPLICITO}"):
            base = nome_titulo[: -len(MARCADOR_EXPLICITO) - 1]
            reserva = len(f" {MARCADOR_EXPLICITO}".encode())
            nome_titulo = f"{truncar_componente_bytes(base, orcamento - reserva)} {MARCADOR_EXPLICITO}"
        else:
            nome_titulo = truncar_componente_bytes(nome_titulo, orcamento)
    return os.path.join(dirn, f"{nome_titulo}{sufixo}")


def _caminho_tracklist_existente(
    dirn: str, titulo_album: str, sanitizar: Sanitizar = sanitizar_componente
) -> str | None:
    """Tracklist já gravado: canônico primeiro, legado reconhecido.

    Arquivo antigo com ``[E]``/🅴 no meio do título (nome de antes
    da regra) continua sendo o Tracklist do álbum: gerar não cria
    outro por cima e anexar letras usa o que existe, preservando
    o conteúdo. Arquivo novo sempre nasce no nome canônico.
    """
    canonico = caminho_tracklist(dirn, titulo_album, sanitizar)
    if os.path.isfile(canonico):
        return canonico
    legado = os.path.join(dirn, f"{sanitizar(str(titulo_album or ''))} - Tracklist.txt")
    if legado != canonico and os.path.isfile(legado):
        return legado
    return None


def _rotulo_faixa(numero: Any, disco: Any, total_discos: int) -> str:
    """``"03"`` ou, em álbum com vários discos, ``"01.03"`` (disco.faixa)."""
    try:
        faixa = int(numero)
    except (TypeError, ValueError):
        faixa = 0
    rotulo = f"{faixa:02d}"
    if total_discos > 1:
        try:
            disco_n = int(disco)
        except (TypeError, ValueError):
            disco_n = 1
        rotulo = f"{disco_n:02d}.{rotulo}"
    return rotulo


def gerar_tracklist(
    dirn: str,
    album: dict[str, Any],
    *,
    sanitizar: Sanitizar = sanitizar_componente,
) -> str | None:
    """Grava o Tracklist.txt do álbum; devolve o caminho, ou None se já existia.

    ``album`` (dict neutro): ``titulo``, ``artista``, ``compositor``
    (``"N/A"``/vazio omite a linha), ``rotulo``, ``genero``,
    ``data_lancamento``, ``qualidade`` (texto pronto, ex.:
    ``"FLAC (24-Bit / 96 kHz)"``), ``explicito``, ``total_discos``,
    ``descricao`` e ``faixas`` -- cada faixa: ``numero``, ``disco``,
    ``titulo``, ``explicito``, ``duracao`` (s), ``creditos`` (linhas de
    créditos; vazio cai p/ ``artista`` da faixa).
    """
    titulo = str(album.get("titulo") or "")
    if _caminho_tracklist_existente(dirn, titulo, sanitizar) is not None:
        return None
    tracklist_path = caminho_tracklist(dirn, titulo, sanitizar)

    artista = album.get("artista") or "Unknown Artist"
    compositor = album.get("compositor") or "N/A"
    rotulo = album.get("rotulo") or "Independent"
    genero = album.get("genero") or "Unknown Genre"
    data = album.get("data_lancamento") or "Unknown Date"
    faixas = list(album.get("faixas") or [])
    total_discos = max(
        int(album.get("total_discos") or 1),
        max((int(f.get("disco") or 1) for f in faixas), default=1),
    )

    with atomic_writer(tracklist_path, "w") as f:
        f.write("=" * 70 + "\n")
        f.write(f"ÁLBUM : {_titulo_com_e(titulo, album)}\n")
        if compositor != "N/A":
            f.write(f"COMPOSITOR : {compositor}\n")
        f.write(f"MAIN ART. : {artista}\n")
        f.write(f"RÓTULO : {rotulo}\n")
        f.write(f"GÊNERO : {genero}\n")
        f.write(f"DATA DE LANÇAMENTO : {data}\n")
        f.write(f"QUALIDADE : {album.get('qualidade') or ''}\n")
        f.write("=" * 70 + "\n\n")

        current_disc = None
        for faixa in faixas:
            disc_num = int(faixa.get("disco") or 1)
            if total_discos > 1 and disc_num != current_disc:
                if current_disc is not None:
                    f.write("\n")
                f.write(f"--- DISC {disc_num} ---\n\n")
                current_disc = disc_num

            t_num = _rotulo_faixa(faixa.get("numero"), disc_num, total_discos)
            t_title = _titulo_com_e(faixa.get("titulo") or "Unknown Title", faixa)
            duration = int(faixa.get("duracao") or 0)
            mins, secs = divmod(duration, 60)
            dur_str = f"[{mins:02}:{secs:02}]"
            f.write(f"{f'[{t_num}] {t_title}':<60} {dur_str}\n")

            creditos = [str(c).strip() for c in faixa.get("creditos") or [] if str(c).strip()]
            if creditos:
                for line in creditos:
                    f.write(f"  * {line}\n")
            else:
                f.write(f"  {faixa.get('artista') or artista}\n")
            f.write("\n")

        description = album.get("descricao")
        if description:
            f.write("\n" + "=" * 70 + "\nÁLBUM REVIEW / NOTES\n" + "=" * 70 + "\n\n")
            clean_desc = re.sub(r"<[^<]+>", "", re.sub(r"<br\s*/?>", "\n", str(description)))
            for p in clean_desc.split("\n"):
                if p.strip():
                    f.write(textwrap.fill(p.strip(), width=70) + "\n\n")
    return tracklist_path


def anexar_letras(
    dirn: str,
    titulo_album: str,
    *,
    sanitizar: Sanitizar = sanitizar_componente,
    extensoes: Iterable[str] = (".flac", ".mp3"),
) -> bool:
    """Anexa as letras (.lrc/.txt ao lado dos áudios) ao Tracklist.txt.

    Devolve True se anexou algo. Sem Tracklist ou sem letra, não mexe.
    """
    tracklist_path = _caminho_tracklist_existente(dirn, titulo_album, sanitizar)
    if tracklist_path is None:
        return False
    exts = tuple(extensoes)
    audio_files = []
    # Índice do que o walk já viu: conferir a letra ao lado de cada
    # áudio vira consulta ao índice, sem dois ``exists`` (stat) por
    # faixa. Caminho exato manda (disco sensível a caixa pode ter
    # ``Intro.lrc`` e ``intro.lrc`` distintos); o índice normalizado
    # (NFC + casefold) só aponta possível correspondência quando o
    # exato falta -- aí abre pelo nome solicitado e o próprio
    # sistema de arquivos decide (Windows/macOS resolvem a variante
    # de caixa, Linux recusa e a letra é tratada como ausente).
    exatos: set[str] = set()
    normalizados: dict[str, str] = {}

    def _chave(caminho: str) -> str:
        return unicodedata.normalize("NFC", caminho).replace("\\", "/").casefold()

    for root, _, files in os.walk(dirn):
        for nome in files:
            caminho = os.path.join(root, nome)
            exatos.add(caminho)
            normalizados.setdefault(_chave(caminho), caminho)
            if nome.lower().endswith(exts):
                audio_files.append(caminho)
    audio_files.sort()

    def _ler_letra(solicitado: str) -> str | None:
        if solicitado in exatos:
            with open(solicitado, encoding="utf-8") as f:
                return f.read()
        if _chave(solicitado) in normalizados:
            try:
                with open(solicitado, encoding="utf-8") as f:
                    return f.read()
            except OSError:
                return None
        return None

    lyrics_to_append = []
    for audio_path in audio_files:
        base_path = os.path.splitext(audio_path)[0]
        lrc_path, txt_path = f"{base_path}.lrc", f"{base_path}.txt"
        base_name = os.path.basename(base_path)
        lyrics_text = ""
        raw_lyrics = _ler_letra(lrc_path)
        if raw_lyrics is not None:
            clean_lyrics = re.sub(r"\[[a-zA-Z]+:.*?\]\n?|\[\d{2,}:\d{2}\.\d{2,3}\]", "", raw_lyrics)
            clean_lines = [
                line.strip()
                for line in clean_lyrics.splitlines()
                if line.strip() or (lyrics_text and lyrics_text[-1] != "")
            ]
            lyrics_text = "\n".join(clean_lines).strip()
        elif "Tracklist" not in txt_path:
            texto_txt = _ler_letra(txt_path)
            if texto_txt is not None:
                lyrics_text = texto_txt.strip()
        if lyrics_text:
            lyrics_to_append.append(f"--- {base_name} ---\n\n{lyrics_text}\n\n")

    if not lyrics_to_append:
        return False
    anexar_texto(
        tracklist_path,
        "\n" + "=" * 70 + "\nALBUM LYRICS\n" + "=" * 70 + "\n\n" + "".join(lyrics_to_append),
    )
    return True
