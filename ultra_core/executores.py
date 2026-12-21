"""Executores de thread dedicados do núcleo, por tipo de trabalho.

Antes, todo o trabalho síncrono do núcleo (relatório, scan, dedup,
diário da capa Apple, assinatura de imagem) ia para o executor padrão
do asyncio -- o mesmo que os programas usam para baixar/gravar tags.
Um scan lendo pastas ou vários relatórios gravando ao mesmo tempo
podiam ocupar as threads padrão e atrasar o trabalho do programa (e
vice-versa), sem nenhum limite pensado para o a-Shell/iPhone.

Agora cada tipo tem o seu ``ThreadPoolExecutor`` limitado e nomeado:

- ``disco`` (4): arquivos do relatório, leitura de pastas do scan,
  diário de erros da capa Apple e a trava interprocesso do relatório.
  É I/O de arquivo: algumas em paralelo ajudam, dezenas só disputam o
  flash do aparelho.
- ``sqlite`` (2): dedup e catálogo. O WAL deixa ler enquanto escreve,
  mas escrita continua serializada pelo banco; 2 threads bastam para
  uma leitura não esperar atrás de uma escrita, sem enfileirar
  escritores brigando pelo ``busy_timeout``.
- ``cpu`` (2): assinatura perceptual da capa (Pillow). CPU de verdade;
  mais threads que isso só esquentam o aparelho sem acelerar.

Os executores nascem preguiçosamente no primeiro uso (importar o
núcleo não cria thread nenhuma) e são reaproveitados entre event
loops: ``asyncio.run`` repetido no mesmo processo usa os mesmos.

Regra de uso: função rodando num executor não deve esperar outra do
MESMO executor (submeter e bloquear no resultado pode travar a fila
limitada inteira). As funções migradas do núcleo não fazem isso.

O contexto (``contextvars``) de quem chama é preservado, como no
``asyncio.to_thread``: a função roda numa cópia do contexto atual
(o ``run_in_executor`` sozinho NÃO copia -- o relatório depende
disso para o ``_render_html_context`` chegar na thread).
"""

from __future__ import annotations

import asyncio
import contextvars
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any, TypeVar

_T = TypeVar("_T")

# Tamanhos por categoria (ver docstring do módulo). Pequenos de
# propósito: o alvo é o a-Shell/iPhone, não um servidor.
_TAMANHOS = {
    "disco": 4,
    "sqlite": 2,
    "cpu": 2,
}

_executores: dict[str, ThreadPoolExecutor] = {}
_trava = threading.Lock()


def executor(categoria: str) -> ThreadPoolExecutor:
    """O executor da categoria, criado no primeiro uso e reaproveitado."""
    try:
        tamanho = _TAMANHOS[categoria]
    except KeyError:
        raise ValueError(f"categoria de executor desconhecida: {categoria!r}") from None
    atual = _executores.get(categoria)
    if atual is None:
        with _trava:
            atual = _executores.get(categoria)
            if atual is None:
                atual = ThreadPoolExecutor(
                    max_workers=tamanho,
                    thread_name_prefix=f"ultra-{categoria}",
                )
                _executores[categoria] = atual
    return atual


async def rodar(
    categoria: str,
    funcao: Callable[..., _T],
    /,
    *args: Any,
    **kwargs: Any,
) -> _T:
    """Roda ``funcao(*args, **kwargs)`` no executor dedicado da categoria.

    Substitui o ``asyncio.to_thread`` do núcleo sem mudar a semântica:
    mesmo contexto, mesma propagação de exceção e de cancelamento (o
    cancelamento de quem aguarda não mata a thread já rodando -- quem
    precisa esperar o fim usa ``asyncio.shield``, como o relatório já
    fazia).
    """
    loop = asyncio.get_running_loop()
    contexto = contextvars.copy_context()
    return await loop.run_in_executor(
        executor(categoria),
        contexto.run,
        partial(funcao, *args, **kwargs),
    )


def _reiniciar_para_testes() -> None:
    """Encerra os executores criados; o próximo uso cria outros.

    Só para testes que conferem nome/tamanho das threads do zero --
    encerrar com trabalho em andamento espera ele terminar.
    """
    with _trava:
        atuais = list(_executores.values())
        _executores.clear()
    for atual in atuais:
        atual.shutdown(wait=True)
