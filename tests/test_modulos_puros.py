"""Módulos puros/auxiliares: provedores de letra, capa, tracklist, escrita
atômica, links/diário Apple e retry HTTP.

São as peças compartilhadas que os dois programas usam sem rede real:
aqui entram os caminhos de borda (cabeçalho de imagem truncado, URL de
outro host, diário corrompido, 429 com Retry-After, orçamento estourado)
que a suíte dos programas exercita só de passagem.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import struct

import httpx
import pytest

from ultra_core.apple import links, memoria
from ultra_core.apple.vocabulario import VocabularioApple
from ultra_core.auxiliares.arquivos import (
    anexar_texto,
    atomic_copy,
    atomic_write_bytes,
    atomic_write_json,
    atomic_write_text,
    atomic_writer,
    fsync_dir,
    safe_remove,
)
from ultra_core.auxiliares.tracklist import anexar_letras, caminho_tracklist, gerar_tracklist
from ultra_core.http_resiliente import (
    HttpBudgetExceeded,
    bounded_worker_count,
    http_budget,
    request_async,
    request_sync,
    tempo_restante_orcamento,
)
from ultra_core.letras.provedores import OpcoesLetra, normalizar_provedores_de_letra
from ultra_core.tags.capa import dimensoes_imagem, image_mime, imagem_quadrada

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------- provedores
def test_normalizar_provedores_ordem_cascata_e_apelidos():
    assert normalizar_provedores_de_letra(None) == ()
    assert normalizar_provedores_de_letra("") == ()
    assert normalizar_provedores_de_letra("todos") == ()
    assert normalizar_provedores_de_letra("all") == ()
    # Apelidos e separadores variados; saída na ordem da cascata, sem repetir.
    assert normalizar_provedores_de_letra("lrclib, musixmatch;mxm lrc") == (
        "musixmatch",
        "lrclib",
    )
    assert normalizar_provedores_de_letra(["kugou", "bini", "KUGOU"]) == (
        "binilyrics",
        "kugou",
    )
    assert normalizar_provedores_de_letra("lrc-red, better-lyrics") == (
        "lrcred",
        "betterlyrics",
    )


def test_normalizar_provedores_desconhecido_erro_pronto():
    with pytest.raises(ValueError, match="provedor de letra desconhecido: 'spotify'"):
        normalizar_provedores_de_letra("spotify")


def test_opcoes_letra_padroes():
    opcoes = OpcoesLetra()
    assert opcoes.lyrics_providers == ()
    assert opcoes.lyrics_auto_translation is False  # opt-in, nunca por padrão


# ------------------------------------------------------------------ capa/tags
def _png(largura: int, altura: int) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", largura, altura)
        + b"\x08\x06\x00\x00\x00"
    )


def _jpeg(largura: int, altura: int) -> bytes:
    return (
        b"\xff\xd8\xff\xe0"
        + struct.pack(">H", 16)
        + b"\x00" * 14
        + b"\xff\xc0"
        + struct.pack(">H", 17)
        + b"\x08"
        + struct.pack(">HH", altura, largura)
        + b"\x00" * 10
    )


def test_image_mime_pelos_bytes():
    assert image_mime(_png(10, 10)) == "image/png"
    assert image_mime(b"GIF87a" + b"\x00" * 10) == "image/gif"
    assert image_mime(b"RIFF\x00\x00\x00\x00WEBP") == "image/webp"
    assert image_mime(_jpeg(10, 10)) == "image/jpeg"
    assert image_mime(b"desconhecido") == "image/jpeg"  # padrão histórico


def test_dimensoes_imagem_formatos():
    assert dimensoes_imagem(_png(600, 400)) == (600, 400)
    assert dimensoes_imagem(b"GIF89a" + struct.pack("<HH", 320, 240) + b"\x00" * 4) == (320, 240)
    assert dimensoes_imagem(_jpeg(600, 400)) == (600, 400)
    # WebP estendido (VP8X): largura-1/altura-1 em 3 bytes little-endian.
    vp8x = (
        b"RIFF\x00\x00\x00\x00WEBPVP8X"
        + b"\x00" * 8
        + (599).to_bytes(3, "little")
        + (399).to_bytes(3, "little")
    )
    assert dimensoes_imagem(vp8x) == (600, 400)
    # WebP sem perda (VP8L): 14 bits de largura-1 + 14 de altura-1.
    valor = (300 - 1) | ((200 - 1) << 14)
    vp8l = b"RIFF\x00\x00\x00\x00WEBPVP8L" + b"\x00" * 5 + valor.to_bytes(4, "little")
    assert dimensoes_imagem(vp8l) == (300, 200)
    # WebP com perda (VP8 ): dimensões com bits de escala mascarados.
    vp8 = (
        b"RIFF\x00\x00\x00\x00WEBPVP8 "
        + b"\x00" * 10
        + struct.pack("<HH", 640 | 0x4000, 480)
        + b"\x00" * 2
    )
    assert dimensoes_imagem(vp8) == (640, 480)


def test_dimensoes_imagem_truncada_ou_corrompida():
    assert dimensoes_imagem(None) is None
    assert dimensoes_imagem(b"curto") is None
    assert dimensoes_imagem(b"\x00" * 20) is None
    assert dimensoes_imagem(_png(600, 400)[:16]) is None  # IHDR cortado
    assert dimensoes_imagem(b"\xff\xd8\xff\xd9" + b"\x00" * 10) is None  # EOI sem SOF
    assert dimensoes_imagem(_png(0, 400)) is None  # dimensão zero não vale


def test_imagem_quadrada():
    assert imagem_quadrada((600, 590)) is True  # dentro dos 3%
    assert imagem_quadrada((600, 400)) is False
    assert imagem_quadrada(_png(600, 600)) is True
    assert imagem_quadrada(None) is False
    assert imagem_quadrada((0, 10)) is False
    assert imagem_quadrada(b"lixo") is False


# ------------------------------------------------------------------ tracklist
def test_gerar_tracklist_completo(tmp_path):
    album = {
        "titulo": "Álbum: Teste",
        "artista": "Artista",
        "compositor": "Compositora",
        "rotulo": "Selo",
        "genero": "MPB",
        "data_lancamento": "2020-01-01",
        "qualidade": "FLAC (24-Bit / 96 kHz)",
        "explicito": True,
        "total_discos": 2,
        "descricao": "<p>Notas<br>do álbum</p>",
        "faixas": [
            {
                "numero": 1,
                "disco": 1,
                "titulo": "Abertura",
                "duracao": 65,
                "creditos": ["Voz: Artista", ""],
            },
            {"numero": 1, "disco": 2, "titulo": "Fecho", "explicito": True, "duracao": 3661},
        ],
    }
    caminho = gerar_tracklist(str(tmp_path), album)
    assert caminho is not None and os.path.isfile(caminho)
    texto = pathlib.Path(caminho).read_text(encoding="utf-8")
    assert "ÁLBUM : Álbum: Teste [E]" in texto
    assert "COMPOSITOR : Compositora" in texto
    assert "--- DISC 1 ---" in texto and "--- DISC 2 ---" in texto
    assert "[01.01] Abertura" in texto and "[01:05]" in texto
    assert "  * Voz: Artista" in texto
    assert "[02.01] Fecho [E]" in texto
    assert "ÁLBUM REVIEW / NOTES" in texto and "<p>" not in texto
    # Já existe: não sobrescreve (segunda chamada devolve None).
    assert gerar_tracklist(str(tmp_path), album) is None


def test_gerar_tracklist_ausencias(tmp_path):
    caminho = gerar_tracklist(str(tmp_path), {"titulo": "Solo", "faixas": [{}]})
    texto = pathlib.Path(caminho).read_text(encoding="utf-8")
    assert "MAIN ART. : Unknown Artist" in texto
    assert "COMPOSITOR" not in texto  # N/A omite a linha
    assert "Unknown Title" in texto and "[00:00]" in texto
    assert caminho_tracklist(str(tmp_path), "A/B").endswith("Tracklist.txt")


def test_anexar_letras_lrc_e_txt(tmp_path):
    gerar_tracklist(str(tmp_path), {"titulo": "Álbum", "faixas": []})
    (tmp_path / "01 - Abertura.flac").write_bytes(b"")
    (tmp_path / "01 - Abertura.lrc").write_text(
        "[ti:Abertura]\n[00:01.00]Primeira linha\n[00:05.00]Segunda linha\n",
        encoding="utf-8",
    )
    (tmp_path / "02 - Fecho.mp3").write_bytes(b"")
    (tmp_path / "02 - Fecho.txt").write_text("Letra do fecho\n", encoding="utf-8")
    (tmp_path / "03 - Sem letra.flac").write_bytes(b"")

    assert anexar_letras(str(tmp_path), "Álbum") is True
    texto = (tmp_path / "Álbum - Tracklist.txt").read_text(encoding="utf-8")
    assert "ALBUM LYRICS" in texto
    assert "--- 01 - Abertura ---" in texto and "Primeira linha" in texto
    assert "[00:01.00]" not in texto and "[ti:" not in texto  # timestamps fora
    assert "Letra do fecho" in texto


def test_anexar_letras_sem_tracklist_ou_sem_letra(tmp_path):
    assert anexar_letras(str(tmp_path), "Nada") is False
    gerar_tracklist(str(tmp_path), {"titulo": "Álbum", "faixas": []})
    (tmp_path / "01.flac").write_bytes(b"")
    assert anexar_letras(str(tmp_path), "Álbum") is False


# ------------------------------------------------------------------- arquivos
def test_escrita_atomica_e_anexo(tmp_path):
    destino = tmp_path / "sub" / "dados.json"
    atomic_write_json(str(destino), {"nome": "Álbum"}, sort_keys=True)
    assert json.loads(destino.read_text(encoding="utf-8")) == {"nome": "Álbum"}

    texto = tmp_path / "nota.txt"
    atomic_write_text(str(texto), "linha\n")
    anexar_texto(str(texto), "outra\n")
    assert texto.read_text(encoding="utf-8") == "linha\noutra\n"

    binario = tmp_path / "capa.jpg"
    atomic_write_bytes(str(binario), b"\xff\xd8dados")
    copia = tmp_path / "copia.jpg"
    atomic_copy(str(binario), str(copia))
    assert copia.read_bytes() == b"\xff\xd8dados"
    assert safe_remove(str(copia)) is True
    assert safe_remove(str(copia)) is False  # já não existe, sem erro
    fsync_dir(str(tmp_path))  # best-effort, não levanta


def test_atomic_writer_falha_preserva_destino(tmp_path):
    destino = tmp_path / "config.ini"
    destino.write_text("original\n", encoding="utf-8")
    with pytest.raises(RuntimeError), atomic_writer(str(destino), "w") as fh:
        fh.write("parcial")
        raise RuntimeError("morreu no meio")
    assert destino.read_text(encoding="utf-8") == "original\n"
    assert not list(tmp_path.glob("*.atomic.tmp"))  # temporário limpo
    with pytest.raises(ValueError, match="mode deve ser"), atomic_writer(str(destino), "a"):
        pass


def test_atomic_write_json_nao_serializavel_nao_toca_disco(tmp_path):
    destino = tmp_path / "dados.json"
    with pytest.raises(TypeError):
        atomic_write_json(str(destino), {"x": object()})
    assert not destino.exists()


# ----------------------------------------------------------------- links Apple
def test_limpar_url_apple():
    assert (
        links.limpar_url("http://itunes.apple.com/br/album/x/123?i=456&uo=4#frag")
        == "https://music.apple.com/br/album/x/123?i=456"
    )
    assert links.limpar_url("https://example.com/br/album/x") is None
    assert links.limpar_url("") is None
    assert links.limpar_url("https://music.apple.com/") is None
    assert links.limpar_url("ftp://music.apple.com/br/album/x") is None
    assert links.sem_faixa("https://music.apple.com/br/album/x/1?i=2") == (
        "https://music.apple.com/br/album/x/1"
    )
    assert links.sem_faixa(None) is None
    assert links.pais_da_url("https://music.apple.com/br/album/x") == "br"
    assert links.pais_da_url("https://music.apple.com/album/x") is None


def test_de_resultado_e_faixas_de_lookup():
    resultado = links.de_resultado(
        {
            "collectionViewUrl": "https://music.apple.com/br/album/x/1?uo=4",
            "collectionId": 1,
            "trackViewUrl": "https://music.apple.com/br/album/x/1?i=2",
            "trackId": 2,
        }
    )
    assert resultado == {
        "album_url": "https://music.apple.com/br/album/x/1",
        "album_id": "1",
        "track_url": "https://music.apple.com/br/album/x/1?i=2",
        "track_id": "2",
    }
    # Só faixa: o álbum deriva tirando o ?i=.
    so_faixa = links.de_resultado(
        {"trackViewUrl": "https://music.apple.com/br/album/x/1?i=2", "trackId": 2}
    )
    assert so_faixa["album_url"].endswith("/album/x/1")
    # Link de faixa sem ?i= não aponta para a faixa: descartado.
    assert links.de_resultado({"trackViewUrl": "https://music.apple.com/br/album/x/1"}) == {}
    assert links.de_resultado("lixo") == {}

    faixas = links.faixas_de_lookup(
        {
            "results": [
                {
                    "trackName": "A",
                    "trackViewUrl": "https://music.apple.com/br/album/x/1?i=2",
                    "trackId": 2,
                    "discNumber": 1,
                    "trackNumber": 3,
                    "trackTimeMillis": 200000,
                },
                {"trackName": "B"},  # sem link
                {"foo": 1},
            ]
        }
    )
    assert faixas == [
        {
            "id": "2",
            "titulo": "A",
            "disco": 1,
            "numero": 3,
            "ms": 200000,
            "url": "https://music.apple.com/br/album/x/1?i=2",
        }
    ]
    assert links.faixas_de_lookup(None) == []


def test_achar_faixa_posicao_desempata():
    faixas = [
        {"titulo": "Song", "numero": 1, "disco": 1, "ms": 200000, "url": "u1"},
        {"titulo": "Song", "numero": 2, "disco": 1, "ms": 200000, "url": "u2"},
    ]
    item = {"title": "Song", "track_number": 2, "media_number": 1, "duration": 200}
    assert links.achar_faixa(faixas, item) == "u2"
    # Empate sem posição confirmada: link errado é pior que ausente.
    assert links.achar_faixa(faixas, {"title": "Song", "duration": 200}) is None
    assert links.achar_faixa(faixas, {"title": "Outra"}) is None
    assert links.achar_faixa(faixas, {}) is None
    assert links.achar_faixa(faixas, "não é dict") is None
    # Versão entra no título, como a Apple junta os dois.
    com_versao = [{"titulo": "Song (Live)", "numero": 1, "disco": 1, "ms": 200000, "url": "u3"}]
    assert (
        links.achar_faixa(com_versao, {"title": "Song", "version": "Live", "duration": 200})
        == "u3"
    )


def test_registro_e_mescla_de_links():
    links.limpar_registro()
    try:
        token = links.iniciar_captura()
        destino = links.destino_atual()
        assert destino is not None
        destino.update(
            {
                "album_url": "https://music.apple.com/br/album/x/1",
                "track_url": "https://music.apple.com/br/album/x/1?i=2",
            }
        )
        capturado = links.finalizar_captura(token, "album-1", "faixa-1")
        assert capturado["album_url"].endswith("/album/x/1")
        assert links.destino_atual() is None
        faixa, album = links.obter("album-1", {"id": "faixa-1"})
        assert faixa.endswith("?i=2") and album.endswith("/album/x/1")
        assert links.obter("desconhecido", {}) == (None, None)
        linhas = links.linhas_para("album-1", {"id": "faixa-1"})
        assert linhas[0].startswith("Faixa Apple Music: ")
        assert linhas[1].startswith("Álbum Apple Music: ")
    finally:
        links.limpar_registro()


def test_mesclar_album_novo_descarta_faixa_antiga():
    existentes = [
        "Faixa Apple Music: https://music.apple.com/br/album/x/1?i=9",
        "Álbum Apple Music: https://music.apple.com/br/album/x/1",
    ]
    # Álbum novo (outra edição) sem faixa nova: a faixa antiga apontaria
    # para o álbum errado, então sai junto.
    assert links.mesclar(
        ["Álbum Apple Music: https://music.apple.com/br/album/y/2"], existentes
    ) == ["Álbum Apple Music: https://music.apple.com/br/album/y/2"]
    # Sem novidade, o que o arquivo tinha é mantido como estava.
    assert links.mesclar([], existentes) == existentes
    assert links.extrair_linhas("\n".join(existentes)) == existentes
    assert links.montar_linhas(None, "https://music.apple.com/br/album/x/1") == [
        "Álbum Apple Music: https://music.apple.com/br/album/x/1"
    ]


# ---------------------------------------------------------------- memória Apple
def _vocab(tmp_path) -> VocabularioApple:
    return VocabularioApple(pasta_config=lambda: str(tmp_path))


def test_memoria_caminho_env_e_desligado(tmp_path, monkeypatch):
    vocab = _vocab(tmp_path)
    monkeypatch.delenv(vocab.env_erros, raising=False)
    assert memoria.caminho(vocab) == str(tmp_path / memoria.ARQUIVO)
    monkeypatch.setenv(vocab.env_erros, "off")
    assert memoria.caminho(vocab) is None
    outro = tmp_path / "outro.json"
    monkeypatch.setenv(vocab.env_erros, str(outro))
    assert memoria.caminho(vocab) == str(outro)
    monkeypatch.delenv(vocab.env_erros)
    assert memoria.caminho(VocabularioApple(pasta_config=None)) is None


def test_memoria_anotar_consultar_listar(tmp_path, monkeypatch):
    vocab = _vocab(tmp_path)
    monkeypatch.delenv(vocab.env_erros, raising=False)
    memoria.limpar_cache_diario()
    chave = memoria.chave("0123", "Artista", "Álbum", "Faixa")
    assert chave == memoria.chave("123", "Artista", "Álbum", "Faixa")  # UPC sem zeros
    assert memoria.id_candidato({"collectionId": 1, "trackId": 2}) == "c1t2"
    assert memoria.id_candidato({"artworkUrl100": "http://x/y.jpg"}) == "http://x/y.jpg"

    entrada = {
        "chave": chave,
        "candidato": "c1t2",
        "tipo": "capa",
        "motivo": "imagem diferente",
        "pedido": "Artista - Álbum",
        "achado": "Outro",
    }
    assert memoria.anotar([entrada], vocab) == 1
    assert memoria.anotar([entrada], vocab) == 1  # soma `vezes`, não duplica
    erros = memoria.erros_do_pedido(chave, vocab)
    assert erros["c1t2"]["vezes"] == 2
    assert erros["c1t2"]["motivo"] == "imagem diferente"
    listagem = memoria.listar(vocab)
    assert len(listagem) == 1 and listagem[0]["candidato"] == "c1t2"
    assert memoria.erros_do_pedido("outra-chave", vocab) == {}
    assert memoria.anotar([], vocab) == 0


def test_memoria_diario_corrompido_e_separado(tmp_path, monkeypatch):
    vocab = _vocab(tmp_path)
    monkeypatch.delenv(vocab.env_erros, raising=False)
    memoria.limpar_cache_diario()
    arquivo = tmp_path / memoria.ARQUIVO
    arquivo.write_text("{json quebrado", encoding="utf-8")
    assert memoria.listar(vocab) == []  # nunca levanta
    assert (tmp_path / (memoria.ARQUIVO + ".corrompido")).exists()


# ----------------------------------------------------------------- http retry
class _Resposta:
    def __init__(self, status: int, headers: dict | None = None):
        self.status_code = status
        self.headers = headers or {}
        self.fechada = False

    def close(self):
        self.fechada = True

    async def aclose(self):
        self.fechada = True


class _ClienteSync:
    def __init__(self, respostas):
        self._respostas = list(respostas)
        self.chamadas = 0

    def get(self, url, **kwargs):
        self.chamadas += 1
        item = self._respostas.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    post = get


def test_http_sync_retry_ate_sucesso(monkeypatch):
    from ultra_core import http_resiliente

    http_resiliente._reset_state_for_tests()
    monkeypatch.setattr(http_resiliente.time, "sleep", lambda _s: None)
    cliente = _ClienteSync([_Resposta(500), _Resposta(200)])
    resposta = request_sync(cliente, "GET", "https://exemplo.test/x")
    assert resposta.status_code == 200 and cliente.chamadas == 2


def test_http_sync_nao_repete_post_nem_4xx(monkeypatch):
    from ultra_core import http_resiliente

    http_resiliente._reset_state_for_tests()
    monkeypatch.setattr(http_resiliente.time, "sleep", lambda _s: None)
    cliente = _ClienteSync([_Resposta(500)])
    assert request_sync(cliente, "POST", "https://exemplo.test/x").status_code == 500
    assert cliente.chamadas == 1
    cliente = _ClienteSync([_Resposta(404)])
    assert request_sync(cliente, "GET", "https://exemplo.test/x").status_code == 404
    assert cliente.chamadas == 1


def test_http_sync_429_publica_cooldown_e_orcamento_barra(monkeypatch):
    from ultra_core import http_resiliente

    http_resiliente._reset_state_for_tests()
    monkeypatch.setattr(http_resiliente.time, "sleep", lambda _s: None)
    # max_attempts=1: desiste na hora, mas o cooldown fica publicado.
    cliente = _ClienteSync([_Resposta(429, {"Retry-After": "30"})])
    resposta = request_sync(cliente, "GET", "https://limitado.test/x", max_attempts=1)
    assert resposta.status_code == 429
    # A próxima chamada ao mesmo host, com orçamento curto, nem espera.
    cliente2 = _ClienteSync([_Resposta(200)])
    with http_budget(10, max_cooldown_wait=5), pytest.raises(HttpBudgetExceeded) as exc:
        request_sync(cliente2, "GET", "https://limitado.test/y")
    assert exc.value.reason == "cooldown" and cliente2.chamadas == 0
    http_resiliente._reset_state_for_tests()


def test_http_sync_erro_transporte_esgota_tentativas(monkeypatch):
    from ultra_core import http_resiliente

    http_resiliente._reset_state_for_tests()
    monkeypatch.setattr(http_resiliente.time, "sleep", lambda _s: None)
    erro = httpx.ConnectError("sem rede", request=httpx.Request("GET", "https://x.test"))
    cliente = _ClienteSync([erro, erro])
    with pytest.raises(httpx.ConnectError):
        request_sync(cliente, "GET", "https://x.test/", max_attempts=2)
    assert cliente.chamadas == 2


def test_http_orcamento_aninhado_pega_o_mais_restrito():
    assert tempo_restante_orcamento() is None
    with http_budget(60, max_cooldown_wait=30):
        restante = tempo_restante_orcamento()
        assert restante is not None and 0 < restante <= 60
        with http_budget(5, max_cooldown_wait=1):
            assert tempo_restante_orcamento() <= 5
    assert tempo_restante_orcamento() is None
    assert bounded_worker_count("8") == 8
    assert bounded_worker_count("lixo") == 1
    assert bounded_worker_count(999, maximum=16) == 16
    assert bounded_worker_count(None) == 1


def test_http_async_retry_e_cooldown(monkeypatch):
    from ultra_core import http_resiliente

    http_resiliente._reset_state_for_tests()
    respostas = [_Resposta(503, {"Retry-After": "0"}), _Resposta(200)]

    class ClienteAsync:
        def __init__(self):
            self.chamadas = 0

        async def get(self, url, **kwargs):
            self.chamadas += 1
            return respostas.pop(0)

    cliente = ClienteAsync()
    resposta = asyncio.run(request_async(cliente, "GET", "https://exemplo.test/x"))
    assert resposta.status_code == 200 and cliente.chamadas == 2
    http_resiliente._reset_state_for_tests()
