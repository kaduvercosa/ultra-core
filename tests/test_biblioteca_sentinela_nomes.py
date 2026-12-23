"""Biblioteca: sentinela única (leitura dos payloads antigos) e nomes."""

import json
import os

import pytest

from ultra_core.biblioteca import (
    PLACEHOLDERS_FAIXA,
    PLACEHOLDERS_PASTA,
    TEMPLATE_FAIXA,
    TEMPLATE_PASTA_ALBUM,
    build_payload,
    caminho_playlist,
    discover_sentinels,
    extrair_qualidade,
    limpar_nome,
    montar_qualidade,
    nome_faixa,
    nome_faixa_playlist,
    nome_pasta_album,
    normalizar_payload,
    pasta_disco,
    read_sentinel,
    rotulo_release_type,
    sanitizar_componente,
    sentinel_identity,
    sufixo_qualidade,
    truncar_componente_pasta,
    truncar_nome_faixa,
    validar_template,
    validate_folder,
    write_sentinel,
)

pytestmark = pytest.mark.unit

# Payload como o qobuz gravava: success sempre true, sem path,
# quality={format, bit_depth, sampling_rate}.
PAYLOAD_QOBUZ_ANTIGO = {
    "source": "qobuz",
    "album_id": "abc123",
    "title": "Álbum Q",
    "artist": "Artista Q",
    "tracks_count": 2,
    "downloaded_at": "2026-01-01T00:00:00+00:00",
    "release_date": "2020-01-01",
    "quality": {"format": "FLAC", "bit_depth": 24, "sampling_rate": 96},
    "tracks": [
        {"id": "1", "title": "Um", "success": True},
        {"id": "2", "title": "Dois", "success": True},
    ],
    "tracks_downloaded": 2,
}

# Payload como o tidal gravava: success real + path,
# quality={tier, format, bit_depth}.
PAYLOAD_TIDAL_ANTIGO = {
    "source": "tidal",
    "album_id": "456",
    "title": "Álbum T",
    "artist": "Artista T",
    "tracks_count": 2,
    "downloaded_at": "2026-01-01T00:00:00+00:00",
    "release_date": "2021-01-01",
    "quality": {"tier": "HI_RES_LOSSLESS", "format": "FLAC", "bit_depth": 24},
    "tracks": [
        {"id": "10", "title": "Um", "success": True, "path": "01. Um.flac"},
        {"id": "11", "title": "Dois", "success": False, "path": None},
    ],
    "tracks_downloaded": 1,
}


def _gravar_bruto(pasta, payload):
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / ".streamrip.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_sentinela_antiga_qobuz_lida_e_normalizada(tmp_path):
    pasta = tmp_path / "Album Q"
    _gravar_bruto(pasta, PAYLOAD_QOBUZ_ANTIGO)
    (pasta / "01. Um.flac").write_bytes(b"x")
    (pasta / "02. Dois.flac").write_bytes(b"x")
    payload = read_sentinel(pasta)
    assert sentinel_identity(payload) == ("qobuz", "abc123")
    assert extrair_qualidade(payload) == {
        "format": "FLAC",
        "bit_depth": 24,
        "sampling_rate": 96,
    }
    assert payload["tracks"][0]["success"] is True
    assert "path" not in payload["tracks"][0]
    assert validate_folder(pasta, payload) == []


def test_sentinela_antiga_tidal_lida_e_normalizada(tmp_path):
    pasta = tmp_path / "Album T"
    _gravar_bruto(pasta, PAYLOAD_TIDAL_ANTIGO)
    payload = read_sentinel(pasta)
    assert sentinel_identity(payload) == ("tidal", "456")
    assert extrair_qualidade(payload) == {
        "format": "FLAC",
        "bit_depth": 24,
        "tier": "HI_RES_LOSSLESS",
    }
    # success real preservado; path nulo some na normalização.
    assert payload["tracks"][1]["success"] is False
    assert "path" not in payload["tracks"][1]
    assert payload["tracks"][0]["path"] == "01. Um.flac"


def test_sentinela_sem_source_e_libsync(tmp_path):
    payload = {"album_id": 42, "title": "X", "artist": "Y"}
    assert sentinel_identity(payload) == ("qobuz", "42")
    assert sentinel_identity(payload, fonte_padrao="tidal") == ("tidal", "42")
    with pytest.raises(ValueError):
        sentinel_identity(
            {"source": "spotify", "album_id": "1"},
            fontes_suportadas={"qobuz", "tidal"},
        )


def test_build_payload_unico_success_real_e_quality_unificada():
    payload = build_payload(
        "tidal",
        456,
        "Álbum T",
        "Artista T",
        3,
        [
            {"id": 10, "title": "Um", "success": True, "path": "01. Um.flac"},
            {"id": 11, "title": "Dois", "success": False},
            {"id": 12, "title": "Três"},  # sem success: não inventa true
        ],
        release_date="2021-01-01",
        quality=montar_qualidade(format="FLAC", bit_depth=24, sampling_rate=96, tier="HI_RES_LOSSLESS"),
    )
    assert payload["album_id"] == "456"
    assert payload["quality"] == {
        "format": "FLAC",
        "bit_depth": 24,
        "sampling_rate": 96,
        "tier": "HI_RES_LOSSLESS",
    }
    assert [t["success"] for t in payload["tracks"]] == [True, False, False]
    assert payload["tracks"][0]["path"] == "01. Um.flac"
    assert payload["tracks_downloaded"] == 1
    # Campos vazios da qualidade não são gravados.
    assert montar_qualidade(format="MP3", bit_depth=None, tier="") == {"format": "MP3"}


def test_normalizar_preserva_chaves_desconhecidas():
    payload = dict(PAYLOAD_QOBUZ_ANTIGO, campo_futuro={"x": 1})
    assert normalizar_payload(payload)["campo_futuro"] == {"x": 1}


def test_discover_le_arvore_mista_dos_dois(tmp_path):
    _gravar_bruto(tmp_path / "Album" / "Q", PAYLOAD_QOBUZ_ANTIGO)
    _gravar_bruto(tmp_path / "Album" / "T", PAYLOAD_TIDAL_ANTIGO)
    registros, falhas, vistos = discover_sentinels(tmp_path)
    assert falhas == [] and vistos == 2
    fontes = {sentinel_identity(r.payload)[0] for r in registros}
    assert fontes == {"qobuz", "tidal"}


def test_write_e_read_roundtrip(tmp_path):
    pasta = tmp_path / "Album"
    pasta.mkdir()
    payload = build_payload("qobuz", "1", "T", "A", 1, [])
    assert write_sentinel(pasta, payload) is True
    assert read_sentinel(pasta)["album_id"] == "1"


# ---------------------------------------------------------------------------
# Nomes
# ---------------------------------------------------------------------------


def test_templates_padrao_sao_os_do_qobuz():
    assert TEMPLATE_PASTA_ALBUM == ("{release_type}/{album_artist} - {album_title} ({year}) [{quality_tag}]")
    assert TEMPLATE_FAIXA == "{track_number}. {track_title_base} {explicit}"
    assert validar_template(TEMPLATE_PASTA_ALBUM, PLACEHOLDERS_PASTA) == []
    assert validar_template(TEMPLATE_FAIXA, PLACEHOLDERS_FAIXA) == []
    assert validar_template("{inexistente}", PLACEHOLDERS_PASTA) == ["inexistente"]


def test_nome_pasta_album_e_sufixo_qualidade():
    valores = {
        "release_type": "Album",
        "album_artist": "AC/DC",
        "album_title": "Back in Black",
        "year": "1980",
        "format": "FLAC",
        "bit_depth": 24,
    }
    assert nome_pasta_album(valores).replace(os.sep, "/") == "Album/AC／DC - Back in Black (1980) [FLAC 24]"
    # Atmos: sem "[ATMOS ]" com espaço (bug do tidal na auditoria).
    atmos = dict(valores, format="ATMOS", bit_depth=None)
    assert nome_pasta_album(atmos).endswith("[ATMOS]")
    assert " ]" not in nome_pasta_album(atmos)
    assert sufixo_qualidade("FLAC", 24) == "FLAC 24"
    assert sufixo_qualidade("MP3", 16) == "MP3"
    assert sufixo_qualidade("AAC", 16) == "AAC"
    assert sufixo_qualidade("ec-3", None) == "ATMOS"
    assert sufixo_qualidade(None, None) == ""
    # Sem ano e sem qualidade: parênteses/colchetes vazios somem.
    pelado = dict(valores, year="", format="", bit_depth=None)
    assert nome_pasta_album(pelado).replace(os.sep, "/") == "Album/AC／DC - Back in Black"


def test_nome_faixa_titulo_base_e_explicito():
    nome = nome_faixa(
        {
            "track_number": 3,
            "track_title": "Canção (Remix)",
            "track_title_base": "Canção",
            "version": "Remix",
            "explicit": True,
        }
    )
    assert nome == "03. Canção \U0001f174"
    # Sem track_title_base, deriva do título completo + versão.
    nome2 = nome_faixa({"track_number": 1, "track_title": "Canção (Remix)", "version": "Remix"})
    assert nome2 == "01. Canção"
    # "(Explicit)" antigo do tidal também vira o marcador único.
    nome3 = nome_faixa({"track_number": 2, "track_title_base": "X", "explicit": "(Explicit)"})
    assert nome3 == "02. X \U0001f174"
    assert pasta_disco(2) == "CD 02"


def test_playlist_singular_sem_indice():
    assert caminho_playlist("Favoritas: 2026?").replace(os.sep, "/") == "Playlist/Favoritas： 2026？"
    nome = nome_faixa_playlist({"artist": "Artista", "track_title": "Faixa (Live)"})
    assert nome == "Artista - Faixa (Live)"
    assert not nome[0].isdigit()


def test_sanitizacao_fullwidth_reservados_e_limpeza():
    assert sanitizar_componente("AC/DC") == "AC／DC"
    assert sanitizar_componente('a:b*c?d"e<f>g|h\\i') == "a：b＊c？d＂e＜f＞g｜h＼i"
    # Reservados do Windows (o tidal tratava, o qobuz não).
    assert sanitizar_componente("CON") == "_CON"
    assert sanitizar_componente("nul.txt") == "_nul.txt"
    assert sanitizar_componente("COM1") == "_COM1"
    # Limpeza do qobuz: pares vazios somem, espaços colapsam.
    assert limpar_nome("Álbum () [] {}  Deluxe") == "Álbum Deluxe"
    assert sanitizar_componente("Nome... ") == "Nome"
    assert sanitizar_componente("") == "_"
    # Charmap legado continua disponível.
    assert sanitizar_componente("AC/DC: Ao Vivo?", legacy_charmap=True) == "AC-DC- Ao Vivo"
    # NFC: e + acento combinante vira é.
    assert sanitizar_componente("Cafe\u0301") == "Café"


def test_truncamento_no_meio_do_qobuz():
    pasta = "A" * 80 + " - " + "B" * 80
    truncada = truncar_componente_pasta(pasta)
    assert "..." in truncada
    assert truncada.startswith("A" * 60)
    assert truncada.endswith("B" * 50)
    assert len(truncada) <= 120

    faixa = "01. " + "C" * 200 + " fim"
    truncada = truncar_nome_faixa(faixa)
    assert truncada.startswith("01. " + "C" * 106)
    assert "..." in truncada
    assert len(truncada) <= 180
    # Extensão conta no limite quando informada.
    com_ext = truncar_nome_faixa(faixa, extensao=".flac")
    assert len(com_ext) + len(".flac") <= 180
    # Nome curto não muda.
    assert truncar_nome_faixa("01. Curta") == "01. Curta"
    # Limite menor que começo+fim: os lados encolhem, o limite manda.
    assert len(truncar_nome_faixa("C" * 300, limite=20)) <= 20
    assert len(truncar_nome_faixa("C" * 300, extensao=".complete")) + len(".complete") <= 180


def test_release_type_heuristica_com_type_da_api():
    # Contagem manda sobre o type da API (o mesmo álbum, a mesma pasta).
    assert rotulo_release_type("SINGLE", track_count=5) == "EP"
    assert rotulo_release_type("ALBUM", track_count=2) == "Single"
    assert rotulo_release_type("EP", track_count=12) == "Album"
    assert rotulo_release_type("single", track_count=3) == "Single"
    assert rotulo_release_type("album", track_count=8) == "Album"
    # Palavras-chave têm prioridade sobre a contagem.
    assert rotulo_release_type("ALBUM", track_count=12, version="Live") == "Live"
    assert rotulo_release_type("ALBUM", track_count=12, title="Greatest Hits") == "Compilation"
    assert rotulo_release_type("ALBUM", track_count=12, title="Sessões EP") == "EP"
    # Sem contagem: duração, depois o type da API, depois Desconhecido.
    assert rotulo_release_type(None, duration_seconds=3600) == "Album"
    assert rotulo_release_type("EP") == "EP"
    assert rotulo_release_type(None) == "Desconhecido"
