"""
Gera o relatorio de downloads (album/faixa/playlist) -- compartilhado.

Extraído do ``postprocess.py`` do qobuz-dl-ultra para o núcleo: o mesmo
``.report.json``/``report.html``/``collection_index.jsonl`` nos dois
programas, com o vocabulário do serviço nos dados (título, URL, IDs).
Eventos são injetáveis (``eventos=``): o qobuz emite daqui, como sempre;
o tidal já emite do downloader dele e passa ``None`` p/ não duplicar.

.report.json (arquivo oculto, prefixo com ponto) e' a fonte de verdade
-- lido e reescrito a cada faixa que termina, sob lock por pasta, pra
suportar downloads em paralelo sem duplicar/perder entradas. Fica
escondido de proposito: ninguem deveria abrir esse arquivo na mao,
so' existe pra alimentar o report.html. O report.html e' gerado na
finalizacao do album (ver _save_report), como a "vitrine" visivel pra
abrir no navegador -- nunca e' lido de volta, entao uma falha ao
gera-lo nunca derruba o download em si (so' loga e segue).
"""

import asyncio
import copy
import errno
import json
import logging
import os
import threading
from collections import OrderedDict, deque
from collections.abc import Callable
from contextvars import ContextVar
from datetime import datetime
from typing import Any

from ultra_core.auxiliares.arquivos import atomic_write_json, atomic_write_text
from ultra_core.executores import rodar

logger = logging.getLogger(__name__)

_renderizar_report_html: Callable[[dict[Any, Any]], str] | None
_render_html_context: ContextVar[bool] = ContextVar("render_html_context", default=False)

try:
    from ultra_core.auxiliares.report_viewer import (
        renderizar_html as _renderizar_report_html,
    )
except ImportError as e:
    # Falha visível, nunca silenciosa: sem o visualizador o report.html
    # simplesmente não é gerado -- loga uma vez, na inicialização.
    _renderizar_report_html = None
    logger.warning(
        "report.html desativado: nao foi possivel importar "
        "ultra_core.auxiliares.report_viewer (%s). Verifique se o "
        "ultra-core foi reinstalado.",
        e,
    )

REPORT_FILENAME = ".report.json"
_NO_PROCESS_LOCK = object()


class _PedidoAtualizacao:
    """Uma chamada de ``update_track_status`` aguardando o lote da pasta."""

    __slots__ = ("dados", "futuro")

    def __init__(self, dados: dict[str, Any], futuro: "asyncio.Future[dict]"):
        self.dados = dados
        self.futuro = futuro


class _ReportLock:
    """Lock reutilizável que combina exclusão local e interprocesso.

    Também guarda a fila de coalescência da pasta: chamadas de
    ``update_track_status`` que chegam enquanto um lote está sendo
    gravado (ou aguardando o lock) entram na fila e são aplicadas
    juntas, numa leitura/gravação só, pelo líder da fila. Cada
    chamada só retorna depois que o lote dela foi gravado (fsync),
    então a durabilidade por faixa é a mesma de antes -- o que some
    é a reescrita do JSON inteiro por faixa em rajadas paralelas.
    """

    def __init__(self, path: str):
        self.path = path
        self.local_lock = asyncio.Lock()
        self.process_handle: Any | None = None
        self.fila: deque[_PedidoAtualizacao] = deque()
        self.lider_ativo = False

    async def __aenter__(self) -> "_ReportLock":
        await self.local_lock.acquire()
        try:
            self.process_handle = await _acquire_process_lock(self.path)
        except BaseException:
            self.local_lock.release()
            raise
        return self

    async def __aexit__(self, _exc_type: Any, _exc: Any, _traceback: Any) -> None:
        handle = self.process_handle
        self.process_handle = None
        try:
            if handle is not None:
                await _release_process_lock_async(handle)
        finally:
            self.local_lock.release()


_locks: dict[str, _ReportLock] = {}
_locks_guard = asyncio.Lock()


# ============================================================================
# INFRAESTRUTURA
# ============================================================================


async def _get_lock(path: str) -> _ReportLock:
    """Lock local e interprocesso para impedir atualizacoes perdidas."""
    # Caminho rápido sem o guard: no event loop, dict.get é atômico e
    # lock já criado nunca é trocado/removido, então devolver direto é
    # seguro e evita serializar pastas diferentes no guard a cada
    # faixa. Só a criação (uma vez por pasta) passa pelo guard, com
    # dupla checagem para duas tasks estreando a mesma pasta.
    lock = _locks.get(path)
    if lock is not None:
        return lock
    async with _locks_guard:
        lock = _locks.get(path)
        if lock is None:
            lock = _ReportLock(path)
            _locks[path] = lock
        return lock


def _try_acquire_process_lock(path: str) -> Any:
    """Tenta adquirir lock exclusivo sem bloquear a thread do event loop."""
    lock_path = f"{path}.lock"
    try:
        os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
        # O handle é o lock: vive até _release_process_lock fechar.
        handle = open(lock_path, "a+b")  # noqa: SIM115
    except OSError as exc:
        logger.debug(
            "Lock interprocesso indisponível em %s; usando lock local: %s",
            lock_path,
            exc,
        )
        return _NO_PROCESS_LOCK
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            locking_name = "locking"
            lock_mode_name = "LK_NBLCK"
            locking = getattr(msvcrt, locking_name)
            lock_mode = getattr(msvcrt, lock_mode_name)
            locking(handle.fileno(), lock_mode, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except OSError as exc:
        handle.close()
        if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            return None
        logger.debug(
            "Lock interprocesso indisponível em %s; usando lock local: %s",
            lock_path,
            exc,
        )
        return _NO_PROCESS_LOCK


def _release_process_lock(handle: Any) -> None:
    if handle is _NO_PROCESS_LOCK:
        return
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            locking_name = "locking"
            lock_mode_name = "LK_UNLCK"
            locking = getattr(msvcrt, locking_name)
            lock_mode = getattr(msvcrt, lock_mode_name)
            locking(handle.fileno(), lock_mode, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


async def _acquire_process_lock(path: str) -> Any:
    handle = None
    while handle is None:
        acquire_task = asyncio.create_task(rodar("disco", _try_acquire_process_lock, path))
        try:
            handle = await asyncio.shield(acquire_task)
        except asyncio.CancelledError:
            handle = await acquire_task
            if handle is not None:
                await rodar("disco", _release_process_lock, handle)
            raise
        if handle is None:
            await asyncio.sleep(0.05)
    return handle


async def _release_process_lock_async(handle: Any) -> None:
    release_task = asyncio.create_task(rodar("disco", _release_process_lock, handle))
    try:
        await asyncio.shield(release_task)
    except asyncio.CancelledError:
        await release_task
        raise


async def _aguardar_coletando(coro: Any) -> tuple[Any, BaseException | None, BaseException | None]:
    """Aguarda a coroutine terminar e devolve (resultado, interrupção, erro).

    Cancelamento/Ctrl+C de quem chama não interrompe o trabalho nem
    se perde: ele é devolvido como ``interrupção`` depois que a
    thread conclui, para o lock da pasta nunca ser liberado com
    leitura/gravação ainda em andamento (a próxima atualização leria
    o relatório pela metade e perderia esta). O erro do próprio
    trabalho vem em ``erro``, sem encobrir uma interrupção já
    recebida (cancelar e depois falhar o disco não vira OSError para
    quem chamou), salvo interrupção nova mais forte
    (Ctrl+C/SystemExit) que não seja o próprio erro da tarefa.
    """
    tarefa = asyncio.create_task(coro)
    interrupcao: BaseException | None = None
    while True:
        try:
            resultado = await asyncio.shield(tarefa)
            return resultado, interrupcao, None
        except GeneratorExit:
            raise
        except BaseException as exc:
            if tarefa.done():
                erro_tarefa = exc if tarefa.cancelled() else tarefa.exception()
                if isinstance(exc, (KeyboardInterrupt, SystemExit)) and exc is not erro_tarefa:
                    interrupcao = exc
                return None, interrupcao, erro_tarefa
            if interrupcao is None or isinstance(exc, (KeyboardInterrupt, SystemExit)):
                interrupcao = exc


async def _aguardar_inteiro(coro: Any) -> Any:
    """``_aguardar_coletando`` propagando interrupção/erro, como sempre."""
    resultado, interrupcao, erro = await _aguardar_coletando(coro)
    if interrupcao is not None:
        raise interrupcao
    if erro is not None:
        raise erro
    return resultado


def _now_iso() -> str:
    """
    Retorna data/hora atual no fuso LOCAL da máquina, em ISO 8601 (com o
    offset UTC embutido, ex.: "-03:00" ou "+01:00").

    ANTES: cravava timezone(timedelta(hours=-3), name="BRT") direto no
    código -- funcionava certo só pra quem está no fuso de Brasília,
    mostrando hora errada no relatório de qualquer outro fuso. Sem
    argumento, datetime.now() pega a hora local do sistema; astimezone()
    (sem argumento também) anexa o offset UTC correspondente a esse fuso
    local, automaticamente, em qualquer máquina/fuso onde o programa rodar.
    """
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _load_report(path: str) -> dict:
    """Le o JSON existente ou retorna um dicionario vazio."""
    if not os.path.isfile(path):
        return {}

    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("Relatorio ilegivel em %s; sera recriado (%s)", path, exc)
        return {}


def _atomic_write_json(path: str, data: Any) -> None:
    """Grava o .report.json de forma atômica, compacto.

    O arquivo é oculto e só é lido de volta por ``json.load`` (a
    vitrine legível é o report.html): indentar custava o encoder
    Python puro do ``json`` a cada faixa -- medido 4,9x mais lento
    que o compacto num relatório de 500 faixas, com arquivo 39%
    maior para gravar e fsyncar sob o lock da pasta. O conteúdo
    (dados) é exatamente o mesmo; muda só o espaço em branco.
    Relatório antigo indentado continua sendo lido normalmente.
    """
    atomic_write_json(path, data, ensure_ascii=False, indent=None, separators=(",", ":"))


def _norm_id(value: Any) -> str | None:
    """Converte ID em texto normalizado."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


# ============================================================================
# CACHE DO RELATÓRIO EM MEMÓRIA
# ============================================================================
#
# Cada faixa relia e reparseava o .report.json inteiro (e reorganizava
# os campos) sob o lock da pasta: O(n²) numa playlist. O cache guarda
# o relatório já organizado + o índice id→faixa da última gravação
# deste processo, validado pela assinatura do arquivo (inode, mtime,
# tamanho) conferida sob o lock interprocesso a cada uso: outro
# processo (ou edição manual) que regrave o arquivo muda a assinatura
# -- a escrita atômica troca o inode -- e o cache é descartado e
# relido do disco. A gravação continua acontecendo a cada lote/faixa
# com fsync, como sempre: o cache só evita reler/reorganizar, nunca
# adia durabilidade. Qualquer falha de mutação/gravação invalida a
# entrada, para estado não gravado nunca ser reaproveitado.
# Limitado (LRU) para não acumular relatórios de todos os álbuns da
# sessão; a entrada em uso é referenciada por quem está com o lock,
# então despejar outra pasta nunca quebra uma atualização em curso.

_CACHE_MAXIMO = 16


class _CacheRelatorio:
    __slots__ = ("assinatura", "fragmentos", "indice", "report")

    def __init__(
        self, report: dict, indice: dict, assinatura: tuple | None, fragmentos: dict | None = None
    ):
        self.report = report
        self.indice = indice
        self.assinatura = assinatura
        # JSON já serializado de cada faixa (id do dict -> texto):
        # gravar a faixa seguinte não reserializa as 499 anteriores.
        self.fragmentos = fragmentos if fragmentos is not None else {}


_cache_relatorios: OrderedDict[str, _CacheRelatorio] = OrderedDict()
_cache_lock = threading.Lock()


def _assinatura_arquivo(path: str) -> tuple | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _indice_faixas(report: dict) -> dict:
    """id normalizado → primeira faixa com esse id (como a busca linear)."""
    indice: dict = {}
    for faixa in report.get("faixas") or []:
        if isinstance(faixa, dict):
            indice.setdefault(_norm_id(faixa.get("id")), faixa)
    return indice


def _cache_obter(path: str) -> _CacheRelatorio | None:
    """Entrada do cache se a assinatura ainda casa com o disco."""
    assinatura = _assinatura_arquivo(path)
    if assinatura is None:
        return None
    with _cache_lock:
        entrada = _cache_relatorios.get(path)
        if entrada is None or entrada.assinatura != assinatura:
            return None
        _cache_relatorios.move_to_end(path)
        return entrada


def _cache_guardar(path: str, report: dict, indice: dict, fragmentos: dict | None = None) -> None:
    entrada = _CacheRelatorio(report, indice, _assinatura_arquivo(path), fragmentos)
    with _cache_lock:
        _cache_relatorios[path] = entrada
        _cache_relatorios.move_to_end(path)
        while len(_cache_relatorios) > _CACHE_MAXIMO:
            _cache_relatorios.popitem(last=False)


def _cache_invalidar(path: str) -> None:
    with _cache_lock:
        _cache_relatorios.pop(path, None)


def _carregar_relatorio(path: str) -> tuple[dict, dict, bool, dict]:
    """(relatório, índice, veio_do_cache, fragmentos) p/ mutação sob o lock.

    Do cache, o relatório já vem organizado (ordem de campos da
    última gravação); do disco, quem grava reorganiza e o resultado
    organizado vira a nova entrada do cache.
    """
    entrada = _cache_obter(path)
    if entrada is not None:
        return entrada.report, entrada.indice, True, entrada.fragmentos
    report = _load_report(path)
    return report, _indice_faixas(report), False, {}


def _formatar_artistas(valor: Any) -> str:
    """Converte artista individual ou lista em texto separado por virgulas."""
    if valor is None:
        return ""
    if isinstance(valor, (list, tuple, set)):
        return ", ".join(str(item).strip() for item in valor if str(item).strip())
    return str(valor).strip()


def _lista_artistas(valor: Any) -> list[str]:
    """Converte artista individual, lista ou texto CSV em lista limpa."""
    if valor is None:
        return []
    if isinstance(valor, (list, tuple, set)):
        return [str(item).strip() for item in valor if str(item).strip()]

    texto = str(valor).strip()
    if not texto:
        return []
    return [item.strip() for item in texto.split(",") if item.strip()]


def _normalizar_status(status: str) -> str:
    """Normaliza o status legado ok para concluido."""
    return "concluido" if status == "ok" else (status or "pendente")


def _track_sort_key(entry: dict) -> tuple:
    """Ordena faixas por disco e numero."""
    numero = entry.get("numero")
    if numero is None:
        return (1, "")
    try:
        return (0, int(numero))
    except (TypeError, ValueError):
        return (1, str(numero or ""))


# ============================================================================
# ORDEM DE SERIALIZACAO
# ============================================================================

_REPORT_FIELD_ORDER = [
    "tipo",
    "identificacao",
    "qualidade",
    "progresso",
    "extra",
    "faixas",
]

_IDENTIFICACAO_ITEM_ORDER = ["titulo", "artista", "tipo_lancamento", "id", "upc", "url"]

_QUALIDADE_ITEM_ORDER = ["formato", "bit_depth", "sampling_rate", "alvo_atingida"]

_PROGRESSO_ITEM_ORDER = ["estado", "resumo"]

_ESTADO_ITEM_ORDER = ["situacao", "verificado", "criado_em", "atualizado_em"]

_RESUMO_ORDER = ["total", "concluidas", "puladas", "falhas", "pendentes"]

_FAIXA_FIELD_ORDER = ["numero", "id", "identificacao", "download", "letras"]

_IDENTIFICACAO_FAIXA_ORDER = [
    "titulo",
    "main_artists",
    "artista",
    "artista_album",
    "album",
    "tipo_lancamento",
    "isrc",
    "compositor",
]

_DOWNLOAD_FAIXA_ORDER = ["situacao", "motivo", "checksum", "atualizado_em"]

_LETRAS_FAIXA_ORDER = [
    "situacao",
    "sincronizada",
    "bilingue",
    "idioma_original",
    "traducao_disponivel",
    "fonte",
    "destino",
    "observacao",
]

_TIPO_PRIORIDADE = {"faixa": 1, "playlist": 2, "album": 3}


def _ordenar(dados: dict, ordem: list[str]) -> dict:
    """Reordena chaves conhecidas, mantendo chaves extras ao final."""
    saida = {chave: dados[chave] for chave in ordem if chave in dados}
    for chave, valor in dados.items():
        if chave not in saida:
            saida[chave] = valor
    return saida


# ============================================================================
# ESTRUTURAS DE RELATORIO
# ============================================================================


def _skeleton(
    tipo: str,
    titulo: str,
    artista: Any,
    item_id: str,
    extra: dict | None,
    qualidade: dict | None,
    tipo_lancamento: str | None = None,
    upc: str | None = None,
) -> dict:
    """Cria o esqueleto de um relatorio no nivel do item."""
    agora = _now_iso()
    qualidade = qualidade or {}
    extra = extra or {}

    return {
        "tipo": tipo,
        "identificacao": {
            "titulo": titulo or "",
            "artista": _formatar_artistas(artista),
            "tipo_lancamento": tipo_lancamento or "",
            "id": item_id or "",
            "upc": upc or extra.get("upc", ""),
            "url": extra.get("url", ""),
        },
        "qualidade": {
            "formato": qualidade.get("formato", ""),
            "bit_depth": qualidade.get("bit_depth"),
            "sampling_rate": qualidade.get("sampling_rate"),
            "alvo_atingida": None,
        },
        "progresso": {
            "estado": {
                "situacao": "em_andamento",
                "verificado": False,
                "criado_em": agora,
                "atualizado_em": agora,
            },
            "resumo": {},
        },
        "extra": extra,
        "faixas": [],
    }


def _criar_faixa_pendente(faixa: dict) -> dict:
    """Cria uma faixa prevista ainda sem resultado do download."""
    artistas = _lista_artistas(faixa.get("artista", ""))
    artista_album = _formatar_artistas(faixa.get("artista_album", ""))
    album = _formatar_artistas(faixa.get("album", ""))

    return {
        "numero": faixa.get("numero"),
        # IDs da API podem chegar como int, mas URLs/update usam str.
        # O relatório deve ter uma representação canônica única.
        "id": _norm_id(faixa.get("id")),
        "identificacao": {
            "titulo": faixa.get("titulo", "Faixa"),
            "main_artists": artistas,
            "artista": ", ".join(artistas),
            "artista_album": artista_album,
            "album": album,
            "tipo_lancamento": faixa.get("tipo_lancamento", ""),
            "isrc": faixa.get("isrc", ""),
            "compositor": _formatar_artistas(faixa.get("compositor", "")),
        },
        "download": {
            "situacao": "pendente",
            "motivo": "",
            "checksum": None,
            "atualizado_em": None,
        },
        "letras": {},
    }


def _garantir_estrutura_item(report: dict) -> None:
    """Garante campos obrigatorios do relatorio no nivel do item."""
    report.setdefault("tipo", "faixa")
    report.setdefault("identificacao", {})
    report.setdefault("qualidade", {})
    report.setdefault("extra", {})
    report.setdefault("faixas", [])

    identificacao = report["identificacao"]
    for chave in _IDENTIFICACAO_ITEM_ORDER:
        identificacao.setdefault(chave, "")

    qualidade = report["qualidade"]
    qualidade.setdefault("formato", "")
    qualidade.setdefault("bit_depth", None)
    qualidade.setdefault("sampling_rate", None)
    qualidade.setdefault("alvo_atingida", None)

    progresso = report.setdefault("progresso", {})
    estado = progresso.setdefault("estado", {})
    estado.setdefault("situacao", "em_andamento")
    estado.setdefault("verificado", False)
    # _now_iso() só quando falta: setdefault avalia o argumento
    # sempre, e esta função roda várias vezes por faixa.
    if "criado_em" not in estado:
        estado["criado_em"] = _now_iso()
    if "atualizado_em" not in estado:
        estado["atualizado_em"] = _now_iso()
    progresso.setdefault("resumo", {})


def _garantir_estrutura_faixa(faixa: dict) -> None:
    """Garante campos obrigatorios do relatorio no nivel de faixa."""
    identificacao = faixa.setdefault("identificacao", {})
    identificacao.setdefault("titulo", "Faixa")
    identificacao.setdefault("main_artists", [])
    identificacao.setdefault("artista", "")
    identificacao.setdefault("artista_album", "")
    identificacao.setdefault("album", "")
    identificacao.setdefault("tipo_lancamento", "")
    identificacao.setdefault("isrc", "")
    identificacao.setdefault("compositor", "")

    download = faixa.setdefault("download", {})
    download.setdefault("situacao", "pendente")
    download.setdefault("motivo", "")
    download.setdefault("checksum", None)
    download.setdefault("atualizado_em", None)

    faixa.setdefault("letras", {})


# ============================================================================
# API PUBLICA USADA PELO DOWNLOADER
# ============================================================================


def _iniciar_relatorio_sync(
    path: str,
    *,
    tipo: str,
    titulo: str,
    artista: Any,
    tipo_lancamento: str,
    item_id: str,
    extra: dict | None,
    qualidade: dict | None,
    faixas_previstas: list[dict] | None,
    upc: str | None,
) -> dict:
    """Cria/atualiza o relatório numa thread só; devolve dados p/ eventos."""
    report, indice, veio_do_cache, fragmentos = _carregar_relatorio(path)
    try:
        if not report:
            report = _skeleton(
                tipo=tipo,
                titulo=titulo,
                artista=artista,
                item_id=item_id,
                extra=extra,
                qualidade=qualidade,
                tipo_lancamento=tipo_lancamento,
                upc=upc,
            )
            indice = {}
            veio_do_cache = False
        else:
            _garantir_estrutura_item(report)
            promovendo = _TIPO_PRIORIDADE.get(tipo, 0) > _TIPO_PRIORIDADE.get(report.get("tipo", ""), 0)
            if promovendo:
                report["tipo"] = tipo

                identificacao = report["identificacao"]
                identificacao["titulo"] = titulo
                identificacao["artista"] = _formatar_artistas(artista)
                identificacao["tipo_lancamento"] = tipo_lancamento or ""
                identificacao["id"] = item_id
                if upc:
                    identificacao["upc"] = upc

                report["extra"] = extra or {}
                if extra and extra.get("upc") and not identificacao.get("upc"):
                    identificacao["upc"] = extra["upc"]
                if extra and extra.get("url"):
                    identificacao["url"] = extra["url"]

                if qualidade:
                    qualidade_item = report["qualidade"]
                    for chave in ("formato", "bit_depth", "sampling_rate"):
                        if chave in qualidade and qualidade[chave] is not None:
                            qualidade_item[chave] = qualidade[chave]
            # tipo igual ou "menor": cabecalho existente e mantido como esta
            # (ex.: retomando um album interrompido -- nao regenera o
            # cabecalho a cada retry, so completa faixas que faltam).

        _garantir_estrutura_item(report)

        faixas_novas: list[dict] = []
        if faixas_previstas:
            existentes = set(indice)
            for faixa in faixas_previstas:
                faixa_id = _norm_id(faixa.get("id"))
                if faixa_id in existentes:
                    continue
                nova = _criar_faixa_pendente(faixa)
                report["faixas"].append(nova)
                faixas_novas.append(nova)
                existentes.add(faixa_id)
                indice.setdefault(faixa_id, nova)
            report["faixas"].sort(key=_track_sort_key)

        _atualizar_progresso_item(report)
        _recalc_cabecalho_dinamico(report)
        _recalc_resumo(report)
        organizado = _save_report(
            path,
            report,
            ja_organizado=veio_do_cache,
            faixas_alteradas=faixas_novas if veio_do_cache else None,
            fragmentos=fragmentos if veio_do_cache else None,
        )
        if not veio_do_cache:
            # As faixas organizadas são dicts novos: o índice precisa
            # apontar para elas, não para as do relatório lido.
            indice = _indice_faixas(organizado)
        _cache_guardar(path, organizado, indice, fragmentos)
    except BaseException:
        _cache_invalidar(path)
        raise
    _ident = organizado.get("identificacao") or {}
    return {
        "tipo": organizado.get("tipo", tipo),
        "titulo": _ident.get("titulo", titulo),
        "artista": _ident.get("artista", ""),
        "item_id": _ident.get("id", item_id),
        "faixas": len(organizado.get("faixas") or []),
    }


async def init_report(
    dirn: str,
    tipo: str,
    titulo: str,
    artista: Any = "",
    tipo_lancamento: str = "",
    item_id: str = "",
    extra: dict | None = None,
    qualidade: dict | None = None,
    faixas_previstas: list[dict] | None = None,
    upc: str | None = None,
    filename: str = REPORT_FILENAME,
    eventos: Any = None,
) -> str:
    """Cria ou atualiza o relatorio do item e registra as faixas previstas."""
    path = os.path.join(dirn, filename)
    lock = await _get_lock(path)

    async with lock:
        # Leitura/mutação/gravação inteiras numa thread sob o lock da
        # pasta (antes a mutação rodava no event loop entre dois hops
        # de thread), aguardadas até o fim mesmo com cancelamento de
        # quem chamou -- o lock nunca é liberado com gravação em curso.
        info = await _aguardar_inteiro(
            rodar("disco",
                _iniciar_relatorio_sync,
                path,
                tipo=tipo,
                titulo=titulo,
                artista=artista,
                tipo_lancamento=tipo_lancamento,
                item_id=item_id,
                extra=extra,
                qualidade=qualidade,
                faixas_previstas=faixas_previstas,
                upc=upc,
            )
        )
        if eventos is not None:
            eventos.lancamento_iniciado(
                dirn,
                tipo=info["tipo"],
                titulo=info["titulo"],
                artista=info["artista"],
                item_id=info["item_id"],
                faixas=info["faixas"],
            )
        return path


def _aplicar_atualizacao(
    report: dict, indice: dict, dados: dict[str, Any]
) -> tuple[dict, dict, dict, bool]:
    """Aplica UMA atualização de faixa ao relatório em memória.

    Devolve (relatório, info parcial, faixa alterada, precisa ordenar).
    Não grava nem recalcula resumo/cabeçalho: quem chama faz isso uma
    vez por lote, depois de aplicar todas as atualizações enfileiradas.
    """
    numero = dados["numero"]
    item_id = dados["item_id"]
    titulo = dados["titulo"]
    status = dados["status"]
    artista = dados["artista"]
    artista_album = dados["artista_album"]
    tipo_lancamento = dados["tipo_lancamento"]
    motivo = dados["motivo"]
    isrc = dados["isrc"]
    compositor = dados["compositor"]
    checksum = dados["checksum"]
    letras = dados["letras"]
    tipo_default = dados["tipo_default"]
    titulo_default = dados["titulo_default"]
    id_default = dados["id_default"]

    is_new = not report
    if is_new:
        report = _skeleton(
            tipo=tipo_default,
            titulo=titulo_default or titulo,
            artista=artista_album or artista,
            item_id=id_default,
            extra=None,
            qualidade=None,
            tipo_lancamento=tipo_lancamento,
        )
        promovendo = False
    else:
        _garantir_estrutura_item(report)
        promovendo = _TIPO_PRIORIDADE.get(tipo_default, 0) > _TIPO_PRIORIDADE.get(
            report.get("tipo", ""), 0
        )
        if promovendo:
            report["tipo"] = tipo_default

    _garantir_estrutura_item(report)
    item_identificacao = report["identificacao"]

    if is_new or promovendo:
        if titulo_default:
            item_identificacao["titulo"] = titulo_default
        if id_default:
            item_identificacao["id"] = id_default
    # tipo igual ou "menor": titulo/id do cabecalho mantidos como estao
    # -- so as faixas e o recalculo dinamico (artista/tipo_lancamento)
    # continuam de qualquer forma, mais abaixo.

    alvo = _norm_id(item_id)
    entrada = indice.get(alvo)
    entrada_nova = entrada is None
    if entrada is None:
        entrada = _criar_faixa_pendente(
            {
                "numero": numero,
                "id": item_id,
                "titulo": titulo,
                "artista": artista,
                "artista_album": artista_album or "",
                "album": titulo_default if tipo_default == "faixa" else "",
                "tipo_lancamento": tipo_lancamento or "",
                "isrc": isrc,
                "compositor": compositor,
            }
        )
        report["faixas"].append(entrada)
        indice.setdefault(alvo, entrada)

    _garantir_estrutura_faixa(entrada)
    numero_antigo = entrada.get("numero")
    entrada["numero"] = numero if numero is not None else numero_antigo
    precisa_ordenar = entrada_nova or entrada["numero"] != numero_antigo

    identificacao = entrada["identificacao"]
    identificacao["titulo"] = titulo or identificacao.get("titulo", "Faixa")

    if artista:
        artistas = _lista_artistas(artista)
        identificacao["main_artists"] = artistas
        identificacao["artista"] = ", ".join(artistas)

    if artista_album is not None:
        identificacao["artista_album"] = _formatar_artistas(artista_album)

    # Para faixa avulsa, titulo_default e o album. Para playlist ele e a playlist,
    # entao nao deve ser repetido como album da faixa.
    if tipo_default == "faixa" and titulo_default:
        identificacao["album"] = titulo_default

    if tipo_lancamento is not None:
        identificacao["tipo_lancamento"] = tipo_lancamento
    if isrc:
        identificacao["isrc"] = isrc
    if compositor:
        identificacao["compositor"] = _formatar_artistas(compositor)

    download = entrada["download"]
    download["situacao"] = _normalizar_status(status)
    download["motivo"] = motivo or ""
    if checksum is not None:
        download["checksum"] = checksum
    download["atualizado_em"] = _now_iso()

    if letras:
        # Na ordem canônica já na atribuição: no caminho do cache a
        # gravação não reorganiza o relatório inteiro de novo.
        entrada["letras"] = _ordenar(letras, _LETRAS_FAIXA_ORDER) if isinstance(letras, dict) else letras

    info = {
        "is_new": is_new,
        "artista": entrada["identificacao"].get("artista", ""),
        "situacao": download["situacao"],
    }
    return report, info, entrada, precisa_ordenar


def _atualizar_faixas_sync(path: str, pedidos: list[dict[str, Any]]) -> list[dict | BaseException]:
    """Aplica um lote de atualizações e grava o relatório uma vez só.

    Devolve, na ordem dos pedidos, a info de cada faixa ou a exceção
    dela. A gravação (atômica, com fsync) acontece antes de qualquer
    pedido do lote ser dado como concluído: coalescer rajadas de
    faixas paralelas não adia durabilidade nenhuma, só evita reler e
    reescrever o JSON inteiro por faixa. Se a gravação falhar, todos
    os pedidos que dependiam dela recebem a exceção e o cache é
    invalidado -- nada é dado como registrado sem estar no disco.
    """
    report, indice, veio_do_cache, fragmentos = _carregar_relatorio(path)
    resultados: list[dict | BaseException] = []
    alteradas: list[dict] = []
    alteradas_ids: set[int] = set()
    # Vindo do disco, ordena uma vez (relatório legado pode estar fora
    # de ordem); do cache, já está ordenado e só reordena se alguma
    # faixa nasceu ou mudou de número neste lote.
    precisa_ordenar = not veio_do_cache
    for dados in pedidos:
        report_antes = report
        try:
            report, info, entrada, ordenar = _aplicar_atualizacao(report, indice, dados)
        except BaseException as exc:
            if not report_antes:
                # O esqueleto nasceu neste pedido e ele falhou: como
                # no caminho um-a-um, nada foi gravado e o próximo
                # pedido cria o relatório do zero (is_new dele).
                report, indice = {}, {}
            resultados.append(exc)
            continue
        resultados.append(info)
        if id(entrada) not in alteradas_ids:
            alteradas.append(entrada)
            alteradas_ids.add(id(entrada))
        precisa_ordenar = precisa_ordenar or ordenar

    if not alteradas:
        # Nenhum pedido vingou: nada a gravar, e mutação parcial de
        # pedido falho não pode ficar no cache.
        _cache_invalidar(path)
        return resultados

    try:
        if precisa_ordenar:
            report["faixas"].sort(key=_track_sort_key)
        _atualizar_progresso_item(report)
        _recalc_cabecalho_dinamico(report)
        _recalc_resumo(report)
        organizado = _save_report(
            path,
            report,
            ja_organizado=veio_do_cache,
            faixas_alteradas=alteradas if veio_do_cache else None,
            fragmentos=fragmentos if veio_do_cache else None,
        )
        if not veio_do_cache:
            indice = _indice_faixas(organizado)
        _cache_guardar(path, organizado, indice, fragmentos)
    except BaseException as exc:
        _cache_invalidar(path)
        return [exc if isinstance(r, dict) else r for r in resultados]

    _ident = organizado.get("identificacao") or {}
    for resultado in resultados:
        if isinstance(resultado, dict):
            resultado.update(
                tipo=organizado.get("tipo", ""),
                titulo=_ident.get("titulo", ""),
                artista_cabecalho=_ident.get("artista", ""),
                item_id=_ident.get("id", ""),
                faixas=len(organizado.get("faixas") or []),
            )
    return resultados


def _atualizar_faixa_sync(
    path: str,
    *,
    numero: Any,
    item_id: Any,
    titulo: str,
    status: str,
    artista: Any,
    artista_album: Any,
    tipo_lancamento: str | None,
    motivo: str,
    isrc: str,
    compositor: Any,
    checksum: str | None,
    letras: dict | None,
    tipo_default: str,
    titulo_default: str | None,
    id_default: str,
) -> dict:
    """Atualização de uma faixa só (lote de um), como sempre foi."""
    resultado = _atualizar_faixas_sync(
        path,
        [
            {
                "numero": numero,
                "item_id": item_id,
                "titulo": titulo,
                "status": status,
                "artista": artista,
                "artista_album": artista_album,
                "tipo_lancamento": tipo_lancamento,
                "motivo": motivo,
                "isrc": isrc,
                "compositor": compositor,
                "checksum": checksum,
                "letras": letras,
                "tipo_default": tipo_default,
                "titulo_default": titulo_default,
                "id_default": id_default,
            }
        ],
    )[0]
    if isinstance(resultado, BaseException):
        raise resultado
    return resultado


async def _lider_fila_atualizacoes(
    lock: _ReportLock, path: str, pedido_lider: _PedidoAtualizacao | None = None
) -> tuple[BaseException | None, BaseException | None]:
    """Processa a fila da pasta em lotes até ela esvaziar.

    Devolve (interrupção do líder, erro ao adquirir o lock). O líder
    não abandona a fila se for cancelado: os lotes em curso e os já
    enfileirados terminam (cada pedido recebe seu resultado) e só
    então a interrupção é devolvida para quem chamou propagar.
    """
    _, interrupcao, erro = await _aguardar_coletando(lock.__aenter__())
    if interrupcao is not None and pedido_lider is not None:
        # Cancelado esperando a trava, antes de qualquer lote: o
        # pedido do líder sai da fila e não é gravado (igual aos
        # demais pedidos cancelados na fila); os outros drenam.
        try:
            lock.fila.remove(pedido_lider)
        except ValueError:
            pass
        else:
            if not pedido_lider.futuro.done():
                pedido_lider.futuro.cancel()
    if erro is not None:
        pedidos = list(lock.fila)
        lock.fila.clear()
        lock.lider_ativo = False
        for pedido in pedidos:
            if not pedido.futuro.done():
                pedido.futuro.set_exception(erro)
        return interrupcao, erro
    try:
        while True:
            if not lock.fila:
                # Sem await entre conferir e desligar: quem chegar
                # depois vira o próximo líder, ninguém fica órfão.
                lock.lider_ativo = False
                break
            lote = list(lock.fila)
            lock.fila.clear()
            resultados, interrupcao_lote, erro_lote = await _aguardar_coletando(
                rodar("disco",
                    _atualizar_faixas_sync, path, [pedido.dados for pedido in lote]
                )
            )
            if interrupcao is None:
                interrupcao = interrupcao_lote
            for pedido, resultado in zip(
                lote, resultados if erro_lote is None else [erro_lote] * len(lote), strict=True
            ):
                if pedido.futuro.done():
                    continue
                if isinstance(resultado, BaseException):
                    pedido.futuro.set_exception(resultado)
                else:
                    pedido.futuro.set_result(resultado)
    finally:
        if lock.lider_ativo and not lock.fila:
            lock.lider_ativo = False
        _, interrupcao_saida, _erro_saida = await _aguardar_coletando(
            lock.__aexit__(None, None, None)
        )
        if interrupcao is None:
            interrupcao = interrupcao_saida
    return interrupcao, None


async def _aguardar_pedido(lock: _ReportLock, pedido: _PedidoAtualizacao) -> dict:
    """Espera o lote do pedido, com a semântica de cancelamento de sempre.

    Cancelado ainda na fila (lote nem começou): sai da fila e a
    faixa não é registrada, como quando esperava o lock. Cancelado
    com o lote já gravando: espera a gravação terminar (a faixa fica
    registrada) e só então propaga o cancelamento.
    """
    try:
        return await asyncio.shield(pedido.futuro)
    except asyncio.CancelledError:
        try:
            lock.fila.remove(pedido)
        except ValueError:
            pass
        else:
            raise
        while not pedido.futuro.done():
            try:
                await asyncio.shield(pedido.futuro)
            except asyncio.CancelledError:
                continue
            except BaseException:
                break
        if not pedido.futuro.cancelled():
            pedido.futuro.exception()  # consome, sem encobrir o cancelamento
        raise


async def update_track_status(
    dirn: str,
    numero: Any,
    item_id: Any,
    titulo: str,
    status: str,
    artista: Any = "",
    artista_album: Any = None,
    tipo_lancamento: str | None = None,
    motivo: str = "",
    isrc: str = "",
    compositor: Any = "",
    checksum: str | None = None,
    letras: dict | None = None,
    tipo_default: str = "faixa",
    titulo_default: str | None = None,
    id_default: str = "",
    filename: str = REPORT_FILENAME,
    eventos: Any = None,
    **_ignored: Any,
) -> None:
    """
    Atualiza uma faixa no relatorio.

    A assinatura aceita os argumentos exatamente usados pelo downloader.py,
    incluindo artista_album, tipo_default, titulo_default e id_default.
    Argumentos extras sao ignorados intencionalmente para manter compatibilidade
    com futuras versoes do downloader.

    Assim como `init_report`, so promove o cabecalho (tipo/titulo/id) quando
    `tipo_default` tiver prioridade MAIOR que o tipo ja registrado (ex.:
    faixa avulsa -> playlist na mesma pasta). Titulo/id NAO sao mais
    sobrescritos incondicionalmente a cada chamada -- so quando a pasta e
    criada agora ou quando esta chamada de fato promove o tipo, senao um
    cabecalho ja promovido (playlist) regride pro titulo/id de uma chamada
    de prioridade MENOR que chegue depois (faixa avulsa do mesmo release).
    Artista e tipo_lancamento do cabecalho nunca sao setados aqui -- sempre
    recalculados a partir de TODAS as faixas por `_recalc_cabecalho_dinamico`.

    Chamadas concorrentes para a mesma pasta são coalescidas: as que
    chegam enquanto um lote grava entram no lote seguinte e todas são
    aplicadas numa leitura/gravação só, na ordem de chegada. Cada
    chamada só retorna (e só emite evento) depois que o lote dela foi
    gravado com fsync -- a durabilidade por faixa é a mesma do
    desenho um-a-um; chamada sequencial continua gravando na hora.

    Cancelamento durante a atualização: a leitura/mutação/gravação roda
    inteira numa thread sob o lock da pasta e é aguardada até o fim
    (shield), só então o cancelamento propaga -- nunca sobra gravação
    em andamento com o lock já liberado para a próxima faixa ler o
    relatório pela metade. A faixa atualizada fica registrada mesmo
    com o cancelamento de quem chamou (ela já terminou de baixar).
    Cancelado ainda na fila, antes do lote começar, a faixa não é
    registrada (como quando esperava o lock).
    """
    path = os.path.join(dirn, filename)
    lock = await _get_lock(path)

    pedido = _PedidoAtualizacao(
        {
            "numero": numero,
            "item_id": item_id,
            "titulo": titulo,
            "status": status,
            "artista": artista,
            "artista_album": artista_album,
            "tipo_lancamento": tipo_lancamento,
            "motivo": motivo,
            "isrc": isrc,
            "compositor": compositor,
            "checksum": checksum,
            "letras": letras,
            "tipo_default": tipo_default,
            "titulo_default": titulo_default,
            "id_default": id_default,
        },
        asyncio.get_running_loop().create_future(),
    )
    lock.fila.append(pedido)
    if not lock.lider_ativo:
        lock.lider_ativo = True
        interrupcao, _erro = await _lider_fila_atualizacoes(lock, path, pedido)
        if interrupcao is not None:
            if pedido.futuro.done() and not pedido.futuro.cancelled():
                pedido.futuro.exception()  # consome, sem encobrir a interrupção
            raise interrupcao
        info = pedido.futuro.result()
    else:
        info = await _aguardar_pedido(lock, pedido)

    if eventos is not None:
        if info["is_new"]:
            # Faixa avulsa: a pasta nasce aqui (não passou por init_report).
            eventos.lancamento_iniciado(
                dirn,
                tipo=info["tipo"],
                titulo=info["titulo"],
                artista=info["artista_cabecalho"],
                item_id=info["item_id"],
                faixas=info["faixas"],
            )
        eventos.faixa(
            dirn,
            numero,
            item_id,
            titulo,
            info["artista"],
            situacao=info["situacao"],
            motivo=motivo,
        )


async def resumable_track_ids(directory: str, scan_ids: Callable[[str], Any] | None = None) -> set[str]:
    """Retorna IDs marcados como concluidos cujo arquivo de audio ainda existe.

    O relatorio por faixa ja e a fonte persistente do progresso. Cruzar os IDs
    concluidos com as tags do serviço nos arquivos (``scan_ids``: pasta ->
    ids/caminhos lidos das tags, injetado por cada programa) evita pular um
    arquivo apagado, movido ou sem uma identificacao legivel depois da
    ultima execucao. Sem ``scan_ids``, vale só o relatório.
    """
    return await rodar("disco", _resumable_track_ids_sync, directory, scan_ids)


def _resumable_track_ids_sync(directory: str, scan_ids: Callable[[str], Any] | None = None) -> set[str]:
    if not os.path.isdir(directory):
        return set()

    completed: set[str] = set()
    for root, _dirs, files in os.walk(directory):
        if REPORT_FILENAME not in files:
            continue
        report = _load_report(os.path.join(root, REPORT_FILENAME))
        tracks = report.get("faixas", [])
        if not isinstance(tracks, list):
            continue
        for track in tracks:
            if not isinstance(track, dict):
                continue
            download = track.get("download", {})
            if not isinstance(download, dict):
                continue
            if _normalizar_status(download.get("situacao", "")) != "concluido":
                continue
            track_id = _norm_id(track.get("id"))
            if track_id:
                completed.add(track_id)

    if not completed or scan_ids is None:
        return completed

    return completed.intersection(scan_ids(directory))


def _finalizar_relatorio_sync(
    path: str,
    *,
    completo: bool,
    qualidade_atingida: bool | None,
    verificado: bool,
) -> dict | None:
    """Finaliza o relatório numa thread só; None se não havia relatório."""
    report, indice, veio_do_cache, fragmentos = _carregar_relatorio(path)
    if not report:
        return None
    try:
        _garantir_estrutura_item(report)
        estado = report["progresso"]["estado"]
        estado["situacao"] = "completo" if completo else "incompleto"
        estado["verificado"] = verificado
        estado["atualizado_em"] = _now_iso()

        if qualidade_atingida is not None:
            report["qualidade"]["alvo_atingida"] = qualidade_atingida

        _recalc_resumo(report)
        organizado = _save_report(
            path,
            report,
            render_html=True,
            ja_organizado=veio_do_cache,
            faixas_alteradas=[] if veio_do_cache else None,
            fragmentos=fragmentos if veio_do_cache else None,
        )
        if not veio_do_cache:
            indice = _indice_faixas(organizado)
        _cache_guardar(path, organizado, indice, fragmentos)
    except BaseException:
        _cache_invalidar(path)
        raise
    return organizado


async def finalize_report(
    dirn: str,
    completo: bool,
    qualidade_atingida: bool | None = None,
    verificado: bool = False,
    filename: str = REPORT_FILENAME,
    eventos: Any = None,
) -> None:
    """Finaliza o estado geral de um relatorio."""
    path = os.path.join(dirn, filename)
    lock = await _get_lock(path)

    async with lock:
        # Leitura/mutação/gravação (JSON + report.html) inteiras numa
        # thread sob o lock da pasta, aguardadas até o fim mesmo com
        # cancelamento de quem chamou.
        report = await _aguardar_inteiro(
            rodar("disco",
                _finalizar_relatorio_sync,
                path,
                completo=completo,
                qualidade_atingida=qualidade_atingida,
                verificado=verificado,
            )
        )
        if report is None:
            return
        if eventos is not None:
            # Cópia: o relatório vivo é a entrada do cache e o
            # consumidor do evento não pode mutá-lo por acidente.
            eventos.lancamento_concluido(dirn, bool(completo), copy.deepcopy(report))


# ============================================================================
# CALCULOS E APRESENTACAO
# ============================================================================


def _atualizar_progresso_item(report: dict) -> None:
    """Update progress for a postprocessing item."""
    _garantir_estrutura_item(report)
    report["progresso"]["estado"]["atualizado_em"] = _now_iso()


def _recalc_resumo(report: dict) -> None:
    """Recalcula o resumo com base no status de cada faixa."""
    _garantir_estrutura_item(report)

    faixas = report.get("faixas", [])
    concluidas = puladas = falhas = pendentes = 0
    for faixa in faixas:
        situacao = faixa.get("download", {}).get("situacao")
        if situacao == "concluido":
            concluidas += 1
        elif situacao == "pulada":
            puladas += 1
        elif situacao == "falha":
            falhas += 1
        elif situacao == "pendente":
            pendentes += 1
    report["progresso"]["resumo"] = {
        "total": len(faixas),
        "concluidas": concluidas,
        "puladas": puladas,
        "falhas": falhas,
        "pendentes": pendentes,
    }


def _recalc_cabecalho_dinamico(report: dict) -> None:
    """
    Recalcula "artista" e "tipo_lancamento" do cabecalho a partir de TODAS
    as faixas ja registradas -- roda de novo a cada faixa que chega, entao
    converge pro valor certo independente de qual faixa "nasceu" o arquivo
    primeiro (em playlist/lote os downloads rodam em paralelo, entao isso e
    meio aleatorio). Roda por completo a cada chamada (nao so quando o
    campo ainda esta vazio), senao uma faixa de artista/release diferente
    chegando DEPOIS da primeira nunca faria o cabecalho reconvergir.

    Artista: usa o artista_album de cada faixa (o OFICIAL do release dela),
    caindo pro artista da faixa isolada so como fallback -- evita falso
    positivo de "Vários Artistas" quando faixas do MESMO release tem
    performer divergente so por causa de um "feat." pontual. Se houver mais
    de um artista distinto entre as faixas, vira "Vários Artistas".

    Tipo de lancamento: usa o tipo_lancamento de cada faixa (Single/EP/
    Album/Live/Compilação do release AO QUAL ELA PERTENCE -- nao de quantas
    faixas estao sendo baixadas nesta sessao). Se todas concordam, usa esse
    valor; se vierem de releases com classificacoes diferentes (lote/
    playlist misto), vira "Diversos".

    Aplica pra QUALQUER tipo que nao seja "album" -- faixa avulsa, lote
    (que tambem usa tipo="faixa") e playlist passam TODOS por aqui, sem
    excecao. Album fica de fora: ali e um release so, o cabecalho ja vem
    definitivo do proprio init_report e nao deve ser recalculado.
    """
    if report.get("tipo") == "album":
        return

    identificacao = report["identificacao"]
    faixas = report.get("faixas", [])

    # Uma passada só, com saída antecipada quando os dois campos já
    # viraram "vários/diversos" (o resto das faixas não muda mais
    # nada): antes eram duas comprehensions com get repetido por
    # faixa, a cada faixa que chegava.
    artista_unico: Any = None
    varios_artistas = False
    tipo_unico: Any = None
    varios_tipos = False
    for faixa in faixas:
        ident_faixa = faixa.get("identificacao", {})
        if not varios_artistas:
            artista = ident_faixa.get("artista_album") or ident_faixa.get("artista")
            if artista:
                if artista_unico is None:
                    artista_unico = artista
                elif artista != artista_unico:
                    varios_artistas = True
        if not varios_tipos:
            tipo = ident_faixa.get("tipo_lancamento")
            if tipo:
                if tipo_unico is None:
                    tipo_unico = tipo
                elif tipo != tipo_unico:
                    varios_tipos = True
        if varios_artistas and varios_tipos:
            break
    if varios_artistas:
        identificacao["artista"] = "Vários Artistas"
    elif artista_unico is not None:
        identificacao["artista"] = artista_unico
    if varios_tipos:
        identificacao["tipo_lancamento"] = "Diversos"
    elif tipo_unico is not None:
        identificacao["tipo_lancamento"] = tipo_unico


def _compatibilidade_cabecalho(report: dict) -> None:
    """Aliases planos do cabeçalho (ver ``_aplicar_compatibilidade_legada``)."""
    ident = report.get("identificacao", {})
    report["titulo"] = ident.get("titulo", "")
    report["artista"] = ident.get("artista", "")
    report["id"] = ident.get("id", "")

    estado = report.get("progresso", {}).get("estado", {})
    report["estado"] = estado.get("situacao", "em_andamento")

    resumo = report.get("progresso", {}).get("resumo", {})
    resumo_legacy = dict(resumo)
    resumo_legacy["baixadas"] = resumo.get("concluidas", 0)
    report["resumo"] = resumo_legacy

    report["qualidade_atingida"] = report.get("qualidade", {}).get("alvo_atingida")


def _compatibilidade_faixa(faixa: dict) -> None:
    """Aliases planos de uma faixa (ver ``_aplicar_compatibilidade_legada``)."""
    identificacao = faixa.get("identificacao", {})
    download = faixa.get("download", {})

    situacao = download.get("situacao", "pendente")
    faixa["status"] = "ok" if situacao == "concluido" else situacao
    faixa["motivo"] = download.get("motivo", "")

    for chave in ("isrc", "compositor", "titulo", "artista"):
        if chave in identificacao:
            faixa[chave] = identificacao[chave]


def _aplicar_compatibilidade_legada(report: dict) -> None:
    """Mantém aliases planos para consumidores da API anterior.

    A estrutura canônica continua sendo a aninhada; os campos abaixo
    preservam compatibilidade com integrações e testes que ainda leem
    o formato legado.
    """
    _compatibilidade_cabecalho(report)
    for faixa in report.get("faixas", []):
        _compatibilidade_faixa(faixa)


def _organizar_report(report: dict) -> dict:
    """Organiza a ordem dos campos antes de salvar o JSON."""
    organizado = _ordenar(report, _REPORT_FIELD_ORDER)

    if isinstance(organizado.get("identificacao"), dict):
        organizado["identificacao"] = _ordenar(organizado["identificacao"], _IDENTIFICACAO_ITEM_ORDER)

    if isinstance(organizado.get("qualidade"), dict):
        organizado["qualidade"] = _ordenar(organizado["qualidade"], _QUALIDADE_ITEM_ORDER)

    progresso = organizado.get("progresso")
    if isinstance(progresso, dict):
        progresso = _ordenar(progresso, _PROGRESSO_ITEM_ORDER)
        if isinstance(progresso.get("estado"), dict):
            progresso["estado"] = _ordenar(progresso["estado"], _ESTADO_ITEM_ORDER)
        if isinstance(progresso.get("resumo"), dict):
            progresso["resumo"] = _ordenar(progresso["resumo"], _RESUMO_ORDER)
        organizado["progresso"] = progresso

    faixas = organizado.get("faixas")
    if isinstance(faixas, list):
        faixas_organizadas = []
        for faixa in faixas:
            faixa_organizada = _ordenar(faixa, _FAIXA_FIELD_ORDER)
            if isinstance(faixa_organizada.get("identificacao"), dict):
                faixa_organizada["identificacao"] = _ordenar(
                    faixa_organizada["identificacao"], _IDENTIFICACAO_FAIXA_ORDER
                )
            if isinstance(faixa_organizada.get("download"), dict):
                faixa_organizada["download"] = _ordenar(faixa_organizada["download"], _DOWNLOAD_FAIXA_ORDER)
            if isinstance(faixa_organizada.get("letras"), dict):
                faixa_organizada["letras"] = _ordenar(faixa_organizada["letras"], _LETRAS_FAIXA_ORDER)
            faixas_organizadas.append(faixa_organizada)
        organizado["faixas"] = faixas_organizadas

    return organizado


def _serializar_organizado(report: dict, fragmentos: dict) -> str:
    """JSON compacto do relatório reaproveitando fragmentos de faixas.

    ``fragmentos`` mapeia id(faixa) -> JSON da faixa e é atualizado
    no lugar (faixas novas entram, faixas que saíram são podadas
    para um id de objeto reaproveitado nunca casar com fragmento
    velho). O resultado é idêntico a
    ``json.dumps(report, ensure_ascii=False, separators=(",", ":"))``.
    """
    faixas = report.get("faixas")
    if isinstance(faixas, list) and len(fragmentos) > len(faixas):
        vivos = {id(faixa) for faixa in faixas if isinstance(faixa, dict)}
        for chave in [chave for chave in fragmentos if chave not in vivos]:
            del fragmentos[chave]
    partes: list[str] = []
    for chave, valor in report.items():
        chave_json = json.dumps(chave, ensure_ascii=False)
        if chave == "faixas" and isinstance(valor, list):
            textos = []
            for faixa in valor:
                if isinstance(faixa, dict):
                    texto = fragmentos.get(id(faixa))
                    if texto is None:
                        texto = json.dumps(faixa, ensure_ascii=False, separators=(",", ":"))
                        fragmentos[id(faixa)] = texto
                    textos.append(texto)
                else:
                    textos.append(json.dumps(faixa, ensure_ascii=False, separators=(",", ":")))
            partes.append(f"{chave_json}:[{','.join(textos)}]")
        else:
            partes.append(
                f"{chave_json}:{json.dumps(valor, ensure_ascii=False, separators=(',', ':'))}"
            )
    return "{" + ",".join(partes) + "}"


def _save_report(
    path: str,
    report: dict,
    render_html: bool | None = None,
    *,
    ja_organizado: bool = False,
    faixas_alteradas: list[dict] | None = None,
    fragmentos: dict | None = None,
) -> dict:
    """
    Escreve .report.json (fonte de verdade oculta, reorganizada numa
    ordem de campos fixa -- ver `_organizar_report`) e devolve o
    relatório organizado gravado. O report.html só é regenerado
    quando `render_html` é verdadeiro, normalmente na finalização
    do álbum; o JSON continua sendo atualizado a cada faixa para
    retomada.

    ``ja_organizado`` é o caminho do cache: o relatório já está na
    ordem da última gravação (faixas novas nascem nessa ordem e os
    aliases legados são atualizados no lugar), então reorganizar
    tudo a cada faixa seria trabalho repetido. Com
    ``faixas_alteradas``, os aliases legados só são refeitos nas
    faixas que mudaram neste lote -- as demais já estão gravadas
    com os aliases certos. Sem os dois, o comportamento é o de
    sempre (compatibilidade e organização completas).

    O html e' visivel de proposito (e' a "vitrine"); o json fica oculto
    e nunca e' lido de volta -- se a geracao do html falhar por
    qualquer motivo, so' loga e segue, nunca derruba o download por
    causa disso.
    """
    if faixas_alteradas is None:
        _aplicar_compatibilidade_legada(report)
    else:
        _compatibilidade_cabecalho(report)
        for faixa in faixas_alteradas:
            _compatibilidade_faixa(faixa)
    organizado = report if ja_organizado else _organizar_report(report)
    if ja_organizado and fragmentos is not None and faixas_alteradas is not None:
        # Serialização incremental: só as faixas alteradas neste lote
        # são reserializadas; as demais reaproveitam o fragmento JSON
        # da gravação anterior. O texto montado é byte a byte o mesmo
        # do json.dumps compacto do relatório inteiro.
        for faixa in faixas_alteradas:
            fragmentos.pop(id(faixa), None)
        atomic_write_text(path, _serializar_organizado(organizado, fragmentos) + "\n")
    else:
        _atomic_write_json(path, organizado)

    if render_html is None:
        render_html = _render_html_context.get()
    if render_html and _renderizar_report_html is not None:
        try:
            html_path = os.path.join(os.path.dirname(path), "report.html")
            tmp_path = f"{html_path}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(_renderizar_report_html(organizado))
            os.replace(tmp_path, html_path)
        except Exception as e:
            logger.warning("Falha ao gerar report.html em %s (%s)", path, e)
    return organizado


# ============================================================================
# RELATORIOS DA COLECAO
# ============================================================================


def generate_index_entry(
    db_path: str,
    album_id: str,
    album_title: str,
    artist_name: str,
    dirn: str,
    file_format: str,
    bit_depth: Any,
    sampling_rate: Any,
    release_date: str,
    url: str,
) -> None:
    """Adiciona um album ao indice JSONL da colecao."""
    entry = {
        "album_id": album_id,
        "album_titulo": album_title,
        "artista": artist_name,
        "caminho": os.path.abspath(dirn),
        "formato": file_format,
        "bit_depth": bit_depth,
        "sampling_rate": sampling_rate,
        "data_lancamento": release_date,
        "url": url,
        "gerado_em": _now_iso(),
    }
    index_path = os.path.join(os.path.dirname(db_path), "collection_index.jsonl")
    with open(index_path, "a", encoding="utf-8") as file:
        file.write(json.dumps(entry, ensure_ascii=False) + "\n")


def update_collection_report(db_path: str, stats: dict) -> None:
    """Acrescenta um resumo Markdown da colecao."""
    report_path = os.path.join(os.path.dirname(db_path), "collection_report.md")
    linhas = [
        "# Relatorio da Colecao",
        "",
        f"Gerado em: {_now_iso()}",
        "",
        "## Totais",
        f"- Albuns: {stats.get('albums', 0)}",
        f"- Faixas: {stats.get('tracks', 0)}",
        f"- Hi-Res (>=24bit): {stats.get('hires', 0)}",
        f"- FLAC: {stats.get('flac', 0)}",
        f"- MP3: {stats.get('mp3', 0)}",
        f"- Qualidade atingida: {stats.get('quality_met', 0)}",
        f"- Qualidade nao atingida: {stats.get('quality_not_met', 0)}",
    ]

    for titulo, chave in (
        ("Formatos", "formats"),
        ("Bit Depths", "bit_depths"),
        ("Sample Rates", "sample_rates"),
    ):
        linhas.extend(["", f"## {titulo}"])
        for nome, total in stats.get(chave, {}).items():
            linhas.append(f"- {nome}: {total}")

    linhas.extend(["", "## Top Artistas"])
    for nome, total in stats.get("top_artists", [])[:10]:
        linhas.append(f"- {nome}: {total}")

    if stats.get("oldest") or stats.get("newest"):
        linhas.extend(["", "## Periodo"])
        if stats.get("oldest"):
            linhas.append(f"- Mais antigo: {stats['oldest']}")
        if stats.get("newest"):
            linhas.append(f"- Mais recente: {stats['newest']}")

    with open(report_path, "a", encoding="utf-8") as file:
        file.write("\n".join(linhas) + "\n")
