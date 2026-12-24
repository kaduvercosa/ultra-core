"""Catálogo local único (``library.db``): favoritos, downloads e artistas.

ORIGEM DA IDEIA
---------------
Portado do modelo de dados do libsync (``backend/models/database.py``): uma
tabela ``albums`` com o que existe no serviço (favoritos) e o estado local de
cada álbum, mais ``sync_runs`` (histórico de sincronizações). É a base dos
comandos ``sync-favorites``, ``scan`` e ``library``.

POR QUE UM BANCO SEPARADO DO BANCO DE DEDUP?
--------------------------------------------
O banco de dedup (``qobuz_dl.db``/``tidal_dl.db``, tabela ``downloads``,
ver ``dedup.py``) é o dedup do downloader e tem formato/contrato próprio.
Este banco
responde a outra pergunta -- "o que eu TENHO na conta vs. o que eu TENHO no
disco?" -- e pode ser apagado a qualquer momento sem perder nada além do cache
(é reconstruído por ``sync-favorites`` + ``scan``).

Decisões herdadas de bugs reais do libsync:
  * ``upsert_album`` é um UPSERT *estreito*: campos omitidos (None) NUNCA
    sobrescrevem um valor já gravado. (No libsync, um upsert ingênuo apagava a
    capa de todo álbum assim que o download terminava.)
  * Estados "em voo" (``queued``/``downloading``) não sobrevivem a um
    reinício -- ``reset_stuck`` os devolve a ``not_downloaded``.

SCHEMA ÚNICO (Fase 3, ultra-core 0.3.0)
---------------------------------------
Base: o schema v5 do qobuz-dl-ultra (``albums`` com 21 colunas,
``sync_runs``, ``followed_artists``/``artist_releases``, WAL e os índices
do qobuz). O tidal-dl-ultra estava na v1 (mesmas ``albums``/``sync_runs``,
um índice só, sem WAL nem tabelas de artistas): abrir um banco v1 aqui
migra de forma ADITIVA para a v6 -- cria o que falta, não apaga nem
reescreve linha nenhuma. Um banco qobuz v5 abre igual (só ganha o carimbo
v6). E a volta também funciona: os programas antigos abrem o banco v6 sem
perda (o schema é o mesmo; tabelas/índices a mais são ignorados) -- é o
que os testes de migração ida-e-volta provam. O ``source`` de cada linha
continua dizendo de qual serviço ela veio; o vocabulário
(``VocabularioBiblioteca``) só fornece o padrão quando quem chama omite.

Só usa ``sqlite3`` da biblioteca padrão (uma conexão curta por operação,
então é seguro chamar pelo executor sqlite dedicado; roda no a-Shell).
"""

from __future__ import annotations

import contextlib
import functools
import logging
import os
import re
import sqlite3
import unicodedata
from collections.abc import Iterable, Iterator
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from ultra_core.demora import vigiar

if TYPE_CHECKING:
    from ultra_core.biblioteca.modelo import VocabularioBiblioteca

logger = logging.getLogger(__name__)

# v6 = schema único da Fase 3 (base: v5 do qobuz; v1 do tidal migra p/ cá).
SCHEMA_VERSION = 6

# Estados possíveis de ``albums.download_status``.
STATUS_NOT_DOWNLOADED = "not_downloaded"
STATUS_QUEUED = "queued"
STATUS_DOWNLOADING = "downloading"
STATUS_COMPLETE = "complete"
STATUS_INCOMPLETE = "incomplete"
STATUS_FAILED = "failed"
IN_FLIGHT_STATUSES = (STATUS_QUEUED, STATUS_DOWNLOADING)

_ALBUM_COLUMNS = (
    "title",
    "artist",
    "track_count",
    "bit_depth",
    "sample_rate",
    "release_date",
    "label",
    "genre",
    "upc",
    "duration_seconds",
    "cover_url",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@functools.lru_cache(maxsize=8192)
def _chave_ordenacao_artista(name: str) -> tuple[str, str]:
    """(nome sem diacríticos, nome casefold) p/ ordenar artistas.

    Cacheada: a lista de seguidos é relida a cada tela/sync e os
    nomes se repetem entre chamadas.
    """
    folded = unicodedata.normalize("NFKD", name.casefold())
    plain = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return plain, name.casefold()


def _release_is_after_cutoff(release_date: Any, seen_at: str, cutoff: str) -> bool:
    """Compara datas Qobuz de precisão variável com a data-base do artista."""
    value = str(release_date or "").strip()
    baseline = str(cutoff or "")
    if value:
        date_match = re.match(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?", value)
        cutoff_match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", baseline)
        if date_match and cutoff_match:
            year, month, day = date_match.groups()
            base_year, base_month, base_day = cutoff_match.groups()
            if day:
                return (year, month, day) >= (base_year, base_month, base_day)
            if month:
                return (year, month) > (base_year, base_month)
            return year > base_year
    # Se o serviço não fornecer uma data utilizável, a primeira observação
    # posterior ao baseline é o único sinal disponível de novidade.
    return bool(baseline and str(seen_at) > baseline)


class AlbumNotFoundError(LookupError):
    """Álbum inexistente no catálogo local."""


class LibraryDB:
    """Acesso ao ``library.db``. Uma conexão curta por chamada."""

    def __init__(
        self,
        path: str | os.PathLike,
        vocabulario: VocabularioBiblioteca | None = None,
        *,
        usar_wal: bool | None = None,
    ):
        self.path = os.fspath(path)
        self.vocabulario = vocabulario
        # WAL ligado por padrão; usar_wal=False (ou ULTRA_CORE_SQLITE_WAL=0,
        # com o nome antigo QOBUZ_DL_SQLITE_WAL aceito) usa o journal comum
        # -- o WAL depende de memória compartilhada (-shm) e de locks de
        # arquivo, que em alguns sandboxes (iOS) podem travar.
        if usar_wal is None:
            usar_wal = (
                os.environ.get(
                    "ULTRA_CORE_SQLITE_WAL",
                    os.environ.get("QOBUZ_DL_SQLITE_WAL", "1"),
                )
                != "0"
            )
        self.usar_wal = usar_wal
        self._wal_ativo = False
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_schema()

    # -- infraestrutura ----------------------------------------------------

    @contextlib.contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA foreign_keys=ON")
            if self._wal_ativo:
                # synchronous é por conexão; journal_mode=WAL persiste
                # no arquivo e só é (re)afirmado no _init_schema --
                # executá-lo em toda conexão curta custava uma ida ao
                # banco por operação sem mudar nada. Só com WAL de
                # fato ativo: sem ele, synchronous fica no padrão
                # (FULL), como era quando o WAL falhava.
                conn.execute("PRAGMA synchronous=NORMAL")
            with vigiar("acessando biblioteca", motivo="banco"), conn:
                # commit/rollback automático; busy_timeout vigiado
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as c:
            try:
                if self.usar_wal:
                    linha = c.execute("PRAGMA journal_mode=WAL").fetchone()
                    self._wal_ativo = bool(linha) and str(linha[0]).lower() == "wal"
            except sqlite3.DatabaseError:
                logger.debug("WAL indisponível neste armazenamento", exc_info=True)
            version = c.execute("PRAGMA user_version").fetchone()[0]
            if version >= SCHEMA_VERSION:
                return
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS albums (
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
                CREATE INDEX IF NOT EXISTS idx_albums_status
                    ON albums (source, download_status);
                CREATE INDEX IF NOT EXISTS idx_albums_artist_title
                    ON albums (artist COLLATE NOCASE, title COLLATE NOCASE);
                CREATE INDEX IF NOT EXISTS idx_albums_removed
                    ON albums (source, removed_from_service);
                CREATE TABLE IF NOT EXISTS sync_runs (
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
                CREATE TABLE IF NOT EXISTS followed_artists (
                    source TEXT NOT NULL,
                    source_artist_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    is_followed INTEGER NOT NULL DEFAULT 1,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    tracking_since_at TEXT,
                    last_reviewed_at TEXT,
                    last_catalog_sync_at TEXT,
                    review_playlist_id TEXT,
                    undo_available INTEGER NOT NULL DEFAULT 0,
                    undo_reviewed_at TEXT,
                    undo_tracking_since_at TEXT,
                    PRIMARY KEY (source, source_artist_id)
                );
                CREATE INDEX IF NOT EXISTS idx_followed_artists_name
                    ON followed_artists (name COLLATE NOCASE);
                CREATE TABLE IF NOT EXISTS artist_releases (
                    source TEXT NOT NULL,
                    source_artist_id TEXT NOT NULL,
                    source_release_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    release_date TEXT,
                    release_type TEXT,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    reviewed_at TEXT,
                    pending_review INTEGER NOT NULL DEFAULT 0,
                    undo_pending INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (source, source_artist_id, source_release_id),
                    FOREIGN KEY (source, source_artist_id)
                        REFERENCES followed_artists(source, source_artist_id)
                );
                CREATE INDEX IF NOT EXISTS idx_artist_releases_pending
                    ON artist_releases (source, source_artist_id, reviewed_at);
                """
            )
            # Migração aditiva: banco antigo (tidal v1 ou variante) ganha
            # qualquer coluna que falte, sem tocar nas linhas existentes.
            for tabela, colunas in (
                (
                    "albums",
                    {
                        "track_count": "INTEGER",
                        "bit_depth": "INTEGER",
                        "sample_rate": "REAL",
                        "release_date": "TEXT",
                        "label": "TEXT",
                        "genre": "TEXT",
                        "upc": "TEXT",
                        "duration_seconds": "INTEGER",
                        "cover_url": "TEXT",
                        "download_status": "TEXT NOT NULL DEFAULT 'not_downloaded'",
                        "downloaded_at": "TEXT",
                        "local_folder_path": "TEXT",
                        "removed_from_service": "INTEGER NOT NULL DEFAULT 0",
                        "added_to_library_at": "TEXT",
                    },
                ),
                (
                    "sync_runs",
                    {
                        "completed_at": "TEXT",
                        "status": "TEXT NOT NULL DEFAULT 'running'",
                        "albums_found": "INTEGER NOT NULL DEFAULT 0",
                        "albums_new": "INTEGER NOT NULL DEFAULT 0",
                        "albums_removed": "INTEGER NOT NULL DEFAULT 0",
                        "albums_downloaded": "INTEGER NOT NULL DEFAULT 0",
                    },
                ),
            ):
                existentes = {row["name"] for row in c.execute(f"PRAGMA table_info({tabela})")}
                for coluna, ddl in colunas.items():
                    if coluna not in existentes:
                        c.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {ddl}")
            artist_columns = {row["name"] for row in c.execute("PRAGMA table_info(followed_artists)")}
            if "tracking_since_at" not in artist_columns:
                c.execute("ALTER TABLE followed_artists ADD COLUMN tracking_since_at TEXT")
            for column, ddl in (
                ("review_playlist_id", "TEXT"),
                ("undo_available", "INTEGER NOT NULL DEFAULT 0"),
                ("undo_reviewed_at", "TEXT"),
                ("undo_tracking_since_at", "TEXT"),
            ):
                if column not in artist_columns:
                    c.execute(f"ALTER TABLE followed_artists ADD COLUMN {column} {ddl}")
            release_columns = {row["name"] for row in c.execute("PRAGMA table_info(artist_releases)")}
            if "undo_pending" not in release_columns:
                c.execute("ALTER TABLE artist_releases ADD COLUMN undo_pending INTEGER NOT NULL DEFAULT 0")
            if "pending_review" not in release_columns:
                c.execute("ALTER TABLE artist_releases ADD COLUMN pending_review INTEGER NOT NULL DEFAULT 0")
            # A migração não converte o histórico v3 em novidades: usa a última
            # sincronização/revisão como baseline e deixa os registros antigos fora da fila.
            c.execute(
                "UPDATE followed_artists SET tracking_since_at="
                "COALESCE(last_reviewed_at, last_catalog_sync_at, first_seen_at) "
                "WHERE tracking_since_at IS NULL"
            )
            unreviewed_releases = c.execute(
                "SELECT r.source, r.source_artist_id, r.source_release_id, "
                "r.release_date, r.first_seen_at, a.last_reviewed_at "
                "FROM artist_releases r JOIN followed_artists a "
                "ON a.source=r.source AND a.source_artist_id=r.source_artist_id "
                "WHERE r.reviewed_at IS NULL AND r.pending_review=0 "
                "AND a.last_reviewed_at IS NOT NULL"
            ).fetchall()
            for release in unreviewed_releases:
                if _release_is_after_cutoff(
                    release["release_date"],
                    release["first_seen_at"],
                    release["last_reviewed_at"],
                ):
                    c.execute(
                        "UPDATE artist_releases SET pending_review=1 "
                        "WHERE source=? AND source_artist_id=? AND source_release_id=?",
                        (
                            release["source"],
                            release["source_artist_id"],
                            release["source_release_id"],
                        ),
                    )
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_artist_releases_pending_state "
                "ON artist_releases (source, source_artist_id, pending_review)"
            )
            c.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _fonte(self, source: str | None) -> str:
        """``source`` explícito, ou o do vocabulário; erro se nenhum dos dois."""
        fonte = source or (self.vocabulario.source if self.vocabulario else None)
        if not fonte:
            raise ValueError("source não informado e LibraryDB sem VocabularioBiblioteca")
        return fonte

    # -- álbuns ------------------------------------------------------------

    def _upsert_album_conn(
        self,
        c: sqlite3.Connection,
        source: str,
        source_album_id: Any,
        title: str,
        artist: str,
        fields: dict[str, Any],
        now: str,
    ) -> int:
        """UPSERT estreito de um álbum numa conexão já aberta."""
        source_album_id = str(source_album_id)
        extras = {k: v for k, v in fields.items() if k in _ALBUM_COLUMNS and v is not None}
        added_at = fields.get("added_to_library_at")
        # SELECT + INSERT/UPDATE: medido mais rápido que o UPSERT
        # único com RETURNING neste esquema (índices de artista/
        # título são mantidos a cada UPDATE do ON CONFLICT), e o
        # ganho do lote vem da transação única, não do comando.
        row = c.execute(
            "SELECT id FROM albums WHERE source=? AND source_album_id=?",
            (source, source_album_id),
        ).fetchone()
        if row is None:
            cols = [
                "source",
                "source_album_id",
                "title",
                "artist",
                "first_seen_at",
                "last_seen_at",
                "added_to_library_at",
            ]
            vals = [source, source_album_id, title or "", artist or "", now, now, added_at or now]
            for k, v in extras.items():
                if k in ("title", "artist"):
                    continue
                cols.append(k)
                vals.append(v)
            marks = ",".join("?" for _ in cols)
            cur = c.execute(f"INSERT INTO albums ({','.join(cols)}) VALUES ({marks})", vals)
            return int(cur.lastrowid or 0)
        sets = ["last_seen_at=?", "removed_from_service=0"]
        vals = [now]
        if title:
            sets.append("title=?")
            vals.append(title)
        if artist:
            sets.append("artist=?")
            vals.append(artist)
        for k, v in extras.items():
            if k in ("title", "artist"):
                continue
            sets.append(f"{k}=?")
            vals.append(v)
        vals.append(row["id"])
        c.execute(f"UPDATE albums SET {', '.join(sets)} WHERE id=?", vals)
        return int(row["id"])

    def upsert_album(
        self,
        source: str | None,
        source_album_id: Any,
        title: str,
        artist: str,
        **fields: Any,
    ) -> int:
        """Insere/atualiza um álbum e devolve o ``id`` local.

        UPSERT *estreito*: só grava campos NÃO-None e nunca mexe em
        ``download_status``/``local_folder_path``/``downloaded_at`` de um álbum
        já existente. Reaparecer na conta zera ``removed_from_service``.
        """
        with self._conn() as c:
            return self._upsert_album_conn(
                c, self._fonte(source), source_album_id, title, artist, fields, _now()
            )

    def upsert_albums(self, source: str | None, albums: Iterable[dict]) -> list[int]:
        """``upsert_album`` em lote: uma conexão e uma transação só.

        Cada item é um dict com ``source_album_id``, ``title`` e
        ``artist`` mais os campos opcionais do ``upsert_album``
        (``track_count``, ``upc``, ``added_to_library_at``...); um
        ``source`` no item sobrescreve o do lote. Devolve os ids
        locais na ordem dos itens. É o caminho do sync de favoritos:
        antes eram uma conexão e um commit por álbum.
        """
        fonte_lote = self._fonte(source) if source else None
        now = _now()
        ids: list[int] = []
        with self._conn() as c:
            for album in albums:
                fields = {
                    k: v
                    for k, v in album.items()
                    if k not in ("source", "source_album_id", "title", "artist")
                }
                ids.append(
                    self._upsert_album_conn(
                        c,
                        self._fonte(album.get("source") or fonte_lote),
                        album.get("source_album_id"),
                        album.get("title") or "",
                        album.get("artist") or "",
                        fields,
                        now,
                    )
                )
        return ids

    def get_album(self, album_id: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM albums WHERE id=?", (album_id,)).fetchone()
        return dict(row) if row else None

    def get_album_by_source_id(self, source: str | None, source_album_id: Any) -> dict | None:
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM albums WHERE source=? AND source_album_id=?",
                (self._fonte(source), str(source_album_id)),
            ).fetchone()
        return dict(row) if row else None

    def get_albums_by_source_ids(
        self, source: str | None, source_album_ids: Iterable[Any]
    ) -> dict[str, dict]:
        """Álbuns por ``source_album_id`` numa consulta só: ``{id: linha}``.

        Conferir favoritos/playlist inteiro sem uma conexão por
        álbum (o ``get_album_by_source_id`` em lote).
        """
        fonte = self._fonte(source)
        ids = [str(item) for item in source_album_ids]
        encontrados: dict[str, dict] = {}
        if not ids:
            return encontrados
        with self._conn() as c:
            for inicio in range(0, len(ids), 500):
                bloco = ids[inicio : inicio + 500]
                marcas = ", ".join("?" for _ in bloco)
                for row in c.execute(
                    f"SELECT * FROM albums WHERE source=? AND source_album_id IN ({marcas})",
                    [fonte, *bloco],
                ):
                    encontrados[str(row["source_album_id"])] = dict(row)
        return encontrados

    def get_albums(
        self,
        source: str | None = None,
        status: str | None = None,
        *,
        include_removed: bool = True,
        limit: int | None = None,
    ) -> list[dict]:
        sql = "SELECT * FROM albums WHERE 1=1"
        args: list[Any] = []
        if source:
            sql += " AND source=?"
            args.append(source)
        if status:
            sql += " AND download_status=?"
            args.append(status)
        if not include_removed:
            sql += " AND removed_from_service=0"
        sql += " ORDER BY artist COLLATE NOCASE, title COLLATE NOCASE"
        if limit:
            sql += " LIMIT ?"
            args.append(int(limit))
        with self._conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def get_all_albums_for_index(self, source: str | None = None) -> list[dict]:
        """Linhas leves usadas para montar o índice de matching do ``scan``."""
        return self.get_albums(source, include_removed=True)

    # -- artistas seguidos e revisão de lançamentos ------------------------

    def sync_followed_artists(self, source: str | None, artists: Iterable[dict]) -> int:
        """Atualiza artistas seguidos; só deve ser chamado após paginação completa."""
        source = self._fonte(source)
        now = _now()
        parsed = {
            str(a["source_artist_id"]): str(a.get("name") or "Unknown")
            for a in artists
            if a.get("source_artist_id") not in (None, "")
        }
        with self._conn() as c:
            c.executemany(
                "INSERT INTO followed_artists "
                "(source, source_artist_id, name, is_followed, first_seen_at, last_seen_at) "
                "VALUES (?, ?, ?, 1, ?, ?) "
                "ON CONFLICT(source, source_artist_id) DO UPDATE SET "
                "name=excluded.name, is_followed=1, last_seen_at=excluded.last_seen_at",
                [(source, artist_id, name, now, now) for artist_id, name in parsed.items()],
            )
            rows = c.execute(
                "SELECT source_artist_id FROM followed_artists WHERE source=? AND is_followed=1",
                (source,),
            ).fetchall()
            c.executemany(
                "UPDATE followed_artists SET is_followed=0 WHERE source=? AND source_artist_id=?",
                [(source, row["source_artist_id"]) for row in rows if row["source_artist_id"] not in parsed],
            )
        return len(parsed)

    def record_artist_releases(self, source: str | None, artist_id: Any, releases: Iterable[dict]) -> int:
        """Registra lançamentos e retorna quantos novos entraram na fila de revisão."""
        source = self._fonte(source)
        artist_id = str(artist_id)
        now = _now()
        newly_pending = 0
        with self._conn() as c:
            # BEGIN IMMEDIATE: a leitura dos já existentes e o lote
            # abaixo são uma unidade -- sem ele, outro processo
            # inserindo no meio faria a contagem de novos divergir.
            c.execute("BEGIN IMMEDIATE")
            artist = c.execute(
                "SELECT tracking_since_at, last_reviewed_at, last_catalog_sync_at "
                "FROM followed_artists WHERE source=? AND source_artist_id=?",
                (source, artist_id),
            ).fetchone()
            if artist is None:
                return 0
            cutoff = (
                artist["tracking_since_at"] or artist["last_reviewed_at"] or artist["last_catalog_sync_at"]
            )
            first_catalog = cutoff is None
            if first_catalog:
                cutoff = now
                c.execute(
                    "UPDATE followed_artists SET tracking_since_at=? WHERE source=? AND source_artist_id=?",
                    (cutoff, source, artist_id),
                )
            existentes = {
                row[0]
                for row in c.execute(
                    "SELECT source_release_id FROM artist_releases WHERE source=? AND source_artist_id=?",
                    (source, artist_id),
                )
            }
            linhas: list[tuple] = []
            vistos: set[str] = set()
            for release in releases:
                release_id = release.get("source_release_id")
                if release_id in (None, ""):
                    continue
                release_id = str(release_id)
                pending = (
                    0
                    if first_catalog
                    else int(_release_is_after_cutoff(release.get("release_date"), now, str(cutoff)))
                )
                if pending and release_id not in existentes and release_id not in vistos:
                    newly_pending += 1
                vistos.add(release_id)
                linhas.append(
                    (
                        source,
                        artist_id,
                        release_id,
                        str(release.get("title") or "Unknown"),
                        release.get("release_date"),
                        release.get("release_type"),
                        now,
                        now,
                        pending,
                    )
                )
            # Um UPSERT por lançamento (antes: INSERT OR IGNORE +
            # UPDATE, dois comandos): no conflito, título/last_seen
            # atualizam e data/tipo só com valor novo -- pending_review
            # e first_seen_at do registro existente ficam como estão.
            c.executemany(
                "INSERT INTO artist_releases "
                "(source, source_artist_id, source_release_id, title, release_date, "
                "release_type, first_seen_at, last_seen_at, pending_review) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(source, source_artist_id, source_release_id) DO UPDATE SET "
                "title=excluded.title, "
                "release_date=COALESCE(excluded.release_date, artist_releases.release_date), "
                "release_type=COALESCE(excluded.release_type, artist_releases.release_type), "
                "last_seen_at=excluded.last_seen_at",
                linhas,
            )
            c.execute(
                "UPDATE followed_artists SET last_catalog_sync_at=? WHERE source=? AND source_artist_id=?",
                (now, source, artist_id),
            )
        return newly_pending

    def get_followed_artists(self, source: str | None = None) -> list[dict]:
        sql = (
            "SELECT a.*, (SELECT COUNT(*) FROM artist_releases r "
            "WHERE r.source=a.source AND r.source_artist_id=a.source_artist_id "
            "AND r.pending_review=1) AS pending_count "
            "FROM followed_artists a WHERE a.is_followed=1"
        )
        args: list[Any] = []
        if source:
            sql += " AND a.source=?"
            args.append(source)
        sql += " ORDER BY a.name COLLATE NOCASE, a.source_artist_id"
        with self._conn() as c:
            artists = [dict(row) for row in c.execute(sql, args).fetchall()]

        def sort_key(artist: dict) -> tuple[str, str, str]:
            plain, folded = _chave_ordenacao_artista(str(artist.get("name") or ""))
            return plain, folded, str(artist.get("source_artist_id") or "")

        return sorted(artists, key=sort_key)

    def get_artist_releases(
        self, source: str | None, artist_id: Any, *, pending_only: bool = False
    ) -> list[dict]:
        sql = "SELECT * FROM artist_releases WHERE source=? AND source_artist_id=?"
        args: list[Any] = [self._fonte(source), str(artist_id)]
        if pending_only:
            sql += " AND pending_review=1"
        sql += " ORDER BY COALESCE(release_date, '') DESC, title COLLATE NOCASE"
        with self._conn() as c:
            return [dict(row) for row in c.execute(sql, args).fetchall()]

    def mark_artist_reviewed(self, source: str | None, artist_id: Any) -> bool:
        """Marca como conferidos os lançamentos pendentes encontrados até agora.

        Guarda o estado anterior (um nível) para ``unmark_artist_reviewed``
        poder desfazer, inclusive quais lançamentos estavam pendentes.
        """
        source = self._fonte(source)
        now = _now()
        with self._conn() as c:
            previous = c.execute(
                "SELECT last_reviewed_at, tracking_since_at FROM followed_artists "
                "WHERE source=? AND source_artist_id=? AND is_followed=1",
                (source, str(artist_id)),
            ).fetchone()
            if previous is None:
                return False
            c.execute(
                "UPDATE followed_artists SET last_reviewed_at=?, tracking_since_at=?, "
                "undo_available=1, undo_reviewed_at=?, undo_tracking_since_at=? "
                "WHERE source=? AND source_artist_id=?",
                (
                    now,
                    now,
                    previous["last_reviewed_at"],
                    previous["tracking_since_at"],
                    source,
                    str(artist_id),
                ),
            )
            c.execute(
                "UPDATE artist_releases SET undo_pending=pending_review "
                "WHERE source=? AND source_artist_id=?",
                (source, str(artist_id)),
            )
            c.execute(
                "UPDATE artist_releases SET reviewed_at=?, pending_review=0 "
                "WHERE source=? AND source_artist_id=?",
                (now, source, str(artist_id)),
            )
        return True

    def unmark_artist_reviewed(self, source: str | None, artist_id: Any) -> bool:
        """Desfaz a última conferência do artista (a playlist não é tocada).

        Restaura a data da conferência anterior e os lançamentos que estavam
        pendentes. Sem estado guardado (conferido antes deste recurso), só
        limpa a data da conferência. Devolve False se o artista não estiver
        seguido ou não estiver conferido.
        """
        source = self._fonte(source)
        with self._conn() as c:
            row = c.execute(
                "SELECT last_reviewed_at, undo_available, undo_reviewed_at, "
                "undo_tracking_since_at FROM followed_artists "
                "WHERE source=? AND source_artist_id=? AND is_followed=1",
                (source, str(artist_id)),
            ).fetchone()
            if row is None or not row["last_reviewed_at"]:
                return False
            if row["undo_available"]:
                restored = c.execute(
                    "UPDATE artist_releases SET pending_review=1, reviewed_at=NULL, "
                    "undo_pending=0 WHERE source=? AND source_artist_id=? "
                    "AND undo_pending=1",
                    (source, str(artist_id)),
                ).rowcount
                # Sem lançamentos de volta à fila, o artista tem de aparecer como
                # não conferido; com eles, volta a data da conferência anterior.
                c.execute(
                    "UPDATE followed_artists SET last_reviewed_at=?, "
                    "tracking_since_at=COALESCE(?, tracking_since_at), "
                    "undo_available=0, undo_reviewed_at=NULL, "
                    "undo_tracking_since_at=NULL "
                    "WHERE source=? AND source_artist_id=?",
                    (
                        row["undo_reviewed_at"] if restored else None,
                        row["undo_tracking_since_at"],
                        source,
                        str(artist_id),
                    ),
                )
            else:
                c.execute(
                    "UPDATE followed_artists SET last_reviewed_at=NULL WHERE source=? AND source_artist_id=?",
                    (source, str(artist_id)),
                )
        return True

    def set_artist_review_playlist(self, source: str | None, artist_id: Any, playlist_id: Any) -> bool:
        """Guarda o id da playlist de controle do artista (None limpa)."""
        source = self._fonte(source)
        with self._conn() as c:
            cur = c.execute(
                "UPDATE followed_artists SET review_playlist_id=? WHERE source=? AND source_artist_id=?",
                (
                    None if playlist_id in (None, "") else str(playlist_id),
                    source,
                    str(artist_id),
                ),
            )
        return bool(cur.rowcount)

    # -- estado de download ------------------------------------------------

    def update_status(self, album_id: int, status: str) -> None:
        with self._conn() as c:
            c.execute("UPDATE albums SET download_status=? WHERE id=?", (status, album_id))

    def set_download_state(
        self,
        album_id: int,
        *,
        downloaded: bool,
        downloaded_at: str | None = None,
        local_folder_path: str | None = None,
        status: str | None = None,
    ) -> dict:
        """Marca (ou desmarca) um álbum como baixado. Devolve a linha anterior.

        ``local_folder_path=None`` preserva o caminho já gravado ao MARCAR; ao
        desmarcar, o caminho é limpo.
        """
        with self._conn() as c:
            # Leitura da linha anterior e escrita na mesma conexão/
            # transação (antes: get_album abria outra conexão).
            row = c.execute("SELECT * FROM albums WHERE id=?", (album_id,)).fetchone()
            if row is None:
                raise AlbumNotFoundError(f"Álbum {album_id} não encontrado")
            old = dict(row)
            if downloaded:
                c.execute(
                    "UPDATE albums SET download_status=?, downloaded_at=?, "
                    "local_folder_path=COALESCE(?, local_folder_path) WHERE id=?",
                    (
                        status or STATUS_COMPLETE,
                        downloaded_at or _now(),
                        local_folder_path,
                        album_id,
                    ),
                )
            else:
                c.execute(
                    "UPDATE albums SET download_status=?, downloaded_at=NULL, "
                    "local_folder_path=NULL WHERE id=?",
                    (status or STATUS_NOT_DOWNLOADED, album_id),
                )
        return old

    def set_local_folder(self, album_id: int, path: str | None) -> None:
        """Grava só o caminho local (sem mexer no status)."""
        with self._conn() as c:
            c.execute("UPDATE albums SET local_folder_path=? WHERE id=?", (path, album_id))

    def reset_stuck(self, source: str | None = None) -> int:
        """Devolve ``queued``/``downloading`` a ``not_downloaded`` (artefato de reinício)."""
        sql = "UPDATE albums SET download_status=? WHERE download_status IN (?, ?)"
        args: list[Any] = [STATUS_NOT_DOWNLOADED, *IN_FLIGHT_STATUSES]
        if source:
            sql += " AND source=?"
            args.append(source)
        with self._conn() as c:
            return c.execute(sql, args).rowcount

    def mark_removed(self, source: str | None, present_ids: Iterable[Any]) -> list[dict]:
        """Marca como ``removed_from_service`` tudo que não está em ``present_ids``.

        Devolve as linhas *recém* marcadas (as que estavam ativas antes).
        """
        source = self._fonte(source)
        present = {str(i) for i in present_ids}
        removed: list[dict] = []
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM albums WHERE source=? AND removed_from_service=0",
                (source,),
            ).fetchall()
            removed = [dict(r) for r in rows if r["source_album_id"] not in present]
            c.executemany(
                "UPDATE albums SET removed_from_service=1 WHERE id=?",
                [(r["id"],) for r in removed],
            )
        return removed

    # -- relatórios --------------------------------------------------------

    def status_counts(self) -> list[dict]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT source, download_status, COUNT(*) AS cnt FROM albums "
                "GROUP BY source, download_status ORDER BY source, download_status"
            ).fetchall()
        return [dict(r) for r in rows]

    def stuck_albums(self) -> list[dict]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM albums WHERE download_status IN (?, ?) ORDER BY id",
                IN_FLIGHT_STATUSES,
            ).fetchall()
        return [dict(r) for r in rows]

    def complete_without_folder(self) -> list[dict]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM albums WHERE download_status=? "
                "AND (local_folder_path IS NULL OR local_folder_path='')",
                (STATUS_COMPLETE,),
            ).fetchall()
        return [dict(r) for r in rows]

    # -- histórico de sync -------------------------------------------------

    def create_sync_run(self, source: str | None = None) -> int:
        source = self._fonte(source)
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO sync_runs (source, started_at) VALUES (?, ?)",
                (source, _now()),
            )
            return int(cur.lastrowid or 0)

    def complete_sync_run(
        self,
        run_id: int,
        *,
        albums_found: int,
        albums_new: int,
        albums_removed: int = 0,
        albums_downloaded: int = 0,
    ) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE sync_runs SET status='complete', completed_at=?, albums_found=?, "
                "albums_new=?, albums_removed=?, albums_downloaded=? WHERE id=?",
                (
                    _now(),
                    albums_found,
                    albums_new,
                    albums_removed,
                    albums_downloaded,
                    run_id,
                ),
            )

    def update_sync_run_downloaded(self, run_id: int, albums_downloaded: int) -> None:
        """Update the downloaded-album count for a synchronization run."""
        with self._conn() as c:
            c.execute(
                "UPDATE sync_runs SET albums_downloaded=? WHERE id=?",
                (albums_downloaded, run_id),
            )

    def _finish_run(self, run_id: int, status: str) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE sync_runs SET status=?, completed_at=? WHERE id=?",
                (status, _now(), run_id),
            )

    def fail_sync_run(self, run_id: int) -> None:
        self._finish_run(run_id, "failed")

    def interrupt_sync_run(self, run_id: int) -> None:
        self._finish_run(run_id, "interrupted")

    def get_sync_history(self, source: str | None = None, limit: int = 10) -> list[dict]:
        sql = "SELECT * FROM sync_runs"
        args: list[Any] = []
        if source:
            sql += " WHERE source=?"
            args.append(source)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(int(limit))
        with self._conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]
