"""Humana primeiro, Google por último; ISRC/UPC provam a gravação.

Contrato (2026-12-27): tradução humana/de provedor vence sem chamar
o Google; Google Tradutor só após a cascata sincronizada humana
completa; ISRC da faixa e UPC do álbum garantem a letra certa --
divergente rejeita, certo aceita, sem inventar parâmetro onde a API
não aceita (validação local da identidade declarada).
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ultra_core.letras import binilyrics
from ultra_core.letras import engine as engine_mod
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine, LyricsQuery
from ultra_core.letras.provedores import OpcoesLetra

pytestmark = pytest.mark.unit

ORIGINAL = "[00:01.00]I know that you are the one\n[00:05.00]And I will never let you go"
ISRC = "BRABC2600001"
OUTRO_ISRC = "BRABC2600002"
UPC = "012345678905"


def _resultado(isrc="", upc="", titulo="Song", artista="Artist", album="Album", duracao=200):
    return {
        "lyricsUrl": "https://exemplo/letra.ttml",
        "isrc": isrc,
        "upc": upc,
        "track_name": titulo,
        "artist_name": artista,
        "album_name": album,
        "duration": duracao,
        "timing_type": "line",
    }


# ------------------------------------------------------- seleção BiniLyrics
def test_select_isrc_certo_aceita_e_divergente_rejeita():
    certo = _resultado(isrc=ISRC)
    errado = _resultado(isrc=OUTRO_ISRC)
    escolhido = binilyrics.select_candidate(
        [errado, certo], isrc="BR-ABC-26-00001", title="Song", artist="Artist", duration=200
    )
    assert escolhido is certo
    # Só o divergente, mesmo com título/artista/duração iguais: nada.
    assert (
        binilyrics.select_candidate([errado], isrc=ISRC, title="Song", artist="Artist", duration=200) is None
    )
    # Sem ISRC declarado, o nome ainda prova.
    sem_isrc = _resultado()
    assert (
        binilyrics.select_candidate([sem_isrc], isrc=ISRC, title="Song", artist="Artist", duration=200)
        is sem_isrc
    )


def test_select_upc_certo_aceita_e_divergente_rejeita():
    certo = _resultado(upc=UPC)
    errado = _resultado(upc="999999999999")
    assert (
        binilyrics.select_candidate([errado, certo], upc=UPC, title="Song", artist="Artist", duration=200)
        is certo
    )
    assert binilyrics.select_candidate([errado], upc=UPC, title="Song", artist="Artist", duration=200) is None
    # ISRC exato prova a mesma gravação mesmo em outra edição (UPC outro).
    outra_edicao = _resultado(isrc=ISRC, upc="999999999999", album="Album Deluxe")
    assert (
        binilyrics.select_candidate(
            [outra_edicao], isrc=ISRC, upc=UPC, title="Song", artist="Artist", duration=200
        )
        is outra_edicao
    )


# ------------------------------------------------------------ barreira local
def _consultar(candidata, **query_kw):
    engine = LyricsEngine(session=MagicMock(), settings=OpcoesLetra())
    engine._provider_teste = lambda query: candidata
    query = LyricsQuery(artist="Artist", track="Song", album="Album", duration=200, **query_kw)
    return engine._consultar_fonte("_provider_teste", query, None)


def _candidata(**kw):
    return LyricsCandidate(ORIGINAL, "Teste", True, language="en", **kw)


def test_barreira_isrc_upc_divergente_rejeita_certo_aceita():
    assert _consultar(_candidata(isrc=OUTRO_ISRC), isrc=ISRC) is None
    assert _consultar(_candidata(isrc=ISRC), isrc=ISRC) is not None
    assert _consultar(_candidata(upc="999999999999"), upc=UPC) is None
    assert _consultar(_candidata(upc=UPC), upc=UPC) is not None
    # ISRC exato + UPC de outra edição: mesma gravação, aceita.
    assert _consultar(_candidata(isrc=ISRC, upc="999999999999"), isrc=ISRC, upc=UPC) is not None


def test_barreira_titulo_artista_album_duracao_divergentes():
    assert _consultar(_candidata(track="Outra")) is None
    assert _consultar(_candidata(track="Song (Live)")) is None
    assert _consultar(_candidata(artist="Outro")) is None
    assert _consultar(_candidata(album="Outro Álbum")) is None
    assert _consultar(_candidata(duration=260)) is None
    assert _consultar(_candidata(track="Song", artist="Artist", album="Album", duration=202)) is not None
    # Sem identidade declarada: não rejeita (fonte não disse nada).
    assert _consultar(_candidata(), isrc=ISRC, upc=UPC) is not None


# --------------------------------------------------- humana x Google (ordem)
def _engine_ordem(monkeypatch, ordem):
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(
            lyrics_translation_lang="pt",
            lyrics_auto_translation=True,
            lyrics_location="ambos",
        ),
    )
    engine._inject_metadata = MagicMock(return_value=True)
    engine._save_lrc_file = MagicMock(return_value=True)
    for provider in engine.PROVIDERS:
        nome = provider.removeprefix("_provider_")
        setattr(
            engine,
            provider,
            MagicMock(side_effect=lambda q, n=nome: ordem.append(n)),
        )

    def google_falso(session, texto, destino, user_agent=None, on_provider=None):
        ordem.append("google")
        if on_provider is not None:
            on_provider("Google Tradutor")
        return SimpleNamespace(
            lrc="[00:01.00]Eu sei\n[00:05.00]Nunca vou deixar",
            idioma_origem="en",
            idioma_destino="pt",
        )

    monkeypatch.setattr(engine_mod, "traduzir_lrc_automatico", google_falso)
    return engine


def test_humana_da_ultima_fonte_tradutora_vence_sem_google(monkeypatch):
    ordem = []
    engine = _engine_ordem(monkeypatch, ordem)
    engine._provider_lrcred = MagicMock(side_effect=lambda q: ordem.append("lrcred") or _candidata())
    humana = LyricsCandidate(
        "[00:01.00]I know\n[00:01.00]Eu sei",
        "Unison",
        True,
        language="en+pt",
        bilingual=True,
        translation_kind="humana",
    )
    engine._provider_unison = MagicMock(side_effect=lambda q: ordem.append("unison") or humana)
    resultado = engine.fetch_and_inject("/m/a.flac", "Artist", "Song", "Album", quiet=True)
    assert resultado["source"] == "Unison"
    assert resultado["translation_kind"] == "humana"
    assert "google" not in ordem


def test_google_so_apos_cascata_humana_completa(monkeypatch):
    ordem = []
    engine = _engine_ordem(monkeypatch, ordem)
    engine._provider_lrcred = MagicMock(side_effect=lambda q: ordem.append("lrcred") or _candidata())
    resultado = engine.fetch_and_inject("/m/a.flac", "Artist", "Song", "Album", quiet=True)
    assert resultado["translation_kind"] == "automatica"
    # Todas as fontes que podem trazer tradução humana foram
    # consultadas antes do Google, na ordem dos irmãos.
    humanas = [p.removeprefix("_provider_") for p in LyricsEngine.TRANSLATING_PROVIDERS]
    assert [n for n in ordem if n in humanas] == humanas
    assert ordem.index("google") > max(ordem.index(n) for n in humanas)


def test_titulos_nao_latinos_diferentes_nao_colidem():
    query = LyricsQuery(artist="YOASOBI", track="夜に駆ける", album="", duration=200)
    errada = _candidata(track="群青", artist="YOASOBI")
    assert not LyricsEngine._identidade_compativel(errada, query)
    certa = _candidata(track="夜に駆ける", artist="YOASOBI")
    assert LyricsEngine._identidade_compativel(certa, query)
    # Artista só em japonês, idêntico dos dois lados: aceita.
    query_jp = LyricsQuery(artist="宇多田ヒカル", track="Song", album="", duration=200)
    assert LyricsEngine._identidade_compativel(_candidata(track="Song", artist="宇多田ヒカル"), query_jp)


def test_candidata_so_timestamps_sem_verso_descartada():
    assert _consultar_texto("[00:01.000]\n[00:03.000]") is None
    assert _consultar_texto("[00:01.000]♪ ♪ ♪") is None
    assert _consultar_texto("[00:01.000]<00:01.000>") is None


def _candidata_texto(texto):
    return LyricsCandidate(texto, "Teste", True, language="en")


def _consultar_texto(texto):
    return _consultar(_candidata_texto(texto))


def test_kugou_hash_incompativel_nao_bloqueia_os_seguintes(monkeypatch):
    from ultra_core.letras.provedores_extra import ExtraLyricsProviders

    provedor = ExtraLyricsProviders(
        session=MagicMock(),
        settings=OpcoesLetra(),
        candidate_factory=LyricsCandidate,
        bilingual_builder=lambda a, b: a,
    )
    infos = [
        {"hash": "errado", "songname": "Outra", "singername": "Artist", "duration": 200},
        {"hash": "certo", "songname": "Song", "singername": "Artist", "duration": 200},
    ]
    resposta = MagicMock(status_code=200)
    resposta.json = lambda: {"data": {"info": infos}}
    monkeypatch.setattr(provedor, "_get", lambda *a, **k: resposta)
    buscados = []
    monkeypatch.setattr(
        provedor,
        "_kugou_search_lyrics",
        lambda **kw: buscados.append(kw) or [{"id": 1, "accesskey": "k"}],
    )
    monkeypatch.setattr(provedor, "_kugou_download", lambda item: ORIGINAL)
    query = LyricsQuery(artist="Artist", track="Song", album="Album", duration=200)
    candidata = provedor.kugou(query)
    assert candidata is not None and candidata.track == "Song"
    assert buscados == [{"hash_value": "certo"}]
