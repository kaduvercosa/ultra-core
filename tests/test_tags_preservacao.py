"""Preservação: gravar não apaga o que não foi mencionado (critério da fase).

Inclui o vocabulário alheio: um ID/link de outro serviço sobrevive à
gravação com o vocabulário de um serviço, e vice-versa. A limpeza total
só acontece com ``preservar_desconhecidas=False``.
"""

import mutagen.id3 as id3
import pytest
from test_tags_escrita import (
    COMENTARIO,
    CRIADORES,
    VOCAB_QOBUZ,
    VOCAB_TIDAL,
    flac_minimo,
    mp3_minimo,
    png_minimo,
)

from ultra_core.tags import OpcoesTags, gravar_tags, ler_capa, ler_tags

pytestmark = pytest.mark.unit


@pytest.fixture(params=["flac", "mp3", "m4a"])
def arquivo(request, tmp_path):
    return CRIADORES[request.param](tmp_path / f"faixa.{request.param}")


class TestPreservacao:
    def test_chave_desconhecida_sobrevive(self, arquivo):
        gravar_tags(arquivo, {"CHAVE_DE_OUTRO_PROGRAMA": "fica", "TITLE": "Antes"})
        gravar_tags(arquivo, {"TITLE": "Depois"})
        lidas = ler_tags(arquivo)
        assert lidas["CHAVE_DE_OUTRO_PROGRAMA"] == ["fica"]
        assert lidas["TITLE"] == ["Depois"]

    def test_id_de_outro_vocabulario_sobrevive(self, arquivo):
        # Arquivo tagueado pelo programa Tidal...
        gravar_tags(
            arquivo,
            {
                "TITLE": "Faixa",
                "TIDALTRACKID": "999",
                "COMMENT": "Faixa Tidal: https://tidal.com/track/999",
            },
            vocabulario=VOCAB_TIDAL,
        )
        # ...regravado pelo programa Qobuz: ID e link do Tidal ficam.
        gravar_tags(
            arquivo,
            {"TITLE": "Faixa", "QOBUZTRACKID": "555", "COMMENT": COMENTARIO},
            vocabulario=VOCAB_QOBUZ,
        )
        lidas = ler_tags(arquivo, VOCAB_QOBUZ)
        assert lidas["TIDALTRACKID"] == ["999"]
        assert lidas["QOBUZTRACKID"] == ["555"]
        assert lidas["QOBUZ_APP_TRACK_URL"] == ["https://open.qobuz.com/track/555"]
        # O link do Tidal continua lá (lido com o vocabulário dele).
        assert ler_tags(arquivo, VOCAB_TIDAL)["TIDAL_TRACK_URL"] == ["https://tidal.com/track/999"]

    def test_e_vice_versa(self, arquivo):
        gravar_tags(
            arquivo,
            {"QOBUZTRACKID": "555", "COMMENT": COMENTARIO},
            vocabulario=VOCAB_QOBUZ,
        )
        gravar_tags(
            arquivo,
            {
                "TIDALTRACKID": "999",
                "COMMENT": "Faixa Tidal: https://tidal.com/track/999",
            },
            vocabulario=VOCAB_TIDAL,
        )
        lidas = ler_tags(arquivo, VOCAB_TIDAL)
        assert lidas["QOBUZTRACKID"] == ["555"]
        assert lidas["TIDALTRACKID"] == ["999"]
        assert ler_tags(arquivo, VOCAB_QOBUZ)["QOBUZ_APP_TRACK_URL"] == ["https://open.qobuz.com/track/555"]

    def test_remover_chaves_apaga_so_o_pedido(self, arquivo):
        gravar_tags(
            arquivo,
            {"TITLE": "X", "ENCODER": "programa", "CHAVE_DESCONHECIDA": "fica"},
        )
        gravar_tags(
            arquivo,
            {"TITLE": "Y"},
            opcoes=OpcoesTags(remover_chaves={"ENCODER"}),
        )
        lidas = ler_tags(arquivo)
        assert "ENCODER" not in lidas
        assert lidas["CHAVE_DESCONHECIDA"] == ["fica"]
        assert lidas["TITLE"] == ["Y"]

    def test_limpeza_total_com_preservar_desconhecidas_false(self, arquivo):
        gravar_tags(
            arquivo,
            {"TITLE": "Antes", "CHAVE_DESCONHECIDA": "some", "TIDALTRACKID": "999"},
            capa=png_minimo(),
        )
        gravar_tags(
            arquivo,
            {"TITLE": "Depois"},
            opcoes=OpcoesTags(preservar_desconhecidas=False),
        )
        assert ler_tags(arquivo) == {"TITLE": ["Depois"]}
        assert ler_capa(arquivo) is None

    def test_limpeza_total_com_capa_nova_mantem_a_nova(self, arquivo):
        gravar_tags(arquivo, {"TITLE": "Antes"}, capa=png_minimo(100, 100))
        gravar_tags(
            arquivo,
            {"TITLE": "Depois"},
            capa=png_minimo(600, 600),
            opcoes=OpcoesTags(preservar_desconhecidas=False),
        )
        assert ler_capa(arquivo) == png_minimo(600, 600)


class TestPreservacaoMp3:
    def test_frame_desconhecido_e_comm_de_outro_programa_ficam(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "a.mp3")
        audio = id3.ID3(arquivo)
        audio.add(id3.TPE4(encoding=3, text=["Remixer"]))
        audio.add(id3.COMM(encoding=3, lang="por", desc="nota", text=["anotação"]))
        audio.add(id3.USLT(encoding=3, lang="por", desc="fonte-antiga", text="letra velha"))
        audio.save(arquivo)

        gravar_tags(arquivo, {"TITLE": "X", "COMMENT": "comentário novo"})
        audio = id3.ID3(arquivo)
        assert audio["TPE4"].text == ["Remixer"]
        comentarios = {(f.lang, f.desc): f.text for f in audio.getall("COMM")}
        assert comentarios[("por", "nota")] == ["anotação"]
        assert comentarios[("eng", "")] == ["comentário novo"]
        # Sem LYRICS no dicionário, o USLT existente também fica.
        assert len(audio.getall("USLT")) == 1
        assert ler_tags(arquivo)["TPE4"] == ["Remixer"]

    def test_lyrics_plana_e_unsynced_novos_recusados_existente_fica(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "a.mp3")
        audio = id3.ID3(arquivo)
        audio.add(id3.USLT(encoding=3, lang="por", desc="fonte-antiga", text="letra velha"))
        audio.save(arquivo)
        # Plana nova e UNSYNCEDLYRICS novo nunca gravam; existente fica.
        gravar_tags(arquivo, {"LYRICS": "letra nova", "UNSYNCEDLYRICS": "plana"})
        frames = id3.ID3(arquivo).getall("USLT")
        assert {(f.desc, str(f.text)) for f in frames} == {("fonte-antiga", "letra velha")}
        # Sincronizada nova substitui e não cria UNSYNCEDLYRICS.
        gravar_tags(arquivo, {"LYRICS": "[00:01.000]letra nova", "UNSYNCEDLYRICS": "plana"})
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == ["[00:01.000]letra nova"]
        assert "UNSYNCEDLYRICS" not in lidas


class TestPreservacaoFlac:
    def test_vendor_e_chaves_existentes_nao_sao_reescritos(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "a.flac")
        gravar_tags(arquivo, {"TITLE": "X", "LYRICS_SOURCE": "BiniLyrics"})
        gravar_tags(arquivo, {"TITLE": "Y"})
        assert ler_tags(arquivo)["LYRICS_SOURCE"] == ["BiniLyrics"]
