"""Prazo total opcional da cascata de letras (`total_budget`).

Contrato: quem não passa `total_budget` segue como sempre (sem teto,
timeout da requisição intocado). Quem passa compartilha um prazo só
entre provedores e tradução automática (Google): timeout de cada
requisição limitado ao restante, fonte nova não é consultada com o
prazo vencido e a reserva sincronizada já achada é entregue ao vencer
o prazo em vez de se perder (o teto externo do deezer descartava a
reserva junto com o resultado tardio). `on_provider` avisa a fonte
consultada sem poder derrubar a cascata.
"""

from __future__ import annotations

import asyncio
import struct
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

from ultra_core import http_resiliente
from ultra_core.http_resiliente import (
    HttpBudgetExceeded,
    http_budget,
    request_async,
    request_sync,
    tempo_restante_requisicao,
)
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine
from ultra_core.letras.provedores import OpcoesLetra
from ultra_core.tags.escrita import ler_tags

pytestmark = pytest.mark.unit

SINCRONIZADA = "[00:01.000]Hello world again\n[00:03.000]We sing together now"
BILINGUE = (
    "[00:01.000]Hello world again\n[00:01.000]Olá mundo de novo\n"
    "[00:03.000]We sing together now\n[00:03.000]Cantamos juntos agora"
)


def flac_minimo(caminho):
    info = (
        struct.pack(">HH", 4096, 4096)
        + (0).to_bytes(3, "big")
        + (0).to_bytes(3, "big")
        + ((44100 << 44) | (1 << 41) | (15 << 36)).to_bytes(8, "big")
        + bytes(16)
    )
    caminho.write_bytes(b"fLaC" + bytes([0x80, 0, 0, 34]) + info)
    return str(caminho)


def candidata(texto=SINCRONIZADA, fonte="BiniLyrics", **kwargs):
    return LyricsCandidate(text=texto, source=fonte, synchronized=True, language="en", **kwargs)


def engine_com_fontes(fontes, settings=None, session=None):
    engine = LyricsEngine(session=session or MagicMock(), settings=settings)
    engine.PROVIDERS = tuple(fontes)
    return engine


class SessaoLenta:
    """Session falsa: dorme o timeout recebido e estoura como o httpx."""

    def __init__(self):
        self.timeouts = []

    def get(self, url, **kwargs):
        timeout = kwargs.get("timeout")
        self.timeouts.append(timeout)
        time.sleep(min(float(timeout or 0), 5.0))
        raise httpx.ReadTimeout("lento", request=httpx.Request("GET", url))


# ------------------------------------------------- http_resiliente: teto
class ClienteRegistro:
    def __init__(self, respostas=None):
        self.kwargs = []
        self.respostas = list(respostas) if respostas is not None else None

    def get(self, url, **kwargs):
        self.kwargs.append(kwargs)
        if self.respostas is None:
            return SimpleNamespace(status_code=200, headers={})
        resposta = self.respostas.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


def test_sem_prazo_total_timeout_intocado():
    http_resiliente._reset_state_for_tests()
    cliente = ClienteRegistro()
    request_sync(cliente, "GET", "https://exemplo.test/x", timeout=8)
    assert cliente.kwargs[0]["timeout"] == 8
    # Orçamento só de espera (network_budget por fonte): idem.
    cliente = ClienteRegistro()
    with http_budget(15, max_cooldown_wait=5):
        assert tempo_restante_requisicao() is None
        request_sync(cliente, "GET", "https://exemplo.test/x", timeout=8)
    assert cliente.kwargs[0]["timeout"] == 8


def test_prazo_total_limita_timeout_ao_restante():
    http_resiliente._reset_state_for_tests()
    cliente = ClienteRegistro()
    with http_budget(0.5, max_cooldown_wait=0.5, limitar_timeout=True):
        restante = tempo_restante_requisicao()
        assert restante is not None and 0 < restante <= 0.5
        request_sync(cliente, "GET", "https://exemplo.test/x", timeout=8)
        # Timeout menor que o restante fica como veio; ausente vira o restante.
        request_sync(cliente, "GET", "https://exemplo.test/x", timeout=0.1)
        request_sync(cliente, "GET", "https://exemplo.test/x")
    assert 0 < cliente.kwargs[0]["timeout"] <= 0.5
    assert cliente.kwargs[1]["timeout"] == 0.1
    assert 0 < cliente.kwargs[2]["timeout"] <= 0.5
    assert tempo_restante_requisicao() is None


def test_prazo_total_limita_fases_do_httpx_timeout():
    http_resiliente._reset_state_for_tests()
    cliente = ClienteRegistro()
    with http_budget(0.5, limitar_timeout=True):
        request_sync(
            cliente,
            "GET",
            "https://exemplo.test/x",
            timeout=httpx.Timeout(connect=8, read=8, write=8, pool=8),
        )
    timeout = cliente.kwargs[0]["timeout"]
    assert all(0 < fase <= 0.5 for fase in (timeout.connect, timeout.read, timeout.write, timeout.pool))


def test_prazo_total_vencido_nem_toca_a_rede():
    http_resiliente._reset_state_for_tests()
    cliente = ClienteRegistro()
    with http_budget(0, limitar_timeout=True), pytest.raises(HttpBudgetExceeded) as exc:
        request_sync(cliente, "GET", "https://exemplo.test/x", timeout=8)
    assert exc.value.reason == "tempo"
    assert cliente.kwargs == []


def test_orcamento_interno_de_espera_nao_encurta_requisicao_alem_do_total():
    # Por fonte (só espera, 0.2 s) aninhado no total (5 s): a requisição
    # é limitada pelo total, não pelo orçamento interno.
    http_resiliente._reset_state_for_tests()
    cliente = ClienteRegistro()
    with http_budget(5, limitar_timeout=True), http_budget(0.2, max_cooldown_wait=0.2):
        request_sync(cliente, "GET", "https://exemplo.test/x", timeout=8)
    assert 0.2 < cliente.kwargs[0]["timeout"] <= 5


def test_retry_dentro_do_prazo_total_nao_passa_do_teto():
    http_resiliente._reset_state_for_tests()
    erro = httpx.ReadTimeout("lento", request=httpx.Request("GET", "https://exemplo.test/x"))
    cliente = ClienteRegistro([erro, SimpleNamespace(status_code=200, headers={})])
    inicio = time.monotonic()
    with http_budget(0.4, limitar_timeout=True), pytest.raises(HttpBudgetExceeded):
        request_sync(cliente, "GET", "https://exemplo.test/x", timeout=8)
    # Uma tentativa só: a pausa do retry não cabe no restante.
    assert len(cliente.kwargs) == 1
    assert time.monotonic() - inicio < 2


def test_prazo_total_tambem_no_async():
    http_resiliente._reset_state_for_tests()
    registros = []

    class ClienteAsync:
        async def get(self, url, **kwargs):
            registros.append(kwargs)
            return SimpleNamespace(status_code=200, headers={})

    async def consultar():
        with http_budget(0.5, limitar_timeout=True):
            return await request_async(ClienteAsync(), "GET", "https://exemplo.test/x", timeout=8)

    assert asyncio.run(consultar()).status_code == 200
    assert 0 < registros[0]["timeout"] <= 0.5


# ------------------------------------------------------- cascata: reserva
def test_reserva_sincronizada_entregue_ao_vencer_o_prazo(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    sessao = SessaoLenta()
    engine = engine_com_fontes(
        ("_provider_binilyrics", "_provider_musixmatch", "_provider_unison"),
        settings=OpcoesLetra(lyrics_translation_lang="pt"),
        session=sessao,
    )
    engine._provider_binilyrics = lambda query: candidata()
    consultadas = []

    def musixmatch_lento(query):
        consultadas.append("musixmatch")
        return request_sync(sessao, "GET", "https://exemplo.test/mxm", timeout=8)

    engine._provider_musixmatch = musixmatch_lento
    engine._provider_unison = lambda query: consultadas.append("unison")
    eventos = []
    inicio = time.monotonic()
    resultado = engine.fetch_and_inject(
        arquivo,
        "Artista",
        "Faixa",
        "Álbum",
        quiet=True,
        network_budget=15,
        total_budget=0.3,
        on_provider=eventos.append,
    )
    decorrido = time.monotonic() - inicio
    assert resultado["success"] is True
    assert resultado["source"] == "BiniLyrics"
    assert resultado["synchronized"] is True
    assert resultado["deadline_exceeded"] is True
    assert "Hello world again" in ler_tags(arquivo)["LYRICS"][0]
    # Timeout da requisição limitado ao restante, sem fonte nova depois.
    assert sessao.timeouts and 0 < sessao.timeouts[0] <= 0.3
    assert consultadas == ["musixmatch"]
    assert eventos == ["BiniLyrics", "Musixmatch"]
    assert decorrido < 2


def test_sem_prazo_total_reserva_espera_bilingue_como_sempre(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = engine_com_fontes(
        ("_provider_binilyrics", "_provider_musixmatch"),
        settings=OpcoesLetra(lyrics_translation_lang="pt"),
    )
    engine._provider_binilyrics = lambda query: candidata()
    engine._provider_musixmatch = lambda query: candidata(
        BILINGUE, "Musixmatch", bilingual=True, translation_kind="humana"
    )
    eventos = []
    resultado = engine.fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, on_provider=eventos.append
    )
    assert resultado["success"] is True
    assert resultado["source"] == "Musixmatch"
    assert resultado["bilingual"] is True
    assert resultado["deadline_exceeded"] is False
    assert eventos == ["BiniLyrics", "Musixmatch"]


def test_sem_reserva_prazo_vencido_devolve_tempo_esgotado(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    sessao = SessaoLenta()
    engine = engine_com_fontes(("_provider_lrclib",), session=sessao)
    engine._provider_lrclib = lambda query: request_sync(
        sessao, "GET", "https://exemplo.test/lrclib", timeout=12
    )
    inicio = time.monotonic()
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, total_budget=0.3)
    assert time.monotonic() - inicio < 2
    assert resultado["success"] is False
    assert resultado["deadline_exceeded"] is True
    assert resultado["error"] == "letra: tempo esgotado (0.3s)"
    assert "LYRICS" not in ler_tags(arquivo)


def test_prazo_zero_nao_consulta_fonte_nem_emite_evento(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = engine_com_fontes(("_provider_lrclib",))
    consultadas = []
    engine._provider_lrclib = lambda query: consultadas.append(1)
    eventos = []
    resultado = engine.fetch_and_inject(
        arquivo,
        "Artista",
        "Faixa",
        "Álbum",
        quiet=True,
        total_budget=0,
        on_provider=eventos.append,
    )
    assert consultadas == [] and eventos == []
    assert resultado["success"] is False
    assert resultado["deadline_exceeded"] is True
    assert resultado["error"] == "letra: tempo esgotado (0s)"


def test_on_provider_que_falha_nao_derruba_a_cascata(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = engine_com_fontes(("_provider_lrclib",))
    engine._provider_lrclib = lambda query: candidata(fonte="LRCLIB")

    def evento_quebrado(rotulo):
        raise RuntimeError("tela quebrou")

    resultado = engine.fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, on_provider=evento_quebrado
    )
    assert resultado["success"] is True
    assert resultado["source"] == "LRCLIB"


# ------------------------------------------------- Google no mesmo prazo
def test_google_compartilha_o_prazo_total(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    sessao = SessaoLenta()
    engine = engine_com_fontes(
        ("_provider_lrclib",),
        settings=OpcoesLetra(lyrics_translation_lang="pt", lyrics_auto_translation=True),
        session=sessao,
    )

    def lrclib(query):
        time.sleep(0.25)  # consome quase todo o prazo antes da entrega
        return candidata(fonte="LRCLIB")

    engine._provider_lrclib = lrclib
    inicio = time.monotonic()
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, total_budget=0.35)
    assert time.monotonic() - inicio < 2
    # Original entregue sem tradução: o Google só teve o restante.
    assert resultado["success"] is True
    assert resultado["bilingual"] is False
    assert resultado["deadline_exceeded"] is True
    assert sessao.timeouts and 0 < sessao.timeouts[0] <= 0.15
    assert "Olá" not in ler_tags(arquivo)["LYRICS"][0]


def test_google_nem_e_chamado_com_prazo_vencido(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    sessao = SessaoLenta()
    engine = engine_com_fontes(
        ("_provider_binilyrics", "_provider_musixmatch"),
        settings=OpcoesLetra(lyrics_translation_lang="pt", lyrics_auto_translation=True),
        session=sessao,
    )
    engine._provider_binilyrics = lambda query: candidata()
    engine._provider_musixmatch = lambda query: time.sleep(0.4)
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, total_budget=0.3)
    assert resultado["success"] is True
    assert resultado["bilingual"] is False
    assert resultado["deadline_exceeded"] is True
    assert sessao.timeouts == []  # Google nem tentou depois do prazo


# ------------------------------------------------------------- dedup
def test_dedup_espera_da_outra_thread_respeita_o_prazo(tmp_path):
    arquivo_lider = flac_minimo(tmp_path / "lider.flac")
    arquivo_seguidor = flac_minimo(tmp_path / "seguidor.flac")
    engine = engine_com_fontes(("_provider_lrclib",))
    entrou = threading.Event()

    def lrclib_lento(query):
        entrou.set()
        time.sleep(1.0)
        return candidata(fonte="LRCLIB")

    engine._provider_lrclib = lrclib_lento
    caixa = {}
    lider = threading.Thread(
        target=lambda: caixa.update(
            lider=engine.fetch_and_inject(arquivo_lider, "Artista", "Faixa", "Álbum", quiet=True)
        )
    )
    lider.start()
    assert entrou.wait(2)
    inicio = time.monotonic()
    seguidor = engine.fetch_and_inject(
        arquivo_seguidor, "Artista", "Faixa", "Álbum", quiet=True, total_budget=0.2
    )
    decorrido = time.monotonic() - inicio
    lider.join(5)
    assert decorrido < 0.8  # não esperou a consulta do líder terminar
    assert seguidor["success"] is False
    assert seguidor["deadline_exceeded"] is True
    assert caixa["lider"]["success"] is True
    assert caixa["lider"]["deadline_exceeded"] is False


# ------------------------------------------- resposta parcelada lenta
class ClienteParcelado:
    """Cliente httpx real (MockTransport) com corpo parcelado lento."""

    def __init__(self, pedacos, intervalo):
        self.pedacos = pedacos
        self.intervalo = intervalo
        self.fechada = False
        dono = self

        class Fluxo(httpx.SyncByteStream):
            def __iter__(self):
                for pedaco in dono.pedacos:
                    time.sleep(dono.intervalo)
                    yield pedaco

            def close(self):
                dono.fechada = True

        def handler(request):
            return httpx.Response(200, stream=Fluxo(), headers={"content-type": "application/json"})

        self._cliente = httpx.Client(transport=httpx.MockTransport(handler))

    def stream(self, method, url, **kwargs):
        return self._cliente.stream(method, url, **kwargs)


def test_resposta_parcelada_lenta_respeita_prazo_de_parede():
    http_resiliente._reset_state_for_tests()
    cliente = ClienteParcelado([b'{"a":', b"1", b"}"], intervalo=0.15)
    inicio = time.monotonic()
    with http_budget(0.3, limitar_timeout=True), pytest.raises(HttpBudgetExceeded):
        request_sync(cliente, "GET", "https://exemplo.test/x", timeout=8)
    # Não esperou a resposta inteira (0.45 s de pedaços) nem o timeout.
    assert time.monotonic() - inicio < 0.9
    assert cliente.fechada is True


def test_streaming_dentro_do_prazo_preserva_conteudo():
    http_resiliente._reset_state_for_tests()
    cliente = ClienteParcelado([b'{"a":', b"1}"], intervalo=0.01)
    with http_budget(5, limitar_timeout=True):
        resposta = request_sync(cliente, "GET", "https://exemplo.test/x", timeout=8)
    assert resposta.status_code == 200
    assert resposta.json() == {"a": 1}


# ------------------------------------------------ trava do Musixmatch
def test_trava_do_token_musixmatch_respeita_o_prazo(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = engine_com_fontes(
        ("_provider_binilyrics", "_provider_musixmatch"),
        settings=OpcoesLetra(lyrics_translation_lang="pt"),
    )
    engine._provider_binilyrics = lambda query: candidata()
    # Outra faixa segurando a trava do token durante o prazo inteiro.
    assert engine._mxm_lock.acquire(timeout=1)
    try:
        inicio = time.monotonic()
        resultado = engine.fetch_and_inject(
            arquivo, "Artista", "Faixa", "Álbum", quiet=True, total_budget=0.3
        )
        decorrido = time.monotonic() - inicio
    finally:
        engine._mxm_lock.release()
    assert decorrido < 2
    assert resultado["success"] is True
    assert resultado["source"] == "BiniLyrics"
    assert resultado["deadline_exceeded"] is True


# --------------------------------------- candidata interrompida/cache
def test_candidata_interrompida_nao_vira_cache_completo(tmp_path):
    arquivo1 = flac_minimo(tmp_path / "um.flac")
    arquivo2 = flac_minimo(tmp_path / "dois.flac")
    engine = engine_com_fontes(("_provider_lrclib",), settings=OpcoesLetra(lyrics_translation_lang="pt"))
    chamadas = []

    def lrclib(query):
        chamadas.append(1)
        if len(chamadas) == 1:
            time.sleep(0.4)  # retorna depois do prazo: reserva local
            return candidata(fonte="LRCLIB")
        return candidata(BILINGUE, "LRCLIB", bilingual=True, translation_kind="humana")

    engine._provider_lrclib = lrclib
    primeiro = engine.fetch_and_inject(arquivo1, "Artista", "Faixa", "Álbum", quiet=True, total_budget=0.3)
    assert primeiro["success"] is True and primeiro["bilingual"] is False
    # Mesma faixa de novo, com tempo: consulta a fonte, não herda o cache.
    segundo = engine.fetch_and_inject(arquivo2, "Artista", "Faixa", "Álbum", quiet=True)
    assert len(chamadas) == 2
    assert segundo["success"] is True and segundo["bilingual"] is True


def test_ultima_fonte_retornando_sem_letra_apos_prazo_marca_tempo_esgotado(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = engine_com_fontes(("_provider_lrclib",))
    engine._provider_lrclib = lambda query: time.sleep(0.4)
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, total_budget=0.3)
    assert resultado["success"] is False
    assert resultado["deadline_exceeded"] is True
    assert resultado["error"] == "letra: tempo esgotado (0.3s)"


def test_gzip_no_streaming_decodifica_uma_vez_so():
    import gzip

    http_resiliente._reset_state_for_tests()
    corpo = gzip.compress(b'{"a": 1}')

    class Fluxo(httpx.SyncByteStream):
        def __iter__(self):
            yield corpo

    def handler(request):
        return httpx.Response(
            200,
            stream=Fluxo(),
            headers={"content-type": "application/json", "content-encoding": "gzip"},
        )

    cliente = httpx.Client(transport=httpx.MockTransport(handler))
    with http_budget(5, limitar_timeout=True):
        resposta = request_sync(cliente, "GET", "https://exemplo.test/x", timeout=8)
    assert resposta.json() == {"a": 1}

    class FluxoAsync(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield corpo

    def handler_async(request):
        return httpx.Response(
            200,
            stream=FluxoAsync(),
            headers={"content-type": "application/json", "content-encoding": "gzip"},
        )

    async def consultar():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler_async)) as cliente_async:
            with http_budget(5, limitar_timeout=True):
                return await request_async(cliente_async, "GET", "https://exemplo.test/x", timeout=8)

    assert asyncio.run(consultar()).json() == {"a": 1}


def test_fonte_sem_letra_perto_do_prazo_nao_pula_a_proxima(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = engine_com_fontes(("_provider_lrclib", "_provider_kugou"))

    def lrclib(query):
        time.sleep(0.28)
        return

    engine._provider_lrclib = lrclib
    engine._provider_kugou = lambda query: candidata(fonte="KuGou")
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, total_budget=0.6)
    assert resultado["success"] is True
    assert resultado["source"] == "KuGou"
    assert resultado["deadline_exceeded"] is False
