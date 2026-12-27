"""Prazo total opcional da cascata de letras (`total_budget`).

Contrato: quem não passa `total_budget` mantém os provedores sem teto
total, mas a tradução automática (Google) tem teto próprio de 15 s
(ou `network_budget` menor) compartilhado entre semáforo e lotes.
Quem passa compartilha um prazo só entre provedores e Google -- vale
o menor entre o teto do Google e o restante total: timeout de cada
requisição limitado ao restante, fonte nova não é consultada com o
prazo vencido e a reserva sincronizada já achada é entregue ao vencer
o prazo em vez de se perder (o teto externo do deezer descartava a
reserva junto com o resultado tardio). `on_provider` avisa a fonte
consultada (inclusive "Google Tradutor" na consulta real) sem poder
derrubar a cascata.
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
from ultra_core.letras import engine as engine_mod
from ultra_core.letras import traducao_automatica as traducao_mod
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine
from ultra_core.letras.provedores import OpcoesLetra
from ultra_core.letras.traducao_automatica import (
    limpar_cache_traducao_automatica,
    traduzir_lrc_automatico,
)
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


class SessaoGoogleValida:
    """Google falso que responde válido e registra o timeout de cada lote."""

    def __init__(self, atraso=0.0):
        self.atraso = atraso
        self.timeouts = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.timeouts.append(timeout)
        if self.atraso:
            time.sleep(self.atraso)
        linhas = (params or {})["q"].splitlines()
        saida = []
        for i in range(0, len(linhas), 2):
            saida.append(f"{linhas[i]}\nPT: {linhas[i + 1]}")
        dados = [[["\n".join(saida), (params or {})["q"], None, None]], None, "en"]
        return SimpleNamespace(status_code=200, headers={}, json=lambda: dados, close=lambda: None)


def letra_longa(marca):
    linhas = [f"Verso {marca} numero {i} " + "palavra " * 8 for i in range(40)]
    return "\n".join(f"[{i // 60:02d}:{i % 60:02d}.00]{linha.strip()}" for i, linha in enumerate(linhas))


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
    eventos = []
    resultado = engine.fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, total_budget=0.3, on_provider=eventos.append
    )
    assert resultado["success"] is True
    assert resultado["bilingual"] is False
    assert resultado["deadline_exceeded"] is True
    assert sessao.timeouts == []  # Google nem tentou depois do prazo
    assert eventos == ["BiniLyrics", "Musixmatch"]  # e nem foi anunciado


def test_google_sem_total_budget_segundo_lote_com_timeout_reduzido(tmp_path):
    # Sem total_budget o Google não fica sem teto: network_budget menor
    # vira o prazo total dele e o segundo lote só recebe o que restou
    # depois do primeiro, em vez de um timeout cheio novo.
    limpar_cache_traducao_automatica()
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    sessao = SessaoGoogleValida(atraso=0.15)
    engine = engine_com_fontes(
        ("_provider_lrclib",),
        settings=OpcoesLetra(lyrics_translation_lang="pt", lyrics_auto_translation=True),
        session=sessao,
    )
    engine._provider_lrclib = lambda query: candidata(letra_longa("lotes"), fonte="LRCLIB")
    eventos = []
    resultado = engine.fetch_and_inject(
        arquivo,
        "Artista",
        "Faixa",
        "Álbum",
        quiet=True,
        network_budget=0.5,
        on_provider=eventos.append,
    )
    assert resultado["success"] is True
    assert resultado["bilingual"] is True
    assert resultado["deadline_exceeded"] is False
    assert eventos == ["LRCLIB", "Google Tradutor"]
    assert len(sessao.timeouts) == 2
    assert 0 < sessao.timeouts[0] <= 0.5
    assert 0 < sessao.timeouts[1] <= 0.38
    assert sessao.timeouts[1] < sessao.timeouts[0] - 0.08
    limpar_cache_traducao_automatica()


def test_google_teto_de_15s_sem_total_e_com_total_maior(monkeypatch):
    # O orçamento aberto para o Google nunca passa de 15 s: sem
    # total_budget, com network_budget maior e aninhado num total de
    # 45 s vale 15; com restante total menor, vale o restante.
    restantes = []

    def capturar(session, texto, destino, **kwargs):
        restantes.append(tempo_restante_requisicao())

    monkeypatch.setattr(engine_mod, "traduzir_lrc_automatico", capturar)
    engine = engine_com_fontes(
        (),
        settings=OpcoesLetra(lyrics_translation_lang="pt", lyrics_auto_translation=True),
    )
    engine._com_traducao_automatica(candidata(), network_budget=30)
    with http_budget(45, limitar_timeout=True):
        engine._com_traducao_automatica(candidata(), network_budget=30)
    with http_budget(0.4, limitar_timeout=True):
        engine._com_traducao_automatica(candidata(), network_budget=15)
    assert 14 < restantes[0] <= 15
    assert 14 < restantes[1] <= 15
    assert 0 < restantes[2] <= 0.4


def test_google_espera_do_semaforo_consome_o_orcamento(tmp_path):
    # As duas vagas ocupadas: a espera na fila sai do mesmo orçamento e
    # a requisição, quando a vaga abre, só recebe o tempo que restou.
    limpar_cache_traducao_automatica()
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    sessao = SessaoGoogleValida()
    engine = engine_com_fontes(
        ("_provider_lrclib",),
        settings=OpcoesLetra(lyrics_translation_lang="pt", lyrics_auto_translation=True),
        session=sessao,
    )
    texto = "[00:01.000]Hello semaphore world\n[00:03.000]We wait together now"
    engine._provider_lrclib = lambda query: candidata(texto, fonte="LRCLIB")
    assert traducao_mod._semaforo.acquire(blocking=False)
    assert traducao_mod._semaforo.acquire(blocking=False)
    liberou = threading.Event()

    def liberar_uma():
        traducao_mod._semaforo.release()
        liberou.set()

    temporizador = threading.Timer(0.25, liberar_uma)
    eventos = []
    try:
        temporizador.start()
        resultado = engine.fetch_and_inject(
            arquivo,
            "Artista",
            "Faixa",
            "Álbum",
            quiet=True,
            network_budget=0.6,
            on_provider=eventos.append,
        )
    finally:
        temporizador.cancel()
        if not liberou.is_set():
            traducao_mod._semaforo.release()
        traducao_mod._semaforo.release()
        limpar_cache_traducao_automatica()
    assert resultado["success"] is True
    assert resultado["bilingual"] is True
    assert eventos == ["LRCLIB", "Google Tradutor"]
    assert len(sessao.timeouts) == 1
    assert 0 < sessao.timeouts[0] <= 0.42


def test_google_prazo_vencido_entrega_original_mesmo_com_cache(tmp_path):
    # Cache pronto não fura o prazo: vencido, a original é entregue sem
    # tradução e o Google não é anunciado nem consultado de novo.
    limpar_cache_traducao_automatica()
    sessao = SessaoGoogleValida()
    assert traduzir_lrc_automatico(sessao, SINCRONIZADA, "pt") is not None
    assert len(sessao.timeouts) == 1
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = engine_com_fontes(
        ("_provider_binilyrics", "_provider_musixmatch"),
        settings=OpcoesLetra(lyrics_translation_lang="pt", lyrics_auto_translation=True),
        session=sessao,
    )
    engine._provider_binilyrics = lambda query: candidata()
    engine._provider_musixmatch = lambda query: time.sleep(0.4)
    eventos = []
    try:
        resultado = engine.fetch_and_inject(
            arquivo,
            "Artista",
            "Faixa",
            "Álbum",
            quiet=True,
            total_budget=0.3,
            on_provider=eventos.append,
        )
    finally:
        limpar_cache_traducao_automatica()
    assert resultado["success"] is True
    assert resultado["bilingual"] is False
    assert resultado["deadline_exceeded"] is True
    assert len(sessao.timeouts) == 1  # só a consulta que encheu o cache
    assert "Google Tradutor" not in eventos
    assert "PT: Hello" not in ler_tags(arquivo)["LYRICS"][0]


def test_on_provider_do_google_que_falha_nao_derruba_a_entrega(tmp_path):
    limpar_cache_traducao_automatica()
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    sessao = SessaoGoogleValida()
    engine = engine_com_fontes(
        ("_provider_lrclib",),
        settings=OpcoesLetra(lyrics_translation_lang="pt", lyrics_auto_translation=True),
        session=sessao,
    )
    texto = "[00:01.000]Hello callback world\n[00:03.000]We sing together now"
    engine._provider_lrclib = lambda query: candidata(texto, fonte="LRCLIB")

    def evento_quebrado(rotulo):
        if rotulo == "Google Tradutor":
            raise RuntimeError("tela quebrou")

    try:
        resultado = engine.fetch_and_inject(
            arquivo, "Artista", "Faixa", "Álbum", quiet=True, on_provider=evento_quebrado
        )
    finally:
        limpar_cache_traducao_automatica()
    assert resultado["success"] is True
    assert resultado["bilingual"] is True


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


def test_parcelada_abaixo_do_timeout_libera_no_vencimento():
    # Pedaços a cada 0,2 s com timeout de leitura de 8 s: nenhum
    # timeout estoura, mas o prazo total de 0,45 s tem de liberar
    # quem chamou no vencimento -- não no pedaço seguinte (0,6 s)
    # nem no fim da resposta (1,0 s). É o caso do Google respondendo
    # aos poucos além do teto de 15 s.
    http_resiliente._reset_state_for_tests()
    cliente = ClienteParcelado([b"a", b"b", b"c", b"d", b"e"], intervalo=0.2)
    inicio = time.monotonic()
    with http_budget(0.45, limitar_timeout=True), pytest.raises(HttpBudgetExceeded):
        request_sync(cliente, "GET", "https://exemplo.test/x", timeout=8)
    decorrido = time.monotonic() - inicio
    assert 0.4 <= decorrido < 0.58
    # A resposta é fechada (no socket real isso encerra a leitura);
    # no mock o fio termina no pedaço seguinte e fecha o fluxo.
    limite = time.monotonic() + 2
    while not cliente.fechada and time.monotonic() < limite:
        time.sleep(0.02)
    assert cliente.fechada is True


def test_parcelada_async_cancela_e_fecha_no_vencimento():
    # Mesmo caso no assíncrono: cancelamento real no vencimento e
    # resposta fechada antes de HttpBudgetExceeded subir.
    http_resiliente._reset_state_for_tests()
    fechada = []

    class FluxoAsync(httpx.AsyncByteStream):
        async def __aiter__(self):
            for pedaco in (b"a", b"b", b"c", b"d", b"e"):
                await asyncio.sleep(0.2)
                yield pedaco

        async def aclose(self):
            fechada.append(True)

    def handler(request):
        return httpx.Response(200, stream=FluxoAsync())

    async def consultar():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as cliente:
            with http_budget(0.45, limitar_timeout=True):
                return await request_async(cliente, "GET", "https://exemplo.test/x", timeout=8)

    inicio = time.monotonic()
    with pytest.raises(HttpBudgetExceeded):
        asyncio.run(consultar())
    assert 0.4 <= time.monotonic() - inicio < 0.58
    assert fechada == [True]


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
