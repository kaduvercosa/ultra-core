"""Diário de erros que aprende + prazo de 30 s da capa Apple.

Offline: relógio injetado, sessões falsas de capa e provedores de
letra dublados. O diário nunca grava segredo/URL/identidade crua,
só pula falha repetida dentro do backoff e sucesso limpa.
"""

import asyncio
import json
import threading
import time
from unittest.mock import MagicMock

import pytest

from ultra_core import pipeline
from ultra_core.apple import PRAZO_BUSCA_CAPA_APPLE_S, capa
from ultra_core.diario_erros import (
    DiarioErros,
    chave_segura,
    sanitizar_motivo,
)
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine
from ultra_core.letras.provedores import OpcoesLetra

pytestmark = pytest.mark.unit


class _Relogio:
    def __init__(self):
        self.agora = 1_800_000_000.0

    def __call__(self):
        return self.agora


def _diario(tmp_path, relogio=None, **kw):
    return DiarioErros(
        caminho=str(tmp_path / "diario_erros.json"),
        agora=relogio or _Relogio(),
        **kw,
    )


# ---------------------------------------------------------------------------
# Diário: aprender, pular, expirar, limpar
# ---------------------------------------------------------------------------


def test_diario_aprende_reduz_depois_pula_e_expira(tmp_path):
    relogio = _Relogio()
    diario = _diario(tmp_path, relogio)
    chave = chave_segura("ISRC123", "Artista", "Faixa")

    assert diario.decisao("letra", "lrcred", chave).acao == "tentar"
    assert diario.registrar_falha(
        "letra", "lrcred", chave, tipo="prazo", motivo="timeout", prazo_s=15, duracao_s=15
    )
    decisao = diario.decisao("letra", "lrcred", chave)
    # Primeira falha só reduz o prazo: não pula nem esconde erro novo.
    assert decisao.acao == "reduzir_prazo"
    assert decisao.prazo_sugerido_s == 7.5
    assert decisao.vezes == 1

    relogio.agora += 61  # backoff da 1ª vencido: sonda tenta de novo
    assert diario.decisao("letra", "lrcred", chave).acao == "tentar"

    assert diario.registrar_falha("letra", "lrcred", chave, tipo="prazo", motivo="timeout")
    decisao = diario.decisao("letra", "lrcred", chave)
    assert decisao.acao == "pular" and decisao.pular
    assert decisao.vezes == 2
    assert decisao.proxima_tentativa_em > relogio.agora

    relogio.agora += 301  # backoff da 2ª vencido: tenta de novo
    assert diario.decisao("letra", "lrcred", chave).acao == "tentar"

    relogio.agora += 8 * 86400  # validade vencida: aprendizado some
    assert diario.decisao("letra", "lrcred", chave).acao == "tentar"


def test_diario_sucesso_limpa_e_fallback_fica_registrado(tmp_path):
    diario = _diario(tmp_path)
    chave = chave_segura("faixa-1")
    diario.registrar_falha("letra", "lrcred", chave, tipo="rede", motivo="sem resposta")
    diario.registrar_falha("letra", "lrcred", chave, tipo="rede", motivo="sem resposta")
    assert diario.registrar_fallback("letra", "lrcred", chave, "lrclib")
    decisao = diario.decisao("letra", "lrcred", chave)
    assert decisao.pular
    assert decisao.fallback_que_funcionou == "lrclib"
    entrada = diario.listar()[0]
    assert entrada["primeira_vez"] and entrada["ultima_vez"]
    assert entrada["fallback"] == "lrclib"

    assert diario.registrar_sucesso("letra", "lrcred", chave)
    assert diario.decisao("letra", "lrcred", chave).acao == "tentar"
    assert diario.listar() == []
    # Sucesso sem entrada não é erro.
    assert diario.registrar_sucesso("letra", "lrcred", chave) is False


def test_diario_ausencia_legitima_nao_penaliza(tmp_path):
    diario = _diario(tmp_path)
    chave = chave_segura("faixa-sem-letra")
    for _ in range(3):
        assert diario.registrar_falha("letra", "lrclib", chave, tipo="ausencia", motivo="não tem") is False
    assert diario.decisao("letra", "lrclib", chave).acao == "tentar"
    assert diario.listar() == []


def test_diario_sanitiza_segredo_url_e_identidade(tmp_path):
    diario = _diario(tmp_path)
    segredo = "token-secreto-1234567890"
    motivo = (
        f"GET https://exemplo.test/letra?access_token={segredo} falhou "
        f"Authorization: Bearer {segredo} cookie=abc123 arl={segredo} "
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.assinatura123"
    )
    assert segredo not in sanitizar_motivo(motivo)
    assert "exemplo.test" not in sanitizar_motivo(motivo)

    diario.registrar_falha("letra", "musixmatch", "BRXXX1234567", tipo="rede", motivo=motivo, prazo_s=15)
    gravado = (tmp_path / "diario_erros.json").read_text(encoding="utf-8")
    assert segredo not in gravado
    assert "exemplo.test" not in gravado
    assert "BRXXX1234567" not in gravado  # identidade só em hash
    assert "eyJhbGciOiJIUzI1NiJ9" not in gravado
    dados = json.loads(gravado)
    entrada = next(iter(dados["entradas"].values()))
    assert len(entrada["motivo"]) <= 160


def test_diario_corrompido_separa_e_nao_derruba(tmp_path):
    arquivo = tmp_path / "diario_erros.json"
    arquivo.write_text("{quebrado", encoding="utf-8")
    diario = _diario(tmp_path)
    assert diario.decisao("letra", "lrcred", chave_segura("x")).acao == "tentar"
    assert (tmp_path / "diario_erros.json.corrompido").exists()
    assert diario.registrar_falha("letra", "lrcred", chave_segura("x"), motivo="timeout")
    assert diario.listar()


def test_diario_teto_de_entradas_e_ordenar_fontes(tmp_path):
    diario = _diario(tmp_path, max_entradas=3)
    for i in range(5):
        diario.registrar_falha("download", f"fonte{i}", chave_segura(f"item{i}"), motivo="erro")
    assert len(diario.listar()) == 3

    chave = chave_segura("album-1")
    diario.registrar_falha("download", "cdn-a", chave, motivo="timeout")
    diario.registrar_falha("download", "cdn-a", chave, motivo="timeout")
    # Penalizada vai para o fim, sem sumir da lista.
    assert diario.ordenar_fontes("download", ["cdn-a", "cdn-b"], chave) == ["cdn-b", "cdn-a"]


def test_diario_env_off_e_caminho_por_env(tmp_path, monkeypatch):
    chave = chave_segura("x")
    monkeypatch.setenv("ULTRA_DIARIO_ERROS", "off")
    diario = DiarioErros(pasta_config=str(tmp_path))
    assert diario.desligado
    assert diario.registrar_falha("letra", "lrcred", chave, motivo="timeout") is False
    assert diario.decisao("letra", "lrcred", chave).acao == "tentar"
    assert not (tmp_path / "diario_erros.json").exists()

    destino = tmp_path / "outro" / "meu-diario.json"
    monkeypatch.setenv("ULTRA_DIARIO_ERROS", str(destino))
    diario = DiarioErros(pasta_config=str(tmp_path))
    assert diario.caminho() == str(destino)
    assert diario.registrar_falha("letra", "lrcred", chave, motivo="timeout")
    assert destino.exists()


def test_diario_concorrencia_nao_corrompe(tmp_path):
    # Instâncias distintas no mesmo arquivo (capa x letra): nenhuma
    # entrada pode sumir na gravação simultânea da outra.
    diarios = [_diario(tmp_path), _diario(tmp_path)]

    def anotar(n):
        for i in range(20):
            diarios[n % 2].registrar_falha(
                "letra", "lrcred", chave_segura(f"faixa-{n}-{i}"), motivo="timeout"
            )

    threads = [threading.Thread(target=anotar, args=(n,)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    dados = json.loads((tmp_path / "diario_erros.json").read_text(encoding="utf-8"))
    assert len(dados["entradas"]) == 80


def test_diario_sem_arquivo_aprende_na_sessao():
    diario = DiarioErros()
    chave = chave_segura("faixa")
    diario.registrar_falha("letra", "lrcred", chave, motivo="timeout")
    diario.registrar_falha("letra", "lrcred", chave, motivo="timeout")
    assert diario.decisao("letra", "lrcred", chave).pular


# ---------------------------------------------------------------------------
# Capa Apple: prazo de 30 s + diário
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
        "trackNumber": 1,
        "discNumber": 1,
        "trackTimeMillis": 180000,
        "trackCount": 10,
    }


class _Resposta:
    def __init__(self, dados=None):
        self.status_code = 200
        self.headers = {}
        self._dados = dados or {"results": []}
        self.content = json.dumps(self._dados).encode()

    def json(self):
        return self._dados


class _AppleFake:
    def __init__(self, faixas=None, erro=None, atraso=0.0):
        self.faixas = [_faixa_apple()] if faixas is None else faixas
        self.erro = erro
        self.atraso = atraso
        self.gets = 0

    async def get(self, url, params=None, headers=None, timeout=None, **kw):
        self.gets += 1
        await asyncio.sleep(self.atraso)
        if self.erro is not None:
            raise self.erro
        return _Resposta({"results": self.faixas})

    async def head(self, url, **kw):
        await asyncio.sleep(self.atraso)
        return _Resposta()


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


@pytest.fixture(autouse=True)
def _cache_capa_limpo():
    capa.limpar_cache_capa()
    yield
    capa.limpar_cache_capa()


def test_prazo_busca_capa_apple_30s_igual_nos_tres():
    assert PRAZO_BUSCA_CAPA_APPLE_S == 30.0
    assert pipeline.PRAZO_BUSCA_CAPA_APPLE_S == 30.0
    assert capa.PRAZO_BUSCA_CAPA_APPLE_S == 30.0
    # Não é mais o teto de 15 s que cortava busca lenta.
    assert PRAZO_BUSCA_CAPA_APPLE_S > 15.0


def test_capa_lenta_dentro_do_prazo_entrega_e_fora_cai_nomeada(tmp_path):
    # Escala do prazo real: busca que leva mais da metade do teto
    # (como 16-30 s no teto de 30 s) ainda entrega; acima do teto
    # cai com motivo nomeado, sem travar quem chama.
    diario = _diario(tmp_path)
    lenta = _AppleFake(atraso=0.2)
    url, _fonte, motivo = asyncio.run(
        capa.get_apple_hq_cover(session=lenta, prazo_s=2, diario=diario, **_PEDIDO)
    )
    assert url and "10000x10000bb" in url
    assert motivo is None

    capa.limpar_cache_capa()
    inicio = time.monotonic()
    url, _fonte, motivo = asyncio.run(
        capa.get_apple_hq_cover(session=_AppleFake(atraso=2), prazo_s=0.05, diario=diario, **_PEDIDO)
    )
    assert url is None
    assert "excedeu o prazo de 0.05s" in motivo
    # Não esperou a busca inteira (2 s): margem larga p/ CI lento.
    assert time.monotonic() - inicio < 1.0
    assert any(e["tipo"] == "prazo" for e in diario.listar())


def test_capa_diario_pula_repetida_e_sucesso_limpa(tmp_path):
    diario = _diario(tmp_path)
    quebrada = _AppleFake(erro=ConnectionError("sem rede https://x.test/?token=segredo"))

    async def fluxo_quebrada():
        for _ in range(2):
            url, _f, _m = await capa.get_apple_hq_cover(
                session=quebrada, diario=diario, fallback_capa="capa-servico", **_PEDIDO
            )
            assert url is None
        gets = quebrada.gets
        url, _f, motivo = await capa.get_apple_hq_cover(
            session=quebrada, diario=diario, fallback_capa="capa-servico", **_PEDIDO
        )
        assert url is None
        assert "diário de erros" in motivo
        assert "capa-servico" in motivo
        assert quebrada.gets == gets  # terceira nem consultou a Apple

    asyncio.run(fluxo_quebrada())
    gravado = (tmp_path / "diario_erros.json").read_text(encoding="utf-8")
    assert "segredo" not in gravado and "x.test" not in gravado

    # Sucesso depois (backoff vencido no relógio real não se espera:
    # diário novo com a penalidade limpa pelo sucesso é provado
    # abaixo com uma falha só).
    diario2 = DiarioErros(caminho=str(tmp_path / "d2.json"))
    chave = chave_segura(None, None, "Artist X", "Debut Album", "Love Me")
    diario2.registrar_falha("capa_apple", "apple", chave, tipo="rede", motivo="sem rede")
    boa = _AppleFake()
    url, _f, _m = asyncio.run(capa.get_apple_hq_cover(session=boa, diario=diario2, **_PEDIDO))
    assert url
    assert diario2.listar() == []


def test_capa_ausencia_nao_entra_no_diario(tmp_path):
    diario = _diario(tmp_path)
    vazia = _AppleFake(faixas=[])
    url, _f, _m = asyncio.run(capa.get_apple_hq_cover(session=vazia, diario=diario, **_PEDIDO))
    assert url is None
    assert diario.listar() == []


# ---------------------------------------------------------------------------
# Letras: provedor que falha repetido é pulado; fallback vencedor
# ---------------------------------------------------------------------------


def _motor(tmp_path, diario, monkeypatch, *, qobuz, lrclib=None, settings=None):
    engine = LyricsEngine(
        session=MagicMock(),
        settings=settings or OpcoesLetra(lyrics_translation_lang=""),
        diario_erros=diario,
    )
    for nome in LyricsEngine.PROVIDERS:
        monkeypatch.setattr(engine, nome, lambda query: None)
    monkeypatch.setattr(engine, "_provider_qobuz", qobuz)
    if lrclib is not None:
        monkeypatch.setattr(engine, "_provider_lrclib", lrclib)
    return engine


def _buscar(engine, tmp_path):
    audio = tmp_path / "song.flac"
    audio.write_bytes(b"dummy")
    return engine.fetch_and_inject(
        str(audio),
        "Artist",
        "Track",
        "Album",
        save_lrc=True,
        embed_lyrics=False,
        lyrics_location="arquivo",
        network_budget=15,
    )


def _candidata(source):
    return LyricsCandidate(
        text="[00:01.000]linha um\n[00:05.000]linha dois",
        source=source,
        synchronized=True,
        language="en",
    )


def test_letra_fallback_vencedor_registrado(tmp_path, monkeypatch):
    diario = _diario(tmp_path)

    def qobuz(query):
        raise TimeoutError("timeout https://x.test/?token=segredo")

    engine = _motor(tmp_path, diario, monkeypatch, qobuz=qobuz, lrclib=lambda q: _candidata("LRCLIB"))
    resultado = _buscar(engine, tmp_path)
    assert resultado["success"] is True
    entradas = [e for e in diario.listar() if e["fonte"] == "qobuz"]
    assert entradas and all(e["fallback"] == "lrclib" for e in entradas)
    gravado = (tmp_path / "diario_erros.json").read_text(encoding="utf-8")
    assert "segredo" not in gravado


def test_letra_provedor_repetido_pulado_e_sucesso_limpa(tmp_path, monkeypatch):
    relogio = _Relogio()
    diario = _diario(tmp_path, relogio)
    chamadas = {"qobuz": 0}

    def qobuz_falha(query):
        chamadas["qobuz"] += 1
        raise TimeoutError("timeout")

    engine = _motor(tmp_path, diario, monkeypatch, qobuz=qobuz_falha)
    _buscar(engine, tmp_path)
    _buscar(engine, tmp_path)
    assert chamadas["qobuz"] == 2
    resultado = _buscar(engine, tmp_path)
    # Terceira: nem consulta o provedor repetido dentro do backoff.
    assert chamadas["qobuz"] == 2
    assert resultado["success"] is False

    # Backoff vencido: sonda consulta; sucesso limpa a penalidade.
    relogio.agora += 301
    monkeypatch.setattr(engine, "_provider_qobuz", lambda q: _candidata("Qobuz"))
    resultado = _buscar(engine, tmp_path)
    assert resultado["success"] is True
    assert [e for e in diario.listar() if e["fonte"] == "qobuz"] == []


def test_letra_provedor_explicito_nao_e_pulado(tmp_path, monkeypatch):
    diario = _diario(tmp_path)
    chave = chave_segura(None, None, "Artist", "Track", "Album")
    diario.registrar_falha("letra", "qobuz", chave, tipo="prazo", motivo="timeout")
    diario.registrar_falha("letra", "qobuz", chave, tipo="prazo", motivo="timeout")
    chamadas = {"qobuz": 0}

    def qobuz(query):
        chamadas["qobuz"] += 1
        return _candidata("Qobuz")

    engine = _motor(
        tmp_path,
        diario,
        monkeypatch,
        qobuz=qobuz,
        settings=OpcoesLetra(lyrics_translation_lang="", lyrics_providers=("qobuz",)),
    )
    resultado = _buscar(engine, tmp_path)
    assert chamadas["qobuz"] == 1  # --provedor explícito manda consultar
    assert resultado["success"] is True


def test_diario_bordas_sem_identidade_e_compartilhado(tmp_path, monkeypatch):
    from ultra_core.diario_erros import diario_compartilhado, reiniciar_diarios_compartilhados

    diario = _diario(tmp_path)
    # Sem identidade/fonte não aprende nem pula.
    assert chave_segura() == ""
    assert diario.registrar_falha("letra", "lrcred", "", motivo="timeout") is False
    assert diario.registrar_falha("", "", chave_segura("x"), motivo="timeout") is False
    assert diario.decisao("letra", "lrcred", "").acao == "tentar"
    assert diario.registrar_fallback("letra", "lrcred", chave_segura("x"), "lrclib") is False
    assert diario.registrar_fallback("letra", "lrcred", chave_segura("x"), "") is False
    assert sanitizar_motivo(None) == ""

    # Pasta de config que levanta: cai para memória, sem derrubar.
    def pasta_quebrada():
        raise RuntimeError("sem pasta")

    diario_memoria = DiarioErros(pasta_config=pasta_quebrada)
    assert diario_memoria.caminho() is None
    assert diario_memoria.registrar_falha("letra", "lrcred", chave_segura("y"), motivo="timeout")

    # Compartilhado: mesma pasta/env devolve a mesma instância.
    reiniciar_diarios_compartilhados()
    um = diario_compartilhado(str(tmp_path))
    assert diario_compartilhado(lambda: str(tmp_path)) is um
    reiniciar_diarios_compartilhados()
    assert diario_compartilhado(str(tmp_path)) is not um

    # Entrada adulterada no arquivo não derruba a decisão.
    arquivo = tmp_path / "diario_erros.json"
    arquivo.write_text(
        json.dumps({"formato": 1, "entradas": {"letra|lrcred|abc": {"ultima_vez": "nunca"}}}),
        encoding="utf-8",
    )
    assert _diario(tmp_path).decisao("letra", "lrcred", "abc").acao == "tentar"
    monkeypatch.setenv("ULTRA_DIARIO_ERROS", "off")
    assert _diario(tmp_path).listar() == []


def test_capa_erro_cacheado_nao_reconta_no_diario(tmp_path):
    diario = _diario(tmp_path)

    class _Apple503(_AppleFake):
        async def get(self, url, params=None, headers=None, timeout=None, **kw):
            self.gets += 1
            resposta = _Resposta({"results": []})
            resposta.status_code = 503
            return resposta

    apple = _Apple503()

    async def fluxo():
        for _ in range(3):
            url, _f, _m = await capa.get_apple_hq_cover(session=apple, diario=diario, **_PEDIDO)
            assert url is None
            capa.limpar_cache_capa()  # força nova busca; o JSON segue cacheado na sessão

    asyncio.run(fluxo())
    # Só a falha fresca contou: repetir sobre o cache negativo não
    # antecipa o bloqueio do pedido/fonte.
    assert diario.listar()
    assert all(e["vezes"] == 1 for e in diario.listar())


def test_capa_links_lentos_nao_descartam_capa_validada(tmp_path):
    from ultra_core.apple import links

    diario = _diario(tmp_path)
    faixa = _faixa_apple()
    faixa["trackViewUrl"] = "https://music.apple.com/br/album/debut/111?i=222&uo=4"
    faixa["collectionViewUrl"] = "https://music.apple.com/br/album/debut/111?uo=4"

    class _AppleLinksLentos(_AppleFake):
        async def get(self, url, params=None, headers=None, timeout=None, **kw):
            if (params or {}).get("id"):  # lookup dos links: lento
                await asyncio.sleep(0.3)
            return await super().get(url, params=params, headers=headers, timeout=timeout, **kw)

    async def fluxo():
        token = links.iniciar_captura()
        try:
            # Prazo da busca curto; o lookup dos links passa dele,
            # mas a capa já validada é entregue (links são bônus).
            return await capa.get_apple_hq_cover(
                session=_AppleLinksLentos(faixas=[faixa]), prazo_s=0.1, diario=diario, **_PEDIDO
            )
        finally:
            links.finalizar_captura(token, 111, 222)

    url, _fonte, motivo = asyncio.run(fluxo())
    assert url and "10000x10000bb" in url
    assert motivo is None
    assert diario.listar() == []


def test_capa_prazo_cancela_requisicao_sem_consumidor(tmp_path):
    diario = _diario(tmp_path)
    canceladas = []

    class _AppleLenta(_AppleFake):
        async def get(self, url, params=None, headers=None, timeout=None, **kw):
            try:
                await asyncio.sleep(2)
            except asyncio.CancelledError:
                canceladas.append(url)
                raise
            return _Resposta({"results": []})

    async def fluxo():
        url, _f, motivo = await capa.get_apple_hq_cover(
            session=_AppleLenta(), prazo_s=0.05, diario=diario, **_PEDIDO
        )
        assert url is None and "excedeu o prazo" in motivo
        await asyncio.sleep(0.1)

    asyncio.run(fluxo())
    # A requisição compartilhada não segue sem consumidor após o prazo.
    assert canceladas
