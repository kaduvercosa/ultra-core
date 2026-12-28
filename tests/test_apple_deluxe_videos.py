"""Capa Apple: título/total com vídeos e edição Deluxe divergente.

Casos que vetavam a capa certa e caíam para o fallback do serviço:
álbum com vídeos (total do serviço maior que o da Apple, ou o
`trackCount` da Apple incluindo clipes), Deluxe que na Apple só
existe padrão (e vice-versa) com a mesma arte, título com sufixo de
edição escrito de outro jeito, single com vídeo e faixa avulsa de
álbum grande. A reserva só entra com a imagem provada a mesma arte;
sem prova, e para homônimo de outro artista, continua recusado.
"""

from __future__ import annotations

import asyncio
import io

import pytest

from ultra_core.apple import capa, certeza

pytestmark = pytest.mark.unit

REF = "https://ref.example/capa_600.jpg"


@pytest.fixture(autouse=True)
def _caches_limpos(monkeypatch):
    capa.limpar_cache_capa()
    certeza.limpar_cache_assinaturas()
    if not TEM_PILLOW:
        # O CI do núcleo não instala o extra `covers` (Pillow): sem
        # este dublê, todos os casos de reserva eram pulados lá e a
        # lógica nova ficava sem cobertura justamente onde ela roda.
        # A prova de imagem em si (hash perceptual) é do certeza.py;
        # aqui o dublê só decide igual/diferente pelos bytes que a
        # Apple falsa serve, e o caminho da reserva roda inteiro.
        async def _comparar_por_bytes(client, url_ref, url_apple, headers=None):
            ref = await client.get(url_ref)
            apple = await client.get(url_apple)
            if not ref.content or not apple.content:
                return None, "imagem não pôde ser baixada/lida"
            return ref.content == apple.content, "bytes do dublê"

        monkeypatch.setattr(certeza, "comparar_imagens", _comparar_por_bytes)
    yield
    capa.limpar_cache_capa()
    certeza.limpar_cache_assinaturas()


class _R:
    def __init__(self, dados=None, status=200, content=b""):
        self._d, self.status_code, self.content = dados or {}, status, content
        self.headers = {}

    def json(self):
        return self._d


class _Apple:
    """Apple falsa: toda busca devolve os mesmos resultados.

    `album` (lista de faixas do lookup) e `imagens` (trecho da URL ->
    bytes) são opcionais; sem lookup próprio, o lookup devolve os
    mesmos resultados da busca.
    """

    def __init__(self, resultados, album=None, imagens=None, exato=None):
        self.resultados = resultados
        self.album = album
        self.imagens = imagens or {}
        self.exato = exato

    async def get(self, url, params=None, headers=None, timeout=None, **kw):
        for trecho, dados in self.imagens.items():
            if trecho in url:
                return _R(content=dados)
        if params and ("upc" in params or "isrc" in params):
            return _R({"results": self.exato or []})
        if params and params.get("id") and self.album is not None:
            return _R({"results": self.album})
        return _R({"results": self.resultados})

    async def head(self, url, **kw):
        return _R()


def _faixa(album="Album X", faixa="Faixa Um", artista="Artista Y", arte="a", **extra):
    base = {
        "wrapperType": "track",
        "kind": "song",
        "artistName": artista,
        "collectionName": album,
        "trackName": faixa,
        "artworkUrl100": f"https://is1.mzstatic.com/image/thumb/{arte}/100x100bb.jpg",
        "collectionId": 111,
        "trackId": 222,
        "trackTimeMillis": 215000,
        "trackNumber": 1,
        "discNumber": 1,
    }
    base.update(extra)
    return base


def _album(nome="Album X", arte="a", **extra):
    base = {
        "wrapperType": "collection",
        "artistName": "Artista Y",
        "collectionName": nome,
        "collectionId": 111,
        "artworkUrl100": f"https://is1.mzstatic.com/image/thumb/{arte}/100x100bb.jpg",
    }
    base.update(extra)
    return base


def _buscar(apple, **kw):
    pedido = {
        "artist": "Artista Y",
        "album": "Album X",
        "track_title": "Faixa Um",
        "release_kind": "full",
        "strict_edition": True,
        "duration": 215,
        "track_number": 1,
        "disc_number": 1,
    }
    pedido.update(kw)
    return asyncio.run(capa.get_apple_hq_cover(session=apple, **pedido))


try:
    from PIL import Image, ImageDraw

    TEM_PILLOW = True
except ImportError:  # pragma: no cover - Pillow é extra opcional
    TEM_PILLOW = False


def _arte(seed):
    if not TEM_PILLOW:
        return f"arte-{seed}".encode() * 64
    imagem = Image.new("RGB", (300, 300))
    desenho = ImageDraw.Draw(imagem)
    for y in range(300):
        desenho.line(
            [(0, y), (300, y)],
            fill=((seed * 37 + y) % 256, (seed * 91 + y // 2) % 256, seed * 13 % 256),
        )
    for i in range(5):
        x, y = (seed * (17 + i * 29)) % 220, (seed * (11 + i * 53)) % 220
        desenho.rectangle(
            [x, y, x + 70, y + 70],
            fill=((seed * 59 + i * 80) % 256, (seed * 23 + i * 40) % 256, i * 70 % 256),
        )
    buf = io.BytesIO()
    imagem.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _mesma_arte(seed=4):
    return {"ref.example": _arte(seed), "mzstatic": _arte(seed)}


class TestTituloNormalizado:
    @pytest.mark.parametrize(
        "titulo",
        [
            "Album X (Deluxe)",
            "Album X (Deluxe Edition)",
            "Album X (Deluxe Version)",
            "Album X [Deluxe]",
            "Album X - Deluxe Edition",
            "Album X (Deluxe - Explicit)",
        ],
    )
    def test_formas_da_mesma_edicao_canonizam_igual(self, titulo):
        assert capa.titulo_album_comparavel(titulo) == "album x (deluxe)"

    def test_padrao_nao_vira_deluxe(self):
        assert capa.titulo_album_comparavel("Album X") == "album x"
        assert capa.titulo_album_comparavel("Album X (Explicit)") == "album x"


class TestContagemComVideos:
    def test_unidade(self):
        assert certeza.contagem_confere(14, 14, 2) is True  # Apple conta vídeos
        assert certeza.contagem_confere(14, 12, 2) is True  # Apple só áudio
        assert certeza.contagem_confere(14, 13, 2) is False
        assert certeza.contagem_confere(12, 14) is False
        assert certeza.contagem_confere(None, 12, 2) is None

    def test_album_normal(self):
        url, _f, motivo = _buscar(_Apple([_faixa(trackCount=12)]), album_track_count=12)
        assert url is not None, motivo

    def test_total_do_servico_com_videos_maior_que_apple(self):
        # 12 áudios + 2 clipes no serviço; Apple lista só o áudio.
        url, _f, motivo = _buscar(_Apple([_faixa(trackCount=12)]), album_track_count=14, album_video_count=2)
        assert url is not None, motivo

    def test_total_do_servico_com_videos_apple_tambem_conta(self):
        url, _f, motivo = _buscar(_Apple([_faixa(trackCount=14)]), album_track_count=14, album_video_count=2)
        assert url is not None, motivo

    def test_trackcount_da_apple_com_videos_sem_contagem_do_servico(self):
        # Serviço só áudio (12), Apple 14 com clipes: sem saber dos
        # vídeos, a reserva entra pela imagem provada igual.
        apple = _Apple([_faixa(trackCount=14)], imagens=_mesma_arte())
        url, _f, motivo = _buscar(apple, album_track_count=12, reference_cover_url=REF)
        assert url is not None, motivo

    def test_trackcount_divergente_sem_prova_continua_recusado(self):
        url, _f, motivo = _buscar(_Apple([_faixa(trackCount=14)]), album_track_count=12)
        assert url is None and "número de faixas" in motivo

    def test_single_com_video(self):
        apple = _Apple([_faixa(album="Faixa Um - Single", trackCount=1)])
        url, _f, motivo = _buscar(
            apple,
            album="Faixa Um",
            release_kind="single",
            album_track_count=2,
            album_video_count=1,
        )
        assert url is not None, motivo

    def test_ep_confere_como_full(self):
        apple = _Apple([_faixa(album="Album X - EP", trackCount=5)])
        url, _f, motivo = _buscar(apple, album="Album X - EP", album_track_count=5)
        assert url is not None, motivo

    def test_lista_do_album_com_videos_nos_dois_lados(self):
        # Modo álbum: pedido lista 12 áudios + 2 clipes; o lookup da
        # Apple traz os clipes como music-video junto das faixas.
        titulos = [f"Faixa {i}" for i in range(12)]
        lookup = [_faixa(faixa=t, trackCount=14) for t in titulos] + [
            _faixa(faixa="Clipe Um", kind="music-video", trackCount=14),
            _faixa(faixa="Clipe Dois", kind="music-video", trackCount=14),
        ]
        apple = _Apple([_album(trackCount=14)], album=lookup)
        url, _f, motivo = _buscar(
            apple,
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=14,
            album_video_count=2,
            album_tracks=[*titulos, "Clipe Um", "Clipe Dois"],
        )
        assert url is not None, motivo


class TestReservaDeluxe:
    def test_deluxe_pedido_apple_so_padrao_mesma_arte(self):
        apple = _Apple([_faixa(trackCount=12)], imagens=_mesma_arte())
        url, _f, motivo = _buscar(
            apple, album="Album X (Deluxe)", album_track_count=18, reference_cover_url=REF
        )
        assert url is not None, motivo

    def test_padrao_pedido_apple_so_deluxe_mesma_arte(self):
        apple = _Apple([_faixa(album="Album X (Deluxe)", trackCount=18)], imagens=_mesma_arte())
        url, _f, motivo = _buscar(apple, album_track_count=12, reference_cover_url=REF)
        assert url is not None, motivo

    def test_deluxe_arte_diferente_recusado(self):
        apple = _Apple(
            [_faixa(trackCount=12, arte="outra")],
            imagens={"ref.example": _arte(4), "mzstatic": _arte(11)},
        )
        url, _f, motivo = _buscar(
            apple, album="Album X (Deluxe)", album_track_count=18, reference_cover_url=REF
        )
        assert url is None and "edição" in motivo and "mesma arte" in motivo

    def test_deluxe_sem_referencia_nao_presume(self):
        # Sem capa de referência não há prova da mesma arte: a edição
        # estrita continua valendo (comportamento anterior).
        url, _f, motivo = _buscar(
            _Apple([_faixa(trackCount=12)]), album="Album X (Deluxe)", album_track_count=18
        )
        assert url is None and "edição" in motivo

    def test_edicao_certa_vence_a_reserva(self):
        # Padrão e Deluxe na Apple, pedido padrão: a padrão (estrita)
        # vence mesmo com a Deluxe tendo a mesma arte da referência.
        apple = _Apple(
            [
                _faixa(album="Album X (Deluxe)", trackCount=18, arte="dlx"),
                _faixa(trackCount=12, arte="std"),
            ],
            imagens=_mesma_arte(),
        )
        url, _f, motivo = _buscar(apple, album_track_count=12, reference_cover_url=REF)
        assert url is not None and "/std/" in url, motivo

    def test_faixa_avulsa_de_album_grande_deluxe(self):
        apple = _Apple([_faixa(trackCount=12)], imagens=_mesma_arte())
        url, _f, motivo = _buscar(
            apple, album="Album X (Deluxe)", album_track_count=30, reference_cover_url=REF
        )
        assert url is not None, motivo

    def test_album_deluxe_lista_contida_mesma_arte(self):
        # Modo álbum: pedido Deluxe com 18 faixas, Apple só padrão com
        # as 12 primeiras -- lista contida + mesma arte aceita.
        titulos = [f"Faixa {i}" for i in range(12)]
        lookup = [_faixa(faixa=t, trackCount=12) for t in titulos]
        apple = _Apple([_album(trackCount=12)], album=lookup, imagens=_mesma_arte())
        url, _f, motivo = _buscar(
            apple,
            album="Album X (Deluxe Edition)",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=18,
            album_tracks=titulos + [f"Bonus {i}" for i in range(6)],
            reference_cover_url=REF,
        )
        assert url is not None, motivo

    def test_single_pedido_apple_so_album_mesma_arte(self):
        # Pelo ISRC a gravação aparece no álbum (não há single na
        # Apple): tipo/contagem divergem, a mesma arte decide.
        faixa = _faixa(trackCount=12)
        apple = _Apple([faixa], imagens=_mesma_arte(), exato=[faixa])
        url, _f, motivo = _buscar(
            apple,
            isrc="XX123",
            album="Faixa Um",
            release_kind="single",
            album_track_count=1,
            reference_cover_url=REF,
        )
        assert url is not None, motivo


class TestHomonimoRecusado:
    def test_mesmo_titulo_artista_diferente(self):
        apple = _Apple([_faixa(artista="Outro Artista", trackCount=12)])
        url, _f, motivo = _buscar(apple, album_track_count=12)
        assert url is None and "artista" in motivo

    def test_homonimo_deluxe_mesma_arte_nao_entra_pela_reserva(self):
        # A reserva não afrouxa artista: homônimo de outro artista é
        # vetado antes, mesmo com a imagem igual à referência.
        apple = _Apple(
            [_faixa(artista="Outro Artista", album="Album X (Deluxe)", trackCount=18)],
            imagens=_mesma_arte(),
        )
        url, _f, _m = _buscar(apple, album_track_count=12, reference_cover_url=REF)
        assert url is None


class TestReservaSemProvaEExatos:
    def test_reserva_com_prova_de_imagem_indisponivel_recusada(self, monkeypatch):
        # Sem Pillow/rede a imagem não prova nada: a divergência de
        # edição continua valendo e o motivo nomeia a edição.
        async def _indisponivel(client, url_ref, url_apple, headers=None):
            return None, "Pillow não instalado; imagem não verificada"

        monkeypatch.setattr(certeza, "comparar_imagens", _indisponivel)
        apple = _Apple([_faixa(trackCount=12)], imagens=_mesma_arte())
        url, _f, motivo = _buscar(
            apple, album="Album X (Deluxe)", album_track_count=18, reference_cover_url=REF
        )
        assert url is None and "edição" in motivo

    def test_isrc_em_outro_album_sem_referencia_recusado(self):
        faixa = _faixa(album="Coletânea Z", trackCount=12)
        apple = _Apple([faixa], exato=[faixa])
        url, _f, _m = _buscar(
            apple, isrc="XX123", album="Faixa Um", release_kind="single", album_track_count=1
        )
        assert url is None

    def test_isrc_tipo_diferente_sem_referencia_recusado(self):
        faixa = _faixa(trackCount=12)
        apple = _Apple([faixa], exato=[faixa])
        url, _f, _m = _buscar(
            apple, isrc="XX123", album="Faixa Um", release_kind="single", album_track_count=1
        )
        assert url is None

    def test_upc_lista_com_videos_confere_so_audio(self):
        # UPC exato + lista do pedido com clipes: o lookup da Apple
        # lista os vídeos como music-video e a comparação é só áudio.
        titulos = [f"Faixa {i}" for i in range(12)]
        lookup = [_faixa(faixa=t, trackCount=14) for t in titulos] + [
            _faixa(faixa="Clipe Um", kind="music-video", trackCount=14),
            _faixa(faixa="Clipe Dois", kind="music-video", trackCount=14),
        ]
        apple = _Apple([_faixa(trackCount=14)], album=lookup, exato=[_faixa(trackCount=14)])
        url, _f, motivo = _buscar(
            apple,
            upc="123456789012",
            album_track_count=14,
            album_video_count=2,
            album_tracks=[*titulos, "Clipe Um", "Clipe Dois"],
        )
        assert url is not None, motivo

    def test_upc_lista_diferente_sem_referencia_recusado(self):
        titulos = [f"Faixa {i}" for i in range(12)]
        lookup = [_faixa(faixa=f"Outra {i}", trackCount=12) for i in range(12)]
        apple = _Apple([_faixa(trackCount=12)], album=lookup, exato=[_faixa(trackCount=12)])
        url, _f, _m = _buscar(
            apple,
            upc="123456789012",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=12,
            album_tracks=titulos,
        )
        assert url is None

    def test_upc_lista_sem_faixa_em_comum_mesma_arte_recusado(self):
        # UPC de outra obra: zero faixas em comum não entra pela
        # reserva nem com a imagem igual (devin PR #98).
        titulos = [f"Faixa {i}" for i in range(12)]
        lookup = [_faixa(faixa=f"Outra {i}", trackCount=12) for i in range(12)]
        apple = _Apple(
            [_faixa(trackCount=12)],
            album=lookup,
            exato=[_faixa(trackCount=12)],
            imagens=_mesma_arte(),
        )
        url, _f, _motivo = _buscar(
            apple,
            upc="123456789012",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=12,
            album_tracks=titulos,
            reference_cover_url=REF,
        )
        assert url is None

    def test_upc_lista_contida_mesma_arte_entra_pela_reserva(self):
        # Pedido Deluxe (18) e UPC na Apple padrão (12 primeiras):
        # lista menor contida na maior + mesma arte aceita.
        titulos = [f"Faixa {i}" for i in range(12)]
        lookup = [_faixa(faixa=t, trackCount=12) for t in titulos]
        apple = _Apple(
            [_faixa(trackCount=12)],
            album=lookup,
            exato=[_faixa(trackCount=12)],
            imagens=_mesma_arte(),
        )
        url, _f, motivo = _buscar(
            apple,
            upc="123456789012",
            album="Album X (Deluxe)",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=18,
            album_tracks=titulos + [f"Bonus {i}" for i in range(6)],
            reference_cover_url=REF,
        )
        assert url is not None, motivo

    def test_album_pedido_apple_so_single_mesma_arte(self):
        # Modo álbum: pedido full, Apple só tem o single com a mesma
        # arte -- tipo divergente vira reserva, não descarte.
        lookup = [_faixa(album="Album X - Single", trackCount=1)]
        apple = _Apple(
            [_album(nome="Album X - Single", trackCount=1)],
            album=lookup,
            imagens=_mesma_arte(),
        )
        url, _f, motivo = _buscar(
            apple,
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=1,
            album_tracks=["Faixa Um"],
            reference_cover_url=REF,
        )
        assert url is not None, motivo


class TestDevinPr98:
    def test_essencia_remove_sufixo_edicao_com_hifen(self):
        # Só a essência do álbum remove o sufixo de edição; a genérica
        # (faixa/artista) preserva "Intro - Bonus" inteiro.
        assert capa.extrair_essencia_album("Rare - Deluxe Edition") == "rare"
        assert capa.extrair_essencia_album("Rare - Edição Deluxe") == "rare"
        assert capa.extrair_essencia_album("Rare (Deluxe)") == "rare"
        assert capa.extrair_essencia("Intro - Bonus") == "intro bonus"
        assert capa.titulo_album_comparavel("Rare (Edição Deluxe)") == "rare (deluxe)"

    def test_faixa_titulo_com_hifen_casa_edicao_certa(self):
        apple = _Apple([_faixa(album="Rare (Deluxe)", trackCount=18)])
        url, _f, motivo = _buscar(apple, album="Rare - Deluxe Edition", album_track_count=18)
        assert url is not None, motivo

    def test_album_lista_titulo_com_hifen_casa_edicao_certa(self):
        titulos = [f"Faixa {i}" for i in range(12)]
        lookup = [_faixa(album="Rare (Deluxe)", faixa=t, trackCount=12) for t in titulos]
        apple = _Apple([_album(nome="Rare (Deluxe)", trackCount=12)], album=lookup)
        url, _f, motivo = _buscar(
            apple,
            album="Rare - Deluxe Edition",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=12,
            album_tracks=titulos,
        )
        assert url is not None, motivo

    def test_album_sem_lista_deluxe_reserva_mesma_arte(self):
        # Sem lista de faixas, "Rare (Deluxe)" x "Rare" derrubava a
        # similaridade do título completo antes da prova de imagem.
        apple = _Apple([_album(nome="Rare", trackCount=12)], imagens=_mesma_arte())
        url, _f, motivo = _buscar(
            apple,
            album="Rare (Deluxe)",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=18,
            reference_cover_url=REF,
        )
        assert url is not None, motivo

    def test_album_sem_lista_deluxe_sem_referencia_recusado(self):
        apple = _Apple([_album(nome="Rare", trackCount=12)])
        url, _f, _m = _buscar(
            apple,
            album="Rare (Deluxe)",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=18,
        )
        assert url is None

    def test_isrc_reserva_outro_artista_recusado(self):
        faixa = _faixa(artista="Outro Artista", trackCount=12)
        apple = _Apple([faixa], exato=[faixa], imagens=_mesma_arte())
        url, _f, _m = _buscar(
            apple,
            isrc="XX123",
            album="Faixa Um",
            release_kind="single",
            album_track_count=1,
            reference_cover_url=REF,
        )
        assert url is None


class TestDevinPr98SegundaRodada:
    def test_faixa_intro_bonus_pontuacao_diferente(self):
        apple = _Apple([_faixa(faixa="Intro Bonus", trackCount=12)])
        url, _f, motivo = _buscar(apple, track_title="Intro - Bonus", album_track_count=12)
        assert url is not None, motivo

    def test_upc_single_lista_ja_so_audio_com_videos_no_total(self):
        # Lista já filtrada (só áudio) + total com clipes: descontar
        # os vídeos da lista zerava o esperado e recusava o UPC.
        faixa = _faixa(album="Faixa Um - Single", trackCount=3)
        lookup = [faixa] + [
            _faixa(album="Faixa Um - Single", faixa=f"Clipe {i}", kind="music-video", trackCount=3)
            for i in range(2)
        ]
        apple = _Apple([faixa], album=lookup, exato=[faixa], imagens=_mesma_arte())
        url, _f, motivo = _buscar(
            apple,
            upc="123456789012",
            album="Faixa Um",
            release_kind="single",
            album_track_count=3,
            album_video_count=2,
            album_tracks=["Faixa Um"],
            reference_cover_url=REF,
        )
        assert url is not None, motivo

    def test_album_lista_ja_so_audio_com_videos_no_total(self):
        # Formato do tidal: lista só de áudio, total com vídeos.
        titulos = [f"Faixa {i}" for i in range(12)]
        lookup = [_faixa(faixa=t, trackCount=14) for t in titulos] + [
            _faixa(faixa="Clipe Um", kind="music-video", trackCount=14),
            _faixa(faixa="Clipe Dois", kind="music-video", trackCount=14),
        ]
        apple = _Apple([_album(trackCount=14)], album=lookup)
        url, _f, motivo = _buscar(
            apple,
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=14,
            album_video_count=2,
            album_tracks=titulos,
        )
        assert url is not None, motivo

    def test_album_sem_lista_ao_vivo_nao_entra_pela_reserva(self):
        apple = _Apple(
            [_album(nome="Greatest Hits Live (Deluxe)", trackCount=12)],
            imagens=_mesma_arte(),
        )
        url, _f, motivo = _buscar(
            apple,
            album="Greatest Hits",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=12,
            reference_cover_url=REF,
        )
        assert url is None and "versão" in motivo


class TestEpTituloCurto:
    def test_essencia_e_titulo_comparavel_sem_sufixo_ep(self):
        assert capa.extrair_essencia_album("Glow - EP") == "glow"
        assert capa.extrair_essencia_album("Glow") == "glow"
        assert capa.titulo_album_comparavel("Glow - EP") == "glow"

    def test_ep_curto_lista_so_apple_com_sufixo(self):
        titulos = [f"Faixa {i}" for i in range(5)]
        lookup = [_faixa(album="Glow - EP", faixa=t, trackCount=5) for t in titulos]
        apple = _Apple([_album(nome="Glow - EP", trackCount=5)], album=lookup)
        url, _f, motivo = _buscar(
            apple,
            album="Glow",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=5,
            album_tracks=titulos,
        )
        assert url is not None, motivo

    def test_ep_curto_sem_lista_so_apple_com_sufixo(self):
        apple = _Apple([_album(nome="Glow - EP", trackCount=5)])
        url, _f, motivo = _buscar(
            apple,
            album="Glow",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=5,
        )
        assert url is not None, motivo


class TestEpSoltoOutroLancamento:
    def test_titulo_comparavel_preserva_ep_sem_separador(self):
        assert capa.titulo_album_comparavel("Glow - EP") == "glow"
        assert capa.titulo_album_comparavel("Sessions EP") == "sessions ep"
        assert capa.titulo_album_comparavel("Sessions") == "sessions"

    def test_sessions_ep_sem_lista_nao_e_sessions(self):
        apple = _Apple([_album(nome="Sessions EP", trackCount=5)])
        url, _f, motivo = _buscar(
            apple,
            album="Sessions",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=5,
        )
        assert url is None, motivo


class TestEpComTravessao:
    def test_titulo_comparavel_travessao_e_meia_risca(self):
        assert capa.titulo_album_comparavel("Sessions \u2013 EP") == "sessions"
        assert capa.titulo_album_comparavel("Sessions \u2014 EP") == "sessions"
        assert capa.extrair_essencia_album("Sessions \u2013 EP") == "sessions"

    def test_sessions_ep_travessao_sem_lista_aceita(self):
        apple = _Apple([_album(nome="Sessions \u2013 EP", trackCount=5)])
        url, _f, motivo = _buscar(
            apple,
            album="Sessions",
            track_title=None,
            duration=None,
            track_number=None,
            album_track_count=5,
        )
        assert url is not None, motivo
