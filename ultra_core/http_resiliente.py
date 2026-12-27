"""Retry HTTP seletivo para tarefas paralelas, sem atrasar respostas saudáveis.

Somente GET/HEAD e falhas transitórias são repetidos. Um 429/503 publica um
cooldown por host compartilhado entre threads; chamadas normais não recebem
pausas artificiais. O módulo não cria clientes nem altera max_connections.

Orçamento de tempo (``http_budget``): por padrão uma requisição espera o
cooldown inteiro (até 60 s por tentativa). Isso é certo para quem não tem
pressa, mas num download em paralelo uma única fonte de letras limitada seria
capaz de segurar a faixa (e um worker) por minutos. Dentro de
``with http_budget(segundos, max_cooldown_wait=...)`` a requisição, em vez de
dormir além do combinado, levanta ``HttpBudgetExceeded`` na hora e quem chamou
segue para outra fonte. Fora do ``with`` nada muda.

Prazo total (``http_budget(..., limitar_timeout=True)``): além de limitar a
espera, o ``timeout`` de cada requisição é limitado ao tempo que resta do
prazo -- uma cascata de fontes (provedores de letra + tradução) compartilha
um teto só, em vez de cada requisição poder gastar o timeout cheio depois
que o teto venceu. O prazo é de parede e interrompe a requisição em
andamento (cabeçalhos e corpo parcelado lento inclusive): quem chamou é
liberado no vencimento, não quando o próximo pedaço chega. Sem
``limitar_timeout`` o timeout da requisição não é tocado: quem já usava
``http_budget`` só para espera segue igual.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import email.utils
import logging
import random
import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from ultra_core.demora import EsperaDemora, motivo_de_status, vigia_padrao

logger = logging.getLogger(__name__)
_MAX_ATTEMPTS = 4
_MAX_RETRY_AFTER = 60.0
_lock = threading.Lock()
_cooldowns: dict[str, float] = {}
# Fios de leitura abandonados no vencimento do prazo, por host: quem
# tem limite de consultas simultâneas (ex.: semáforo da tradução)
# espera estes fios terminarem antes de liberar a vaga, senão
# consultas vencidas furam o limite enquanto a conexão segue ativa.
_abandonados: dict[str, set[threading.Thread]] = {}


def aguardar_requisicoes_abandonadas(host: str) -> int:
    """Espera os fios abandonados de ``host`` terminarem; devolve quantos.

    Para quem segura uma vaga de concorrência e só pode liberá-la
    quando a requisição realmente acabou, mesmo já tendo desistido
    dela no vencimento do prazo. Sem abandonados, volta na hora.
    """
    with _lock:
        fios = list(_abandonados.get(host, ()))
    for fio in fios:
        fio.join()
    return len(fios)


class HttpBudgetExceeded(Exception):
    """A espera necessária passaria do orçamento de tempo de ``http_budget``.

    ``reason`` é ``"cooldown"`` (o host pediu uma pausa maior que a tolerada) ou
    ``"tempo"`` (o prazo total acabou). ``wait`` é a pausa que seria preciso.
    """

    def __init__(self, host: str, wait: float = 0.0, reason: str = "cooldown"):
        super().__init__(f"{host or 'host'}: {reason} ({wait:.0f}s)")
        self.host = host
        self.wait = wait
        self.reason = reason


@dataclass(frozen=True)
class _Budget:
    deadline: float  # time.monotonic() em que o orçamento de espera acaba
    max_cooldown_wait: float  # maior pausa de cooldown aceita (s)
    total: float  # duração do orçamento ao abrir (teto do restante)
    # Prazo que também limita o timeout da requisição (só com
    # ``limitar_timeout=True``); None = timeout da requisição intocado.
    # Separado do ``deadline`` de espera: orçamento interno por fonte
    # (só espera) aninhado num prazo total não pode encurtar a requisição
    # além do que o prazo total manda.
    prazo_requisicao: float | None = None
    # Duração do prazo total ao abrir (teto do restante, contra o
    # epsilon da subtração de floats do relógio monotônico no Windows).
    prazo_requisicao_duracao: float | None = None


# ContextVar: vale para a thread/tarefa que abriu o ``with`` e é independente
# entre faixas em paralelo. Só atravessa para outra thread quando quem chama
# propaga de propósito (task/to_thread/``executores.rodar`` copiam o contexto)
# ou quando o ``with`` é aberto DENTRO da função que roda na thread (é o que
# o engine de letras faz). Thread crua/de fundo e submit direto nos
# executores do núcleo rodam com contexto vazio (``executores.isolada``):
# no free-threaded a thread nova herdaria o orçamento do criador e ele
# vazaria entre operações.
_budget: contextvars.ContextVar[_Budget | None] = contextvars.ContextVar(
    "resilient_http_budget", default=None
)


@contextlib.contextmanager
def http_budget(
    seconds: float, *, max_cooldown_wait: float = 5.0, limitar_timeout: bool = False
) -> Iterator[None]:
    """Limita quanto as requisições deste bloco podem ESPERAR.

    Combina com um orçamento já aberto pegando o mais restrito dos dois.
    Com ``limitar_timeout=True`` o prazo vira teto total do bloco: o
    ``timeout`` de cada requisição (inclusive retries) é limitado ao
    tempo restante, e requisição nova com o prazo vencido levanta
    ``HttpBudgetExceeded`` sem tocar a rede. Sem ele, o tempo de rede da
    requisição não é limitado (comportamento histórico).
    """
    total = max(0.0, float(seconds))
    deadline = time.monotonic() + total
    cap = max(0.0, float(max_cooldown_wait))
    prazo_requisicao = deadline if limitar_timeout else None
    prazo_duracao = total if limitar_timeout else None
    atual = _budget.get()
    if atual is not None:
        deadline = min(deadline, atual.deadline)
        cap = min(cap, atual.max_cooldown_wait)
        total = min(total, atual.total)
        if atual.prazo_requisicao is not None and (
            prazo_requisicao is None or atual.prazo_requisicao <= prazo_requisicao
        ):
            prazo_requisicao = atual.prazo_requisicao
            prazo_duracao = atual.prazo_requisicao_duracao
    token = _budget.set(_Budget(deadline, cap, total, prazo_requisicao, prazo_duracao))
    try:
        yield
    finally:
        _budget.reset(token)


def tempo_restante_orcamento() -> float | None:
    """Segundos até o prazo do ``http_budget`` aberto; None sem orçamento.

    Para quem espera por um recurso local antes de requisitar (ex.: o
    semáforo da tradução automática): a espera na fila também tem de caber
    no prazo, senão a faixa fica presa além do orçamento mesmo sem rede.
    """
    budget = _budget.get()
    if budget is None:
        return None
    # Teto no total: a subtração de floats do relógio monotônico pode
    # devolver 60.00000000000003 para um orçamento de 60 s (visto no
    # Windows), e restante maior que o orçamento não faz sentido.
    return min(budget.total, budget.deadline - time.monotonic())


def tempo_restante_requisicao() -> float | None:
    """Segundos até o prazo total que limita o timeout da requisição.

    None sem prazo total aberto (``limitar_timeout=True``): orçamento só
    de espera não entra aqui. Pode voltar <= 0 com o prazo vencido. Para
    quem espera fora da rede dentro do prazo (ex.: dedup de fonte de
    letra aguardando outra thread) não passar do teto esperando.
    """
    budget = _budget.get()
    if budget is None or budget.prazo_requisicao is None:
        return None
    restante = budget.prazo_requisicao - time.monotonic()
    if budget.prazo_requisicao_duracao is not None:
        restante = min(budget.prazo_requisicao_duracao, restante)
    return restante


def _kwargs_com_timeout_limitado(host: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """Cópia de ``kwargs`` com o timeout limitado ao restante do prazo total.

    Sem prazo total devolve ``kwargs`` como veio (mesmo objeto, timeout
    intocado). Com prazo: timeout ausente/None vira o restante, número
    vira ``min(timeout, restante)`` e ``httpx.Timeout`` tem cada fase
    limitada ao restante. Prazo vencido levanta ``HttpBudgetExceeded``
    antes de tocar a rede.
    """
    restante = tempo_restante_requisicao()
    if restante is None:
        return kwargs
    if restante <= 0:
        raise HttpBudgetExceeded(host, 0.0, "tempo")
    limitado = dict(kwargs)
    timeout = limitado.get("timeout")
    if timeout is None:
        limitado["timeout"] = restante
    elif isinstance(timeout, httpx.Timeout):
        limitado["timeout"] = httpx.Timeout(
            connect=min(timeout.connect, restante) if timeout.connect is not None else restante,
            read=min(timeout.read, restante) if timeout.read is not None else restante,
            write=min(timeout.write, restante) if timeout.write is not None else restante,
            pool=min(timeout.pool, restante) if timeout.pool is not None else restante,
        )
    else:
        try:
            limitado["timeout"] = min(float(timeout), restante)
        except (TypeError, ValueError):
            limitado["timeout"] = restante
    return limitado


def _check_budget(host: str, delay: float = 0.0) -> None:
    """Levanta ``HttpBudgetExceeded`` se dormir ``delay`` s não cabe no orçamento."""
    budget = _budget.get()
    if budget is None:
        return
    restante = budget.deadline - time.monotonic()
    if delay > budget.max_cooldown_wait:
        raise HttpBudgetExceeded(host, delay, "cooldown")
    if restante <= 0 or delay > restante:
        raise HttpBudgetExceeded(host, delay, "tempo")


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _retry_after(headers: Mapping[str, str]) -> float | None:
    value = headers.get("Retry-After") or headers.get("retry-after")
    if not value:
        return None
    try:
        return min(_MAX_RETRY_AFTER, max(0.0, float(value)))
    except (TypeError, ValueError):
        try:
            date = email.utils.parsedate_to_datetime(value).timestamp()
            return min(_MAX_RETRY_AFTER, max(0.0, date - time.time()))
        except (TypeError, ValueError, OverflowError):
            return None


def _delay(attempt: int, retry_after: float | None) -> float:
    if retry_after is not None:
        return retry_after
    base = min(8.0, 0.5 * (2 ** (attempt - 1)))
    return base + random.uniform(0.0, base * 0.2)


def _publish_cooldown(host: str, delay: float) -> None:
    if not host or delay <= 0:
        return
    until = time.monotonic() + delay
    with _lock:
        _cooldowns[host] = max(_cooldowns.get(host, 0.0), until)


def _wait_host(host: str, espera: EsperaDemora | None = None) -> None:
    with _lock:
        delay = max(0.0, _cooldowns.get(host, 0.0) - time.monotonic())
    _check_budget(host, delay)
    if delay:
        if espera is not None:
            espera.atualizar(motivo="cooldown", proxima_em=delay)
        vigia_padrao().dormir_sync(delay, espera)


async def _await_host(host: str, espera: EsperaDemora | None = None) -> None:
    with _lock:
        delay = max(0.0, _cooldowns.get(host, 0.0) - time.monotonic())
    _check_budget(host, delay)
    if delay:
        if espera is not None:
            espera.atualizar(motivo="cooldown", proxima_em=delay)
        await vigia_padrao().dormir_async(delay, espera)


def _exigir_prazo_requisicao(host: str) -> None:
    restante = tempo_restante_requisicao()
    if restante is not None and restante <= 0:
        raise HttpBudgetExceeded(host, 0.0, "tempo")


def _ler_stream_sync(client, method, url, host, kwargs_limitado, resposta_ref):
    """Lê o corpo em streaming conferindo o prazo a cada pedaço.

    Os pedaços são os bytes brutos (``iter_raw``): a resposta
    reconstruída aplica o ``Content-Encoding`` uma vez só, como a
    chamada comum. ``resposta_ref`` recebe a resposta assim que os
    cabeçalhos chegam, para quem espera poder fechá-la no vencimento.
    """
    with client.stream(method, url, **kwargs_limitado) as response:
        resposta_ref.append(response)
        pedacos = []
        for pedaco in response.iter_raw():
            pedacos.append(pedaco)
            _exigir_prazo_requisicao(host)
        _exigir_prazo_requisicao(host)
        if isinstance(response, httpx.Response):
            return httpx.Response(
                response.status_code,
                headers=response.headers,
                content=b"".join(pedacos),
                request=response.request,
                extensions=response.extensions,
            )
        return response


def _executar_sync(client, method, url, host, kwargs):
    """Uma tentativa síncrona; com prazo total, prazo de parede absoluto.

    O timeout do httpx limita cada espera por dados, não a duração da
    requisição: resposta parcelada lenta (um pedaço a cada poucos
    segundos, sempre abaixo do timeout de leitura) passaria do prazo
    total sem nenhum timeout estourar, e conferir o relógio só entre
    pedaços liberaria quem chamou tarde demais. Por isso, com prazo
    total, a leitura em streaming roda numa thread daemon e quem
    chamou espera no máximo o restante: vencido, fecha a resposta (se
    os cabeçalhos já chegaram, o que encerra a leitura no socket),
    descarta o resultado tardio e levanta ``HttpBudgetExceeded`` no
    instante do vencimento. Sem prazo total (ou cliente sem
    ``stream``, como mocks), a chamada é a de sempre.
    """
    kwargs_limitado = _kwargs_com_timeout_limitado(host, kwargs)
    restante = tempo_restante_requisicao()
    if restante is None or not hasattr(client, "stream"):
        return getattr(client, method.lower())(url, **kwargs_limitado)
    caixa: dict[str, Any] = {}
    resposta_ref: list[Any] = []

    def alvo() -> None:
        try:
            caixa["resposta"] = _ler_stream_sync(client, method, url, host, kwargs_limitado, resposta_ref)
        except BaseException as erro:  # entregue a quem chamou, sem vazar
            caixa["erro"] = erro
        finally:
            with _lock:
                fios = _abandonados.get(host)
                if fios is not None:
                    fios.discard(threading.current_thread())
                    if not fios:
                        del _abandonados[host]

    # Contexto copiado de propósito: o orçamento (ContextVar) tem de
    # valer dentro da thread, senão a conferência entre pedaços some.
    fio = threading.Thread(
        target=contextvars.copy_context().run,
        args=(alvo,),
        daemon=True,
        name="ultra-http-prazo",
    )
    fio.start()
    fio.join(restante)
    if fio.is_alive():
        # Registra antes de desistir: quem limita concorrência espera
        # este fio em aguardar_requisicoes_abandonadas antes de
        # liberar a vaga. Se ele terminar no meio do registro, o
        # finally do alvo já limpou e a conferência abaixo desfaz.
        with _lock:
            _abandonados.setdefault(host, set()).add(fio)
        if not fio.is_alive():
            with _lock:
                fios = _abandonados.get(host)
                if fios is not None:
                    fios.discard(fio)
                    if not fios:
                        del _abandonados[host]
        for resposta in resposta_ref:
            with contextlib.suppress(Exception):
                resposta.close()
        raise HttpBudgetExceeded(host, 0.0, "tempo")
    if "erro" in caixa:
        raise caixa["erro"]
    return caixa["resposta"]


async def _ler_stream_async(client, method, url, host, kwargs_limitado):
    """``_ler_stream_sync`` assíncrono, com a mesma leitura em streaming."""
    async with client.stream(method, url, **kwargs_limitado) as response:
        pedacos = []
        async for pedaco in response.aiter_raw():
            pedacos.append(pedaco)
            _exigir_prazo_requisicao(host)
        _exigir_prazo_requisicao(host)
        if isinstance(response, httpx.Response):
            return httpx.Response(
                response.status_code,
                headers=response.headers,
                content=b"".join(pedacos),
                request=response.request,
                extensions=response.extensions,
            )
        return response


async def _executar_async(client, method, url, host, kwargs):
    """``_executar_sync`` assíncrono, com cancelamento no vencimento.

    Diferente do síncrono, aqui o prazo cancela a operação em
    andamento de verdade (``asyncio.wait_for``): cabeçalhos ou pedaço
    que não chegam até o vencimento abortam e o ``async with`` fecha
    a resposta antes de ``HttpBudgetExceeded`` subir.
    """
    kwargs_limitado = _kwargs_com_timeout_limitado(host, kwargs)
    restante = tempo_restante_requisicao()
    if restante is None or not hasattr(client, "stream"):
        # O endpoint assinado do Qobuz historicamente usa .request() no projeto;
        # manter essa interface também preserva clientes e mocks compatíveis.
        if "track/lyricsUrl" in url:
            return await client.request(method.lower(), url, **kwargs_limitado)
        return await getattr(client, method.lower())(url, **kwargs_limitado)
    try:
        return await asyncio.wait_for(
            _ler_stream_async(client, method, url, host, kwargs_limitado),
            timeout=restante,
        )
    except (TimeoutError, asyncio.TimeoutError) as erro:
        raise HttpBudgetExceeded(host, 0.0, "tempo") from erro


def request_sync(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    max_attempts: int | None = None,
    **kwargs: Any,
) -> httpx.Response:
    """Executa request síncrona resiliente; falhas finais são propagadas.

    ``max_attempts=1`` é para quem prefere desistir na hora a insistir
    (ex.: tradução automática opt-in diante de um 429): a espera de
    cooldown já publicada e o orçamento de ``http_budget`` continuam
    valendo antes da única tentativa, e um 429/503 publica o cooldown
    para as próximas chamadas ao mesmo host.
    """
    method = method.upper()
    host = _host(url)
    attempts = _MAX_ATTEMPTS if method in {"GET", "HEAD"} else 1
    if max_attempts is not None:
        attempts = max(1, min(int(max_attempts), attempts))
    espera = vigia_padrao().iniciar(
        "consultando serviço", servico=host, motivo="rede", total_tentativas=attempts
    )
    try:
        return _request_sync_vigiado(client, method, url, host, attempts, espera, kwargs)
    except BaseException:
        espera.concluir(falhou=True)
        raise
    finally:
        espera.concluir()


def _request_sync_vigiado(client, method, url, host, attempts, espera, kwargs):
    for attempt in range(1, attempts + 1):
        espera.atualizar(tentativa=attempt, motivo="rede")
        _wait_host(host, espera)
        try:
            response = _executar_sync(client, method, url, host, kwargs)
            status = getattr(response, "status_code", 200)
            retryable = isinstance(status, int) and (status in {408, 425, 429} or status >= 500)
            if not retryable:
                return response
            if attempt == attempts:
                if response.status_code in {429, 503}:
                    # Mesmo desistindo, o host pediu pausa: publica para as
                    # próximas chamadas não baterem nele durante o cooldown.
                    _publish_cooldown(host, _delay(attempt, _retry_after(response.headers)))
                logger.debug(
                    "HTTP %s %s continuou retornando %s após %d tentativas",
                    method,
                    host,
                    response.status_code,
                    attempts,
                )
                return response
            delay = _delay(attempt, _retry_after(response.headers))
            response.close()
            shared_cooldown = response.status_code in {429, 503}
            if shared_cooldown:
                _publish_cooldown(host, delay)
            logger.debug(
                "HTTP %s %s retornou %s; retry %d/%d em %.2fs",
                method,
                host,
                response.status_code,
                attempt,
                attempts,
                delay,
            )
            espera.atualizar(
                motivo=motivo_de_status(response.status_code),
                tentativa=attempt + 1,
                proxima_em=delay,
            )
            if not shared_cooldown:
                _check_budget(host, delay)
                vigia_padrao().dormir_sync(delay, espera)
        except httpx.TransportError:
            if attempt == attempts:
                raise
            delay = _delay(attempt, None)
            _check_budget(host, delay)
            espera.atualizar(motivo="reconectando", tentativa=attempt + 1, proxima_em=delay)
            vigia_padrao().dormir_sync(delay, espera)
    raise RuntimeError("fluxo de retry HTTP inesperado")


async def request_async(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    max_attempts: int | None = None,
    **kwargs: Any,
) -> httpx.Response:
    """Executa request assíncrona resiliente sem bloquear o event loop.

    ``max_attempts`` tem a mesma semântica de ``request_sync``.
    """
    method = method.upper()
    host = _host(url)
    attempts = _MAX_ATTEMPTS if method in {"GET", "HEAD"} else 1
    if max_attempts is not None:
        attempts = max(1, min(int(max_attempts), attempts))
    espera = vigia_padrao().iniciar(
        "consultando serviço", servico=host, motivo="rede", total_tentativas=attempts
    )
    vigia_padrao()._garantir_tarefa()
    try:
        return await _request_async_vigiado(client, method, url, host, attempts, espera, kwargs)
    except BaseException:
        espera.concluir(falhou=True)
        raise
    finally:
        espera.concluir()


async def _request_async_vigiado(client, method, url, host, attempts, espera, kwargs):
    for attempt in range(1, attempts + 1):
        espera.atualizar(tentativa=attempt, motivo="rede")
        await _await_host(host, espera)
        try:
            response = await _executar_async(client, method, url, host, kwargs)
            status = getattr(response, "status_code", 200)
            retryable = isinstance(status, int) and (status in {408, 425, 429} or status >= 500)
            if not retryable:
                return response
            if attempt == attempts:
                if response.status_code in {429, 503}:
                    # Mesmo desistindo, o host pediu pausa: publica para as
                    # próximas chamadas não baterem nele durante o cooldown.
                    _publish_cooldown(host, _delay(attempt, _retry_after(response.headers)))
                logger.debug(
                    "HTTP %s %s continuou retornando %s após %d tentativas",
                    method,
                    host,
                    response.status_code,
                    attempts,
                )
                return response
            delay = _delay(attempt, _retry_after(response.headers))
            await response.aclose()
            shared_cooldown = response.status_code in {429, 503}
            if shared_cooldown:
                _publish_cooldown(host, delay)
            logger.debug(
                "HTTP %s %s retornou %s; retry %d/%d em %.2fs",
                method,
                host,
                response.status_code,
                attempt,
                attempts,
                delay,
            )
            espera.atualizar(
                motivo=motivo_de_status(response.status_code),
                tentativa=attempt + 1,
                proxima_em=delay,
            )
            if not shared_cooldown:
                _check_budget(host, delay)
                await vigia_padrao().dormir_async(delay, espera)
        except httpx.TransportError:
            if attempt == attempts:
                raise
            delay = _delay(attempt, None)
            _check_budget(host, delay)
            espera.atualizar(motivo="reconectando", tentativa=attempt + 1, proxima_em=delay)
            await vigia_padrao().dormir_async(delay, espera)
    raise RuntimeError("fluxo de retry HTTP inesperado")


def _reset_state_for_tests() -> None:
    """Limpa cooldowns compartilhados; uso exclusivo dos testes."""
    with _lock:
        _cooldowns.clear()


def bounded_worker_count(value: str | int | float | None, *, maximum: int = 16) -> int:
    """Normaliza max_workers sem o antigo teto artificial de quatro letras."""
    try:
        workers = int(value or 1)
    except (TypeError, ValueError):
        workers = 1
    return max(1, min(workers, max(1, int(maximum))))
