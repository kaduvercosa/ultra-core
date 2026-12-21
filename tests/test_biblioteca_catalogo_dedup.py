"""Biblioteca: migração do library.db (v1 tidal / v5 qobuz) e do dedup.

Os bancos "antigos" são criados com o DDL exato de cada programa, com
linhas dentro; abrir com o núcleo tem de preservar tudo (migração
aditiva) e o programa antigo tem de continuar abrindo o banco migrado
(ida e volta do catálogo).
"""

import asyncio
import sqlite3
from pathlib import Path

import pytest

from ultra_core.biblioteca import (
    SCHEMA_VERSION,
    LibraryDB,
    VocabularioBiblioteca,
    caminho_dedup,
    get_record,
    get_stats,
    handle_download_id,
    init_db,
    is_downloaded,
    mark_downloaded,
    purge,
    remove_record,
)

pytestmark = pytest.mark.unit

VOCAB_QOBUZ = VocabularioBiblioteca(
    source="qobuz",
    chaves_id_album=("QDL_ALBUM_ID", "QOBUZALBUMID"),
    nome_arquivo_dedup="qobuz_dl.db",
    qualidade_padrao_legado=27,
)
VOCAB_TIDAL = VocabularioBiblioteca(
    source="tidal",
    chaves_id_album=("TIDALALBUMID",),
    nome_arquivo_dedup="tidal_dl.db",
)

ALBUMS_DDL = """
CREATE TABLE albums (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    source_album_id TEXT NOT NULL,
    title TEXT NOT NULL,
    artist TEXT NOT NULL,
    track_count INTEGER,
    bit_depth INTEGER,
    sample_rate REAL,
    release_date TEXT,
    label TEXT,
    genre TEXT,
    upc TEXT,
    duration_seconds INTEGER,
    cover_url TEXT,
    download_status TEXT NOT NULL DEFAULT 'not_downloaded',
    downloaded_at TEXT,
    local_folder_path TEXT,
    removed_from_service INTEGER NOT NULL DEFAULT 0,
    added_to_library_at TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    UNIQUE (source, source_album_id)
);
CREATE TABLE sync_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    albums_found INTEGER NOT NULL DEFAULT 0,
    albums_new INTEGER NOT NULL DEFAULT 0,
    albums_removed INTEGER NOT NULL DEFAULT 0,
    albums_downloaded INTEGER NOT NULL DEFAULT 0
);
"""


def _banco_tidal_v1(caminho):
    """library.db como o tidal-dl-ultra 0.2.x criava (SCHEMA_VERSION=1)."""
    conn = sqlite3.connect(caminho)
    conn.executescript(ALBUMS_DDL)
    conn.execute("CREATE INDEX idx_albums_status ON albums (source, download_status)")
    conn.execute(
        "INSERT INTO albums (source, source_album_id, title, artist, track_count,"
        " bit_depth, sample_rate, release_date, upc, download_status,"
        " downloaded_at, local_folder_path, first_seen_at, last_seen_at)"
        " VALUES ('tidal', '123', 'Álbum T', 'Artista T', 10, 24, 96.0,"
        " '2020-01-01', '111', 'complete', '2026-01-01T00:00:00+00:00',"
        " '/musica/Album/Artista T - Álbum T', '2026-01-01', '2026-01-02')"
    )
    conn.execute(
        "INSERT INTO sync_runs (source, started_at, status, albums_found)"
        " VALUES ('tidal', '2026-01-01', 'complete', 7)"
    )
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
    conn.close()


def _banco_qobuz_v5(caminho):
    """library.db como o qobuz-dl-ultra criava (SCHEMA_VERSION=5)."""
    conn = sqlite3.connect(caminho)
    conn.executescript(ALBUMS_DDL)
    conn.executescript(
        """
        CREATE INDEX idx_albums_status ON albums (source, download_status);
        CREATE INDEX idx_albums_artist_title
            ON albums (artist COLLATE NOCASE, title COLLATE NOCASE);
        CREATE INDEX idx_albums_removed ON albums (source, removed_from_service);
        CREATE TABLE followed_artists (
            source TEXT NOT NULL, source_artist_id TEXT NOT NULL,
            name TEXT NOT NULL, is_followed INTEGER NOT NULL DEFAULT 1,
            first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
            tracking_since_at TEXT, last_reviewed_at TEXT,
            last_catalog_sync_at TEXT, review_playlist_id TEXT,
            undo_available INTEGER NOT NULL DEFAULT 0,
            undo_reviewed_at TEXT, undo_tracking_since_at TEXT,
            PRIMARY KEY (source, source_artist_id)
        );
        CREATE TABLE artist_releases (
            source TEXT NOT NULL, source_artist_id TEXT NOT NULL,
            source_release_id TEXT NOT NULL, title TEXT NOT NULL,
            release_date TEXT, release_type TEXT,
            first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
            reviewed_at TEXT, pending_review INTEGER NOT NULL DEFAULT 0,
            undo_pending INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (source, source_artist_id, source_release_id)
        );
        """
    )
    conn.execute(
        "INSERT INTO albums (source, source_album_id, title, artist, track_count,"
        " download_status, first_seen_at, last_seen_at)"
        " VALUES ('qobuz', 'abc', 'Álbum Q', 'Artista Q', 5, 'complete',"
        " '2026-01-01', '2026-01-02')"
    )
    conn.execute(
        "INSERT INTO followed_artists (source, source_artist_id, name,"
        " first_seen_at, last_seen_at, tracking_since_at)"
        " VALUES ('qobuz', '42', 'Artista Q', '2026-01-01', '2026-01-02',"
        " '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO artist_releases (source, source_artist_id,"
        " source_release_id, title, release_date, first_seen_at, last_seen_at,"
        " pending_review) VALUES ('qobuz', '42', 'novo', 'Novo', '2026-02-01',"
        " '2026-02-01', '2026-02-01', 1)"
    )
    conn.execute("PRAGMA user_version = 5")
    conn.commit()
    conn.close()


def _versao_e_tabelas(caminho):
    conn = sqlite3.connect(caminho)
    versao = conn.execute("PRAGMA user_version").fetchone()[0]
    tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    indices = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    conn.close()
    return versao, tabelas, indices


def test_migracao_tidal_v1_sem_perda(tmp_path):
    caminho = str(tmp_path / "library.db")
    _banco_tidal_v1(caminho)

    lib = LibraryDB(caminho, VOCAB_TIDAL)
    album = lib.get_album_by_source_id(None, "123")
    assert album["title"] == "Álbum T"
    assert album["download_status"] == "complete"
    assert album["local_folder_path"].endswith("Álbum T")
    assert lib.get_sync_history("tidal")[0]["albums_found"] == 7

    versao, tabelas, indices = _versao_e_tabelas(caminho)
    assert versao == SCHEMA_VERSION == 6
    assert {"albums", "sync_runs", "followed_artists", "artist_releases"} <= tabelas
    assert {
        "idx_albums_status",
        "idx_albums_artist_title",
        "idx_albums_removed",
    } <= indices
    # O tidal ganha a API de artistas seguidos que só o qobuz tinha.
    assert lib.sync_followed_artists(None, [{"source_artist_id": "9", "name": "Novo"}]) == 1
    assert lib.get_followed_artists("tidal")[0]["name"] == "Novo"


def test_migracao_qobuz_v5_sem_perda(tmp_path):
    caminho = str(tmp_path / "library.db")
    _banco_qobuz_v5(caminho)

    lib = LibraryDB(caminho, VOCAB_QOBUZ)
    assert lib.get_album_by_source_id("qobuz", "abc")["title"] == "Álbum Q"
    artistas = lib.get_followed_artists("qobuz")
    assert artistas[0]["name"] == "Artista Q"
    assert artistas[0]["pending_count"] == 1
    versao, _, _ = _versao_e_tabelas(caminho)
    assert versao == 6
    # Reabrir é idempotente.
    LibraryDB(caminho, VOCAB_QOBUZ)
    assert lib.get_album_by_source_id("qobuz", "abc")["track_count"] == 5


def test_ida_e_volta_programa_antigo_abre_banco_migrado(tmp_path):
    """Depois da migração, o código antigo (v1/v5) continua lendo o banco.

    Simula a abertura antiga: ``user_version >= SCHEMA_VERSION`` antigo
    fazia o programa pular a criação e ir direto às consultas.
    """
    for criar, versao_antiga, source, album_id in (
        (_banco_tidal_v1, 1, "tidal", "123"),
        (_banco_qobuz_v5, 5, "qobuz", "abc"),
    ):
        caminho = str(tmp_path / f"library-{source}.db")
        criar(caminho)
        LibraryDB(caminho)  # migra p/ v6
        conn = sqlite3.connect(caminho)
        versao = conn.execute("PRAGMA user_version").fetchone()[0]
        assert versao >= versao_antiga  # programa antigo não recria nada
        titulo = conn.execute(
            "SELECT title FROM albums WHERE source=? AND source_album_id=?",
            (source, album_id),
        ).fetchone()[0]
        assert titulo.startswith("Álbum")
        # E consegue escrever no schema que conhece.
        conn.execute(
            "UPDATE albums SET download_status='incomplete' WHERE source=? AND source_album_id=?",
            (source, album_id),
        )
        conn.commit()
        conn.close()
        # O núcleo relê o que o programa antigo escreveu.
        lib = LibraryDB(caminho)
        assert lib.get_album_by_source_id(source, album_id)["download_status"] == "incomplete"


def test_catalogo_novo_wal_e_upsert_estreito(tmp_path):
    caminho = str(tmp_path / "novo" / "library.db")
    lib = LibraryDB(caminho, VOCAB_QOBUZ)
    conn = sqlite3.connect(caminho)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    colunas = [r[1] for r in conn.execute("PRAGMA table_info(albums)")]
    conn.close()
    assert len(colunas) == 21

    album_id = lib.upsert_album(None, "1", "Título", "Artista", track_count=3, cover_url="http://x/c.jpg")
    # Upsert estreito: campo omitido não apaga o gravado.
    lib.upsert_album(None, "1", "Título", "Artista")
    album = lib.get_album(album_id)
    assert album["cover_url"] == "http://x/c.jpg"
    assert album["track_count"] == 3

    run = lib.create_sync_run()
    lib.complete_sync_run(run, albums_found=1, albums_new=1)
    lib.update_sync_run_downloaded(run, 1)
    assert lib.get_sync_history()[0]["albums_downloaded"] == 1


# ---------------------------------------------------------------------------
# Banco de dedup
# ---------------------------------------------------------------------------


def _dedup_qobuz(caminho, pasta_album):
    conn = sqlite3.connect(caminho)
    conn.execute(
        """
        CREATE TABLE downloads (
          "id" text NOT NULL, "media_type" text NOT NULL DEFAULT 'album',
          "quality" integer NOT NULL DEFAULT 27,
          "file_format" text NOT NULL DEFAULT 'FLAC',
          "quality_met" integer NOT NULL DEFAULT 0,
          "bit_depth" text, "sampling_rate" text,
          "saved_path" text NOT NULL DEFAULT '',
          "status" text NOT NULL DEFAULT 'downloaded',
          "url" text NOT NULL DEFAULT '',
          "release_date" text NOT NULL DEFAULT '',
          "artist" text NOT NULL DEFAULT '', "album" text NOT NULL DEFAULT '',
          PRIMARY KEY ("id", "quality")
        )
        """
    )
    conn.execute(
        "INSERT INTO downloads VALUES ('a1','album',27,'FLAC',1,'24','96',?,"
        "'downloaded','https://open.qobuz.com/album/a1','2020-01-01',"
        "'Artista Q','Álbum Q')",
        (str(pasta_album),),
    )
    conn.execute(
        "INSERT INTO downloads VALUES ('a1','album',6,'FLAC',0,'16','44.1',?,"
        "'downloaded','','2020-01-01','Artista Q','Álbum Q')",
        (str(pasta_album),),
    )
    conn.commit()
    conn.close()


def _dedup_tidal(caminho, pasta_album):
    conn = sqlite3.connect(caminho)
    conn.execute(
        """
        CREATE TABLE downloads (
            id TEXT NOT NULL, media_type TEXT NOT NULL,
            quality INTEGER NOT NULL DEFAULT 0, file_format TEXT,
            bit_depth INTEGER, sampling_rate REAL, saved_path TEXT,
            artist TEXT, album TEXT, title TEXT, release_date TEXT,
            downloaded_at TEXT NOT NULL,
            PRIMARY KEY (id, media_type)
        )
        """
    )
    conn.execute(
        "INSERT INTO downloads VALUES ('99','album',4,'FLAC',24,96.0,?,"
        "'Artista T','Álbum T','Álbum T','2021-05-05','2026-01-01T00:00:00+00:00')",
        (str(pasta_album),),
    )
    conn.execute(
        "INSERT INTO downloads VALUES ('100','track',2,'FLAC',16,44.1,?,"
        "'Artista T','Álbum T','Faixa T','2021-05-05','2026-01-02T00:00:00+00:00')",
        (str(pasta_album / "01. Faixa T.flac"),),
    )
    conn.commit()
    conn.close()


def test_migracao_dedup_qobuz_sem_perda(tmp_path):
    pasta = tmp_path / "Album"
    pasta.mkdir()
    caminho = str(tmp_path / "qobuz_dl.db")
    _dedup_qobuz(caminho, pasta)

    init_db(caminho, VOCAB_QOBUZ)
    rec = get_record(caminho, "a1", "album")
    assert rec["quality"] == 27  # maior qualidade primeiro
    assert rec["bit_depth"] == 24 and rec["sampling_rate"] == 96.0
    assert rec["status"] == "downloaded"
    assert rec["url"] == "https://open.qobuz.com/album/a1"
    assert rec["quality_met"] == 1
    assert rec["title"] is None and rec["downloaded_at"] is None
    assert get_record(caminho, "a1", "album", quality=6)["bit_depth"] == 16
    assert (tmp_path / "qobuz_dl.db.bak").exists()
    conn = sqlite3.connect(caminho)
    pk = [
        r[1]
        for r in sorted(
            (r for r in conn.execute("PRAGMA table_info(downloads)") if r[5]),
            key=lambda r: r[5],
        )
    ]
    conn.close()
    assert pk == ["id", "media_type", "quality"]


def test_migracao_dedup_tidal_sem_perda(tmp_path):
    pasta = tmp_path / "Album"
    pasta.mkdir()
    (pasta / "01. Faixa T.flac").write_bytes(b"x")
    caminho = str(tmp_path / "tidal_dl.db")
    _dedup_tidal(caminho, pasta)

    init_db(caminho, VOCAB_TIDAL)
    rec = get_record(caminho, "99", "album")
    assert rec["quality"] == 4 and rec["title"] == "Álbum T"
    assert rec["downloaded_at"] == "2026-01-01T00:00:00+00:00"
    assert rec["status"] == "downloaded" and rec["url"] == ""
    assert rec["quality_met"] == 0
    # Semântica do tidal: qualidade salva >= pedida conta.
    assert is_downloaded(caminho, "99", "album", quality=4) == str(pasta)
    assert is_downloaded(caminho, "99", "album", quality=5) is None
    assert is_downloaded(caminho, "100", "track", quality=2) is not None


def test_migracao_dedup_legado_v1(tmp_path):
    caminho = str(tmp_path / "qobuz_dl.db")
    conn = sqlite3.connect(caminho)
    conn.execute("CREATE TABLE downloads (id TEXT PRIMARY KEY)")
    conn.executemany("INSERT INTO downloads VALUES (?)", [("x1",), ("x2",)])
    conn.commit()
    conn.close()
    init_db(caminho, VOCAB_QOBUZ)
    rec = get_record(caminho, "x1", "album")
    assert rec["quality"] == 27  # qualidade legada do vocabulário do qobuz


def test_dedup_escrita_stats_e_nome_por_programa(tmp_path):
    assert caminho_dedup(tmp_path, VOCAB_QOBUZ).endswith("qobuz_dl.db")
    assert caminho_dedup(tmp_path, VOCAB_TIDAL).endswith("tidal_dl.db")

    caminho = str(tmp_path / "tidal_dl.db")
    pasta = tmp_path / "Album"
    pasta.mkdir()
    mark_downloaded(
        caminho,
        "7",
        "album",
        quality=4,
        saved_path=str(pasta),
        file_format="FLAC",
        bit_depth=24,
        sampling_rate=96.0,
        artist="Artista",
        album="Álbum",
        title="Álbum",
        release_date="2022-02-02",
        vocabulario=VOCAB_TIDAL,
    )
    # Upsert estreito: regravar sem artista não apaga o artista.
    mark_downloaded(caminho, "7", "album", quality=4, saved_path=str(pasta))
    assert get_record(caminho, "7", "album")["artist"] == "Artista"

    stats = get_stats(caminho)
    assert stats["total"] == 1 and stats["albums"] == 1 and stats["hires"] == 1
    assert stats["by_type"] == {"album": 1}
    assert stats["by_year"] == {"2022": 1}
    assert stats["latest"][0]["title"] == "Álbum"
    assert stats["artist_list"] == ["Artista"]

    assert remove_record(caminho, "7", "album", quality=4) == 1
    mark_downloaded(caminho, "8", "track", quality=2)
    assert purge(caminho) == 1


def test_dedup_registro_obsoleto_some(tmp_path):
    caminho = str(tmp_path / "tidal_dl.db")
    mark_downloaded(
        caminho,
        "7",
        "album",
        quality=4,
        saved_path=str(tmp_path / "sumiu"),
    )
    assert is_downloaded(caminho, "7", "album") is None
    assert get_record(caminho, "7", "album") is None


def test_handle_download_id_compativel_qobuz(tmp_path):
    asyncio.run(_handle_download_id_compativel_qobuz(tmp_path))


async def _handle_download_id_compativel_qobuz(tmp_path):
    pasta = tmp_path / "Album"
    pasta.mkdir()
    caminho = str(tmp_path / "qobuz_dl.db")
    await handle_download_id(
        caminho,
        "a1",
        add_id=True,
        media_type="album",
        quality=27,
        file_format="FLAC",
        quality_met=1,
        bit_depth="24",
        sampling_rate="96",
        saved_path=str(pasta),
        status="downloaded",
        url="https://open.qobuz.com/album/a1",
        artist="Artista",
        album="Álbum",
        vocabulario=VOCAB_QOBUZ,
    )
    achado = await handle_download_id(caminho, "a1", quality=27)
    assert achado == ("a1", str(pasta), "downloaded", "album")
    # Qualidade exata: outra qualidade não casa (semântica do qobuz).
    assert await handle_download_id(caminho, "a1", quality=6) is None
    assert await handle_download_id(None, "a1") is None


def test_upsert_albums_lote_estreito(tmp_path):
    lib = LibraryDB(str(tmp_path / "library.db"), VOCAB_QOBUZ)
    ids = lib.upsert_albums(
        None,
        [
            {"source_album_id": "1", "title": "Um", "artist": "Artista", "upc": "111", "genre": "Rock"},
            {"source_album_id": "2", "title": "Dois", "artist": "Artista", "track_count": 12},
        ],
    )
    assert len(ids) == 2 and ids[0] != ids[1]
    # Lote de novo: título/artista vazios e campo omitido preservam;
    # campo com valor novo (inclusive "") substitui.
    ids2 = lib.upsert_albums(
        None,
        [
            {"source_album_id": "1", "title": "", "artist": "", "genre": ""},
            {"source_album_id": "2", "title": "Dois (remaster)", "artist": "Artista"},
        ],
    )
    assert ids2 == ids
    um = lib.get_album(ids[0])
    assert um["title"] == "Um" and um["artist"] == "Artista"
    assert um["upc"] == "111" and um["genre"] == ""
    dois = lib.get_album(ids[1])
    assert dois["title"] == "Dois (remaster)" and dois["track_count"] == 12
    # upsert individual continua com a mesma semântica estreita.
    assert lib.upsert_album(None, "1", "", "", upc=None, label="Selo") == ids[0]
    um = lib.get_album(ids[0])
    assert um["title"] == "Um" and um["upc"] == "111" and um["label"] == "Selo"


def test_dedup_stats_campos_nulos_e_init_cacheado(tmp_path):
    import os

    from ultra_core.biblioteca import dedup

    caminho = str(tmp_path / "qobuz_dl.db")
    mark_downloaded(caminho, "1", "track", quality=27)
    stats = get_stats(caminho)
    assert stats["total"] == 1
    # Sem formato/bit_depth gravados, as contagens são 0 (não None).
    assert stats["flac"] == 0 and stats["mp3"] == 0 and stats["hires"] == 0
    assert stats["oldest"] is None and stats["newest"] is None

    # Banco trocado por arquivo vazio com o init ainda cacheado: o
    # mark percebe o erro de esquema, inicializa e grava mesmo assim.
    os.remove(caminho)
    Path(caminho).write_bytes(b"")
    with dedup._bancos_wal_lock:
        dedup._bancos_inicializados.add((os.path.abspath(caminho), os.stat(caminho).st_ino))
    mark_downloaded(caminho, "2", "track", quality=27, file_format="FLAC")
    assert get_record(caminho, "2", "track", 27)["file_format"] == "FLAC"


def test_uri_readonly_unc_e_local(tmp_path):
    from ultra_core.biblioteca.dedup import _uri_readonly

    assert (
        _uri_readonly(r"\\servidor\musica nova\qobuz_dl.db")
        == "file:////servidor/musica%20nova/qobuz_dl.db?mode=ro"
    )
    local = tmp_path / "a b.db"
    assert _uri_readonly(str(local)) == local.as_uri() + "?mode=ro"
