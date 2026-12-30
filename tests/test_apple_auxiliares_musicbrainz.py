"""Lotes 4/5 no núcleo: capa Apple + links, arquivos auxiliares, MusicBrainz.

Tudo offline: HTTP falso injetado como sessão (mesma interface do httpx
que a busca usa: ``get``/``head`` -> status_code/headers/json/content).
"""

import asyncio
import json
import os
import threading
from pathlib import Path

import pytest

from ultra_core import musicbrainz
from ultra_core.apple import VocabularioApple, capa, certeza, links, memoria
from ultra_core.auxiliares import relatorio, tracklist
from ultra_core.configuracao import CHAVES_COMUNS

pytestmark = pytest.mark.unit

VOCAB_TIDAL = VocabularioApple(
    nome_servico="Tidal",
    artigo="do",
    artigo_definido="o",
    preposicao="no",
    env_modo="TIDAL_DL_APPLE_COVER_MATCH",
    env_erros="TIDAL_DL_APPLE_COVER_ERROS",
)
VOCAB_QOBUZ = VocabularioApple(
    nome_servico="Qobuz",
    artigo="da",
    artigo_definido="a",
    preposicao="na",
    env_modo="QOBUZ_DL_APPLE_COVER_MATCH",
    env_erros="QOBUZ_DL_APPLE_COVER_ERROS",
)


class _R:
    def __init__(self, dados=None, status=200, content=b""):
        self._d, self.status_code, self.content = dados or {}, status, content
        self.headers = {}

    def json(self):
        return self._d

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _faixa_apple(**extra):
    base = {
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
    base.update(extra)
    return base


class _AppleFake:
    """Lookup por UPC/ISRC e busca devolvem a mesma faixa; lookup de álbum lista faixas."""

    def __init__(self, faixas):
        self.faixas = faixas
        self.chamadas = []

    async def get(self, url, params=None, headers=None, timeout=None, **kw):
        self.chamadas.append((url, dict(params or {})))
        params = params or {}
        if "lookup" in url and params.get("entity") == "song":
            return _R({"results": self.faixas})
        return _R({"results": self.faixas})

    async def head(self, url, **kw):
        return _R()


def _buscar(apple, vocab, **kw):
    pedido = {
        "artist": "Artist X",
        "album": "Debut Album",
        "track_title": "Love Me",
        "release_kind": "full",
        "strict_edition": True,
        "vocabulario": vocab,
    }
    pedido.update(kw)
    return asyncio.run(capa.get_apple_hq_cover(session=apple, **pedido))


class TestCapaAppleVocabulario:
    def test_upc_exato_aceita_e_captura_links(self):
        apple = _AppleFake([_faixa_apple()])
        token = links.iniciar_captura()
        url, fonte, motivo = _buscar(
            apple,
            VOCAB_TIDAL,
            upc="123456789012",
            duration=180,
            track_number=1,
            disc_number=1,
            album_track_count=10,
        )
        capturado = links.finalizar_captura(token, 999, 888)
        assert url and "10000x10000bb" in url
        assert fonte == "Apple/iTunes" and motivo is None
        assert capturado["album_url"] == "https://music.apple.com/br/album/debut/111"
        linhas = links.linhas_para(
            999,
            {"id": 888, "title": "Love Me", "track_number": 1, "media_number": 1, "duration": 180},
            vocabulario=VOCAB_TIDAL,
        )
        assert linhas == [
            "Faixa Apple Music: https://music.apple.com/br/album/debut/111?i=222",
            "Álbum Apple Music: https://music.apple.com/br/album/debut/111",
        ]
        links.limpar_registro()

    def test_recusa_fala_o_nome_do_servico(self):
        # Duração contradiz: motivo cita o serviço do vocabulário.
        apple = _AppleFake([_faixa_apple(trackTimeMillis=300000)])
        url, _f, motivo = _buscar(apple, VOCAB_TIDAL, duration=180)
        assert url is None and "Tidal 180s" in motivo
        apple = _AppleFake([_faixa_apple(trackTimeMillis=300000)])
        url, _f, motivo = _buscar(apple, VOCAB_QOBUZ, duration=180)
        assert url is None and "Qobuz 180s" in motivo

    def test_veto_artista_concorda_com_o_servico(self):
        assert "do Tidal" in certeza.veto_artista("A1, A2", "A1", VOCAB_TIDAL)
        assert "da Qobuz" in certeza.veto_artista("A1, A2", "A1", VOCAB_QOBUZ)

    def test_modo_pela_variavel_do_programa(self, monkeypatch):
        monkeypatch.setenv("TIDAL_DL_APPLE_COVER_MATCH", "normal")
        assert certeza.modo(VOCAB_TIDAL) == certeza.MODO_NORMAL
        assert certeza.modo(VOCAB_QOBUZ) == certeza.MODO_ESTRITO

    def test_url_pequena_das_duas_cdns(self):
        assert certeza.url_pequena_referencia(
            "https://static.qobuz.com/images/covers/ab/cd_600.jpg"
        ).endswith("_300.jpg")
        assert certeza.url_pequena_referencia(
            "https://resources.tidal.com/images/a/b/1280x1280.jpg"
        ).endswith("300x300.jpg")
        # Nome histórico continua o mesmo objeto.
        assert certeza.url_pequena_qobuz is certeza.url_pequena_referencia


class TestMemoria:
    def test_diario_na_pasta_do_vocabulario(self, tmp_path, monkeypatch):
        monkeypatch.delenv("TIDAL_DL_APPLE_COVER_ERROS", raising=False)
        vocab = VocabularioApple(
            nome_servico="Tidal",
            env_erros="TIDAL_DL_APPLE_COVER_ERROS",
            pasta_config=lambda: str(tmp_path),
        )
        assert memoria.caminho(vocab) == str(tmp_path / "apple_cover_erros.json")
        entrada = {
            "chave": "k",
            "candidato": "c1",
            "tipo": "identidade",
            "motivo": "x",
            "pedido": "p",
            "achado": "a",
        }
        assert memoria.anotar([entrada], vocab) == 1
        assert "c1" in memoria.erros_do_pedido("k", vocab)
        monkeypatch.setenv("TIDAL_DL_APPLE_COVER_ERROS", "off")
        assert memoria.caminho(vocab) is None


class TestAuxiliares:
    def test_tracklist_mesmo_formato(self, tmp_path):
        album = {
            "titulo": "Debut Album",
            "artista": "Artist X",
            "compositor": "N/A",
            "rotulo": "Label",
            "genero": "Pop",
            "data_lancamento": "2020-01-02",
            "qualidade": "FLAC (24-Bit / 96 kHz)",
            "explicito": True,
            "total_discos": 1,
            "faixas": [
                {"numero": 1, "disco": 1, "titulo": "Love Me", "duracao": 180, "artista": "Artist X"},
                {
                    "numero": 2,
                    "disco": 1,
                    "titulo": "Two",
                    "duracao": 61,
                    "explicito": True,
                    "creditos": ["Producer: P"],
                },
            ],
        }
        caminho = tracklist.gerar_tracklist(str(tmp_path), album)
        assert os.path.basename(caminho) == "Debut Album - Tracklist.txt"
        texto = Path(caminho).read_text(encoding="utf-8")
        assert "ÁLBUM : Debut Album [E]" in texto
        assert "COMPOSITOR" not in texto
        assert "QUALIDADE : FLAC (24-Bit / 96 kHz)" in texto
        assert "[01] Love Me" in texto and "[03:00]" in texto
        assert "[02] Two [E]" in texto and "  * Producer: P" in texto
        # Segunda vez: já existe, não sobrescreve.
        assert tracklist.gerar_tracklist(str(tmp_path), album) is None

    def test_relatorio_html_e_collection_index(self, tmp_path):
        pasta = str(tmp_path / "album")
        os.makedirs(pasta)

        async def fluxo():
            await relatorio.init_report(
                pasta,
                tipo="album",
                titulo="Debut",
                artista="Artist X",
                tipo_lancamento="Album",
                item_id="999",
                extra={"url": "https://tidal.com/album/999", "upc": "123"},
                qualidade={"formato": "FLAC", "bit_depth": 24, "sampling_rate": 96},
                faixas_previstas=[
                    {
                        "numero": "01",
                        "id": 888,
                        "titulo": "Love Me",
                        "artista": "Artist X",
                        "artista_album": "Artist X",
                        "tipo_lancamento": "Album",
                        "isrc": "USXXX2000001",
                    }
                ],
            )
            await relatorio.update_track_status(
                pasta,
                numero="01",
                item_id=888,
                titulo="Love Me",
                status="concluido",
                artista="Artist X",
                artista_album="Artist X",
                isrc="USXXX2000001",
            )
            await relatorio.finalize_report(pasta, completo=True)

        asyncio.run(fluxo())
        dados = json.loads(Path(pasta, ".report.json").read_text(encoding="utf-8"))
        assert dados["tipo"] == "album"
        assert dados["identificacao"]["id"] == "999"
        assert dados["progresso"]["resumo"]["concluidas"] == 1
        assert dados["faixas"][0]["download"]["situacao"] == "concluido"
        html = Path(pasta, "report.html").read_text(encoding="utf-8")
        assert "Debut" in html and "Love Me" in html

        db = str(tmp_path / "tidal_dl.db")
        relatorio.generate_index_entry(
            db,
            "999",
            "Debut",
            "Artist X",
            pasta,
            "FLAC",
            24,
            96,
            "2020-01-02",
            "https://tidal.com/album/999",
        )
        linha = json.loads((tmp_path / "collection_index.jsonl").read_text(encoding="utf-8").splitlines()[0])
        assert linha["album_id"] == "999" and linha["url"].endswith("/999")
        assert linha["caminho"] == os.path.abspath(pasta)

    def test_eventos_injetaveis(self, tmp_path):
        eventos = []

        class _Eventos:
            def lancamento_iniciado(self, *a, **kw):
                eventos.append(("iniciado", kw.get("titulo")))

            def faixa(self, *a, **kw):
                eventos.append(("faixa", kw.get("situacao")))

            def lancamento_concluido(self, pasta, completo, report):
                eventos.append(("concluido", completo))

        async def fluxo():
            await relatorio.init_report(str(tmp_path), tipo="album", titulo="Debut", eventos=_Eventos())
            await relatorio.finalize_report(str(tmp_path), completo=True, eventos=_Eventos())

        asyncio.run(fluxo())
        assert eventos == [("iniciado", "Debut"), ("concluido", True)]


class _MBFake:
    def __init__(self, dados):
        self.dados = dados
        self.headers_vistos = None

    async def get(self, url, params=None, headers=None, **kw):
        self.headers_vistos = headers
        return _R(self.dados)


class _MBTrackingCache:
    def __init__(self):
        self.calls = []

    def obter(self, chave):
        self.calls.append(("obter", threading.current_thread().name))

    def gravar(self, chave, valor, **kwargs):
        self.calls.append(("gravar", threading.current_thread().name))


class TestMusicBrainz:
    def test_lookup_matching_estrito_com_ua_do_programa(self, monkeypatch):
        monkeypatch.setattr(musicbrainz.asyncio, "sleep", lambda *_: _coro())
        dados = {
            "count": 1,
            "recordings": [
                {
                    "id": "rec-1",
                    "title": "Love Me",
                    "length": 180000,
                    "artist-credit": [{"name": "Artist X", "artist": {"id": "art-1", "name": "Artist X"}}],
                    "releases": [{"id": "rel-1", "title": "Debut Album", "barcode": "0123456789012"}],
                }
            ],
        }
        fake = _MBFake(dados)
        fabrica_kwargs = {}

        def fabrica(**kwargs):
            fabrica_kwargs.update(kwargs)
            fake.aclose = _coro
            return fake

        resultado = asyncio.run(
            musicbrainz.lookup_matching(
                isrc="USXXX2000001",
                title="Love Me",
                album="Debut Album",
                artists=["Artist X"],
                upc="123456789012",
                duration=180,
                user_agent="tidal-dl-ultra/0.4.0 (https://example.invalid)",
                fabrica_cliente=fabrica,
            )
        )
        assert fabrica_kwargs["headers"]["User-Agent"].startswith("tidal-dl-ultra/")
        assert resultado == {"track": "rec-1", "album": "rel-1", "artists": ["art-1"]}

    def test_sem_conferencia_nao_grava(self, monkeypatch):
        monkeypatch.setattr(musicbrainz.asyncio, "sleep", lambda *_: _coro())
        dados = {
            "count": 1,
            "recordings": [
                {
                    "id": "rec-2",
                    "title": "Outra",
                    "length": 180000,
                    "artist-credit": [{"name": "Artist X", "artist": {"id": "art-1", "name": "Artist X"}}],
                    "releases": [{"id": "rel-1", "title": "Debut Album"}],
                }
            ],
        }
        resultado = asyncio.run(
            musicbrainz.lookup_matching(
                isrc="USXXX2000002",
                title="Love Me",
                album="Debut Album",
                artists=["Artist X"],
                session=_MBFake(dados),
            )
        )
        assert resultado is None

    def test_lookup_by_isrc_cache_persistente_roda_no_executor_de_disco(self):
        cache = _MBTrackingCache()
        isrc = "USXXX2000011"
        musicbrainz._MB_CACHE.pop(isrc, None)
        resultado = asyncio.run(
            musicbrainz.lookup_by_isrc(
                isrc,
                session=_MBFake(
                    {
                        "recordings": [
                            {
                                "id": "rec-11",
                                "releases": [{"id": "rel-11"}],
                                "artist-credit": [{"artist": {"id": "art-11"}}],
                            }
                        ]
                    }
                ),
                cache=cache,
            )
        )

        assert resultado == ("rec-11", "rel-11", "art-11")
        assert [chamada for chamada, _ in cache.calls] == ["obter", "gravar"]
        assert all(nome.startswith("ultra-disco") for _, nome in cache.calls)

    def test_lookup_matching_cache_persistente_roda_no_executor_de_disco(self):
        cache = _MBTrackingCache()
        resultado = asyncio.run(
            musicbrainz.lookup_matching(
                isrc="USXXX2000012",
                title="Love Me",
                album="Debut Album",
                artists=["Artist X"],
                upc="123456789012",
                duration=180,
                session=_MBFake(
                    {
                        "count": 1,
                        "recordings": [
                            {
                                "id": "rec-12",
                                "title": "Love Me",
                                "length": 180000,
                                "artist-credit": [
                                    {"name": "Artist X", "artist": {"id": "art-12", "name": "Artist X"}}
                                ],
                                "releases": [
                                    {"id": "rel-12", "title": "Debut Album", "barcode": "0123456789012"}
                                ],
                            }
                        ],
                    }
                ),
                cache=cache,
            )
        )

        assert resultado == {"track": "rec-12", "album": "rel-12", "artists": ["art-12"]}
        assert [chamada for chamada, _ in cache.calls] == ["obter", "gravar"]
        assert all(nome.startswith("ultra-disco") for _, nome in cache.calls)


async def _coro():
    return None


def test_chaves_comuns_dos_lotes():
    chaves = {c.nome: c for c in CHAVES_COMUNS}
    assert chaves["og_cover"].padrao == "true"
    assert chaves["no_credits"].padrao == "false"
    assert chaves["musicbrainz"].padrao == "false"
    assert all(chaves[n].tipo == "bool" for n in ("og_cover", "no_credits", "musicbrainz"))
