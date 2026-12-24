"""Contexto não vaza para thread nova (canário free-threaded 3.15t).

No build free-threaded a thread nova herda uma cópia do
``contextvars`` de quem a criou (``thread_inherit_context`` ligado
por padrão); no build com GIL nasce vazia. Orçamento HTTP, captura
da capa Apple e índice/vista da faixa só podem atravessar quando
quem chama propaga de propósito (task/``asyncio.to_thread``/
``executores.rodar``). Thread crua/de fundo, ``submit`` direto nos
executores dedicados e a consulta de nome da fila rodam com contexto
vazio explícito nos dois builds.

A herança do free-threaded é simulada aqui rodando o alvo da thread
nova numa cópia do contexto do criador -- é o que o 3.15t faz; o
canário manual prova no interpretador real.
"""

from __future__ import annotations

import asyncio
import contextvars
import threading

import pytest

from ultra_core import executores, fila
from ultra_core.apple import links
from ultra_core.http_resiliente import http_budget, tempo_restante_orcamento
from ultra_core.letras.engine import LyricsEngine

pytestmark = pytest.mark.unit


class _ThreadFreeThreaded(threading.Thread):
    """Thread que herda o contexto do criador, como no 3.15t."""

    def __init__(self, *args, **kwargs):
        contexto = contextvars.copy_context()
        alvo = kwargs.get("target")
        if alvo is not None:
            kwargs["target"] = lambda: contexto.run(alvo)
        super().__init__(*args, **kwargs)


def test_isolada_roda_com_contexto_vazio_e_preserva_retorno():
    marca = contextvars.ContextVar("marca_isolada", default="fora")
    marca.set("dentro")

    def trabalho(a, b=0):
        return marca.get(), a + b

    assert executores.isolada(trabalho)(2, b=3) == ("fora", 5)
    # Quem chamou não é afetado pelo isolamento.
    assert marca.get() == "dentro"
    with pytest.raises(RuntimeError, match="falhou"):
        executores.isolada(lambda: (_ for _ in ()).throw(RuntimeError("falhou")))()


def test_thread_isolada_nao_herda_orcamento_nem_captura(monkeypatch):
    visto = {}

    def alvo():
        visto["orcamento"] = tempo_restante_orcamento()
        visto["destino"] = links.destino_atual()

    monkeypatch.setattr(threading, "Thread", _ThreadFreeThreaded)
    token = links.iniciar_captura()
    try:
        with http_budget(30):
            fio = executores.thread_isolada(alvo, daemon=True)
            fio.start()
            fio.join(5)
    finally:
        links.finalizar_captura(token, "album-thread-isolada")
    assert visto == {"orcamento": None, "destino": None}


def test_consulta_de_nome_da_fila_nao_herda_contexto(monkeypatch):
    visto = {}

    def consulta():
        visto["orcamento"] = tempo_restante_orcamento()
        visto["destino"] = links.destino_atual()
        return "Artista — Título", ""

    monkeypatch.setattr(threading, "Thread", _ThreadFreeThreaded)
    token = links.iniciar_captura()
    try:
        with http_budget(30):
            nome = fila._com_prazo(consulta, 5, "timeout")
    finally:
        links.finalizar_captura(token, "album-fila-isolada")
    assert nome == "Artista — Título"
    assert visto == {"orcamento": None, "destino": None}


def test_submit_direto_isola_e_rodar_propaga_de_proposito():
    marca = contextvars.ContextVar("marca_pool", default="fora")
    marca.set("dentro")
    pool = executores.executor("cpu")
    # Submit direto: contexto vazio, mesmo com o criador marcado --
    # e um set sem reset numa tarefa não vaza para a seguinte na
    # mesma thread do pool.
    assert pool.submit(marca.get).result(5) == "fora"
    pool.submit(marca.set, "vazou").result(5)
    assert [pool.submit(marca.get).result(5) for _ in range(4)] == ["fora"] * 4
    assert marca.get() == "dentro"

    async def fluxo():
        with http_budget(30):
            # rodar/to_thread propagam de propósito: o orçamento
            # aberto por quem chama vale dentro da thread.
            restante = await executores.rodar("cpu", tempo_restante_orcamento)
            assert restante is not None and restante <= 30
            restante = await asyncio.to_thread(tempo_restante_orcamento)
            assert restante is not None and restante <= 30

    asyncio.run(fluxo())


def test_threading_local_do_musixmatch_isolado_entre_threads(monkeypatch):
    local = LyricsEngine._mxm_local
    local.meta = {"track_id": "principal"}
    visto = {}

    def outra():
        visto["antes"] = getattr(local, "meta", None)
        local.meta = {"track_id": "outra"}
        visto["depois"] = local.meta

    try:
        for classe in (threading.Thread, _ThreadFreeThreaded):
            visto.clear()
            fio = classe(target=outra, daemon=True)
            fio.start()
            fio.join(5)
            # threading.local não é contextvar: nem a herança de
            # contexto do free-threaded traz o meta da thread mãe.
            assert visto == {"antes": None, "depois": {"track_id": "outra"}}
            assert local.meta == {"track_id": "principal"}
    finally:
        local.meta = None
