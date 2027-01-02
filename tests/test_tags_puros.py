"""Partes puras das tags: modelo, valores, capa e links (sem arquivo)."""

import pytest
from test_tags_escrita import VOCAB_QOBUZ, jpeg_minimo, png_minimo

from ultra_core.tags import (
    OpcoesTags,
    VocabularioServico,
    capa_candidata_substitui,
    dimensoes_imagem,
    dividir_multi,
    image_mime,
    imagem_quadrada,
    normalizar_tags,
    numero_e_total,
    separar_numero_total,
    url_da_linha,
    urls_do_comentario,
    valores_para_campo,
)

pytestmark = pytest.mark.unit


class TestModelo:
    def test_padrao_preserva_e_idioma_por(self):
        opcoes = OpcoesTags()
        assert opcoes.preservar_desconhecidas is True
        assert opcoes.idioma_uslt == "por"
        assert "ARTIST" in opcoes.multi_value_fields

    def test_idioma_normalizado_por_uslt_lang(self):
        assert OpcoesTags(idioma_uslt="pt-BR").idioma_uslt == "por"
        assert OpcoesTags(idioma_uslt="en").idioma_uslt == "eng"
        assert OpcoesTags(idioma_uslt="desconhecido").idioma_uslt == "xxx"

    def test_conjuntos_normalizados_para_maiusculas(self):
        opcoes = OpcoesTags(multi_value_fields={"artist"}, remover_chaves={"encoder"})
        assert opcoes.multi_value_fields == frozenset({"ARTIST"})
        assert opcoes.remover_chaves == frozenset({"ENCODER"})

    def test_id3_v2_version_invalida(self):
        with pytest.raises(ValueError, match="id3_v2_version"):
            OpcoesTags(id3_v2_version=2)

    def test_vocabulario_chaves_e_campos(self):
        assert VOCAB_QOBUZ.chaves_id == ("QOBUZTRACKID", "QOBUZALBUMID")
        assert VOCAB_QOBUZ.campos_link == (
            "QOBUZ_APP_TRACK_URL",
            "QOBUZ_APP_ALBUM_URL",
            "APPLE_MUSIC_TRACK_URL",
        )
        assert VocabularioServico().chaves_id == ()


class TestValores:
    def test_dividir_multi_protege_nomes_com_virgula(self):
        assert dividir_multi("Tyler, The Creator, Outro") == [
            "Tyler, The Creator",
            "Outro",
        ]
        assert dividir_multi("earth, wind & fire, A") == ["earth, wind & fire", "A"]
        assert dividir_multi("A, B, C") == ["A", "B", "C"]
        assert dividir_multi("") == []

    def test_dividir_multi_com_nomes_extras(self):
        assert dividir_multi("Dupla, Um, Solo", protegidos={"Dupla, Um"}) == [
            "Dupla, Um",
            "Solo",
        ]

    def test_valores_para_campo(self):
        assert valores_para_campo("ARTIST", "A, B") == ["A", "B"]
        assert valores_para_campo("TITLE", "A, B") == ["A, B"]
        assert valores_para_campo("ARTIST", ["A, B"]) == ["A, B"]
        assert valores_para_campo("ARTIST", "") == []
        assert valores_para_campo("BPM", 120) == ["120"]

    def test_normalizar_tags(self):
        assert normalizar_tags({"title": "X", "genre": "", "©nam": "Y"}) == {
            "TITLE": ["X"],
            "GENRE": [],
            "©nam": ["Y"],
        }

    def test_numero_e_total(self):
        assert numero_e_total("3", "10") == "3/10"
        assert numero_e_total("3", None) == "3"
        assert numero_e_total(None, "10") is None
        assert numero_e_total("0", "10") is None
        assert separar_numero_total("3/10") == ("3", "10")
        assert separar_numero_total("3") == ("3", None)
        assert separar_numero_total("") == (None, None)


class TestCapa:
    def test_image_mime(self):
        assert image_mime(jpeg_minimo()) == "image/jpeg"
        assert image_mime(png_minimo()) == "image/png"
        assert image_mime(b"GIF89a......") == "image/gif"
        assert image_mime(b"RIFF....WEBP") == "image/webp"
        assert image_mime(b"???") == "image/jpeg"

    def test_dimensoes_do_cabecalho(self):
        assert dimensoes_imagem(png_minimo(600, 400)) == (600, 400)
        assert dimensoes_imagem(jpeg_minimo(800, 800)) == (800, 800)
        gif = b"GIF89a" + (320).to_bytes(2, "little") + (240).to_bytes(2, "little")
        assert dimensoes_imagem(gif + bytes(4)) == (320, 240)
        assert dimensoes_imagem(b"lixo") is None
        assert dimensoes_imagem(None) is None
        assert dimensoes_imagem(png_minimo()[:10]) is None

    def test_imagem_quadrada(self):
        assert imagem_quadrada((600, 600))
        assert imagem_quadrada((600, 590))  # dentro dos 3%
        assert not imagem_quadrada((600, 400))
        assert imagem_quadrada(png_minimo(600, 600))
        assert not imagem_quadrada(b"lixo")
        assert not imagem_quadrada(None)

    def test_capa_candidata_nunca_rebaixa_embed(self):
        # Completar existente: candidata menor/igual não troca a
        # embutida entregue; maior troca; sem atual entra.
        assert capa_candidata_substitui(png_minimo(3000, 3000), png_minimo(600, 600)) == (False, "")
        assert capa_candidata_substitui(png_minimo(600, 600), png_minimo(600, 600)) == (False, "")
        assert capa_candidata_substitui(png_minimo(600, 600), png_minimo(3000, 3000)) == (True, "")
        assert capa_candidata_substitui(None, png_minimo(600, 600)) == (True, "")
        # Quadrada atual não vira cortada com mais pixels; ilegível
        # preserva a atual com motivo nomeado.
        assert capa_candidata_substitui(png_minimo(600, 600), png_minimo(2000, 1000)) == (
            False,
            "not_square",
        )
        assert capa_candidata_substitui(b"lixo", png_minimo(3000, 3000)) == (False, "unreadable")
        assert capa_candidata_substitui(png_minimo(600, 600), b"lixo") == (False, "unreadable")
        # Várias embutidas: precisa superar todas.
        assert capa_candidata_substitui(
            [png_minimo(600, 600), png_minimo(3000, 3000)], png_minimo(1000, 1000)
        ) == (False, "")


class TestLinks:
    def test_url_da_linha(self):
        assert (
            url_da_linha("Faixa Qobuz: https://open.qobuz.com/track/555", "Faixa Qobuz:")
            == "https://open.qobuz.com/track/555"
        )
        assert url_da_linha("Faixa Qobuz: ?", "Faixa Qobuz:") is None
        assert url_da_linha("Faixa Qobuz: https://x y", "Faixa Qobuz:") is None
        assert url_da_linha("Outra: https://x", "Faixa Qobuz:") is None

    def test_urls_do_comentario_formatos(self):
        esperado = {"QOBUZ_APP_TRACK_URL": "https://open.qobuz.com/track/555"}
        assert (
            urls_do_comentario(
                "Fonte: Qobuz\nFaixa Qobuz: https://open.qobuz.com/track/555",
                VOCAB_QOBUZ,
            )
            == esperado
        )
        # Formato antigo do MP3: linha única separada por " | ".
        assert (
            urls_do_comentario(
                "Fonte: Qobuz | Faixa Qobuz: https://open.qobuz.com/track/555 | Capa: Qobuz",
                VOCAB_QOBUZ,
            )
            == esperado
        )
        assert urls_do_comentario("", VOCAB_QOBUZ) == {}
        assert urls_do_comentario(None, VOCAB_QOBUZ) == {}
        assert urls_do_comentario("Faixa Qobuz: https://x") == {}
