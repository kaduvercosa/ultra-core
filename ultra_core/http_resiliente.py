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
"""

from __future__ import annotations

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
    deadline: float  # time.monotonic() em que o orçamento acaba
    max_cooldown_wait: float  # maior pausa de cooldown aceita (s)
    total: float  # duração do orçamento ao abrir (teto do restante)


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
def http_budget(seconds: float, *, max_cooldown_wait: float = 5.0) -> Iterator[None]:
    """Limita quanto as requisições deste bloco podem ESPERAR (não o tempo de rede).

    Combina com um orçamento já aberto pegando o mais restrito dos dois.
    """
    total = max(0.0, float(seconds))
    deadline = time.monotonic() + total
    cap = max(0.0, float(max_cooldown_wait))
    atual = _budget.get()
    if atual is not None:
        deadline = min(deadline, atual.deadline)
        cap = min(cap, atual.max_cooldown_wait)
        total = min(total, atual.total)
    token = _budget.set(_Budget(deadline, cap, total))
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
            response = getattr(client, method.lower())(url, **kwargs)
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
            # O endpoint assinado do Qobuz historicamente usa .request() no projeto;
            # manter essa interface também preserva clientes e mocks compatíveis.
            if "track/lyricsUrl" in url:
                response = await client.request(method.lower(), url, **kwargs)
            else:
                response = await getattr(client, method.lower())(url, **kwargs)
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
