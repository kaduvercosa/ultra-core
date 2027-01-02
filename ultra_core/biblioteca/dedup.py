"""Banco de dedup único (``qobuz_dl.db``/``tidal_dl.db``): já baixei isto?

Os dois programas tinham o mesmo papel com esquemas divergentes
(auditoria 1.3):

- qobuz: PK ``(id, quality)``, colunas ``status``/``url``/``quality_met``,
  ``bit_depth``/``sampling_rate`` como TEXT, sem ``title``/``downloaded_at``;
- tidal: PK ``(id, media_type)``, colunas ``title``/``downloaded_at``,
  ``bit_depth`` INTEGER/``sampling_rate`` REAL, sem
  ``status``/``url``/``quality_met``.

O esquema único é a UNIÃO dos dois, com PK ``(id, media_type, quality)``:
representa os dois sem perda (o mesmo item pode existir em várias
qualidades, como no qobuz, e álbum/faixa/vídeo são linhas distintas,
como no tidal). ``bit_depth`` vira INTEGER e ``sampling_rate`` REAL (os
TEXT do qobuz, ``"24"``/``"96"``, convertem pelo affinity do SQLite --
o valor é o mesmo, o tipo fica o do tidal). O nome do arquivo continua
por programa (``VocabularioBiblioteca.nome_arquivo_dedup``): os registros
dos dois não se misturam na mesma pasta.

Migração: abrir um banco antigo com :func:`init_db` (toda escrita chama)
detecta o esquema, faz backup ``.bak`` (como o qobuz já fazia), recria a
tabela no esquema único copiando todas as linhas e confere a contagem
antes de apagar a antiga. É uma migração de mão única no sentido de que
o ``db.py`` ANTIGO do qobuz não deve voltar a escrever no banco migrado
(o ``ON CONFLICT(id, quality)`` dele não casa mais com a PK tripla) --
a adoção troca o módulo junto, como nas outras fases.

Só ``sqlite3`` da biblioteca padrão (sem aiosqlite: uma dependência a
menos no a-Shell). Funções síncronas + wrappers ``a_*`` no executor sqlite dedicado, como
o tidal já fazia.
"""

from __future__ import annotations

import contextlib
import logging
import os
import pathlib
import sqlite3
import threading
import urllib.parse
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from ultra_core.auxiliares.arquivos import atomic_copy
from ultra_core.demora import vigiar
from ultra_core.executores import rodar

if TYPE_CHECKING:
    from ultra_core.biblioteca.modelo import VocabularioBiblioteca

logger = logging.getLogger(__name__)

# Versão do esquema único no PRAGMA user_version (os bancos antigos
# tinham 0; o catálogo library.db tem a sua própria numeração).
DEDUP_SCHEMA_VERSION = 1

COLUNAS = (
    "id",
    "media_type",
    "quality",
    "file_format",
    "quality_met",
    "bit_depth",
    "sampling_rate",
    "saved_path",
    "status",
    "url",
    "artist",
    "album",
    "title",
    "release_date",
    "downloaded_at",
)

_DDL = """
CREATE TABLE downloads (
    id TEXT NOT NULL,
    media_type TEXT NOT NULL DEFAULT 'album',
    quality INTEGER NOT NULL DEFAULT 0,
    file_format TEXT,
    quality_met INTEGER NOT NULL DEFAULT 0,
    bit_depth INTEGER,
    sampling_rate REAL,
    saved_path TEXT,
    status TEXT NOT NULL DEFAULT 'downloaded',
    url TEXT NOT NULL DEFAULT '',
    artist TEXT,
    album TEXT,
    title TEXT,
    release_date TEXT,
    downloaded_at TEXT,
    PRIMARY KEY (id, media_type, quality)
)
"""

_INDICES = (
    "CREATE INDEX IF NOT EXISTS idx_downloads_status ON downloads(status)",
    "CREATE INDEX IF NOT EXISTS idx_downloads_artist ON downloads(artist)",
    "CREATE INDEX IF NOT EXISTS idx_downloads_album ON downloads(album)",
    "CREATE INDEX IF NOT EXISTS idx_downloads_media_type ON downloads(media_type)",
)


def caminho_dedup(diretorio: str | os.PathLike, vocabulario: VocabularioBiblioteca) -> str:
    """Caminho do banco de dedup do programa dentro de ``diretorio``."""
    return os.path.join(os.fspath(diretorio), vocabulario.nome_arquivo_dedup)


# Bancos em que este processo já confirmou o WAL ativo (via init_db):
# só neles synchronous=NORMAL é ajustado nas conexões seguintes. Sem
# a confirmação, synchronous fica no padrão (FULL) -- nunca mais
# fraco que o desenho anterior.
_bancos_wal: set[str] = set()
_bancos_wal_lock = threading.Lock()

# Bancos já inicializados/migrados neste processo, por (caminho,
# inode): mark_downloaded chamava init_db a cada faixa -- conexão,
# PRAGMA table_info, quatro CREATE INDEX IF NOT EXISTS e um
# PRAGMA user_version= (escrita) por registro. O init_db explícito
# continua verificando sempre; só o caminho interno do
# mark_downloaded usa o cache, e qualquer erro de esquema nele
# invalida o cache, roda o init de verdade e tenta uma vez mais
# (banco trocado no lugar, inode reaproveitado etc.).
_bancos_inicializados: set[tuple[str, int]] = set()


def _wal_habilitado() -> bool:
    return (
        os.environ.get(
            "ULTRA_CORE_SQLITE_WAL",
            os.environ.get("QOBUZ_DL_SQLITE_WAL", "1"),
        )
        != "0"
    )


def _uri_readonly(path: str) -> str:
    """URI SQLite somente-leitura com escape, incl. UNC do Windows.

    ``Path.as_uri`` num UNC gera ``file://servidor/...`` e o SQLite
    rejeita autoridade remota; a forma aceita preserva as barras no
    caminho: ``file:////servidor/compartilhamento/...``.
    """
    if path.startswith("\\\\"):
        resto = path.lstrip("\\").replace("\\", "/")
        return "file:////" + urllib.parse.quote(resto, safe="/") + "?mode=ro"
    # as_uri escapa caminho Windows (C:\\...) e espaços/#/?.
    return pathlib.Path(os.path.abspath(path)).as_uri() + "?mode=ro"


@contextlib.contextmanager
def _conn(path: str, *, readonly: bool = False, afirmar_wal: bool = False) -> Iterator[sqlite3.Connection]:
    if readonly:
        uri = _uri_readonly(path)
        conn = sqlite3.connect(uri, uri=True, timeout=30)
    else:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=5000")
        if not readonly and _wal_habilitado():
            # journal_mode=WAL persiste no arquivo: só o init_db o
            # (re)afirma. Nas demais conexões curtas ele era uma ida
            # ao banco por operação sem mudar nada; synchronous é
            # por conexão e continua sendo ajustado aqui. Se o WAL
            # não estiver ativo no arquivo (init ainda não rodou ou
            # falhou), synchronous=NORMAL só afrouxa a durabilidade
            # do journal comum -- por isso ele acompanha a afirmação
            # do WAL no init e, fora dele, só vale porque o init já
            # ligou o WAL neste banco (mark_downloaded garante).
            if afirmar_wal:
                try:
                    linha = conn.execute("PRAGMA journal_mode=WAL").fetchone()
                except sqlite3.DatabaseError:
                    logger.debug("WAL indisponível neste armazenamento", exc_info=True)
                else:
                    if linha and str(linha[0]).lower() == "wal":
                        with _bancos_wal_lock:
                            _bancos_wal.add(os.path.abspath(path))
                        conn.execute("PRAGMA synchronous=NORMAL")
            else:
                with _bancos_wal_lock:
                    wal_ativo = os.path.abspath(path) in _bancos_wal
                if wal_ativo:
                    conn.execute("PRAGMA synchronous=NORMAL")
        with vigiar("acessando biblioteca", motivo="banco"), conn:
            yield conn
    finally:
        conn.close()


def _backup_antes_da_migracao(db_path: str) -> None:
    """Cópia atômica ``.bak`` antes de alterar o schema (herdado do qobuz)."""
    if not os.path.exists(db_path):
        return
    backup = f"{db_path}.bak"
    try:
        atomic_copy(db_path, backup)
    except OSError as exc:
        logger.warning("Backup pré-migração não criado: %s", exc)


def _esquema_atual(conn: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """(colunas, colunas da PK em ordem) da tabela ``downloads`` atual."""
    info = conn.execute("PRAGMA table_info(downloads)").fetchall()
    colunas = [row[1] for row in info]
    pk = [row[1] for row in sorted((r for r in info if r[5]), key=lambda r: r[5])]
    return colunas, pk


def init_db(
    path: str | os.PathLike,
    vocabulario: VocabularioBiblioteca | None = None,
) -> str:
    """Cria o banco no esquema único ou migra o antigo sem perda.

    Devolve o caminho (o ``create_db`` do qobuz devolvia o caminho).
    ``vocabulario`` fornece ``qualidade_padrao_legado`` para o banco v1
    (só ``id``): o qobuz assumia 27; sem vocabulário, 0 (desconhecida).
    """
    db_path = os.fspath(path)
    qualidade_legado = vocabulario.qualidade_padrao_legado if vocabulario else 0
    with _conn(db_path, afirmar_wal=True) as conn:
        colunas, pk = _esquema_atual(conn)
        if not colunas:
            conn.execute(_DDL)
        elif colunas != list(COLUNAS) or pk != ["id", "media_type", "quality"]:
            _backup_antes_da_migracao(db_path)
            logger.info("Migrando banco de dedup para o esquema único...")
            conn.execute("SAVEPOINT migrar_dedup")
            try:
                conn.execute("ALTER TABLE downloads RENAME TO downloads_old")
                conn.execute(_DDL)
                # Expressão por coluna nova: a antiga quando existe, senão
                # o padrão do programa que não tinha a coluna. Banco v1
                # (só id) ganha media_type/quality legados do vocabulário.
                expressoes = []
                for coluna in COLUNAS:
                    if coluna in colunas:
                        expressoes.append(f'"{coluna}"')
                    elif coluna == "media_type":
                        expressoes.append("'album'")
                    elif coluna == "quality":
                        expressoes.append(str(int(qualidade_legado)))
                    elif coluna == "status":
                        expressoes.append("'downloaded'")
                    elif coluna == "url":
                        expressoes.append("''")
                    elif coluna == "quality_met":
                        expressoes.append("0")
                    else:
                        expressoes.append("NULL")
                conn.execute(
                    f"INSERT INTO downloads ({', '.join(COLUNAS)}) "
                    f"SELECT {', '.join(expressoes)} FROM downloads_old "
                    "WHERE id IS NOT NULL"
                )
                antigos = conn.execute("SELECT COUNT(*) FROM downloads_old WHERE id IS NOT NULL").fetchone()[
                    0
                ]
                novos = conn.execute("SELECT COUNT(*) FROM downloads").fetchone()[0]
                if antigos != novos:
                    raise sqlite3.DatabaseError("contagem divergente após migrar o banco de dedup")
                conn.execute("DROP TABLE downloads_old")
            except sqlite3.Error:
                conn.execute("ROLLBACK TO migrar_dedup")
                conn.execute("RELEASE migrar_dedup")
                raise
            conn.execute("RELEASE migrar_dedup")
        for indice in _INDICES:
            conn.execute(indice)
        conn.execute(f"PRAGMA user_version = {DEDUP_SCHEMA_VERSION}")
    try:
        inode = os.stat(db_path).st_ino
    except OSError:
        inode = -1
    with _bancos_wal_lock:
        _bancos_inicializados.add((os.path.abspath(db_path), inode))
    return db_path


def _garantir_init(path: str, vocabulario: VocabularioBiblioteca | None) -> None:
    """init_db só se este processo ainda não inicializou este arquivo."""
    try:
        inode = os.stat(path).st_ino
    except OSError:
        inode = -1
    with _bancos_wal_lock:
        if (os.path.abspath(path), inode) in _bancos_inicializados and inode != -1:
            return
    init_db(path, vocabulario)


def _invalidar_init(path: str) -> None:
    absoluto = os.path.abspath(path)
    with _bancos_wal_lock:
        _bancos_inicializados.difference_update(
            {chave for chave in _bancos_inicializados if chave[0] == absoluto}
        )


# Alias com o nome que o qobuz já usa.
create_db = init_db


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_record(
    path: str,
    item_id: Any,
    media_type: str | None = None,
    quality: int | None = None,
) -> dict | None:
    """Registro do item; sem ``quality``, o de MAIOR qualidade gravada."""
    if not os.path.isfile(path):
        return None
    sql = "SELECT * FROM downloads WHERE id=?"
    args: list[Any] = [str(item_id)]
    if media_type is not None:
        sql += " AND media_type=?"
        args.append(media_type)
    if quality is not None:
        sql += " AND quality=?"
        args.append(int(quality))
    sql += " ORDER BY quality DESC LIMIT 1"
    with _conn(path) as conn:
        row = conn.execute(sql, args).fetchone()
    return dict(row) if row else None


def remove_record(
    path: str,
    item_id: Any,
    media_type: str | None = None,
    quality: int | None = None,
) -> int:
    """Remove registro(s) do item. Devolve quantos saíram."""
    if not os.path.isfile(path):
        return 0
    sql = "DELETE FROM downloads WHERE id=?"
    args: list[Any] = [str(item_id)]
    if media_type is not None:
        sql += " AND media_type=?"
        args.append(media_type)
    if quality is not None:
        sql += " AND quality=?"
        args.append(int(quality))
    with _conn(path) as conn:
        return conn.execute(sql, args).rowcount


def is_downloaded(
    path: str,
    item_id: Any,
    media_type: str = "album",
    quality: int = 0,
    *,
    verificar_caminho: bool = True,
) -> str | None:
    """``saved_path`` se já baixado em qualidade >= ``quality``, senão None.

    Registro cujo caminho sumiu do disco é descartado sozinho (o arquivo
    foi movido/apagado: baixa de novo) -- regra que os dois já tinham.
    """
    rec = get_record(path, item_id, media_type)
    if rec is None:
        return None
    saved = rec.get("saved_path") or ""
    if verificar_caminho and saved and not os.path.exists(saved):
        remove_record(path, item_id, media_type, rec.get("quality"))
        return None
    if int(rec.get("quality") or 0) < int(quality):
        return None
    return saved


def mark_downloaded(
    path: str,
    item_id: Any,
    media_type: str = "album",
    *,
    quality: int = 0,
    saved_path: str | None = None,
    file_format: str | None = None,
    quality_met: int | None = None,
    bit_depth: Any | None = None,
    sampling_rate: Any | None = None,
    status: str | None = None,
    url: str | None = None,
    artist: str | None = None,
    album: str | None = None,
    title: str | None = None,
    release_date: str | None = None,
    downloaded_at: str | None = None,
    vocabulario: VocabularioBiblioteca | None = None,
) -> None:
    """Grava/atualiza o registro ``(id, media_type, quality)``.

    UPSERT estreito, como o do catálogo: campo omitido (None) nunca
    apaga o que já estava gravado. ``downloaded_at`` omitido vira agora.
    """
    _garantir_init(path, vocabulario)
    sql, parametros = _sql_upsert(
        item_id,
        media_type,
        quality,
        {
            "file_format": file_format,
            "quality_met": quality_met,
            "bit_depth": bit_depth,
            "sampling_rate": sampling_rate,
            "saved_path": saved_path,
            "status": status,
            "url": url,
            "artist": artist,
            "album": album,
            "title": title,
            "release_date": release_date,
            "downloaded_at": downloaded_at or _agora(),
        },
    )
    try:
        with _conn(path) as conn:
            conn.execute(sql, parametros)
    except sqlite3.Error:
        # Banco trocado/migrado por fora desde o init cacheado (ou
        # inode reaproveitado por arquivo novo): invalida, inicializa
        # de verdade e tenta uma vez mais. Erro que persistir (disco,
        # corrupção) propaga da segunda tentativa, como antes.
        _invalidar_init(path)
        init_db(path, vocabulario)
        with _conn(path) as conn:
            conn.execute(sql, parametros)


def _sql_upsert(
    item_id: Any, media_type: str, quality: int, valores: Mapping[str, Any]
) -> tuple[str, list[Any]]:
    """UPSERT estreito: campo None nunca apaga o gravado."""
    presentes = {k: v for k, v in valores.items() if v is not None}
    colunas = ["id", "media_type", "quality", *presentes]
    marcas = ", ".join("?" for _ in colunas)
    atualizacoes = ", ".join(f"{k}=excluded.{k}" for k in presentes)
    sql = (
        f"INSERT INTO downloads ({', '.join(colunas)}) VALUES ({marcas}) "
        f"ON CONFLICT(id, media_type, quality) DO UPDATE SET {atualizacoes}"
    )
    return sql, [str(item_id), media_type, int(quality), *presentes.values()]


def _registro_lote(registro: Mapping[str, Any]) -> tuple[str, list[Any]]:
    valores = {
        chave: registro.get(chave) for chave in COLUNAS if chave not in ("id", "media_type", "quality")
    }
    if not valores.get("downloaded_at"):
        valores["downloaded_at"] = _agora()
    return _sql_upsert(
        registro.get("item_id", registro.get("id")),
        str(registro.get("media_type") or "album"),
        int(registro.get("quality") or 0),
        valores,
    )


def mark_downloaded_lote(
    path: str,
    registros: Iterable[Mapping[str, Any]],
    *,
    vocabulario: VocabularioBiblioteca | None = None,
) -> int:
    """``mark_downloaded`` em lote: uma conexão e uma transação só.

    Cada registro é um dict com ``item_id`` (ou ``id``),
    ``media_type``, ``quality`` e os campos opcionais do
    ``mark_downloaded``; campo omitido/None nunca apaga o gravado,
    como no um-a-um. Devolve quantos registros entraram. É o caminho
    de álbum/playlist inteiro: antes eram uma conexão e um commit
    (com fsync do WAL) por faixa.
    """
    comandos = [_registro_lote(registro) for registro in registros]
    if not comandos:
        return 0
    _garantir_init(path, vocabulario)

    def _executar() -> None:
        with _conn(path) as conn:
            # Agrupa só operações CONSECUTIVAS de SQL idêntico para
            # executemany, preservando a ordem de entrada: a mesma
            # PK repetida no lote com campos diferentes tem de
            # terminar com os últimos valores fornecidos, como no
            # um-a-um (agrupar o lote inteiro invertia atualizações).
            # grupo_sql começa vazio e só é executado com grupo
            # não-vazio, quando já é o SQL do grupo (str de verdade).
            grupo_sql = ""
            grupo: list[list[Any]] = []
            for sql, parametros in comandos:
                if sql != grupo_sql and grupo:
                    conn.executemany(grupo_sql, grupo)
                    grupo = []
                grupo_sql = sql
                grupo.append(parametros)
            if grupo:
                conn.executemany(grupo_sql, grupo)

    try:
        _executar()
    except sqlite3.Error:
        _invalidar_init(path)
        init_db(path, vocabulario)
        _executar()
    return len(comandos)


def get_records_lote(
    path: str,
    item_ids: Iterable[Any],
    media_type: str | None = None,
) -> dict[str, dict]:
    """Registro de maior qualidade de cada id, numa consulta só.

    Devolve ``{id: registro}`` só dos ids encontrados -- o
    ``get_record`` em lote para conferir álbum/playlist inteiro sem
    uma conexão por faixa.
    """
    ids = [str(item_id) for item_id in item_ids]
    if not ids or not os.path.isfile(path):
        return {}
    encontrados: dict[str, dict] = {}
    with _conn(path) as conn:
        for inicio in range(0, len(ids), 500):
            bloco = ids[inicio : inicio + 500]
            marcas = ", ".join("?" for _ in bloco)
            sql = f"SELECT * FROM downloads WHERE id IN ({marcas})"
            args: list[Any] = list(bloco)
            if media_type is not None:
                sql += " AND media_type=?"
                args.append(media_type)
            sql += " ORDER BY quality DESC"
            for row in conn.execute(sql, args):
                registro = dict(row)
                encontrados.setdefault(str(registro["id"]), registro)
    return encontrados


def is_downloaded_lote(
    path: str,
    pedidos: Iterable[Mapping[str, Any]],
) -> list[str | None]:
    """``is_downloaded`` em lote: ``saved_path ou None`` por pedido, na ordem.

    Cada pedido: ``item_id`` (ou ``id``), ``media_type`` (padrão
    ``album``, como no um-a-um), ``quality`` e
    ``verificar_caminho`` opcionais, com a mesma regra do um-a-um
    (registro cujo caminho sumiu é descartado pela chave primária
    dele -- aqui, numa transação só para todos os obsoletos do
    lote). A resposta é por pedido, não por ID: álbum e faixa com
    o mesmo ID, ou o mesmo ID em qualidades diferentes, não se
    confundem.
    """
    lista = list(pedidos)
    resultado: list[str | None] = [None] * len(lista)
    if not lista:
        return resultado
    # Uma consulta por media_type presente no lote.
    por_tipo: dict[str, list[int]] = {}
    for indice, pedido in enumerate(lista):
        media_type = str(pedido.get("media_type") or "album")
        por_tipo.setdefault(media_type, []).append(indice)
    obsoletos: list[tuple[str, Any, Any]] = []
    for media_type, indices in por_tipo.items():
        registros = get_records_lote(
            path,
            [lista[i].get("item_id", lista[i].get("id")) for i in indices],
            media_type,
        )
        for indice in indices:
            pedido = lista[indice]
            item_id = str(pedido.get("item_id", pedido.get("id")))
            rec = registros.get(item_id)
            if rec is None:
                continue
            saved = rec.get("saved_path") or ""
            verificar = pedido.get("verificar_caminho", True)
            if verificar and saved and not os.path.exists(saved):
                obsoletos.append((item_id, rec.get("media_type"), rec.get("quality")))
                continue
            if int(rec.get("quality") or 0) < int(pedido.get("quality") or 0):
                continue
            resultado[indice] = saved
    if obsoletos and os.path.isfile(path):
        with _conn(path) as conn:
            conn.executemany(
                "DELETE FROM downloads WHERE id=? AND media_type=? AND quality=?",
                obsoletos,
            )
    return resultado


def _nome_curto_do_caminho(caminho: Any, limite: int = 36) -> str:
    """Só o nome do arquivo/pasta, cortado (aviso legível no a-Shell)."""
    if not caminho:
        return "sem caminho"
    texto = str(caminho).replace("\\", "/").rstrip("/")
    nome = texto.rsplit("/", 1)[-1] or texto
    return nome[: limite - 1] + "…" if len(nome) > limite else nome


def _consultar_exato(path: str, item_id: Any, media_type: str, quality: int) -> tuple | None:
    """Consulta do qobuz: qualidade EXATA + conferência do caminho.

    Devolve ``(id, saved_path, status, media_type)`` ou None. Registro
    sem caminho, ou cujo arquivo/pasta sumiu, é removido e devolve None
    (não comprova que o download ainda existe). Faixa que sumiu avisa;
    álbum que sumiu é só limpeza silenciosa (o download de álbum confere
    faixa por faixa).
    """
    if not os.path.isfile(path):
        return None
    # Uma consulta só, preferindo o media_type pedido: a
    # compatibilidade com o banco antigo do qobuz (PK (id, quality),
    # linha com outro media_type na mesma qualidade) é o desempate,
    # sem a segunda conexão que o fallback fazia.
    with _conn(path) as conn:
        row = conn.execute(
            "SELECT * FROM downloads WHERE id=? AND quality=? ORDER BY (media_type=?) DESC LIMIT 1",
            (str(item_id), int(quality), media_type),
        ).fetchone()
    rec = dict(row) if row else None
    if rec is None:
        return None
    saved = rec.get("saved_path") or ""
    if not saved:
        existe = False
    elif rec.get("media_type") == "track":
        existe = os.path.isfile(saved) and os.path.getsize(saved) > 0
    else:
        existe = os.path.isdir(saved)
    if not existe:
        if rec.get("media_type") == "track":
            logger.warning("Registro obsoleto removido: %s", _nome_curto_do_caminho(saved))
        else:
            logger.debug(
                "Registro de álbum obsoleto removido: %s",
                _nome_curto_do_caminho(saved),
            )
        remove_record(path, item_id, rec.get("media_type"), quality)
        return None
    return (rec["id"], saved, rec.get("status"), rec.get("media_type"))


async def handle_download_id(
    db_path: Any,
    item_id: Any,
    add_id: bool = False,
    media_type: str = "album",
    quality: Any = 0,
    file_format: Any = None,
    quality_met: Any = None,
    bit_depth: Any = None,
    sampling_rate: Any = None,
    saved_path: Any = None,
    status: str | None = None,
    url: Any = None,
    release_date: Any = None,
    artist: Any = None,
    album: Any = None,
    title: Any = None,
    vocabulario: VocabularioBiblioteca | None = None,
) -> Any:
    """Compatível com o ``handle_download_id`` do qobuz, sem aiosqlite.

    ``add_id=True`` grava o download concluído; ``add_id=False`` consulta
    a qualidade EXATA e devolve ``(id, saved_path, status, media_type)``
    ou None (registro obsoleto é removido). Sem ``db_path``, é no-op.
    Roda em thread para não travar o event loop.
    """
    if not db_path:
        return None
    if add_id:
        await rodar(
            "sqlite",
            mark_downloaded,
            db_path,
            item_id,
            media_type,
            quality=int(quality or 0),
            saved_path=saved_path,
            file_format=file_format,
            quality_met=quality_met,
            bit_depth=bit_depth,
            sampling_rate=sampling_rate,
            status=status,
            url=url,
            artist=artist,
            album=album,
            title=title,
            release_date=release_date,
            vocabulario=vocabulario,
        )
        return None
    return await rodar("sqlite", _consultar_exato, db_path, item_id, media_type, int(quality or 0))


def purge(path: str) -> int:
    """Apaga todos os registros. Devolve quantos saíram."""
    if not os.path.isfile(path):
        return 0
    with _conn(path) as conn:
        return conn.execute("DELETE FROM downloads").rowcount


def get_stats(path: str) -> dict:
    """Estatísticas do banco: a união das chaves dos dois ``stats``.

    Chaves do qobuz (``albums``/``tracks``/``hires``/``flac``/``mp3``/
    ``quality_met``/``top_artists``/``formats``/``bit_depths``/
    ``sample_rates``/``oldest``/``newest``/``artist_list``/...) e do
    tidal (``by_type``/``by_format``/``by_year``/``latest``), sobre o
    mesmo banco. Sem banco ou com erro, devolve o dicionário zerado.
    """
    vazio: dict[str, Any] = {
        "total": 0,
        "albums": 0,
        "tracks": 0,
        "hires": 0,
        "flac": 0,
        "mp3": 0,
        "quality_met": 0,
        "quality_not_met": 0,
        "unique_artists": 0,
        "unique_albums": 0,
        "top_artists": [],
        "formats": {},
        "bit_depths": {},
        "sample_rates": {},
        "oldest": None,
        "newest": None,
        "artist_list": [],
        "by_type": {},
        "by_format": {},
        "by_year": {},
        "latest": [],
    }
    if not path or not os.path.isfile(path):
        return vazio
    try:
        with _conn(path, readonly=True) as conn:
            c = conn.cursor()
            # Contagens escalares numa varredura agregada só (eram
            # onze SELECT COUNT/MIN/MAX separados sobre a tabela).
            agregado = c.execute(
                "SELECT COUNT(*), "
                "COALESCE(SUM(media_type='album'), 0), COALESCE(SUM(media_type='track'), 0), "
                "COALESCE(SUM(CAST(bit_depth AS INTEGER) >= 24), 0), "
                "COALESCE(SUM(file_format='FLAC'), 0), COALESCE(SUM(file_format='MP3'), 0), "
                "COALESCE(SUM(quality_met=1), 0), COALESCE(SUM(quality_met=0), 0), "
                "COUNT(DISTINCT CASE WHEN artist IS NOT NULL AND artist != '' THEN artist END), "
                "COUNT(DISTINCT CASE WHEN album IS NOT NULL AND album != '' THEN album END), "
                "MIN(CASE WHEN release_date IS NOT NULL AND release_date != '' THEN release_date END), "
                "MAX(CASE WHEN release_date IS NOT NULL AND release_date != '' THEN release_date END) "
                "FROM downloads"
            ).fetchone()
            total = agregado[0]
            if total == 0:
                return vazio
            (
                _,
                albums,
                tracks,
                hires,
                flac,
                mp3,
                quality_met,
                quality_not_met,
                unique_artists,
                unique_albums,
                oldest,
                newest,
            ) = agregado

            def mapa(sql: str) -> dict:
                return {(r[0] if r[0] not in (None, "") else "?"): r[1] for r in c.execute(sql)}

            return {
                "total": total,
                "albums": albums,
                "tracks": tracks,
                "hires": hires,
                "formats": mapa(
                    "SELECT file_format, COUNT(*) FROM downloads GROUP BY file_format ORDER BY COUNT(*) DESC"
                ),
                "flac": flac,
                "mp3": mp3,
                "quality_met": quality_met,
                "quality_not_met": quality_not_met,
                "unique_artists": unique_artists,
                "unique_albums": unique_albums,
                "top_artists": [
                    (r[0], r[1])
                    for r in c.execute(
                        "SELECT artist, COUNT(*) AS cnt FROM downloads "
                        "WHERE artist IS NOT NULL AND artist != '' "
                        "GROUP BY artist ORDER BY cnt DESC LIMIT 10"
                    )
                ],
                "bit_depths": mapa(
                    "SELECT bit_depth, COUNT(*) FROM downloads "
                    "WHERE bit_depth IS NOT NULL AND bit_depth != '' "
                    "GROUP BY bit_depth ORDER BY CAST(bit_depth AS INTEGER) DESC"
                ),
                "sample_rates": mapa(
                    "SELECT sampling_rate, COUNT(*) FROM downloads "
                    "WHERE sampling_rate IS NOT NULL AND sampling_rate != '' "
                    "GROUP BY sampling_rate ORDER BY CAST(sampling_rate AS REAL) DESC"
                ),
                "oldest": oldest,
                "newest": newest,
                "artist_list": [
                    r[0]
                    for r in c.execute(
                        "SELECT DISTINCT artist FROM downloads "
                        "WHERE artist IS NOT NULL AND artist != '' "
                        "ORDER BY artist COLLATE NOCASE ASC"
                    )
                ],
                "by_type": mapa("SELECT media_type, COUNT(*) FROM downloads GROUP BY media_type"),
                "by_format": mapa(
                    "SELECT file_format, COUNT(*) FROM downloads "
                    "WHERE media_type='track' GROUP BY file_format ORDER BY 2 DESC"
                ),
                "by_year": mapa(
                    "SELECT substr(release_date,1,4) AS y, COUNT(*) FROM downloads "
                    "WHERE media_type='album' AND release_date IS NOT NULL "
                    "AND release_date != '' GROUP BY y ORDER BY y DESC LIMIT 10"
                ),
                "latest": [
                    dict(r)
                    for r in c.execute(
                        "SELECT artist, album, title, media_type, downloaded_at "
                        "FROM downloads ORDER BY downloaded_at DESC LIMIT 5"
                    )
                ],
            }
    except sqlite3.Error:
        return vazio


# -- wrappers assíncronos (como os do tidal) ---------------------------------


async def a_is_downloaded(path: str, item_id: Any, media_type: str = "album", quality: int = 0) -> str | None:
    return await rodar("sqlite", is_downloaded, path, item_id, media_type, quality)


async def a_mark_downloaded(path: str, item_id: Any, media_type: str, **kw: Any) -> None:
    await rodar("sqlite", mark_downloaded, path, item_id, media_type, **kw)


async def a_mark_downloaded_lote(
    path: str,
    registros: Iterable[Mapping[str, Any]],
    *,
    vocabulario: VocabularioBiblioteca | None = None,
) -> int:
    """``mark_downloaded_lote`` no executor sqlite dedicado."""
    return await rodar("sqlite", mark_downloaded_lote, path, list(registros), vocabulario=vocabulario)


async def a_is_downloaded_lote(path: str, pedidos: Iterable[Mapping[str, Any]]) -> list[str | None]:
    """``is_downloaded_lote`` no executor sqlite dedicado."""
    return await rodar("sqlite", is_downloaded_lote, path, list(pedidos))
