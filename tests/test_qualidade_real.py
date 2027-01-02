"""Qualidade real: rótulos, agregação mista e probe do arquivo.

A regra (Eduardo, 2026-12-15): bits/taxa/bitrate só quando reais e
conhecidos; sem fonte confiável, "qualidade desconhecida" e pasta sem
qualidade falsa. Arquivos sintéticos mínimos como nos testes de tags
(FLAC só com STREAMINFO, MP3 com frames MPEG, M4A com ftyp+moov/trak),
sem ffmpeg e sem rede.
"""

import os
import struct
from typing import ClassVar

import mutagen.id3 as id3
import pytest

from ultra_core.biblioteca.nomes import nome_pasta_album, nome_pasta_album_de_arquivos, sufixo_qualidade
from ultra_core.qualidade import (
    AgregadoQualidade,
    QualidadeReal,
    agregar_qualidades,
    agregar_qualidades_de_arquivos,
    qualidade_de_registro,
    sondar_qualidade,
    taxa_para_hz,
    valores_template_agregado,
    valores_template_faixa,
)

pytestmark = pytest.mark.unit

FLAC_24_96 = QualidadeReal(formato="FLAC", bits=24, taxa_hz=96000)
FLAC_16_441 = QualidadeReal(formato="FLAC", bits=16, taxa_hz=44100)
AAC_320 = QualidadeReal(formato="AAC", bitrate_kbps=320)
ATMOS = QualidadeReal(atmos=True)
DESCONHECIDA = QualidadeReal()


class TestRotulos:
    @pytest.mark.parametrize(
        ("taxa_hz", "curto", "pasta"),
        [
            (44100, "44,1kHz", "44.1"),
            (48000, "48kHz", "48"),
            (88200, "88,2kHz", "88.2"),
            (96000, "96kHz", "96"),
            (176400, "176,4kHz", "176.4"),
            (192000, "192kHz", "192"),
        ],
    )
    def test_taxas_comuns_virgula_no_terminal_ponto_na_pasta(self, taxa_hz, curto, pasta):
        qualidade = QualidadeReal(formato="FLAC", bits=24, taxa_hz=taxa_hz)
        assert qualidade.rotulo_curto == f"24bit/{curto}"
        assert qualidade.rotulo_pasta == f"FLAC 24/{pasta}"
        assert qualidade.rotulo_longo == (f"FLAC 24-bit / {curto.removesuffix('kHz')} kHz")

    def test_exemplos_aprovados(self):
        assert FLAC_24_96.rotulo_curto == "24bit/96kHz"
        assert FLAC_24_96.rotulo_longo == "FLAC 24-bit / 96 kHz"
        assert FLAC_24_96.rotulo_pasta == "FLAC 24/96"
        assert FLAC_16_441.rotulo_curto == "16bit/44,1kHz"
        assert FLAC_16_441.rotulo_longo == "FLAC 16-bit / 44,1 kHz"
        assert FLAC_16_441.rotulo_pasta == "FLAC 16/44.1"
        assert AAC_320.rotulo_curto == "AAC 320 kbps"
        assert AAC_320.rotulo_longo == "AAC 320 kbps"
        assert AAC_320.rotulo_pasta == "AAC 320"
        assert ATMOS.rotulo_curto == "Dolby Atmos"
        assert ATMOS.rotulo_longo == "Dolby Atmos"
        assert ATMOS.rotulo_pasta == "ATMOS"

    def test_desconhecida_nao_inventa(self):
        assert not DESCONHECIDA.conhecida
        assert DESCONHECIDA.rotulo_curto == "qualidade desconhecida"
        assert DESCONHECIDA.rotulo_longo == "qualidade desconhecida"
        assert DESCONHECIDA.rotulo_pasta == ""

    def test_parcial_so_bits_nao_inventa_taxa(self):
        qualidade = QualidadeReal(formato="FLAC", bits=24)
        assert qualidade.conhecida
        assert qualidade.rotulo_curto == "24bit"
        assert qualidade.rotulo_longo == "FLAC 24-bit"
        assert qualidade.rotulo_pasta == "FLAC 24"

    def test_parcial_so_taxa_nao_inventa_bits(self):
        qualidade = QualidadeReal(formato="FLAC", taxa_hz=96000)
        assert qualidade.rotulo_curto == "96kHz"
        assert qualidade.rotulo_longo == "FLAC 96 kHz"
        # Na pasta o kHz evita ler a taxa como profundidade.
        assert qualidade.rotulo_pasta == "FLAC 96kHz"

    def test_so_formato_e_so_bitrate_e_so_bits_taxa(self):
        assert QualidadeReal(formato="FLAC").rotulo_curto == "FLAC"
        assert QualidadeReal(formato="FLAC").rotulo_pasta == "FLAC"
        assert QualidadeReal(formato="AAC").rotulo_curto == "AAC"
        assert QualidadeReal(bitrate_kbps=320).rotulo_curto == "320 kbps"
        assert QualidadeReal(bitrate_kbps=320).rotulo_pasta == "320"
        sem_formato = QualidadeReal(bits=24, taxa_hz=96000)
        assert sem_formato.rotulo_curto == "24bit/96kHz"
        assert sem_formato.rotulo_longo == "24-bit / 96 kHz"
        assert sem_formato.rotulo_pasta == "24/96"

    def test_mp3_e_eac3_por_bitrate_sem_profundidade(self):
        mp3 = QualidadeReal(formato="MP3", bits=16, taxa_hz=44100, bitrate_kbps=320)
        assert mp3.bits is None and mp3.taxa_hz is None
        assert mp3.rotulo_curto == "MP3 320 kbps"
        assert mp3.rotulo_pasta == "MP3 320"
        eac3 = QualidadeReal(formato="ec-3", bitrate_kbps=768)
        assert eac3.formato == "EAC3" and not eac3.atmos
        assert eac3.rotulo_curto == "EAC3 768 kbps"

    def test_normalizacao_canonica(self):
        # AAC com bits/taxa do contêiner não divide grupo nem ganha 16bit.
        assert QualidadeReal(formato="aac", bits=16, taxa_hz=44100, bitrate_kbps=320) == AAC_320
        # Atmos apaga o contêiner; grafias de Atmos viram atmos=True.
        assert QualidadeReal(atmos=True, formato="EAC3", bitrate_kbps=768) == ATMOS
        assert QualidadeReal(formato="Dolby Atmos") == ATMOS
        assert QualidadeReal(formato="ATMOS") == ATMOS
        # Bits/taxa presentes apagam o bitrate redundante.
        assert QualidadeReal(formato="FLAC", bits=24, taxa_hz=96000, bitrate_kbps=3000) == FLAC_24_96
        # Lixo numérico vira desconhecido, nunca default inventado.
        assert QualidadeReal(formato="FLAC", bits=0, taxa_hz=-96000) == QualidadeReal(formato="FLAC")
        assert QualidadeReal(bits=True, taxa_hz=44.1) == DESCONHECIDA
        assert QualidadeReal(formato="  ") == DESCONHECIDA


class TestOrdenacao:
    def test_maior_para_menor(self):
        embaralhadas = [
            AAC_320,
            DESCONHECIDA,
            FLAC_16_441,
            ATMOS,
            QualidadeReal(formato="AAC", bitrate_kbps=128),
            FLAC_24_96,
            QualidadeReal(formato="MP3", bitrate_kbps=320),
            QualidadeReal(formato="FLAC", bits=24, taxa_hz=44100),
            QualidadeReal(formato="FLAC", bits=16, taxa_hz=192000),
        ]
        ordenadas = sorted(embaralhadas, reverse=True)
        assert [q.rotulo_pasta for q in ordenadas] == [
            "FLAC 24/96",
            "FLAC 24/44.1",  # bits antes de taxa: 24/44,1 > 16/192
            "FLAC 16/192",
            "FLAC 16/44.1",
            "ATMOS",  # abaixo do sem perda, acima do estéreo com perda
            "AAC 320",  # empate de bitrate: AAC antes de MP3
            "MP3 320",
            "AAC 128",
            "",  # desconhecida por último
        ]
        assert max(embaralhadas) == FLAC_24_96
        assert FLAC_24_96 > FLAC_16_441 > ATMOS > AAC_320 > DESCONHECIDA


class TestAgregacao:
    def test_uniforme(self):
        agregado = agregar_qualidades([FLAC_24_96] * 10)
        assert agregado.uniforme and not agregado.misto
        assert agregado.distintas == (FLAC_24_96,)
        assert agregado.grupos == ((FLAC_24_96, 10),)
        assert agregado.total == 10 and agregado.desconhecidas == 0
        assert agregado.tag_pasta == "[FLAC 24/96]"
        assert agregado.quality_tag == "FLAC 24/96"  # template já tem []
        assert agregado.formato == "FLAC"
        assert agregado.bits == 24 and agregado.bit_depth == 24
        assert agregado.taxa_hz == 96000
        assert agregado.sampling_rate_khz == 96.0
        assert agregado.bitrate_kbps is None and not agregado.atmos
        assert agregado.linhas_resumo() == ("FLAC 24bit/96kHz · 10 faixas",)
        assert agregado.texto_resumo() == "FLAC 24bit/96kHz · 10 faixas"

    def test_misto_dois_flac_formato_repetido_sai(self):
        agregado = agregar_qualidades([FLAC_16_441] * 5 + [FLAC_24_96] * 10)
        assert agregado.misto and not agregado.uniforme
        assert agregado.distintas == (FLAC_24_96, FLAC_16_441)
        assert agregado.tag_pasta == "[FLAC 24/96 · 16/44.1]"
        # Misto não promete bits/taxa de uma faixa pelas outras.
        assert agregado.bits is None and agregado.taxa_hz is None
        assert agregado.formato is None and agregado.sampling_rate_khz is None
        assert agregado.linhas_resumo() == (
            "FLAC 24bit/96kHz · 10 faixas",
            "FLAC 16bit/44,1kHz · 5 faixas",
        )

    def test_misto_formatos_e_atmos(self):
        agregado = agregar_qualidades([AAC_320, FLAC_24_96, ATMOS, AAC_320])
        assert agregado.tag_pasta == "[FLAC 24/96 · ATMOS · AAC 320]"
        assert agregado.linhas_resumo() == (
            "FLAC 24bit/96kHz · 1 faixa",
            "Dolby Atmos · 1 faixa",
            "AAC 320 kbps · 2 faixas",
        )
        assert agregar_qualidades([AAC_320, FLAC_24_96]).tag_pasta == ("[FLAC 24/96 · AAC 320]")

    def test_misto_tres_distintas_lista_todas(self):
        agregado = agregar_qualidades(
            [
                QualidadeReal(formato="AAC", bitrate_kbps=128),
                AAC_320,
                FLAC_24_96,
            ]
        )
        assert agregado.tag_pasta == "[FLAC 24/96 · AAC 320 · 128]"

    def test_acima_de_tres_mesmo_formato_vira_misto_do_formato(self):
        agregado = agregar_qualidades(
            [
                FLAC_24_96,
                FLAC_16_441,
                QualidadeReal(formato="FLAC", bits=24, taxa_hz=48000),
                QualidadeReal(formato="FLAC", bits=16, taxa_hz=96000),
            ]
        )
        assert len(agregado.distintas) == 4
        assert agregado.tag_pasta == "[FLAC misto]"
        # O resumo continua agrupado por qualidade real, sem resumir demais.
        assert len(agregado.linhas_resumo()) == 4

    def test_acima_de_tres_formatos_mistos_vira_misto(self):
        agregado = agregar_qualidades(
            [
                FLAC_24_96,
                FLAC_16_441,
                AAC_320,
                QualidadeReal(formato="MP3", bitrate_kbps=192),
            ]
        )
        assert agregado.tag_pasta == "[misto]"

    def test_com_desconhecida_nao_e_uniforme(self):
        agregado = agregar_qualidades([FLAC_24_96, FLAC_24_96, None, DESCONHECIDA])
        assert not agregado.uniforme and not agregado.misto
        assert agregado.tem_desconhecida and agregado.desconhecidas == 2
        assert agregado.total == 4
        assert agregado.distintas == (FLAC_24_96,)
        assert agregado.grupos == ((FLAC_24_96, 2), (DESCONHECIDA, 2))
        # Bits/taxa uniformes somem: a desconhecida pode ser outra coisa.
        assert agregado.bits is None and agregado.taxa_hz is None
        # A tag descreve as conhecidas; uniforme/tem_desconhecida avisam.
        assert agregado.tag_pasta == "[FLAC 24/96]"
        assert agregado.linhas_resumo() == (
            "FLAC 24bit/96kHz · 2 faixas",
            "qualidade desconhecida · 2 faixas",
        )

    def test_vazio_e_so_desconhecidas(self):
        vazio = agregar_qualidades([])
        assert vazio == AgregadoQualidade()
        assert vazio.total == 0 and not vazio.uniforme
        assert vazio.tag_pasta == "" and vazio.quality_tag == ""
        assert vazio.linhas_resumo() == () and vazio.texto_resumo() == ""

        so_desconhecidas = agregar_qualidades([None, None, DESCONHECIDA])
        assert so_desconhecidas.distintas == ()
        assert so_desconhecidas.tag_pasta == ""
        assert so_desconhecidas.texto_resumo() == ("qualidade desconhecida · 3 faixas")

    def test_uniforme_aac_e_atmos(self):
        aac = agregar_qualidades([AAC_320, AAC_320])
        assert aac.uniforme and aac.formato == "AAC"
        assert aac.bitrate_kbps == 320 and aac.bits is None
        assert aac.tag_pasta == "[AAC 320]"

        atmos = agregar_qualidades([ATMOS])
        assert atmos.uniforme and atmos.atmos and atmos.formato is None
        assert atmos.tag_pasta == "[ATMOS]"
        assert atmos.texto_resumo() == "Dolby Atmos · 1 faixa"

    def test_aceita_gerador_do_probe(self):
        agregado = agregar_qualidades(q for q in [FLAC_16_441, None, FLAC_24_96])
        assert agregado.distintas == (FLAC_24_96, FLAC_16_441)
        assert agregado.desconhecidas == 1


class TestSufixoQualidadeHistorico:
    def test_comportamento_antigo_intacto_e_taxa_bitrate_novos(self):
        assert sufixo_qualidade("FLAC", 24) == "FLAC 24"
        assert sufixo_qualidade("MP3", 16) == "MP3"
        assert sufixo_qualidade("AAC", 16) == "AAC"
        assert sufixo_qualidade("ec-3", None) == "ATMOS"  # histórico
        assert sufixo_qualidade(None, None) == ""
        assert sufixo_qualidade("FLAC", 24, taxa_hz=96000) == "FLAC 24/96"
        assert sufixo_qualidade("AAC", None, bitrate_kbps=320) == "AAC 320"


# ---------------------------------------------------------------------------
# Probe com arquivos sintéticos mínimos (padrão dos testes de tags)
# ---------------------------------------------------------------------------


def flac_minimo(caminho, taxa_hz=44100, bits=16, canais=2):
    info = (
        struct.pack(">HH", 4096, 4096)
        + (0).to_bytes(3, "big")
        + (0).to_bytes(3, "big")
        + ((taxa_hz << 44) | ((canais - 1) << 41) | ((bits - 1) << 36)).to_bytes(8, "big")
        + bytes(16)
    )
    caminho.write_bytes(b"fLaC" + bytes([0x80, 0, 0, 34]) + info)
    return caminho


def mp3_minimo(caminho, bitrate_kbps=320, taxa_hz=44100):
    # Frame MPEG-1 Layer III: índice de bitrate/taxa do cabeçalho.
    indices_bitrate = {128: 9, 192: 11, 256: 13, 320: 14}
    indices_taxa = {44100: 0, 48000: 1, 32000: 2}
    cabecalho = bytes(
        [
            0xFF,
            0xFB,
            (indices_bitrate[bitrate_kbps] << 4) | (indices_taxa[taxa_hz] << 2),
            0x00,
        ]
    )
    tamanho_frame = int(144 * bitrate_kbps * 1000 / taxa_hz)
    caminho.write_bytes((cabecalho + bytes(tamanho_frame - 4)) * 10)
    return caminho


def _box(tipo, payload):
    return struct.pack(">I", 8 + len(payload)) + tipo + payload


def _descritor(tag, payload):
    return bytes([tag, len(payload)]) + payload


def _esds_aac(bitrate_bps):
    # AudioSpecificConfig: AAC LC (2), 44,1 kHz (índice 4), 2 canais.
    asc = (2 << 11) | (4 << 7) | (2 << 3)
    dsi = _descritor(0x05, struct.pack(">H", asc))
    dcd = _descritor(
        0x04,
        bytes([0x40, 0x15]) + bytes(3) + struct.pack(">II", bitrate_bps, bitrate_bps) + dsi,
    )
    es = _descritor(0x03, struct.pack(">HB", 1, 0) + dcd + _descritor(0x06, b"\x02"))
    return _box(b"esds", bytes(4) + es)


def _entrada_mp4(codec=b"mp4a", canais=2, bits=16, taxa_hz=44100, filho=b""):
    payload = (
        bytes(6)
        + struct.pack(">H", 1)
        + bytes(8)
        + struct.pack(">HHHHI", canais, bits, 0, 0, taxa_hz << 16)
        + filho
    )
    return _box(codec, payload)


def m4a_minimo(caminho, entrada=None):
    if entrada is None:
        caminho.write_bytes(_box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42") + _box(b"moov", b""))
        return caminho
    stsd = _box(b"stsd", bytes(4) + struct.pack(">I", 1) + entrada)
    minf = _box(b"minf", _box(b"stbl", stsd))
    hdlr = _box(b"hdlr", bytes(4) + bytes(4) + b"soun" + bytes(12))
    mdhd = _box(
        b"mdhd",
        bytes(4) + struct.pack(">IIII", 0, 0, 44100, 441000) + struct.pack(">HH", 0x55C4, 0),
    )
    moov = _box(b"moov", _box(b"trak", _box(b"mdia", hdlr + mdhd + minf)))
    caminho.write_bytes(_box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42") + moov)
    return caminho


class TestProbe:
    @pytest.mark.parametrize(("taxa_hz", "bits"), [(44100, 16), (96000, 24), (192000, 24), (48000, 16)])
    def test_flac_bits_e_taxa_reais(self, tmp_path, taxa_hz, bits):
        arquivo = flac_minimo(tmp_path / "faixa.flac", taxa_hz=taxa_hz, bits=bits)
        assert sondar_qualidade(arquivo) == QualidadeReal(formato="FLAC", bits=bits, taxa_hz=taxa_hz)
        assert sondar_qualidade(str(arquivo)).rotulo_pasta.startswith("FLAC ")

    @pytest.mark.parametrize("bitrate_kbps", [128, 192, 320])
    def test_mp3_bitrate_real_sem_bits(self, tmp_path, bitrate_kbps):
        arquivo = mp3_minimo(tmp_path / "faixa.mp3", bitrate_kbps=bitrate_kbps)
        qualidade = sondar_qualidade(arquivo)
        assert qualidade == QualidadeReal(formato="MP3", bitrate_kbps=bitrate_kbps)
        assert qualidade.bits is None and qualidade.taxa_hz is None

    @pytest.mark.parametrize("bitrate_bps", [128000, 256000, 320000])
    def test_m4a_aac_bitrate_real_sem_profundidade(self, tmp_path, bitrate_bps):
        arquivo = m4a_minimo(
            tmp_path / "faixa.m4a",
            _entrada_mp4(filho=_esds_aac(bitrate_bps)),
        )
        qualidade = sondar_qualidade(arquivo)
        assert qualidade == QualidadeReal(formato="AAC", bitrate_kbps=bitrate_bps // 1000)
        # sample_size/sample_rate do contêiner não viram bits/taxa.
        assert qualidade.bits is None and qualidade.taxa_hz is None

    def test_m4a_ec3_nao_inventa_atmos_nem_aac(self, tmp_path):
        arquivo = m4a_minimo(
            tmp_path / "atmos.m4a",
            _entrada_mp4(codec=b"ec-3", canais=6, taxa_hz=48000, filho=_box(b"dec3", bytes(10))),
        )
        qualidade = sondar_qualidade(arquivo)
        assert qualidade == QualidadeReal(formato="EAC3")
        assert not qualidade.atmos
        assert qualidade.rotulo_curto == "EAC3"

    def test_m4a_alac_bits_e_taxa_do_cookie(self, tmp_path):
        cookie = (
            struct.pack(">I", 4096)
            + bytes([0, 24, 40, 10, 14, 2])  # compat, bits, pb, mb, kb, canais
            + struct.pack(">HIII", 255, 0, 0, 96000)
        )
        arquivo = m4a_minimo(
            tmp_path / "faixa.m4a",
            _entrada_mp4(codec=b"alac", filho=_box(b"alac", bytes(4) + cookie)),
        )
        assert sondar_qualidade(arquivo) == QualidadeReal(formato="ALAC", bits=24, taxa_hz=96000)

    def test_m4a_sem_trilha_nao_inventa_aac_pela_extensao(self, tmp_path):
        assert sondar_qualidade(m4a_minimo(tmp_path / "vazio.m4a")) is None

    def test_mp3_so_id3_sem_frame_e_desconhecido(self, tmp_path):
        arquivo = tmp_path / "so-tags.mp3"
        id3.ID3().save(str(arquivo))
        assert sondar_qualidade(arquivo) is None

    def test_ilegivel_ausente_e_diretorio_sem_excecao(self, tmp_path):
        lixo = tmp_path / "lixo.flac"
        lixo.write_bytes(b"isto nao e um flac")
        assert sondar_qualidade(lixo) is None
        truncado = tmp_path / "truncado.m4a"
        truncado.write_bytes(b"\x00\x00\x00\x18ftypM4A ")
        assert sondar_qualidade(truncado) is None
        assert sondar_qualidade(tmp_path / "nao-existe.flac") is None
        assert sondar_qualidade(tmp_path) is None
        texto = tmp_path / "notas.txt"
        texto.write_text("sem audio", encoding="utf-8")
        assert sondar_qualidade(texto) is None

    def test_extensao_desconhecida_detecta_pelo_cabecalho(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "baixando.tmp", taxa_hz=96000, bits=24)
        assert sondar_qualidade(arquivo) == FLAC_24_96


class TestPastaPadraoCentralizada:
    """Pasta padrão igual qobuz [FLAC 24/48], cálculo só no núcleo."""

    BASE: ClassVar[dict] = {
        "release_type": "Album",
        "album_artist": "Artista",
        "album_title": "Disco",
        "year": 2024,
    }

    def test_registro_taxa_khz_ou_hz_e_perda_sem_bits(self):
        assert taxa_para_hz(48) == taxa_para_hz(48000)
        assert taxa_para_hz(48) == 48000 and taxa_para_hz("44,1") == 44100
        assert taxa_para_hz(0) is None and taxa_para_hz("lixo") is None
        assert qualidade_de_registro("FLAC", 24, 48).rotulo_pasta == "FLAC 24/48"
        assert qualidade_de_registro("FLAC", 24, 48000).rotulo_pasta == "FLAC 24/48"
        assert qualidade_de_registro("AAC", 16, 44.1, 320).rotulo_pasta == "AAC 320"
        assert qualidade_de_registro("UNKNOWN", 24, 192) == QualidadeReal()
        assert qualidade_de_registro("EAC3", bitrate_kbps=768).atmos is False
        assert qualidade_de_registro(atmos=True).rotulo_pasta == "ATMOS"

    def test_nome_pasta_uniforme_misto_e_sem_promessa(self):
        pasta = nome_pasta_album({**self.BASE, "format": "FLAC", "bit_depth": 24, "sampling_rate": 48})
        assert pasta.replace("／", "/").replace(os.sep, "/") == "Album/Artista - Disco (2024) [FLAC 24/48]"
        pasta = nome_pasta_album({**self.BASE, "format": "AAC", "bitrate_kbps": 320})
        assert pasta.endswith("[AAC 320]")
        # Qualidades reais vencem quality_tag velho/teto configurado.
        pasta = nome_pasta_album(
            {
                **self.BASE,
                "quality_tag": "FLAC 24/192",
                "qualidades": [QualidadeReal("FLAC", 24, 48000)] * 3,
            }
        )
        assert "[FLAC 24／48]" in pasta and "192" not in pasta
        # Misto honesto: lista distintas, não promete a maior.
        pasta = nome_pasta_album({**self.BASE, "qualidades": [FLAC_24_96, FLAC_24_96, FLAC_16_441]})
        assert pasta.replace("／", "/").endswith("[FLAC 24/96 · 16/44.1]")
        # Sem conhecida: [] órfão some, nada inventado.
        assert nome_pasta_album({**self.BASE, "format": "UNKNOWN"}).endswith("(2024)")

    def test_valores_template_misto_sem_teto_e_arvore_resumo(self):
        agregado = agregar_qualidades([FLAC_24_96, FLAC_24_96, FLAC_16_441, None])
        valores = valores_template_agregado(agregado)
        assert valores["quality_tag"] == "FLAC 24/96 · 16/44.1"
        assert valores["format"] == "FLAC"  # formato comum do misto
        assert valores["bit_depth"] == "" and valores["sampling_rate"] == ""
        assert agregado.linhas_arvore() == (
            "    ├─ FLAC 24bit/96kHz · 2 faixas",
            "    ├─ FLAC 16bit/44,1kHz · 1 faixa",
            "    └─ qualidade desconhecida · 1 faixa",
        )
        uniforme = valores_template_agregado(agregar_qualidades([QualidadeReal("FLAC", 24, 48000)]))
        assert uniforme == {
            "quality_tag": "FLAC 24/48",
            "format": "FLAC",
            "bit_depth": 24,
            "sampling_rate": 48,
            "bitrate_kbps": "",
        }
        assert valores_template_faixa(None)["quality_tag"] == ""
        assert valores_template_faixa(AAC_320)["quality_tag"] == "AAC 320"

    def test_organize_sonda_arquivos_da_pasta(self, tmp_path):
        a = flac_minimo(tmp_path / "01.flac", taxa_hz=48000, bits=24)
        b = flac_minimo(tmp_path / "02.flac", taxa_hz=48000, bits=24)
        agregado = agregar_qualidades_de_arquivos([a, b, tmp_path / "sumiu.flac"])
        assert agregado.quality_tag == "FLAC 24/48" and agregado.desconhecidas == 1
        pasta = nome_pasta_album_de_arquivos(self.BASE, [a, b])
        assert pasta.replace("／", "/").endswith("[FLAC 24/48]")
        c = flac_minimo(tmp_path / "03.flac", taxa_hz=44100, bits=16)
        pasta = nome_pasta_album_de_arquivos(self.BASE, [a, c])
        assert pasta.replace("／", "/").endswith("[FLAC 24/48 · 16/44.1]")

    def test_sampling_rate_numerico_aceita_formato_do_template(self):
        # Devin #137: {sampling_rate:.1f} não pode derrubar a pasta
        # p/ o caminho de reserva; padrão renderiza 48 sem zero.
        template = "{release_type}/{album_artist} - {album_title} ({year}) [{sampling_rate:.1f}]"
        pasta = nome_pasta_album_de_arquivos(
            self.BASE,
            ["a.flac"],
            template,
            sondar=lambda _c: QualidadeReal("FLAC", 24, 48000),
        )
        assert pasta.replace(os.sep, "/") == "Album/Artista - Disco (2026) [48.0]".replace("2026", "2024")
        assert valores_template_faixa(QualidadeReal("FLAC", 16, 44100))["sampling_rate"] == 44.1
