"""Isolamento da suíte: o vigia de demora global não vaza entre testes.

O vigia padrão de ``ultra_core.demora`` é estado global do processo:
``configurar_demora(...)`` (inclusive via ``main()`` do orquestrador,
que traduz ``--atalho``/``--quiet``/``--json`` e ``ULTRA_CORE_DEMORA``
para ``atalho``/``quiet``/``json_modo``/``ativo``) muda a superfície de
quem vier depois no mesmo processo. Sem reset, um teste que ligou
Atalho/quiet ou desligou o vigia fazia a linha de espera -- e o
postfix ``sem dados · Xs`` de uma espera do vigia padrão, se o limiar
também vazasse -- sumir no teste seguinte que pressupõe o padrão.
Com ``pytest-randomly`` a ordem muda a cada rodada, então a falha
aparecia e sumia sem motivo aparente (classe provada no tidal).

A fixture autouse abaixo reinicia o vigia antes E depois de cada
teste e tira ``ULTRA_CORE_DEMORA`` do ambiente durante o teste
(restaurando o valor original no fim): cada teste nasce no padrão de
fábrica, quem quer outra superfície configura explicitamente (ou usa
``monkeypatch.setenv``) e nada do que ele fez alcança o próximo --
nem se o teste falhar no meio.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator

import pytest

from ultra_core.demora import reiniciar_demora_para_testes
from ultra_core.diario_erros import reiniciar_diarios_compartilhados


@contextlib.contextmanager
def demora_isolada() -> Iterator[None]:
    """Vigia padrão limpo ao entrar e ao sair; ambiente restaurado.

    É o mecanismo da fixture autouse, exposto como contextmanager
    para o teste determinístico de isolamento exercitá-lo sem
    depender da ordem de execução dos testes.
    """
    modo_env = os.environ.pop("ULTRA_CORE_DEMORA", None)
    reiniciar_demora_para_testes()
    try:
        yield
    finally:
        reiniciar_demora_para_testes()
        if modo_env is None:
            os.environ.pop("ULTRA_CORE_DEMORA", None)
        else:
            os.environ["ULTRA_CORE_DEMORA"] = modo_env


@pytest.fixture(autouse=True)
def _demora_isolada() -> Iterator[None]:
    """Nenhum teste herda nem deixa superfície de demora para o próximo."""
    with demora_isolada():
        yield


@pytest.fixture(autouse=True)
def _diario_erros_isolado(monkeypatch) -> Iterator[None]:
    """Diário que aprende não vaza entre testes (nem o env dele)."""
    monkeypatch.delenv("ULTRA_DIARIO_ERROS", raising=False)
    reiniciar_diarios_compartilhados()
    yield
    reiniciar_diarios_compartilhados()
