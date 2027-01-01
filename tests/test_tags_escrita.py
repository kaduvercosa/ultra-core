"""Tags genéricas: ida-e-volta FLAC/MP3/M4A, capa, USLT e link tags.

Arquivos reais mínimos, sem ffmpeg: FLAC só com STREAMINFO (como nos
testes do qobuz-dl-ultra), MP3 só com cabeçalho ID3 e M4A só com
ftyp+moov (o mutagen cria o átomo de tags ao salvar).
"""

import struct

import mutagen.id3 as id3
import pytest
from mutagen.flac import FLAC
from mutagen.mp4 import MP4

from ultra_core.tags import (
    OpcoesTags,
    VocabularioServico,
    gravar_tags,
    ler_capa,
    ler_tags,
)

pytestmark = pytest.mark.unit

# Vocabulários de exemplo: quem chama descreve o seu; o núcleo não os conhece.
VOCAB_QOBUZ = VocabularioServico(
    nome_fonte="Qobuz",
    chave_id_faixa="QOBUZTRACKID",
    chave_id_album="QOBUZALBUMID",
    links=(
        ("Faixa Qobuz:", "QOBUZ_APP_TRACK_URL", "Qobuz app (faixa)"),
        ("Álbum Qobuz:", "QOBUZ_APP_ALBUM_URL", "Qobuz app (álbum)"),
        ("Faixa Apple Music:", "APPLE_MUSIC_TRACK_URL", "Apple Music (faixa)"),
    ),
)
VOCAB_TIDAL = VocabularioServico(
    nome_fonte="Tidal",
    chave_id_faixa="TIDALTRACKID",
    chave_id_album="TIDALALBUMID",
    links=(("Faixa Tidal:", "TIDAL_TRACK_URL", "Tidal (faixa)"),),
)

COMENTARIO = (
    "Fonte: Qobuz\n"
    "Faixa Qobuz: https://open.qobuz.com/track/555\n"
    "Álbum Qobuz: https://open.qobuz.com/album/999"
)

TAGS = {
    "TITLE": "Faixa Teste",
    "ARTIST": "Tyler, The Creator, Outro Artista",
    "ALBUMARTIST": "Artista do Álbum",
    "ALBUM": "Álbum Teste",
    "GENRE": "Rock, Pop",
    "TRACKNUMBER": "3",
    "TRACKTOTAL": "10",
    "DISCNUMBER": "1",
    "DISCTOTAL": "2",
    "DATE": "2020-05-01",
    "ISRC": "US1234567890",
    "BARCODE": "1234567890123",
    "COPYRIGHT": "© 2020 Gravadora",
    "BPM": "120",
    "LYRICS": "[00:01.00] letra sincronizada",
    "COMMENT": COMENTARIO,
    "QOBUZTRACKID": "555",
    "REPLAYGAIN_TRACK_GAIN": "-6.50 dB",
    "ITUNESADVISORY": "1",
    "COMPILATION": "1",
}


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


def mp3_minimo(caminho):
    id3.ID3().save(str(caminho))
    return str(caminho)


def _box(tipo, payload):
    return struct.pack(">I", 8 + len(payload)) + tipo + payload


def m4a_minimo(caminho):
    caminho.write_bytes(_box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42") + _box(b"moov", b""))
    return str(caminho)


def png_minimo(largura=600, altura=600):
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", largura, altura)
        + bytes(20)
    )


def jpeg_minimo(largura=800, altura=800):
    sof = struct.pack(">HBHHB", 17, 8, altura, largura, 3) + bytes(9)
    return b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + bytes(14) + b"\xff\xc0" + sof


CRIADORES = {"flac": flac_minimo, "mp3": mp3_minimo, "m4a": m4a_minimo}


@pytest.fixture(params=["flac", "mp3", "m4a"])
def arquivo(request, tmp_path):
    return CRIADORES[request.param](tmp_path / f"faixa.{request.param}")


class TestIdaEVolta:
    def test_tags_completas_nos_tres_formatos(self, arquivo):
        gravar_tags(arquivo, TAGS, vocabulario=VOCAB_QOBUZ)
        lidas = ler_tags(arquivo, VOCAB_QOBUZ)
        esperado = {
            "TITLE": ["Faixa Teste 🅴"],  # advisory explícito: 🅴 no fim do TITLE
            "ARTIST": ["Tyler, The Creator", "Outro Artista"],
            "ALBUMARTIST": ["Artista do Álbum"],
            "ALBUM": ["Álbum Teste"],
            "GENRE": ["Rock", "Pop"],
            "TRACKNUMBER": ["3"],
            "TRACKTOTAL": ["10"],
            "DISCNUMBER": ["1"],
            "DISCTOTAL": ["2"],
            "DATE": ["2020-05-01"],
            "ISRC": ["US1234567890"],
            "BARCODE": ["1234567890123"],
            "COPYRIGHT": ["© 2020 Gravadora"],
            "BPM": ["120"],
            "LYRICS": ["[00:01.00] letra sincronizada"],
            "COMMENT": [COMENTARIO],
            "QOBUZTRACKID": ["555"],
            "REPLAYGAIN_TRACK_GAIN": ["-6.50 dB"],
            "ITUNESADVISORY": ["1"],
            "COMPILATION": ["1"],
            "QOBUZ_APP_TRACK_URL": ["https://open.qobuz.com/track/555"],
            "QOBUZ_APP_ALBUM_URL": ["https://open.qobuz.com/album/999"],
        }
        assert lidas == esperado

    def test_valor_em_lista_e_gravado_como_esta(self, arquivo):
        gravar_tags(arquivo, {"ARTIST": ["Earth, Wind & Fire"], "TITLE": "X"})
        assert ler_tags(arquivo)["ARTIST"] == ["Earth, Wind & Fire"]

    def test_multi_desligado_mantem_texto_unico(self, arquivo):
        opcoes = OpcoesTags(multi_value_fields=frozenset())
        gravar_tags(arquivo, {"ARTIST": "A, B"}, opcoes=opcoes)
        assert ler_tags(arquivo)["ARTIST"] == ["A, B"]

    def test_chave_com_valor_vazio_nao_apaga(self, arquivo):
        # --force pela configuração atual: vazio nunca apaga; remover
        # é só remover_chaves (flag própria).
        gravar_tags(arquivo, {"TITLE": "X", "GENRE": "Rock"})
        gravar_tags(arquivo, {"GENRE": ""})
        lidas = ler_tags(arquivo)
        assert lidas["TITLE"] == ["X"]
        assert lidas["GENRE"] == ["Rock"]
        gravar_tags(arquivo, {}, opcoes=OpcoesTags(remover_chaves={"GENRE"}))
        assert "GENRE" not in ler_tags(arquivo)

    def test_par_numero_total_preserva_outro_lado(self, arquivo):
        gravar_tags(arquivo, {"TRACKNUMBER": "3", "TRACKTOTAL": "10"})
        gravar_tags(arquivo, {"TRACKNUMBER": "4"})
        lidas = ler_tags(arquivo)
        assert (lidas["TRACKNUMBER"], lidas["TRACKTOTAL"]) == (["4"], ["10"])
        gravar_tags(arquivo, {"TRACKTOTAL": ""})
        assert ler_tags(arquivo)["TRACKTOTAL"] == ["10"]  # vazio não apaga
        gravar_tags(arquivo, {}, opcoes=OpcoesTags(remover_chaves={"TRACKTOTAL"}))
        lidas = ler_tags(arquivo)
        assert lidas["TRACKNUMBER"] == ["4"]
        assert "TRACKTOTAL" not in lidas

    def test_extensao_sem_suporte(self, tmp_path):
        with pytest.raises(ValueError, match="sem suporte"):
            gravar_tags(tmp_path / "faixa.ogg", {"TITLE": "X"})
        with pytest.raises(ValueError, match="sem suporte"):
            ler_tags(tmp_path / "faixa.ogg")


class TestCapa:
    def test_capa_embutida_nos_tres_formatos(self, arquivo):
        gravar_tags(arquivo, {"TITLE": "X"}, capa=png_minimo())
        assert ler_capa(arquivo) == png_minimo()
        # Sem capa nova, a existente fica (preservação).
        gravar_tags(arquivo, {"TITLE": "Y"})
        assert ler_capa(arquivo) == png_minimo()

    def test_capa_substitui_a_anterior_sem_duplicar(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "a.flac")
        gravar_tags(arquivo, {}, capa=jpeg_minimo())
        gravar_tags(arquivo, {}, capa=png_minimo())
        pictures = FLAC(arquivo).pictures
        assert len(pictures) == 1
        assert pictures[0].mime == "image/png"
        assert pictures[0].type == 3

    def test_mime_da_capa_no_mp3_e_m4a(self, tmp_path):
        mp3 = mp3_minimo(tmp_path / "a.mp3")
        gravar_tags(mp3, {}, capa=png_minimo())
        assert id3.ID3(mp3).getall("APIC")[0].mime == "image/png"

        m4a = m4a_minimo(tmp_path / "a.m4a")
        gravar_tags(m4a, {}, capa=jpeg_minimo())
        assert bytes(MP4(m4a)["covr"][0]) == jpeg_minimo()

    def test_sem_capa(self, arquivo):
        gravar_tags(arquivo, {"TITLE": "X"})
        assert ler_capa(arquivo) is None


class TestMp3:
    def test_uslt_com_idioma_padrao_e_configurado(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "a.mp3")
        gravar_tags(arquivo, {"LYRICS": "[00:01.000]letra"})
        frame = id3.ID3(arquivo).getall("USLT")[0]
        assert (frame.lang, str(frame.text)) == ("por", "[00:01.000]letra")

        gravar_tags(arquivo, {"LYRICS": "[00:01.000]lyrics"}, opcoes=OpcoesTags(idioma_uslt="en"))
        frames = id3.ID3(arquivo).getall("USLT")
        assert len(frames) == 1
        assert frames[0].lang == "eng"

    def test_frames_conhecidos_e_txxx_para_o_resto(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "a.mp3")
        gravar_tags(arquivo, TAGS, vocabulario=VOCAB_QOBUZ)
        audio = id3.ID3(arquivo)
        assert str(audio["TIT2"].text[0]) == "Faixa Teste 🅴"
        assert str(audio["TRCK"].text[0]) == "3/10"
        assert str(audio["TPOS"].text[0]) == "1/2"
        assert str(audio["TSRC"].text[0]) == "US1234567890"
        assert str(audio["TBPM"].text[0]) == "120"
        assert audio["TXXX:BARCODE"].text == ["1234567890123"]
        assert audio["TXXX:QOBUZTRACKID"].text == ["555"]

    def test_musicbrainz_no_padrao_picard(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "a.mp3")
        gravar_tags(
            arquivo,
            {"MUSICBRAINZ_TRACKID": "mb-faixa", "MUSICBRAINZ_ALBUMID": "mb-album"},
        )
        audio = id3.ID3(arquivo)
        assert audio.getall("UFID")[0].owner == "http://musicbrainz.org"
        assert audio["TXXX:MusicBrainz Album Id"].text == ["mb-album"]
        lidas = ler_tags(arquivo)
        assert lidas["MUSICBRAINZ_TRACKID"] == ["mb-faixa"]
        assert lidas["MUSICBRAINZ_ALBUMID"] == ["mb-album"]

    def test_year_sem_date_vira_tdrc(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "a.mp3")
        gravar_tags(arquivo, {"YEAR": "2020"})
        assert ler_tags(arquivo)["DATE"] == ["2020"]


class TestM4a:
    def test_atomos_conhecidos_e_freeform_para_o_resto(self, tmp_path):
        arquivo = m4a_minimo(tmp_path / "a.m4a")
        gravar_tags(arquivo, TAGS, vocabulario=VOCAB_QOBUZ)
        audio = MP4(arquivo)
        assert audio["\xa9nam"] == ["Faixa Teste 🅴"]
        assert audio["trkn"] == [(3, 10)]
        assert audio["disk"] == [(1, 2)]
        assert audio["tmpo"] == [120]
        assert audio["rtng"] == [1]
        assert bytes(audio["----:com.apple.iTunes:ISRC"][0]) == b"US1234567890"
        assert bytes(audio["----:com.apple.iTunes:QOBUZTRACKID"][0]) == b"555"


class TestLinkTags:
    def test_derivadas_do_comment_nos_tres_formatos(self, arquivo):
        gravar_tags(arquivo, {"COMMENT": COMENTARIO}, vocabulario=VOCAB_QOBUZ)
        lidas = ler_tags(arquivo, VOCAB_QOBUZ)
        assert lidas["QOBUZ_APP_TRACK_URL"] == ["https://open.qobuz.com/track/555"]
        assert lidas["QOBUZ_APP_ALBUM_URL"] == ["https://open.qobuz.com/album/999"]
        assert "APPLE_MUSIC_TRACK_URL" not in lidas

    def test_link_que_sai_do_comment_sai_da_tag(self, arquivo):
        gravar_tags(arquivo, {"COMMENT": COMENTARIO}, vocabulario=VOCAB_QOBUZ)
        gravar_tags(
            arquivo,
            {"COMMENT": "Fonte: Qobuz\nFaixa Qobuz: https://open.qobuz.com/track/777"},
            vocabulario=VOCAB_QOBUZ,
        )
        lidas = ler_tags(arquivo, VOCAB_QOBUZ)
        assert lidas["QOBUZ_APP_TRACK_URL"] == ["https://open.qobuz.com/track/777"]
        assert "QOBUZ_APP_ALBUM_URL" not in lidas

    def test_sincroniza_do_comment_existente_sem_comment_novo(self, arquivo):
        gravar_tags(arquivo, {"COMMENT": COMENTARIO})
        gravar_tags(arquivo, {"TITLE": "X"}, vocabulario=VOCAB_QOBUZ)
        lidas = ler_tags(arquivo, VOCAB_QOBUZ)
        assert lidas["QOBUZ_APP_TRACK_URL"] == ["https://open.qobuz.com/track/555"]

    def test_campo_explicito_vence_a_derivacao(self, arquivo):
        gravar_tags(
            arquivo,
            {"COMMENT": COMENTARIO, "QOBUZ_APP_TRACK_URL": "https://exemplo.invalid/x"},
            vocabulario=VOCAB_QOBUZ,
        )
        lidas = ler_tags(arquivo, VOCAB_QOBUZ)
        assert lidas["QOBUZ_APP_TRACK_URL"] == ["https://exemplo.invalid/x"]

    def test_campo_de_link_vazio_nao_libera_derivacao(self, arquivo):
        gravar_tags(
            arquivo,
            {"COMMENT": COMENTARIO, "QOBUZ_APP_TRACK_URL": "https://exemplo.invalid/x"},
            vocabulario=VOCAB_QOBUZ,
        )
        gravar_tags(
            arquivo,
            {"TITLE": "Y", "QOBUZ_APP_TRACK_URL": ""},
            vocabulario=VOCAB_QOBUZ,
        )
        lidas = ler_tags(arquivo, VOCAB_QOBUZ)
        assert lidas["QOBUZ_APP_TRACK_URL"] == ["https://exemplo.invalid/x"]

    def test_desligado_nao_mexe_nas_tags_de_link(self, arquivo):
        gravar_tags(arquivo, {"COMMENT": COMENTARIO}, vocabulario=VOCAB_QOBUZ)
        gravar_tags(
            arquivo,
            {"COMMENT": "sem links"},
            opcoes=OpcoesTags(aplicar_link_tags=False),
            vocabulario=VOCAB_QOBUZ,
        )
        lidas = ler_tags(arquivo, VOCAB_QOBUZ)
        assert lidas["QOBUZ_APP_TRACK_URL"] == ["https://open.qobuz.com/track/555"]

    def test_wxxx_no_mp3_e_freeform_no_m4a(self, tmp_path):
        mp3 = mp3_minimo(tmp_path / "a.mp3")
        gravar_tags(mp3, {"COMMENT": COMENTARIO}, vocabulario=VOCAB_QOBUZ)
        frames = {f.desc: f.url for f in id3.ID3(mp3).getall("WXXX")}
        assert frames == {
            "Qobuz app (faixa)": "https://open.qobuz.com/track/555",
            "Qobuz app (álbum)": "https://open.qobuz.com/album/999",
        }

        m4a = m4a_minimo(tmp_path / "a.m4a")
        gravar_tags(m4a, {"COMMENT": COMENTARIO}, vocabulario=VOCAB_QOBUZ)
        atomo = MP4(m4a)["----:com.apple.iTunes:QOBUZ_APP_TRACK_URL"]
        assert bytes(atomo[0]) == b"https://open.qobuz.com/track/555"
