"""Adaptadores de provedores sincronizados inspirados nos providers do BitChord.

O módulo não persiste dados: transforma TTML, LRC e JSON temporizado em
``LyricsCandidate`` por meio de uma factory injetada pelo lyrics_engine.
Conteúdo sem timestamps nunca é aceito. TTML usa o parser local, que preserva
traduções vinculadas a cada linha.
"""

from __future__ import annotations

import base64
import html
import json
import logging
import re
from urllib.parse import quote

from ultra_core import __version__
from ultra_core.http_resiliente import request_sync
from ultra_core.letras import binilyrics
from ultra_core.letras.ttml import (
    LetraEstruturada,
    LinhaLetra,
    PalavraLetra,
    letra_de_lrcs,
    letra_de_ttml,
    remover_sincronizacao_palavra_lrc,
    sem_sincronizacao_palavra,
    texto_lrc_sincronizado_valido,
)

logger = logging.getLogger(__name__)

USER_AGENT = f"ultra-core/{__version__} (https://github.com/kaduvercosa/ultra-core)"
_LRC_STAMP = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
_LRC_WORD_STAMP = re.compile(r"<(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?>")
_ISRC = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}\d{7}$", re.I)


class ExtraLyricsProviders:
    """Implementações dos provedores extras; dependências são injetadas."""

    def __init__(
        self,
        session,
        settings,
        candidate_factory,
        bilingual_builder,
        user_agent=None,
    ):
        self.session = session
        self.settings = settings
        self.candidate_factory = candidate_factory
        self.bilingual_builder = bilingual_builder
        # Quem chama pode se identificar com o próprio nome/versão (ex.:
        # tidal-dl-ultra); o padrão continua sendo o do qobuz-dl-ultra.
        self.user_agent = user_agent or USER_AGENT

    @property
    def headers(self):
        return {"User-Agent": self.user_agent}

    @staticmethod
    def _duration(query):
        try:
            value = round(float(query.duration))
            return value if value > 0 else None
        except (TypeError, ValueError):
            return None

    def _get(self, url, *, params=None, timeout=8):
        return request_sync(
            self.session,
            "GET",
            url,
            params=params,
            headers=self.headers,
            timeout=timeout,
        )

    def _json(self, response):
        if response is None or response.status_code != 200:
            return None
        try:
            return response.json()
        except (ValueError, TypeError, json.JSONDecodeError):
            return None

    def _candidata(self, text, source, **kwargs):
        """Factory da candidata; factory antiga sem `estruturada` continua servindo."""
        try:
            return self.candidate_factory(text, source, True, **kwargs)
        except TypeError:
            kwargs.pop("estruturada", None)
            return self.candidate_factory(text, source, True, **kwargs)

    @property
    def _word_sync(self):
        return bool(getattr(self.settings, "lyrics_word_sync", False))

    @staticmethod
    def _consulta(query):
        return {
            "isrc": getattr(query, "isrc", ""),
            "upc": getattr(query, "upc", ""),
            "duration": getattr(query, "duration", None),
            "track": getattr(query, "track", ""),
            "artist": getattr(query, "artist", ""),
            "album": getattr(query, "album", ""),
        }

    def _identidade_forte(self, identidade, query):
        return binilyrics.identidade_forte(identidade or {}, self._consulta(query))

    def _lrc_candidate(self, text, source, query, language="unknown", estruturada=None, identidade=None):
        text = self._clean_lrc(text)
        # Só sincronizada de verdade (timestamp com verso): plana,
        # timestamp vazio e só pausa nunca viram candidata.
        if not texto_lrc_sincronizado_valido(text):
            return None
        if identidade and not self._identidade_ok(identidade, query):
            return None
        # Duração divergente só recusa sem identidade forte
        # (ISRC exato, ou título+artista+álbum conferindo).
        if not self._fits_duration(text, query.duration) and not self._identidade_forte(identidade, query):
            return None
        if not self._word_sync:
            # Word-by-word só com lyrics_word_sync=true: texto e
            # estruturada viram linha, timestamp da linha fica.
            text = remover_sincronizacao_palavra_lrc(text)
            if estruturada is not None:
                estruturada = sem_sincronizacao_palavra(estruturada)
        if estruturada is None:
            estruturada = letra_de_lrcs(text, idioma_original=language)
        return self._candidata(text, source, language=language, estruturada=estruturada, **(identidade or {}))

    @staticmethod
    def _clean_lrc(text):
        text = html.unescape(str(text or "")).replace("\r", "")
        return "\n".join(line.strip() for line in text.splitlines() if line.strip())

    @staticmethod
    def _fits_duration(text, duration):
        try:
            seconds = float(duration)
        except (TypeError, ValueError):
            return True
        if seconds <= 0:
            return True
        stamps = []
        for match in list(_LRC_STAMP.finditer(text or "")) + list(_LRC_WORD_STAMP.finditer(text or "")):
            minute, sec, fraction = match.groups()
            # LRC's 1–2 digits mean centiseconds, 3 digits mean milliseconds.
            fraction = fraction or "0"
            millis = int(fraction.ljust(3, "0")[:3])
            stamps.append(int(minute) * 60 + int(sec) + millis / 1000)
        return not stamps or max(stamps) <= seconds + 5

    def _ttml_candidate(self, text, source, query, identidade=None):
        try:
            doc = binilyrics.parse_ttml(text)
        except (ValueError, TypeError):
            return None
        if doc.timing == "plain":
            return None
        if identidade and not self._identidade_ok(identidade, query):
            return None
        # Duração incompatível rejeita aqui, antes do retorno
        # antecipado: a alternativa da mesma fonte (QQ depois do
        # Apple, busca depois do ISRC) ainda é tentada. Mesma folga
        # de 5 s da barreira da cascata, versos e palavras.
        # Identidade forte vence a divergência (LrcRed 2:28 p/
        # arquivo de 2:12 da mesma gravação); sem ela, recusa.
        forte = self._identidade_forte(identidade, query)
        try:
            limite_ms = (float(query.duration) + 5) * 1000
        except (TypeError, ValueError):
            limite_ms = None
        if (
            not forte
            and limite_ms is not None
            and float(query.duration) > 0
            and any(
                tempo > limite_ms
                for linha in doc.lines
                for tempo in (
                    linha.begin or 0,
                    linha.end or 0,
                    *(span.begin or 0 for span in linha.spans),
                    *(span.end or 0 for span in linha.spans),
                )
            )
        ):
            return None
        use_words = doc.timing == "word" and self._word_sync
        original = binilyrics.to_word_lrc(doc) if use_words else binilyrics.to_line_lrc(doc)
        if not original:
            return None
        # Ausente = pt-BR padrão; "" explícito = sem tradução (nem
        # reserva fora do alvo). Humana fora do alvo entra como
        # reserva quando não há PT; automática PT só promove com
        # opt-in (sem ele, humana fora do alvo vence no documento).
        target = getattr(self.settings, "lyrics_translation_lang", "pt-BR")
        target = "pt-BR" if target is None else str(target).strip()
        trans_lang = binilyrics.pick_translation_lang(
            doc,
            target,
            automatica_optin=bool(getattr(self.settings, "lyrics_auto_translation", False)),
        )
        bilingual = False
        if trans_lang:
            translation = binilyrics.translation_lrc(doc, trans_lang)
            if translation:
                original = self.bilingual_builder(original, translation)
                bilingual = True
        language = str(doc.language or "unknown").lower()
        if bilingual:
            language = f"{language}+{trans_lang.lower()}"
        # TTML marcado como automático é nomeado como tal (COMMENT e rank);
        # o resto é tradução da fonte, humana.
        automatica = bool(bilingual and trans_lang and binilyrics.translation_is_automatic(doc, trans_lang))
        if not texto_lrc_sincronizado_valido(original):
            return None
        estruturada = letra_de_ttml(
            doc,
            # "zxx" = nenhuma tradução escolhida: sem ele, tradução
            # única do documento entraria na estruturada mesmo com a
            # candidata monolíngue (alvo vazio/original no alvo).
            idioma_traducao=trans_lang if bilingual else "zxx",
            tipo_traducao="automatica" if automatica else "humana" if bilingual else "",
        )
        if estruturada is None or not estruturada.sincronizada:
            return None
        if not self._word_sync:
            estruturada = sem_sincronizacao_palavra(estruturada)
        return self._candidata(
            original,
            source,
            language=language,
            bilingual=bilingual,
            translation_kind="automatica" if automatica else "humana" if bilingual else "",
            estruturada=estruturada,
            **(identidade or {}),
        )

    @classmethod
    def _identidade_ok(cls, identidade, query):
        return binilyrics.identidade_compativel(identidade or {}, cls._consulta(query))

    @staticmethod
    def _identidade(dados):
        """Identidade declarada na resposta (só campos presentes)."""
        if not isinstance(dados, dict):
            return {}

        def texto(*chaves):
            for chave in chaves:
                valor = dados.get(chave)
                if isinstance(valor, str) and valor.strip():
                    return valor.strip()
            return ""

        duracao = dados.get("duration")
        return {
            "isrc": texto("isrc", "track_isrc"),
            "upc": texto("upc", "barcode"),
            "duration": float(duracao) if isinstance(duracao, (int, float)) else None,
            "track": texto("track_name", "trackName", "title", "track", "song", "name", "songname"),
            "artist": texto("artist_name", "artistName", "artist", "singername"),
            "album": texto("album_name", "albumName", "album", "albumname"),
        }

    @staticmethod
    def _isrc_url(isrc):
        code = re.sub(r"[\s-]", "", str(isrc or "")).upper()
        return f"https://lrc.red/s/{code}.ttml" if _ISRC.fullmatch(code) else None

    def lrc_red(self, query):
        """LrcRed: TTML via ISRC ou busca JSON validada contra a gravação."""
        direct = self._isrc_url(query.isrc)
        if direct:
            response = self._get(direct, timeout=10)
            if response.status_code == 200:
                candidate = self._ttml_candidate(
                    response.text, "LrcRed", query, identidade={"isrc": str(query.isrc or "")}
                )
                if candidate:
                    return candidate

        response = self._get(
            "https://lrc.red/search.json",
            params={"q": f"{query.track} {query.artist}".strip()},
            timeout=8,
        )
        payload = self._json(response)
        hits = payload.get("hits", []) if isinstance(payload, dict) else []
        if not isinstance(hits, list):
            return None
        duration = self._duration(query)
        mapped = []
        for hit in hits:
            if not isinstance(hit, dict):
                continue
            isrc = re.sub(r"[\s-]", "", str(hit.get("isrc") or "")).upper()
            if not _ISRC.fullmatch(isrc):
                continue
            try:
                raw_duration = hit.get("duration")
                hit_duration = float(raw_duration) if raw_duration is not None else None
            except (TypeError, ValueError):
                hit_duration = None
            # Sem pré-filtro de duração: quem decide é a seleção --
            # identidade forte (título+artista+álbum/ISRC) vence a
            # divergência; sem ela, a tolerância recusa o homônimo.
            mapped.append(
                {
                    "lyricsUrl": self._isrc_url(isrc),
                    "isrc": isrc,
                    "track_name": hit.get("title") or hit.get("track_name") or "",
                    "artist_name": hit.get("artist") or hit.get("artist_name") or "",
                    "album_name": hit.get("album") or hit.get("album_name") or "",
                    "duration": hit_duration,
                    "timing_type": "line",
                }
            )
        chosen = binilyrics.select_candidate(
            mapped,
            isrc=query.isrc,
            upc=query.upc,
            title=query.track,
            artist=query.artist,
            album=query.album,
            duration=duration,
        )
        if not chosen:
            return None
        doc_response = self._get(chosen["lyricsUrl"], timeout=10)
        if doc_response.status_code != 200:
            return None
        return self._ttml_candidate(doc_response.text, "LrcRed", query, identidade=self._identidade(chosen))

    def betterlyrics(self, query):
        """BetterLyrics Apple TTML, com fallback QQ/Portato em LRC."""
        duration = self._duration(query)
        params = {"s": query.track, "a": query.artist}
        if duration:
            params["d"] = duration
        if query.album:
            params["al"] = query.album
        for endpoint, label in (
            ("https://lyrics-api.boidu.dev/getLyrics", "BetterLyrics"),
            ("https://lyrics-api.boidu.dev/qq/getLyrics", "BetterLyrics (QQ)"),
        ):
            response = self._get(endpoint, params=params, timeout=8)
            if response.status_code != 200:
                continue
            body = response.text or ""
            candidate = self._ttml_candidate(body, label, query)
            if candidate:
                return candidate
            # Portato returns karaoke QRC. Convert line timestamps while keeping
            # the original textual order; unsupported/malformed QRC is ignored.
            lrc, estruturada = self._qrc_estruturada(body)
            candidate = self._lrc_candidate(lrc, label, query, estruturada=estruturada)
            if candidate:
                return candidate
        return None

    @staticmethod
    def _qrc_to_lrc(text):
        out = []
        line_re = re.compile(r"^\[(\d{1,8}),(\d{1,8})\](.*)$")
        for line in str(text or "").splitlines():
            match = line_re.match(line.strip())
            if not match:
                continue
            start_ms, _duration, rest = match.groups()
            # QRC word chunks use (start,duration,flag)text. Strip the timing
            # tuples but preserve their visible text.
            visible = re.sub(r"\(\d{1,8},\d{1,8}(?:,\d+)?\)", "", rest)
            stamp = ExtraLyricsProviders._ms_stamp(int(start_ms))
            if visible.strip():
                out.append(f"{stamp}{visible.strip()}")
        return "\n".join(out)

    @staticmethod
    def _qrc_estruturada(text):
        """(LRC por linha, estruturada com spans QRC) sem inventar tempos."""
        out = []
        linhas = []
        line_re = re.compile(r"^\[(\d{1,8}),(\d{1,8})\](.*)$")
        chunk_re = re.compile(r"\((\d{1,8}),(\d{1,8})(?:,\d+)?\)")
        for line in str(text or "").splitlines():
            match = line_re.match(line.strip())
            if not match:
                continue
            start_ms, _duration, rest = match.groups()
            chunks = list(chunk_re.finditer(rest))
            palavras = []
            visivel = ""
            # Duas variantes QRC: marca antes do fragmento
            # ("(1000,500)Hello") ou depois ("Hello(1000,500)").
            marca_depois = bool(chunks) and chunks[0].start() > 0
            for indice, chunk in enumerate(chunks):
                if marca_depois:
                    inicio_texto = chunks[indice - 1].end() if indice else 0
                    fragmento = rest[inicio_texto : chunk.start()]
                else:
                    fim_texto = chunks[indice + 1].start() if indice + 1 < len(chunks) else len(rest)
                    fragmento = rest[chunk.end() : fim_texto]
                visivel += fragmento
                if fragmento.strip():
                    inicio = int(chunk.group(1))
                    palavras.append(
                        PalavraLetra(
                            texto=fragmento.strip(),
                            inicio_ms=inicio,
                            fim_ms=inicio + int(chunk.group(2)),
                            espaco_apos=fragmento.endswith((" ", "\t")),
                        )
                    )
            if marca_depois and chunks:
                visivel += rest[chunks[-1].end() :]
            if not chunks:
                visivel = rest
            visible = " ".join(visivel.split())
            if visible:
                out.append(f"{ExtraLyricsProviders._ms_stamp(int(start_ms))}{visible}")
                linhas.append(LinhaLetra(texto=visible, inicio_ms=int(start_ms), palavras=tuple(palavras)))
        estruturada = LetraEstruturada(linhas=tuple(linhas)) if linhas else None
        return "\n".join(out), estruturada

    @staticmethod
    def _ms_stamp(ms):
        minutes, rest = divmod(max(0, int(ms)), 60000)
        return f"[{minutes:02d}:{rest / 1000:06.3f}]"

    def lyricsplus(self, query):
        """LyricsPlus v2 JSON; tenta mirrors em série com limite de duração."""
        duration = self._duration(query)
        params = {
            "title": query.track,
            "artist": query.artist,
        }
        if duration:
            params["duration"] = duration
        if query.album:
            params["album"] = query.album
        if query.isrc:
            params["isrc"] = query.isrc
        # Sequencial para evitar uma rajada de consultas por faixa. Um mirror
        # instável não bloqueia completamente os dois alternativos seguintes.
        mirrors = (
            "https://lyricsplus.prjktla.my.id",
            "https://lyricsplus.binimum.org",
            "https://lyricsplus.atomix.one",
        )
        for host in mirrors:
            response = self._get(f"{host}/v2/lyrics/get", params=params, timeout=5)
            payload = self._json(response)
            if isinstance(payload, dict) and not self._identidade_ok(self._identidade(payload), query):
                continue  # outra gravação: tenta o próximo mirror
            candidate = self._lyricsplus_payload(payload, query)
            if candidate:
                return candidate
        return None

    def _lyricsplus_payload(self, payload, query):
        if not isinstance(payload, dict):
            return None
        rows = payload.get("lyrics")
        if not isinstance(rows, list):
            return None
        lines = []
        estruturadas = []
        for row in rows:
            if not isinstance(row, dict) or row.get("time") is None:
                continue
            try:
                start = int(float(row["time"]))
            except (TypeError, ValueError):
                # Sem timestamp válido, a linha não pode virar letra sincronizada.
                continue
            syllables = row.get("syllabus")
            syllables = syllables if isinstance(syllables, list) else []
            words = []
            visible = []
            for syllable in syllables:
                if not isinstance(syllable, dict) or syllable.get("text") is None:
                    continue
                text = str(syllable["text"])
                visible.append(text)
                try:
                    word_time = int(float(syllable.get("time", start)))
                except (TypeError, ValueError):
                    word_time = start
                words.append(f"<{self._ms_stamp(word_time)[1:-1]}>{text}")
            line_text = str(row.get("text") or "").strip()
            if not line_text and visible:
                # LyricsPlus encodes word boundaries as trailing spaces in the
                # syllable text; join exactly rather than inserting syllable gaps.
                line_text = "".join(visible).strip()
            if not line_text:
                continue
            use_words = self._word_sync and words
            stamp = self._ms_stamp(start)
            lines.append(stamp + ("".join(words).rstrip() if use_words else line_text))
            # Spans só ficam com lyrics_word_sync=true; desligado, a
            # barreira do _lrc_candidate converte p/ linha.
            palavras = []
            for syllable in syllables:
                if not isinstance(syllable, dict) or syllable.get("text") is None:
                    continue
                fragmento = str(syllable["text"])
                if not fragmento.strip():
                    continue
                try:
                    tempo = int(float(syllable.get("time", start)))
                except (TypeError, ValueError):
                    tempo = start
                palavras.append(
                    PalavraLetra(
                        texto=fragmento.strip(),
                        inicio_ms=tempo,
                        espaco_apos=fragmento.endswith((" ", "\t")),
                    )
                )
            estruturadas.append(LinhaLetra(texto=line_text, inicio_ms=start, palavras=tuple(palavras)))
        estruturada = LetraEstruturada(linhas=tuple(estruturadas)) if estruturadas else None
        return self._lrc_candidate(
            "\n".join(lines),
            "LyricsPlus",
            query,
            estruturada=estruturada,
            identidade=self._identidade(payload),
        )

    def simpmusic(self, query):
        """SimpMusic só funciona se o chamador fornecer um YouTube video ID."""
        video_id = str(getattr(query, "video_id", "") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            return None
        response = self._get(
            f"https://api-lyrics.simpmusic.org/v1/{quote(video_id, safe='')}",
            timeout=8,
        )
        payload = self._json(response)
        if not isinstance(payload, dict) or payload.get("success") is not True:
            return None
        tracks = payload.get("data")
        if not isinstance(tracks, list):
            return None
        expected = self._duration(query)
        ranked = []
        for item in tracks:
            if not isinstance(item, dict):
                continue
            try:
                track_duration = float(item.get("duration") or 0)
            except (TypeError, ValueError):
                track_duration = 0
            distance = abs(track_duration - expected) if expected and track_duration else 0
            if (
                expected
                and track_duration
                and distance > 10
                and not self._identidade_forte(self._identidade(item), query)
            ):
                continue
            ranked.append((distance, item))
        for _distance, item in sorted(ranked, key=lambda pair: pair[0]):
            if not self._identidade_ok(self._identidade(item), query):
                continue  # outra gravação: tenta o próximo item
            text = item.get("richSyncLyrics") or item.get("syncedLyrics") or ""
            candidate = self._lrc_candidate(text, "SimpMusic", query, identidade=self._identidade(item))
            if candidate:
                return candidate
        return None

    def unison(self, query):
        """Unison: TTML ou LRC; descarta explicitamente texto sem sync."""
        params = {
            "song": query.track,
            "artist": query.artist,
        }
        duration = self._duration(query)
        if duration:
            params["duration"] = duration
        if query.album:
            params["album"] = query.album
        response = self._get("https://unison.boidu.dev/lyrics", params=params, timeout=8)
        payload = self._json(response)
        if not isinstance(payload, dict) or payload.get("success") is not True:
            return None
        data = payload.get("data")
        if not isinstance(data, dict):
            return None
        text = str(data.get("lyrics") or "")
        fmt = str(data.get("format") or "").lower()
        sync_type = str(data.get("syncType") or "").lower()
        if fmt == "ttml" or "<tt" in text[:500].lower():
            return self._ttml_candidate(text, "Unison", query, identidade=self._identidade(data))
        if sync_type == "plain":
            return None
        return self._lrc_candidate(text, "Unison", query, identidade=self._identidade(data))

    def megalobiz(self, query):
        """Megalobiz: busca HTML e extrai LRC marcado por linha."""
        response = self._get(
            "https://www.megalobiz.com/searchall",
            params={"qry": f"{query.artist} {query.track}".strip()},
            timeout=8,
        )
        if response.status_code != 200:
            return None
        match = re.search(
            r"href=[\"'](/lrc/maker/download/[^\"']+)[\"']",
            response.text or "",
            re.I,
        )
        if not match:
            return None
        path = html.unescape(match.group(1))
        page = self._get("https://www.megalobiz.com" + path, timeout=8)
        if page.status_code != 200:
            return None
        body = re.search(
            r"id=[\"']lrc_[^\"']*_details[\"'][^>]*>(.*?)</span>",
            page.text or "",
            re.I | re.S,
        )
        if not body:
            return None
        raw = re.sub(r"(?i)<br\s*/?>", "\n", body.group(1))
        raw = re.sub(r"<[^>]+>", "", raw)
        return self._lrc_candidate(html.unescape(raw), "Megalobiz", query)

    def kugou(self, query):
        """KuGou mobile song search and Base64 LRC download."""
        duration = self._duration(query) or 0
        keyword = f"{query.track} - {query.artist}"
        if query.album:
            keyword += f" {query.album}"
        song_resp = self._get(
            "https://mobileservice.kugou.com/api/v3/search/song",
            params={
                "version": "9108",
                "plat": "0",
                "pagesize": "8",
                "showtype": "0",
                "keyword": keyword,
            },
            timeout=8,
        )
        payload = self._json(song_resp) or {}
        data = payload.get("data", {}) if isinstance(payload, dict) else {}
        infos = data.get("info", []) if isinstance(data, dict) else []
        hashes = []
        info_por_hash = {}
        if isinstance(infos, list):
            candidates = []
            for info in infos:
                if not isinstance(info, dict) or not info.get("hash"):
                    continue
                try:
                    length = int(info.get("duration", -1))
                except (TypeError, ValueError):
                    length = -1
                if (
                    duration
                    and length > 0
                    and abs(length - duration) > 8
                    and not self._identidade_forte(self._identidade(info), query)
                ):
                    continue
                candidates.append(
                    (
                        abs(length - duration) if duration and length > 0 else 0,
                        str(info["hash"]),
                        info,
                    )
                )
            ordenados = sorted(candidates, key=lambda item: item[0])
            hashes = [item[1] for item in ordenados]
            info_por_hash = {item[1]: item[2] for item in ordenados}

        # Identidade anda junto do resultado que a produziu e é
        # validada antes de aceitar o lote: hash incompatível não
        # bloqueia os hashes seguintes nem a busca por nome.
        def _tentar(itens, identidade):
            if not self._identidade_ok(identidade, query):
                return None
            for item in itens[:3]:
                lrc = self._kugou_download(item)
                candidate = self._lrc_candidate(lrc, "KuGou", query, identidade=identidade)
                if candidate and not self._is_kugou_instrumental(lrc):
                    return candidate
            return None

        for song_hash in hashes[:3]:
            info = info_por_hash.get(song_hash) or {}
            identidade = self._identidade(info)
            identidade["track"] = identidade.get("track") or str(info.get("songname") or "")
            identidade["artist"] = identidade.get("artist") or str(info.get("singername") or "")
            if not self._identidade_ok(identidade, query):
                continue
            found = self._kugou_search_lyrics(hash_value=song_hash)
            candidate = _tentar(found, identidade) if found else None
            if candidate:
                return candidate
        found = self._kugou_search_lyrics(keyword=keyword, duration=duration)
        for item in found or []:
            identidade = self._identidade(item)
            identidade["track"] = identidade.get("track") or str(item.get("songname") or "")
            identidade["artist"] = identidade.get("artist") or str(item.get("singername") or "")
            candidate = _tentar([item], identidade)
            if candidate:
                return candidate
        return None

    def _kugou_search_lyrics(self, *, hash_value=None, keyword=None, duration=0):
        params = {"ver": "1", "man": "yes", "client": "pc"}
        if hash_value:
            params["hash"] = hash_value
        elif keyword:
            params["keyword"] = keyword
            if duration > 0:
                params["duration"] = duration * 1000
        else:
            return []
        response = self._get("https://lyrics.kugou.com/search", params=params, timeout=8)
        payload = self._json(response)
        items = payload.get("candidates", []) if isinstance(payload, dict) else []
        return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []

    def _kugou_download(self, item):
        if not item.get("id") or not item.get("accesskey"):
            return ""
        response = self._get(
            "https://lyrics.kugou.com/download",
            params={
                "fmt": "lrc",
                "charset": "utf8",
                "client": "pc",
                "ver": "1",
                "id": item["id"],
                "accesskey": item["accesskey"],
            },
            timeout=8,
        )
        payload = self._json(response)
        if not isinstance(payload, dict) or not payload.get("content"):
            return ""
        try:
            text = base64.b64decode(payload["content"]).decode("utf-8", "replace")
        except (ValueError, TypeError):
            return ""
        lines = [line for line in text.replace("\r", "").splitlines() if _LRC_STAMP.search(line)]
        # Trim credits at either edge, following KuGou's public client behavior.
        head = 0
        while head < min(30, len(lines) - 1) and self._is_credit_line(lines[head]):
            head += 1
        tail = len(lines)
        while tail - 1 >= max(head, len(lines) - 30) and self._is_credit_line(lines[tail - 1]):
            tail -= 1
        return "\n".join(lines[head:tail])

    @staticmethod
    def _is_credit_line(line):
        return bool(re.search(r"\][^\[]+[:：].+", line))

    @staticmethod
    def _is_kugou_instrumental(text):
        visible = [
            re.sub(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]", "", line).strip()
            for line in str(text or "").splitlines()
        ]
        visible = [line for line in visible if line]
        return bool(visible) and all("纯音乐" in line and "欣赏" in line for line in visible)
