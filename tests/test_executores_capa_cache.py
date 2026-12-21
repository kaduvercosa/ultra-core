"""Executores dedicados + reuso da capa Apple (dedup/cache/streaming).

Tudo offline: sessões falsas com a interface que a busca usa
(``get``/``head`` e, quando o teste quer, ``stream``).
"""

import asyncio
import contextvars
import json
import threading

import pytest

from ultra_core import executores
from ultra_core.apple import capa, certeza, links
from ultra_core.http_streaming import get_json_limitado, get_limitado

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _caches_limpos():
    capa.limpar_cache_capa()
    certeza.limpar_cache_assinaturas()
    links.limpar_registro()
    yield
    capa.limpar_cache_capa()
    certeza.limpar_cache_assinaturas()
    links.limpar_registro()


# ---------------------------------------------------------------------------
# Executores dedicados
# ---------------------------------------------------------------------------


def test_executores_por_categoria_nomeados_e_limitados():
    async def fluxo():
        nomes = {}
        for categoria in ("disco", "sqlite", "cpu"):
            nomes[categoria] = await executores.rodar(
                categoria, lambda: threading.current_thread().name
            )
        return nomes

    nomes = asyncio.run(fluxo())
    assert nomes["disco"].startswith("ultra-disco")
    assert nomes["sqlite"].startswith("ultra-sqlite")
    assert nomes["cpu"].startswith("ultra-cpu")
    # Limitados e distintos: nenhum é o executor padrão do asyncio.
    assert executores.executor("disco") is not executores.executor("sqlite")
    assert executores.executor("disco")._max_workers == 4
    assert executores.executor("sqlite")._max_workers == 2
    assert executores.executor("cpu")._max_workers == 2
    with pytest.raises(ValueError, match="desconhecida"):
        executores.executor("rede")


def test_rodar_preserva_contexto_kwargs_e_excecao():
    marca = contextvars.ContextVar("marca", default="fora")

    def trabalho(a, b=0):
        return marca.get(), a + b

    async def fluxo():
        marca.set("dentro")
        assert await executores.rodar("disco", trabalho, 2, b=3) == ("dentro", 5)
        with pytest.raises(RuntimeError, match="falhou"):
            await executores.rodar("cpu", lambda: (_ for _ in ()).throw(RuntimeError("falhou")))

    asyncio.run(fluxo())


def test_categoria_saturada_nao_trava_as_outras():
    liberar = threading.Event()
    ocupadas = []
    trava = threading.Lock()

    def bloquear():
        with trava:
            ocupadas.append(1)
        liberar.wait(5)

    async def fluxo():
        tarefas = [asyncio.create_task(executores.rodar("disco", bloquear)) for _ in range(4)]
        # Espera as 4 threads de disco ocuparem.
        for _ in range(200):
            if len(ocupadas) == 4:
                break
            await asyncio.sleep(0.01)
        assert len(ocupadas) == 4
        # SQLite e CPU seguem livres mesmo com o disco saturado.
        assert await asyncio.wait_for(executores.rodar("sqlite", lambda: "sql"), 2) == "sql"
        assert await asyncio.wait_for(executores.rodar("cpu", lambda: "cpu"), 2) == "cpu"
        liberar.set()
        await asyncio.gather(*tarefas)

    try:
        asyncio.run(fluxo())
    finally:
        liberar.set()


# ---------------------------------------------------------------------------
# Streaming com teto
# ---------------------------------------------------------------------------


class _RespostaStream:
    def __init__(self, pedacos, status=200, headers=None):
        self._pedacos = pedacos
        self.status_code = status
        self.headers = headers or {}
        self.consumidos = 0
        self.fechada = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self.fechada = True
        return False

    async def aiter_bytes(self, tamanho):
        for pedaco in self._pedacos:
            self.consumidos += 1
            yield pedaco


class _ClienteStream:
    def __init__(self, resposta):
        self.resposta = resposta
        self.chamadas = []

    def stream(self, metodo, url, **kw):
        self.chamadas.append((metodo, url, kw))
        return self.resposta


def test_streaming_aborta_antes_do_corpo_inteiro():
    # 100 pedaços de 1 KiB, teto de 4 KiB: lê só até passar do teto.
    resposta = _RespostaStream([b"x" * 1024] * 100)
    status, corpo = asyncio.run(get_limitado(_ClienteStream(resposta), "https://x/img", 4096))
    assert status == 200 and corpo is None
    assert resposta.consumidos <= 6
    assert resposta.fechada


def test_streaming_content_length_grande_nem_comeca():
    resposta = _RespostaStream([b"x" * 10], headers={"content-length": "999999"})
    status, corpo = asyncio.run(get_limitado(_ClienteStream(resposta), "https://x/img", 4096))
    assert (status, corpo) == (200, None)
    assert resposta.consumidos == 0
    assert resposta.fechada


def test_streaming_json_e_status():
    corpo = json.dumps({"results": [1, 2]}).encode()
    resposta = _RespostaStream([corpo[:5], corpo[5:]])
    status, dados, estourou = asyncio.run(
        get_json_limitado(_ClienteStream(resposta), "https://x/search", 4096)
    )
    assert (status, dados, estourou) == (200, {"results": [1, 2]}, False)

    resposta = _RespostaStream([b"erro"], status=500)
    status, dados, estourou = asyncio.run(
        get_json_limitado(_ClienteStream(resposta), "https://x/search", 4096)
    )
    assert (status, dados, estourou) == (500, None, False)
    assert resposta.consumidos == 0


class _RespostaGet:
    def __init__(self, dados=None, status=200, content=b"", headers=None):
        self._dados = dados or {}
        self.status_code = status
        self.content = content
        self.headers = headers or {}

    def json(self):
        return self._dados


class _ClienteGet:
    """Fake histórico: só get/head, content separado do json()."""

    def __init__(self, resposta):
        self.resposta = resposta

    async def get(self, url, **kw):
        return self.resposta


def test_sem_stream_vale_interface_historica():
    cliente = _ClienteGet(_RespostaGet({"results": []}, content=b""))
    status, dados, estourou = asyncio.run(get_json_limitado(cliente, "https://x", 4096))
    assert (status, dados, estourou) == (200, {"results": []}, False)

    cliente = _ClienteGet(_RespostaGet({}, content=b"x" * 5000))
    status, dados, estourou = asyncio.run(get_json_limitado(cliente, "https://x", 4096))
    assert (status, dados, estourou) == (200, None, True)


# ---------------------------------------------------------------------------
# Assinatura de imagem: dedup em voo + cache positivo/negativo
# ---------------------------------------------------------------------------


class _ClienteImagem:
    def __init__(self, status=200):
        self.status = status
        self.gets = 0
        self.simultaneos = 0
        self.max_simultaneos = 0

    async def get(self, url, **kw):
        self.gets += 1
        self.simultaneos += 1
        self.max_simultaneos = max(self.max_simultaneos, self.simultaneos)
        await asyncio.sleep(0.03)
        self.simultaneos -= 1
        return _RespostaGet(status=self.status, content=b"imagem-falsa")


def test_assinatura_dedup_em_voo_e_cache_positivo(monkeypatch):
    monkeypatch.setattr(certeza, "assinatura_imagem", lambda dados: (42, (1, 2, 3)))
    cliente = _ClienteImagem()

    async def fluxo():
        resultados = await asyncio.gather(
            *[certeza._assinatura_de(cliente, "https://x/capa.jpg", None) for _ in range(5)]
        )
        assert resultados == [(42, (1, 2, 3))] * 5
        # Repetição depois: cache, sem baixar de novo.
        assert await certeza._assinatura_de(cliente, "https://x/capa.jpg", None) == (42, (1, 2, 3))
        # Headers diferentes são outra entrada.
        await certeza._assinatura_de(cliente, "https://x/capa.jpg", {"User-Agent": "outro"})

    asyncio.run(fluxo())
    assert cliente.gets == 2


def test_assinatura_cache_negativo_com_validade(monkeypatch):
    monkeypatch.setattr(certeza, "assinatura_imagem", lambda dados: (42, ()))
    cliente = _ClienteImagem(status=404)

    async def fluxo():
        assert await certeza._assinatura_de(cliente, "https://x/nada.jpg", None) is None
        assert await certeza._assinatura_de(cliente, "https://x/nada.jpg", None) is None
        assert cliente.gets == 1
        # Validade vencida: tenta de novo.
        chave = certeza._chave_assinatura("https://x/nada.jpg", None)
        certeza._cache_assinaturas[chave] = (0.0, None)
        assert await certeza._assinatura_de(cliente, "https://x/nada.jpg", None) is None
        assert cliente.gets == 2

    asyncio.run(fluxo())


def test_assinatura_cache_limitado_lru(monkeypatch):
    monkeypatch.setattr(certeza, "_CACHE_MAX", 3)
    monkeypatch.setattr(certeza, "assinatura_imagem", lambda dados: (1, ()))
    cliente = _ClienteImagem()

    async def fluxo():
        for i in range(5):
            await certeza._assinatura_de(cliente, f"https://x/{i}.jpg", None)

    asyncio.run(fluxo())
    assert len(certeza._cache_assinaturas) == 3
    urls = [chave[0] for chave in certeza._cache_assinaturas]
    assert urls == ["https://x/2.jpg", "https://x/3.jpg", "https://x/4.jpg"]


def test_comparar_imagens_em_paralelo(monkeypatch):
    monkeypatch.setattr(certeza, "_pillow", lambda: object())
    monkeypatch.setattr(certeza, "assinatura_imagem", lambda dados: (7, (10, 10, 10)))
    cliente = _ClienteImagem()
    igual, _detalhe = asyncio.run(
        certeza.comparar_imagens(
            cliente,
            "https://static.qobuz.com/images/covers/ab/cd_600.jpg",
            "https://is1.mzstatic.com/image/thumb/a/10000x10000bb.jpg",
        )
    )
    assert igual is True
    assert cliente.max_simultaneos == 2


# ---------------------------------------------------------------------------
# Busca da capa: dedup em voo + cache por sessão
# ---------------------------------------------------------------------------


def _faixa_apple():
    return {
        "wrapperType": "track",
        "kind": "song",
        "artistName": "Artist X",
        "collectionName": "Debut Album",
        "trackName": "Love Me",
        "artworkUrl100": "https://is1.mzstatic.com/image/thumb/a/100x100bb.jpg",
        "collectionId": 111,
        "trackId": 222,
        "trackViewUrl": "https://music.apple.com/br/album/debut/111?i=222&uo=4",
        "collectionViewUrl": "https://music.apple.com/br/album/debut/111?uo=4",
        "trackNumber": 1,
        "discNumber": 1,
        "trackTimeMillis": 180000,
        "trackCount": 10,
    }


class _AppleFake:
    def __init__(self, faixas=None, erro=None, atraso=0.02):
        self.faixas = [_faixa_apple()] if faixas is None else faixas
        self.erro = erro
        self.atraso = atraso
        self.gets = 0
        self.heads = 0

    async def get(self, url, params=None, headers=None, timeout=None, **kw):
        self.gets += 1
        await asyncio.sleep(self.atraso)
        if self.erro is not None:
            raise self.erro
        dados = {"results": self.faixas}
        return _RespostaGet(dados, content=json.dumps(dados).encode())

    async def head(self, url, **kw):
        self.heads += 1
        await asyncio.sleep(self.atraso)
        return _RespostaGet()


_PEDIDO = {
    "artist": "Artist X",
    "album": "Debut Album",
    "track_title": "Love Me",
    "release_kind": "full",
    "strict_edition": True,
    "duration": 180,
    "track_number": 1,
    "disc_number": 1,
    "album_track_count": 10,
}


def test_capa_dedup_em_voo_e_cache_na_sessao():
    apple = _AppleFake()

    async def fluxo():
        resultados = await asyncio.gather(
            *[capa.get_apple_hq_cover(session=apple, **_PEDIDO) for _ in range(5)]
        )
        assert all(r[0] and "10000x10000bb" in r[0] for r in resultados)
        assert len({r[0] for r in resultados}) == 1
        # Uma busca só: 1 GET da busca principal + 1 HEAD da arte.
        assert (apple.gets, apple.heads) == (1, 1)
        # Repetição na mesma sessão: cache, nenhuma requisição nova.
        await capa.get_apple_hq_cover(session=apple, **_PEDIDO)
        assert (apple.gets, apple.heads) == (1, 1)
        # Pedido um pouco diferente (duração): busca nova, mas JSON e
        # HEAD reaproveitados na sessão.
        await capa.get_apple_hq_cover(session=apple, **{**_PEDIDO, "duration": 181})
        assert (apple.gets, apple.heads) == (1, 1)

    asyncio.run(fluxo())

    # Outra sessão não recebe o resultado desta.
    outra = _AppleFake()
    asyncio.run(capa.get_apple_hq_cover(session=outra, **_PEDIDO))
    assert outra.gets == 1

    # Limpar o cache força buscar de novo na mesma sessão (o JSON da
    # sessão continua reaproveitado, então é o HEAD/cache de pedido
    # que se prova aqui pelo tamanho do cache).
    capa.limpar_cache_capa()
    assert len(capa._cache_pedidos) == 0


def test_capa_links_para_cada_chamador_no_dedup():
    apple = _AppleFake()

    async def com_captura():
        token = links.iniciar_captura()
        resultado = await capa.get_apple_hq_cover(session=apple, **_PEDIDO)
        capturado = links.finalizar_captura(token, 999, 888)
        return resultado, capturado

    async def fluxo():
        (r1, c1), (r2, c2) = await asyncio.gather(com_captura(), com_captura())
        assert r1[0] == r2[0]
        assert c1["album_url"] == "https://music.apple.com/br/album/debut/111"
        assert c2["album_url"] == "https://music.apple.com/br/album/debut/111"
        # Busca principal + lookup dos links, uma vez cada.
        assert apple.gets == 2
        # E do cache também entrega os links a um terceiro chamador.
        _r3, c3 = await com_captura()
        assert c3["album_url"] == "https://music.apple.com/br/album/debut/111"
        assert apple.gets == 2

    asyncio.run(fluxo())


def test_capa_negativo_definitivo_cacheado_mas_rede_nao():
    vazia = _AppleFake(faixas=[], atraso=0)

    async def fluxo_vazia():
        url1, _f, motivo1 = await capa.get_apple_hq_cover(session=vazia, **_PEDIDO)
        gets = vazia.gets
        url2, _f, motivo2 = await capa.get_apple_hq_cover(session=vazia, **_PEDIDO)
        assert url1 is url2 is None
        assert motivo1 == motivo2
        assert vazia.gets == gets  # negativo definitivo veio do cache

    asyncio.run(fluxo_vazia())

    quebrada = _AppleFake(erro=ConnectionError("sem rede"), atraso=0)

    async def fluxo_quebrada():
        url, _f, motivo = await capa.get_apple_hq_cover(session=quebrada, **_PEDIDO)
        assert url is None and "sem resposta válida" in motivo
        gets = quebrada.gets
        await capa.get_apple_hq_cover(session=quebrada, **_PEDIDO)
        assert quebrada.gets > gets  # erro de rede não fica cacheado

    asyncio.run(fluxo_quebrada())


def test_capa_trace_nao_reusa():
    apple = _AppleFake(atraso=0)

    async def fluxo():
        trace1: list = []
        await capa.get_apple_hq_cover(session=apple, trace=trace1, **_PEDIDO)
        gets = apple.gets
        trace2: list = []
        await capa.get_apple_hq_cover(session=apple, trace=trace2, **_PEDIDO)
        assert apple.gets > gets
        assert trace1 and trace2

    asyncio.run(fluxo())


def test_capa_cancelar_um_chamador_nao_cancela_os_outros():
    apple = _AppleFake(atraso=0.1)

    async def fluxo():
        lider = asyncio.create_task(capa.get_apple_hq_cover(session=apple, **_PEDIDO))
        seguidor = asyncio.create_task(capa.get_apple_hq_cover(session=apple, **_PEDIDO))
        await asyncio.sleep(0.02)
        lider.cancel()
        with pytest.raises(asyncio.CancelledError):
            await lider
        url, _fonte, _motivo = await seguidor
        assert url and "10000x10000bb" in url
        assert apple.gets == 1

    asyncio.run(fluxo())


def test_capa_cache_de_pedidos_limitado(monkeypatch):
    monkeypatch.setattr(capa, "_CACHE_PEDIDOS_MAX", 2)
    apple = _AppleFake(faixas=[], atraso=0)

    async def fluxo():
        for artista in ("A1", "A2", "A3"):
            await capa.get_apple_hq_cover(
                session=apple, artist=artista, album="Album", track_title="Faixa"
            )

    asyncio.run(fluxo())
    assert len(capa._cache_pedidos) == 2


def test_streaming_com_httpx_real_offline():
    # MockTransport: stream/aiter_bytes de verdade, sem rede.
    import httpx

    def handler(request):
        if request.url.path == "/grande":
            return httpx.Response(200, content=b"x" * 100000)
        return httpx.Response(200, json={"results": []})

    async def fluxo():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, trust_env=False) as cliente:
            status, dados, estourou = await get_json_limitado(
                cliente, "https://itunes.apple.com/search", 4096, params={"term": "x"}
            )
            assert (status, dados, estourou) == (200, {"results": []}, False)
            status, corpo = await get_limitado(cliente, "https://x/grande", 4096)
            assert (status, corpo) == (200, None)

    asyncio.run(fluxo())
