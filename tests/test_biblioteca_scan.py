"""Biblioteca: scan único sobre árvore fictícia mista dos dois serviços."""

import asyncio
import json
import struct
import threading

import pytest
from mutagen.flac import FLAC
from mutagen.mp4 import MP4, MP4FreeForm

from ultra_core.biblioteca import (
    LibraryDB,
    VocabularioBiblioteca,
    build_library_index,
    build_payload,
    classify,
    find_album_folders,
    read_folder_metadata,
    reconcile_sentinels,
    run_scan,
    write_sentinel,
)

pytestmark = pytest.mark.unit

VOCAB_QOBUZ = VocabularioBiblioteca(source="qobuz", chaves_id_album=("QDL_ALBUM_ID", "QOBUZALBUMID"))
VOCAB_TIDAL = VocabularioBiblioteca(source="tidal", chaves_id_album=("TIDALALBUMID",))


def _flac(caminho, tags):
    info = (
        struct.pack(">HH", 4096, 4096)
        + (0).to_bytes(3, "big")
        + (0).to_bytes(3, "big")
        + ((44100 << 44) | (1 << 41) | (23 << 36)).to_bytes(8, "big")
        + bytes(16)
    )
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(b"fLaC" + bytes([0x80, 0, 0, 34]) + info)
    audio = FLAC(str(caminho))
    for chave, valor in tags.items():
        audio[chave] = [valor]
    audio.save()
    return caminho


def _m4a(caminho, tags, freeform):
    def box(tipo, payload):
        return struct.pack(">I", 8 + len(payload)) + tipo + payload

    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42") + box(b"moov", b""))
    audio = MP4(str(caminho))
    audio["\xa9ART"] = [tags["artist"]]
    audio["aART"] = [tags["artist"]]
    audio["\xa9alb"] = [tags["album"]]
    for chave, valor in freeform.items():
        audio[f"----:com.apple.iTunes:{chave}"] = [MP4FreeForm(valor.encode("utf-8"))]
    audio.save()
    return caminho


def _arvore_mista(raiz):
    """Álbum qobuz (FLAC), álbum tidal (M4A), sem tag, incompleto, 2 discos."""
    _flac(
        raiz / "Album" / "Artista Um - Álbum Um (2020) [FLAC 24]" / "01. Um.flac",
        {"ALBUMARTIST": "Artista Um", "ALBUM": "Álbum Um", "QOBUZALBUMID": "111", "BARCODE": "7890000000011"},
    )
    _flac(
        raiz / "Album" / "Artista Um - Álbum Um (2020) [FLAC 24]" / "02. Dois.flac",
        {"ALBUMARTIST": "Artista Um", "ALBUM": "Álbum Um", "QOBUZALBUMID": "111"},
    )
    _m4a(
        raiz / "EP" / "Artista Dois - EP Dois (2021) [AAC]" / "01. Um.m4a",
        {"artist": "Artista Dois", "album": "EP Dois"},
        {"TIDALALBUMID": "222", "BARCODE": "7890000000022"},
    )
    # Sem tags de ID: casa pelo nome com o favorito pré-cadastrado.
    _flac(
        raiz / "Album" / "Artista Três - Álbum Três (2019) [FLAC 16]" / "01. Um.flac",
        {"ALBUMARTIST": "Artista Três", "ALBUM": "Álbum Três"},
    )
    # Multi-disco: UM álbum, não dois.
    for disco in ("CD 01", "CD 02"):
        _flac(
            raiz / "Album" / "Artista Quatro - Duplo (2018) [FLAC 16]" / disco / "01. Um.flac",
            {"ALBUMARTIST": "Artista Quatro", "ALBUM": "Duplo", "QOBUZALBUMID": "444"},
        )
    # Pasta incompleta nunca vira completa.
    _flac(
        raiz / "Album" / "[INCOMPLETE] Artista Cinco - Parcial (2022)" / "01. Um.flac",
        {"ALBUMARTIST": "Artista Cinco", "ALBUM": "Parcial", "QOBUZALBUMID": "555"},
    )
    return raiz


def _catalogo(caminho, vocab):
    lib = LibraryDB(str(caminho), vocab)
    lib.upsert_album(None, "fav3", "Álbum Três", "Artista Três", track_count=1, bit_depth=24)
    return lib


def test_scan_verifica_raiz_no_executor_de_disco(tmp_path, monkeypatch):
    raiz = tmp_path / "musica"
    raiz.mkdir()
    lib = _catalogo(tmp_path / "library.db", VOCAB_QOBUZ)
    chamadas = []
    tipo_caminho = type(raiz)
    is_dir_original = tipo_caminho.is_dir

    def is_dir_rastreado(caminho):
        if caminho == raiz:
            chamadas.append(threading.current_thread().name)
        return is_dir_original(caminho)

    monkeypatch.setattr(tipo_caminho, "is_dir", is_dir_rastreado)
    relatorio = asyncio.run(run_scan(lib, raiz, vocabulario=VOCAB_QOBUZ, sentinel_enabled=False))

    assert relatorio["status"] == "complete"
    assert chamadas
    assert all(nome.startswith("ultra-disco") for nome in chamadas)


def test_find_album_folders_multidisco_e_estados(tmp_path):
    raiz = _arvore_mista(tmp_path / "musica")
    pastas, _ = find_album_folders(raiz)
    nomes = [p.name for p in pastas]
    assert len(pastas) == 5
    assert any("Duplo" in n for n in nomes)
    assert not any(n.startswith("CD ") for n in nomes)


def test_read_folder_metadata_respeita_vocabulario(tmp_path):
    pasta = tmp_path / "Album"
    _flac(
        pasta / "01. Um.flac",
        {"ALBUMARTIST": "A", "ALBUM": "B", "QOBUZALBUMID": "q1", "TIDALALBUMID": "t1"},
    )
    assert read_folder_metadata(pasta, VOCAB_QOBUZ).service_album_id == "q1"
    assert read_folder_metadata(pasta, VOCAB_TIDAL).service_album_id == "t1"
    meta = read_folder_metadata(pasta, VOCAB_QOBUZ)
    assert meta.bit_depth == 24 and meta.track_count == 1


def test_scan_arvore_mista_qobuz(tmp_path):
    raiz = _arvore_mista(tmp_path / "musica")
    lib = _catalogo(tmp_path / "library.db", VOCAB_QOBUZ)
    relatorio = asyncio.run(run_scan(lib, raiz, vocabulario=VOCAB_QOBUZ, sentinel_enabled=False))
    assert relatorio["status"] == "complete"
    assert relatorio["scanned"] == 5
    # Favorito casou pelo nome; álbuns com ID qobuz foram adotados.
    assert len(relatorio["auto_matched"]) == 1
    adotados = {a["source_album_id"] for a in relatorio["adopted"]}
    assert adotados == {"111", "444"}
    # O álbum tidal não é adotado pelo scan do qobuz (ID de outro serviço
    # não é lido) e o incompleto não vira completo.
    assert any("EP Dois" in p for p in relatorio["unmatched"])
    assert lib.get_album_by_source_id("qobuz", "555") is None
    duplo = lib.get_album_by_source_id("qobuz", "444")
    assert duplo["track_count"] == 2
    assert duplo["download_status"] == "complete"


def test_scan_arvore_mista_tidal(tmp_path):
    raiz = _arvore_mista(tmp_path / "musica")
    lib = _catalogo(tmp_path / "library.db", VOCAB_TIDAL)
    relatorio = asyncio.run(run_scan(lib, raiz, vocabulario=VOCAB_TIDAL, sentinel_enabled=False))
    assert len(relatorio["auto_matched"]) == 1
    adotados = {a["source_album_id"] for a in relatorio["adopted"]}
    assert adotados == {"222"}  # só o álbum com TIDALALBUMID (M4A)


def test_scan_mesma_arvore_catalogo_identico(tmp_path):
    """Mesma árvore/metadados: catálogo igual, só muda source/id."""
    catalogos = {}
    for vocab, chave in ((VOCAB_QOBUZ, "QOBUZALBUMID"), (VOCAB_TIDAL, "TIDALALBUMID")):
        raiz = tmp_path / vocab.source / "musica"
        _flac(
            raiz / "Album" / "Artista - Álbum (2020) [FLAC 24]" / "01. Um.flac",
            {"ALBUMARTIST": "Artista", "ALBUM": "Álbum", chave: "999", "BARCODE": "7890000000099"},
        )
        lib = LibraryDB(str(tmp_path / vocab.source / "library.db"), vocab)
        relatorio = asyncio.run(run_scan(lib, raiz, vocabulario=vocab, sentinel_enabled=False))
        assert len(relatorio["adopted"]) == 1
        albuns = lib.get_albums()
        catalogos[vocab.source] = [
            {
                k: a[k]
                for k in (
                    "title",
                    "artist",
                    "track_count",
                    "bit_depth",
                    "sample_rate",
                    "upc",
                    "download_status",
                )
            }
            for a in albuns
        ]
    assert catalogos["qobuz"] == catalogos["tidal"]


def test_scan_dry_run_nao_grava_e_exige_source(tmp_path):
    raiz = _arvore_mista(tmp_path / "musica")
    lib = _catalogo(tmp_path / "library.db", VOCAB_QOBUZ)
    relatorio = asyncio.run(run_scan(lib, raiz, vocabulario=VOCAB_QOBUZ, apply=False))
    assert relatorio["dry_run"] is True
    assert lib.get_album_by_source_id("qobuz", "111") is None
    with pytest.raises(ValueError):
        asyncio.run(run_scan(lib, raiz))


def test_classify_exato_fuzzy_e_incompleto(tmp_path):
    raiz = _arvore_mista(tmp_path / "musica")
    lib = _catalogo(tmp_path / "library.db", VOCAB_QOBUZ)
    indice = build_library_index(lib.get_all_albums_for_index())

    pasta_exata = raiz / "Album" / "Artista Três - Álbum Três (2019) [FLAC 16]"
    meta = read_folder_metadata(pasta_exata, VOCAB_QOBUZ)
    resultado = classify(meta, indice, source="qobuz")
    assert resultado.kind == "auto_match" and resultado.reason == "exact"

    pasta_incompleta = raiz / "Album" / "[INCOMPLETE] Artista Cinco - Parcial (2022)"
    meta = read_folder_metadata(pasta_incompleta, VOCAB_QOBUZ)
    assert meta.state == "incomplete"
    assert classify(meta, indice, source="qobuz").kind == "unmatched"


def test_reconcile_sentinelas_antigas_dos_dois(tmp_path):
    raiz = tmp_path / "musica"
    pasta_q = raiz / "Album" / "Q"
    _flac(pasta_q / "01. Um.flac", {"ALBUMARTIST": "AQ", "ALBUM": "Álbum Q"})
    _flac(pasta_q / "02. Dois.flac", {"ALBUMARTIST": "AQ", "ALBUM": "Álbum Q"})
    # Sentinela no formato antigo do qobuz (success true, sem path).
    (pasta_q / ".streamrip.json").write_text(
        json.dumps(
            {
                "source": "qobuz",
                "album_id": "q9",
                "title": "Álbum Q",
                "artist": "AQ",
                "tracks_count": 2,
                "tracks_downloaded": 2,
                "downloaded_at": "2026-01-01T00:00:00+00:00",
                "quality": {"format": "FLAC", "bit_depth": 24, "sampling_rate": 96},
                "tracks": [
                    {"id": "1", "title": "Um", "success": True},
                    {"id": "2", "title": "Dois", "success": True},
                ],
            }
        ),
        encoding="utf-8",
    )
    pasta_t = raiz / "EP" / "T"
    _m4a(pasta_t / "01. Um.m4a", {"artist": "AT", "album": "EP T"}, {})
    write_sentinel(
        pasta_t,
        build_payload(
            "tidal",
            "t9",
            "EP T",
            "AT",
            1,
            [{"id": "9", "title": "Um", "success": True, "path": "01. Um.m4a"}],
            quality={"tier": "HIGH", "format": "AAC", "bit_depth": 16},
        ),
    )

    lib = LibraryDB(str(tmp_path / "library.db"))
    relatorio = reconcile_sentinels(lib, raiz)
    assert relatorio["invalid"] == []
    reconciliados = {(r["source"], r["album_id"]) for r in relatorio["reconciled"]}
    assert reconciliados == {("qobuz", "q9"), ("tidal", "t9")}
    assert lib.get_album_by_source_id("qobuz", "q9")["download_status"] == "complete"
    assert lib.get_album_by_source_id("tidal", "t9")["local_folder_path"] == str(pasta_t)
