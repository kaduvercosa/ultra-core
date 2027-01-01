"""TTML opcional + campo LYRICS-<LANG>: modelo, render, tags e retroativo.

A principal LRC intercalada (Neutron) nunca muda: campo e sidecar são
acréscimos derivados da estruturada, com tradução humana/automática
nomeada e nenhum tempo inventado.
"""

import struct
from types import SimpleNamespace
from unittest.mock import MagicMock

import mutagen.id3 as id3
import pytest
from mutagen.flac import FLAC
from mutagen.mp4 import MP4

from ultra_core.configuracao import CHAVES_COMUNS
from ultra_core.letras import binilyrics as bl
from ultra_core.letras import comentario as lc
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine
from ultra_core.letras.provedores import OpcoesLetra
from ultra_core.letras.ttml import (
    LetraEstruturada,
    LinhaLetra,
    PalavraLetra,
    aplicar_derivados_letra,
    caminho_sidecar,
    campo_traducao,
    derivar_de_principal,
    destino_relacionado,
    gravar_sidecar_ttml,
    letra_de_lrcs,
    letra_de_ttml,
    relacionados_letra,
    renderizar_ttml,
)
from ultra_core.tags import LetraEmbutida, OpcoesTags, gravar_tags, gravar_tags_e_letra, ler_tags

pytestmark = pytest.mark.unit

PRINCIPAL = "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again\n[00:03.000]De novo"
ORIGINAL = "[00:01.000]Hello world\n[00:03.000]Again"
TRADUCAO = "[00:01.000]Olá mundo\n[00:03.000]De novo"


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


CRIADORES = {"flac": flac_minimo, "mp3": mp3_minimo, "m4a": m4a_minimo}


@pytest.fixture(params=["flac", "mp3", "m4a"])
def arquivo(request, tmp_path):
    return CRIADORES[request.param](tmp_path / f"faixa.{request.param}")


def estruturada(tipo="humana", traducao=TRADUCAO):
    return letra_de_lrcs(
        ORIGINAL,
        traducao,
        idioma_original="en",
        idioma_traducao="pt-BR",
        tipo_traducao=tipo,
    )


# ------------------------------------------------------------------ modelo
class TestModelo:
    def test_config_padrao_desligado(self):
        chave = next(c for c in CHAVES_COMUNS if c.nome == "lyrics_ttml")
        assert (chave.tipo, chave.padrao) == ("bool", "false")
        assert OpcoesLetra().lyrics_ttml is False

    def test_campo_traducao_nomes(self):
        assert campo_traducao("pt") == "LYRICS-PT"
        assert campo_traducao("pt-BR") == "LYRICS-PT"
        assert campo_traducao("en-US") == "LYRICS-EN"
        assert campo_traducao("zh-Hans") == "LYRICS-ZH-HANS"
        assert campo_traducao("zh-Hant") == "LYRICS-ZH-HANT"
        assert campo_traducao("unknown") is None
        assert campo_traducao("") is None

    def test_sincronizada_parcial_campo_e_ttml(self):
        letra = estruturada(traducao="[00:01.000]Olá mundo")
        assert letra.bilingue and letra.campo_traducao == "LYRICS-PT"
        assert letra.texto_traducao() == "[00:01.000]Olá mundo"
        ttml = renderizar_ttml(letra)
        assert '<text for="L1">Olá mundo</text>' in ttml
        assert 'for="L2"' not in ttml

    def test_plana_completa_e_parcial(self):
        completa = letra_de_lrcs(
            "primeira\nsegunda", "first\nsecond", idioma_original="pt", idioma_traducao="en"
        )
        assert not completa.sincronizada
        assert completa.texto_traducao() is None  # tradução plana nunca grava
        assert 'itunes:timing="None"' in renderizar_ttml(completa)
        parcial = letra_de_lrcs("primeira\nsegunda", "first", idioma_original="pt", idioma_traducao="en")
        assert parcial.traducao_completa is False
        assert parcial.texto_traducao() is None
        assert "ttm:translation" not in renderizar_ttml(parcial)

    def test_traducao_sem_original_e_incompleta(self):
        letra = estruturada(traducao="[00:09.000]órfã")
        assert letra.traducao_completa is False
        assert letra.campo_traducao is None
        assert "ttm:translation" not in renderizar_ttml(letra)

    def test_offset_nao_zero_recusa(self):
        assert letra_de_lrcs("[offset:+500]\n[00:01.000]Hello") is None
        assert derivar_de_principal("[offset:-200]\n" + PRINCIPAL, idioma="en+pt") is None

    def test_word_spans_do_lrc_estendido(self):
        letra = letra_de_lrcs(
            "[00:01.000]<00:01.000>Hello <00:01.500>world\n[00:03.000]Again",
            idioma_original="en",
        )
        palavras = letra.linhas[0].palavras
        assert [(p.texto, p.inicio_ms, p.espaco_apos) for p in palavras] == [
            ("Hello", 1000, True),
            ("world", 1500, False),
        ]
        ttml = renderizar_ttml(letra)
        assert 'itunes:timing="Word"' in ttml
        assert '<span begin="00:00:01.000" end="00:00:01.500">Hello</span> ' in ttml
        # Última palavra fecha na próxima linha; última linha sem end inventado.
        assert '<span begin="00:00:01.500" end="00:00:03.000">world</span>' in ttml
        assert '<p xml:id="L2" itunes:key="L2" begin="00:00:03.000">Again</p>' in ttml


# ------------------------------------------------------------------ render
class TestRender:
    def test_humana_e_automatica(self):
        humana = renderizar_ttml(estruturada("humana"))
        assert 'xml:lang="en"' in humana
        assert '<ttm:translation type="subtitle" xml:lang="pt-BR" automaticallyCreated="false">' in humana
        automatica = renderizar_ttml(estruturada("automatica"))
        assert 'automaticallyCreated="true"' in automatica

    def test_escape_xml(self):
        letra = LetraEstruturada(
            linhas=(
                LinhaLetra(
                    texto='A & B <c> "d"',
                    inicio_ms=1000,
                    traducao="E & F <g>",
                    palavras=(PalavraLetra(texto="A &", inicio_ms=1000, espaco_apos=True),),
                ),
            ),
            idioma_original="en",
            idioma_traducao="pt",
            tipo_traducao="humana",
        )
        ttml = renderizar_ttml(letra)
        assert "A &amp;" in ttml and "<c>" not in ttml
        doc = bl.parse_ttml(ttml)
        # PT sem região sai pt-BR no xml:lang (é o PT entregue).
        assert doc.translations == {"pt-BR": {"L1": "E & F <g>"}}

    def test_roundtrip_pelo_parser_da_fonte(self):
        letra = estruturada("automatica")
        doc = bl.parse_ttml(renderizar_ttml(letra))
        assert doc.language == "en"
        assert doc.timing == "line"
        assert [(linha.id, linha.text, linha.begin, linha.end) for linha in doc.lines] == [
            ("L1", "Hello world", 1000, 3000),
            ("L2", "Again", 3000, None),
        ]
        assert doc.translations == {"pt-BR": {"L1": "Olá mundo", "L2": "De novo"}}
        assert bl.translation_is_automatic(doc, "pt-BR") is True
        volta = letra_de_ttml(doc, idioma_traducao="pt-BR")
        assert volta.tipo_traducao == "automatica"
        assert [linha.traducao for linha in volta.linhas] == ["Olá mundo", "De novo"]

    def test_end_conhecido_vence_proxima(self):
        letra = LetraEstruturada(
            linhas=(
                LinhaLetra(texto="um", inicio_ms=1000, fim_ms=2000),
                LinhaLetra(texto="dois", inicio_ms=10000),
            ),
            idioma_original="pt",
        )
        assert 'begin="00:00:01.000" end="00:00:02.000"' in renderizar_ttml(letra)

    def test_ttml_da_fonte_preserva_agente_secao_e_spans(self):
        fonte = """<tt xmlns="http://www.w3.org/ns/ttml"
            xmlns:itunes="http://music.apple.com/lyric-ttml-internal"
            xmlns:ttm="http://www.w3.org/ns/ttml#metadata"
            itunes:timing="Word" xml:lang="es"><head><metadata>
            <ttm:agent type="group" xml:id="v2"/>
            <iTunesMetadata xmlns="http://music.apple.com/lyric-ttml-internal"><translations>
            <translation type="subtitle" xml:lang="pt-BR"><text for="L1">olá</text></translation>
            </translations></iTunesMetadata></metadata></head>
            <body><div itunes:song-part="Chorus">
            <p begin="1.000" end="2.000" ttm:agent="v2" itunes:key="L1">
            <span begin="1.000" end="1.500">hola</span> <span begin="1.500" end="2.000">mundo</span></p>
            </div></body></tt>"""
        letra = letra_de_ttml(fonte, idioma_traducao="pt-BR")
        assert letra.linhas[0].agente == "v2"
        assert letra.linhas[0].secao == "Chorus"
        assert [p.texto for p in letra.linhas[0].palavras] == ["hola", "mundo"]
        ttml = renderizar_ttml(letra)
        assert '<ttm:agent type="group" xml:id="v2"/>' in ttml
        assert '<div itunes:song-part="Chorus">' in ttml
        assert 'ttm:agent="v2"' in ttml


# ------------------------------------------------------------------ COMMENT
class TestComentario:
    def test_sufixo_campo_e_ttml(self):
        linha = lc.build_line(
            "Qobuz",
            bilingual=True,
            language="en+pt",
            campo_traducao="LYRICS-PT",
            ttml=True,
        )
        assert linha == "Letra: Qobuz (sincronizada, bilíngue EN+PT, campo LYRICS-PT, TTML arquivo)"
        assert lc.campo_da_linha(linha) == "LYRICS-PT"
        assert lc.ttml_na_linha(linha) is True
        assert lc.build_line("Qobuz", bilingual=True, language="en+pt") == (
            "Letra: Qobuz (sincronizada, bilíngue EN+PT)"
        )


# ------------------------------------------------------------------ tags
class TestTags:
    def test_separadas_nos_tres_formatos_original_e_campo(self, arquivo):
        gravar_tags_e_letra(
            arquivo,
            letra=LetraEmbutida(
                texto=PRINCIPAL,
                fonte="Qobuz",
                idioma="en+pt",
                bilingue=True,
                tipo_traducao="humana",
                campo_traducao="LYRICS-PT",
                texto_traducao=TRADUCAO,
                ttml_gravado=True,
                lyrics_separate_translation=True,
            ),
        )
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]  # separadas: sem duplicar
        assert lidas["LYRICS-PT"] == [TRADUCAO]
        assert "campo LYRICS-PT, TTML arquivo" in lidas["COMMENT"][0]
        if arquivo.endswith(".mp3"):
            frames = id3.ID3(arquivo).getall("USLT")
            assert len(frames) == 1 and str(frames[0].text) == ORIGINAL
            txxx = {f.desc: str(f.text[0]) for f in id3.ID3(arquivo).getall("TXXX")}
            assert txxx["LYRICS-PT"] == TRADUCAO
        if arquivo.endswith(".flac"):
            assert FLAC(arquivo)["LYRICS-PT"] == [TRADUCAO]
        if arquivo.endswith(".m4a"):
            bruto = MP4(arquivo)["----:com.apple.iTunes:LYRICS-PT"]
            assert bytes(bruto[0]).decode("utf-8") == TRADUCAO

    def test_campo_derivado_sem_explicito(self, arquivo):
        gravar_tags_e_letra(
            arquivo,
            letra=LetraEmbutida(
                texto=PRINCIPAL,
                fonte="Qobuz",
                idioma="en+pt",
                bilingue=True,
                lyrics_separate_translation=True,
            ),
        )
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]

    def test_troca_sem_traducao_preserva_campo_alternativo(self, arquivo):
        # Campo existente é alternativa: trocar a principal sem
        # tradução não apaga o campo (só --force tira duplicata exata).
        gravar_tags(arquivo, {"LYRICS": PRINCIPAL, "LYRICS-PT": TRADUCAO})
        gravar_tags_e_letra(
            arquivo,
            letra=LetraEmbutida(texto=ORIGINAL, fonte="LRCLIB", idioma="en"),
        )
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]

    def test_remocao_do_campo_e_da_principal(self, arquivo):
        gravar_tags(arquivo, {"LYRICS": PRINCIPAL, "LYRICS-PT": TRADUCAO, "TITLE": "X"})
        gravar_tags(arquivo, {"LYRICS-PT": ""})  # vazio nunca apaga
        assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO]
        gravar_tags(arquivo, {}, opcoes=OpcoesTags(remover_chaves={"LYRICS-PT"}))
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL] and "LYRICS-PT" not in lidas
        gravar_tags(arquivo, {"LYRICS-PT": TRADUCAO})
        gravar_tags(arquivo, {"TITLE": "Y"}, opcoes=OpcoesTags(remover_chaves={"LYRICS-PT"}))
        assert "LYRICS-PT" not in ler_tags(arquivo)
        # Vazio nunca apaga o que não foi entregue: TITLE fica.
        assert ler_tags(arquivo)["TITLE"] == ["Y"]

    def test_mp3_multiplos_uslt_nao_colapsam(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "faixa.mp3")
        audio = id3.ID3(arquivo)
        audio.add(id3.USLT(encoding=3, lang="xxx", desc="Qobuz", text=PRINCIPAL))
        audio.add(id3.USLT(encoding=3, lang="por", desc="", text=TRADUCAO))
        audio.add(id3.USLT(encoding=3, lang="eng", desc="UNSYNCEDLYRICS", text="plana"))
        audio.save(arquivo)
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]
        assert lidas["UNSYNCEDLYRICS"] == ["plana"]
        # Gravar a principal sincronizada mantém a tradução e aposenta
        # o UNSYNCEDLYRICS plano ao lado dela (upgrade seguro).
        gravar_tags(arquivo, {"LYRICS": ORIGINAL})
        assert ler_tags(arquivo)["LYRICS"] == [ORIGINAL]
        assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO]
        assert "UNSYNCEDLYRICS" not in ler_tags(arquivo)
        # Remover o campo (flag própria) tira só o USLT de tradução.
        gravar_tags(arquivo, {}, opcoes=OpcoesTags(remover_chaves={"LYRICS-PT"}))
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL] and "LYRICS-PT" not in lidas
        assert "UNSYNCEDLYRICS" not in lidas


# ------------------------------------------------------------------ motor
class TestMotor:
    def _engine(self, tmp_path, **settings):
        base = {
            "lyrics_translation_lang": "pt",
            "lyrics_ttml": False,
            "lyrics_separate_translation": True,
        }
        base.update(settings)
        return LyricsEngine(session=MagicMock(), settings=SimpleNamespace(**base))

    def _candidata(self):
        return LyricsCandidate(
            PRINCIPAL,
            "Qobuz",
            True,
            language="en+pt",
            bilingual=True,
            translation_kind="humana",
            estruturada=estruturada(),
        )

    def test_entrega_separadas_sem_ttml_original_e_campo(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        engine = self._engine(tmp_path)
        result = {"embedded": False, "saved_external": False, "saved_ttml": False}
        assert engine._deliver(arquivo, self._candidata(), result, True, True)
        assert result["saved_ttml"] is False
        assert result["translation_field"] == "LYRICS-PT"
        assert not (tmp_path / "faixa.ttml").exists()
        assert (tmp_path / "faixa.lrc").is_file()
        assert PRINCIPAL in (tmp_path / "faixa.lrc").read_text(encoding="utf-8")  # sidecar juntas
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL] and lidas["LYRICS-PT"] == [TRADUCAO]
        assert "campo LYRICS-PT" in lidas["COMMENT"][0]
        assert "TTML" not in lidas["COMMENT"][0]

    def test_entrega_ttml_opt_in(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        engine = self._engine(tmp_path, lyrics_ttml=True)
        result = {"embedded": False, "saved_external": False, "saved_ttml": False}
        assert engine._deliver(arquivo, self._candidata(), result, True, False, save_ttml=True)
        assert result["saved_ttml"] is True
        assert 'xml:lang="en"' in (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
        assert "campo LYRICS-PT, TTML arquivo" in ler_tags(arquivo)["COMMENT"][0]

    def test_entrega_so_ttml_sem_embed_nem_lrc(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        engine = self._engine(tmp_path, lyrics_ttml=True)
        result = {"embedded": False, "saved_external": False, "saved_ttml": False}
        assert engine._deliver(arquivo, self._candidata(), result, False, False, save_ttml=True)
        assert result["success"] is True and result["saved_ttml"] is True
        assert "LYRICS" not in ler_tags(arquivo)

    def test_qobuz_estruturada_com_fim_conhecido(self, tmp_path):
        engine = self._engine(tmp_path)
        query = SimpleNamespace(
            qobuz_lyrics_response={
                "original": {
                    "lang": "en",
                    "lines": [
                        {"line": "Hello world", "start": 1000, "end": 2000},
                        {"line": "Again", "start": 3000, "end": 4000},
                    ],
                }
            },
            qobuz_translation_response={
                "lang": "pt",
                "lines": [
                    {"line": "Olá mundo", "start": 1000, "end": 2000},
                    {"line": "De novo", "start": 3000, "end": 4000},
                ],
            },
        )
        candidata = engine._provider_qobuz(query)
        assert candidata.text == PRINCIPAL
        assert [linha.fim_ms for linha in candidata.estruturada.linhas] == [2000, 4000]
        assert candidata.estruturada.campo_traducao == "LYRICS-PT"


# ------------------------------------------------------------------ retroativo
class TestRetroativo:
    def _arquivo_com_principal(self, tmp_path, nome="faixa.flac", comentario=None):
        arquivo = CRIADORES[nome.rsplit(".", 1)[1]](tmp_path / nome)
        gravar_tags(
            arquivo,
            {
                "LYRICS": PRINCIPAL,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "COMMENT": comentario or "Fonte: Qobuz\nLetra: Qobuz (sincronizada, bilíngue EN+PT)",
            },
        )
        return arquivo

    def test_force_separa_e_ttml_idempotente(self, arquivo):
        gravar_tags(
            arquivo,
            {
                "LYRICS": PRINCIPAL,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "COMMENT": "Letra: Qobuz (sincronizada, bilíngue EN+PT)",
            },
        )
        resultado = aplicar_derivados_letra(
            arquivo, gravar_ttml=True, forcar=True, lyrics_separate_translation=True
        )
        assert resultado.campo_acrescentado and resultado.ttml_acrescentado
        assert resultado.campo_traducao == "LYRICS-PT"
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL] and lidas["LYRICS-PT"] == [TRADUCAO]
        assert "campo LYRICS-PT, TTML arquivo" in lidas["COMMENT"][0]
        assert caminho_sidecar(arquivo).is_file()
        segunda = aplicar_derivados_letra(
            arquivo, gravar_ttml=True, forcar=True, lyrics_separate_translation=True
        )
        assert segunda.alterou is False
        assert ler_tags(arquivo) == lidas

    def test_sem_ttml_quando_desligado(self, tmp_path):
        arquivo = self._arquivo_com_principal(tmp_path)
        resultado = aplicar_derivados_letra(
            arquivo, gravar_ttml=False, forcar=True, lyrics_separate_translation=True
        )
        assert resultado.campo_acrescentado and resultado.ttml is None
        assert ler_tags(arquivo)["LYRICS"] == [ORIGINAL]
        assert not (tmp_path / "faixa.ttml").exists()

    def test_existente_nunca_substitui_nem_apaga(self, tmp_path):
        arquivo = self._arquivo_com_principal(tmp_path)
        gravar_tags(arquivo, {"LYRICS-PT": "[00:01.000]tradução humana minha"})
        (tmp_path / "faixa.ttml").write_text("meu ttml", encoding="utf-8")
        resultado = aplicar_derivados_letra(arquivo, gravar_ttml=True)
        # Campo diverge da principal intercalada: ambíguo, nada muda.
        assert resultado.alterou is False
        assert ler_tags(arquivo)["LYRICS-PT"] == ["[00:01.000]tradução humana minha"]
        assert (tmp_path / "faixa.ttml").read_text(encoding="utf-8") == "meu ttml"

    def test_campo_existente_concordante_gera_ttml(self, tmp_path):
        arquivo = self._arquivo_com_principal(tmp_path)
        gravar_tags(arquivo, {"LYRICS-PT": TRADUCAO})
        resultado = aplicar_derivados_letra(arquivo, gravar_ttml=True)
        assert resultado.campo_acrescentado is False
        assert resultado.ttml_acrescentado is True
        assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO]

    def test_ambigua_nao_toca(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        principal = PRINCIPAL + "\n[00:01.000]terceira no mesmo tempo"
        gravar_tags(arquivo, {"LYRICS": principal, "LYRICS_LANG": "en+pt"})
        resultado = aplicar_derivados_letra(arquivo, gravar_ttml=True)
        assert resultado.alterou is False and "ambígua" in resultado.motivo
        assert "LYRICS-PT" not in ler_tags(arquivo)
        assert not (tmp_path / "faixa.ttml").exists()

    def test_sem_principal_motivo(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        resultado = aplicar_derivados_letra(arquivo, gravar_ttml=True)
        assert resultado.alterou is False and "sem letra principal" in resultado.motivo

    def test_automatica_nomeada_no_ttml(self, tmp_path):
        arquivo = self._arquivo_com_principal(
            tmp_path,
            comentario="Letra: LrcRed (sincronizada, bilíngue EN+PT, tradução automática)",
        )
        aplicar_derivados_letra(arquivo, gravar_ttml=True)
        ttml = (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
        assert 'automaticallyCreated="true"' in ttml

    def test_sidecar_nao_substitui_no_retroativo(self, tmp_path):
        arquivo = tmp_path / "faixa.flac"
        arquivo.write_bytes(b"x")
        (tmp_path / "faixa.ttml").write_text("antigo", encoding="utf-8")
        assert gravar_sidecar_ttml(str(arquivo), estruturada(), substituir=False) is False
        assert (tmp_path / "faixa.ttml").read_text(encoding="utf-8") == "antigo"
        assert gravar_sidecar_ttml(str(arquivo), estruturada(), substituir=True) is True
        assert "antigo" not in (tmp_path / "faixa.ttml").read_text(encoding="utf-8")


# ------------------------------------------------------------------ organize
class TestRelacionados:
    def test_relacionados_e_destino(self, tmp_path):
        audio = tmp_path / "01 - Faixa.flac"
        audio.write_bytes(b"x")
        (tmp_path / "01 - Faixa.lrc").write_text("lrc", encoding="utf-8")
        (tmp_path / "01 - Faixa.ttml").write_text("ttml", encoding="utf-8")
        (tmp_path / "outra.ttml").write_text("não", encoding="utf-8")
        relacionados = relacionados_letra(str(audio))
        assert [c.name for c in relacionados] == ["01 - Faixa.lrc", "01 - Faixa.ttml"]
        destino = tmp_path / "Nova" / "02 - Faixa.flac"
        assert destino_relacionado(relacionados[1], str(destino)).name == "02 - Faixa.ttml"
        assert caminho_sidecar(str(audio)).name == "01 - Faixa.ttml"


class TestProvedoresEstruturados:
    def test_config_lyrics_ttml_parse(self, tmp_path):
        from ultra_core.configuracao import ler_config, ler_valores

        caminho = tmp_path / "config.ini"
        caminho.write_text("[teste]\n", encoding="utf-8")
        assert ler_valores(ler_config(str(caminho)), "teste")["lyrics_ttml"] is False
        caminho.write_text("[teste]\nlyrics_ttml = true\n", encoding="utf-8")
        assert ler_valores(ler_config(str(caminho)), "teste")["lyrics_ttml"] is True

    def test_fetch_dry_run_ttml_e_campo(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        engine = LyricsEngine(
            session=MagicMock(),
            settings=SimpleNamespace(
                lyrics_translation_lang="pt",
                lyrics_ttml=True,
                lyrics_providers=("qobuz",),
                lyrics_separate_translation=True,
            ),
        )
        resultado = engine.fetch_and_inject(
            arquivo,
            "Artista",
            "Faixa",
            "Álbum",
            dry_run=True,
            quiet=True,
            qobuz_lyrics_response={
                "original": {
                    "lang": "en",
                    "lines": [{"line": "Hello world", "start": 1000, "end": 2000}],
                }
            },
            qobuz_translation_response={
                "lang": "pt",
                "lines": [{"line": "Olá mundo", "start": 1000, "end": 2000}],
            },
        )
        assert resultado["saved_ttml"] is True
        assert resultado["translation_field"] == "LYRICS-PT"
        assert not (tmp_path / "faixa.ttml").exists()

    def test_lyricsplus_e_qrc_spans(self):
        from ultra_core.letras.provedores_extra import ExtraLyricsProviders

        extra = ExtraLyricsProviders(
            MagicMock(),
            SimpleNamespace(lyrics_translation_lang="pt", lyrics_word_sync=False),
            LyricsCandidate,
            lambda original, traducao: original,
        )
        query = SimpleNamespace(duration=200)
        candidata = extra._lyricsplus_payload(
            {
                "lyrics": [
                    {
                        "time": 1000,
                        "text": "Hello world",
                        "syllabus": [
                            {"time": 1000, "text": "Hello "},
                            {"time": 1500, "text": "world"},
                        ],
                    }
                ]
            },
            query,
        )
        assert candidata.text == "[00:01.000]Hello world"
        # Padrão lyrics_word_sync=false: estruturada também só por linha.
        assert candidata.estruturada.linhas[0].palavras == ()
        # Explícito true preserva os spans da fonte.
        extra_word = ExtraLyricsProviders(
            MagicMock(),
            SimpleNamespace(lyrics_translation_lang="pt", lyrics_word_sync=True),
            LyricsCandidate,
            lambda original, traducao: original,
        )
        candidata_word = extra_word._lyricsplus_payload(
            {
                "lyrics": [
                    {
                        "time": 1000,
                        "text": "Hello world",
                        "syllabus": [
                            {"time": 1000, "text": "Hello "},
                            {"time": 1500, "text": "world"},
                        ],
                    }
                ]
            },
            query,
        )
        assert [p.texto for p in candidata_word.estruturada.linhas[0].palavras] == ["Hello", "world"]
        assert "<00:01.500>world" in candidata_word.text
        lrc, estruturada_qrc = extra._qrc_estruturada("[1000,2000](1000,500,0)Hello (1500,500,0)world")
        assert lrc == "[00:01.000]Hello world"
        assert [(p.texto, p.fim_ms) for p in estruturada_qrc.linhas[0].palavras] == [
            ("Hello", 1500),
            ("world", 2000),
        ]


class TestBordasCobertura:
    def test_idioma_xml_variantes(self):
        from ultra_core.letras.ttml import idioma_para_xml

        assert idioma_para_xml("pt-br") == "pt-BR"
        assert idioma_para_xml("zh-hans") == "zh-Hans"
        assert idioma_para_xml("es-419") == "es-419"
        assert idioma_para_xml("de-CH-1901") == "de-CH-1901"
        assert idioma_para_xml("unknown") == ""
        assert idioma_para_xml(None) == ""

    def test_texto_traducao_plana_parcial_e_sem_campo(self):
        parcial = LetraEstruturada(
            linhas=(
                LinhaLetra(texto="one", traducao="um"),
                LinhaLetra(texto="two"),
            ),
            idioma_traducao="pt",
            traducao_completa=True,
        )
        assert parcial.texto_traducao() is None
        sem_idioma = LetraEstruturada(
            linhas=(LinhaLetra(texto="one", inicio_ms=0, traducao="um"),),
        )
        assert sem_idioma.texto_traducao() is None

    def test_palavra_sem_tempo_e_fragmento_vazio(self):
        letra = letra_de_lrcs("[00:01.000]antes <00:01.500>meio <00:02.000>\n")
        assert letra is not None
        palavras = letra.linhas[0].palavras
        assert palavras[0].texto == "antes"
        assert palavras[0].inicio_ms is None
        xml = renderizar_ttml(letra)
        assert "antes" in xml and "meio" in xml

    def test_traducao_offset_e_letra_vazia(self):
        assert letra_de_lrcs("[offset:+500]\n[00:01.000]one\n") is None
        letra = letra_de_lrcs(
            "[00:01.000]one\n",
            "[offset:+500]\n[00:01.000]um\n",
            idioma_traducao="pt",
        )
        assert letra is not None
        assert letra.bilingue is False
        assert letra.traducao_completa is False

    def test_ttml_fonte_vazio_e_bytes(self):
        assert letra_de_ttml("<tt><body><div></div></body></tt>") is None
        xml = renderizar_ttml(letra_de_lrcs("[00:01.000]one\n"))
        assert letra_de_ttml(xml.encode("utf-8")) is not None

    def test_derivar_ambiguidades(self):
        assert derivar_de_principal("") is None
        assert derivar_de_principal("[00:01.000]one\n[00:01.000]one\n", idioma="en+pt") is None
        assert derivar_de_principal("[00:01.000]♪ ♪ ♪\n[00:01.000]um\n", idioma="en+pt") is None
        assert derivar_de_principal("one\num\n", idioma="en+pt") is None
        assert (
            derivar_de_principal(
                "[00:01.000]one\n[00:01.000]um\n",
                idioma="en+pt",
                traducao="[offset:+100]\n[00:01.000]um\n",
            )
            is None
        )
        assert (
            derivar_de_principal(
                "[00:01.000]one\n",
                idioma="en",
                traducao="[00:02.000]um\n",
                idioma_traducao="pt",
            )
            is None
        )

    def test_sidecar_falha_de_disco_e_relacionados_ausentes(self, tmp_path):
        from ultra_core.letras.ttml import gravar_sidecar_ttml, relacionados_letra

        letra = letra_de_lrcs("[00:01.000]one\n")
        bloqueio = tmp_path / "bloqueio"
        bloqueio.write_text("arquivo, não pasta", encoding="utf-8")
        assert gravar_sidecar_ttml(bloqueio / "a.flac", letra) is False
        assert relacionados_letra(tmp_path / "a.flac") == ()

    def test_retroativo_ilegivel_e_motivos(self, tmp_path):
        ruim = tmp_path / "ruim.flac"
        ruim.write_bytes(b"nao e audio")
        resultado = aplicar_derivados_letra(ruim)
        assert resultado.alterou is False
        assert "ilegíveis" in resultado.motivo

    def test_retroativo_bilingue_sem_idioma_traducao_nao_toca(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags

        audio = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            str(audio),
            {
                "LYRICS": "[00:01.000]one\n[00:01.000]um\n[00:03.000]two\n",
                "LYRICS_LANG": "en+unknown",
                "LYRICS_BILINGUAL": "true",
            },
        )
        resultado = aplicar_derivados_letra(audio, gravar_ttml=True)
        assert resultado.campo_traducao is None
        assert resultado.ttml is None
        assert resultado.alterou is False
        # Pares sem idioma da tradução: bilíngue de classe incerta
        # protegida -- TTML derivado perderia a tradução, não nasce.
        assert resultado.bilingue is True
        assert "classe incerta" in resultado.motivo


class TestDevin80:
    def test_tempos_ttml_relogio_valido(self):
        xml = renderizar_ttml(estruturada())
        assert 'begin="00:00:01.000"' in xml
        assert 'begin="1.000"' not in xml

    def test_pausa_comum_nao_descarta_traducao(self):
        letra = letra_de_lrcs(
            "[00:01.000]one\n[00:02.000]♪ ♪ ♪\n[00:08.000]two\n",
            "[00:01.000]um\n[00:02.000]♪ ♪ ♪\n[00:08.000]dois\n",
            idioma_original="en",
            idioma_traducao="pt",
            tipo_traducao="humana",
        )
        assert letra.bilingue is True
        assert [linha.traducao for linha in letra.linhas] == ["um", None, "dois"]

    def test_qrc_marca_depois_do_fragmento(self):
        from ultra_core.letras.provedores_extra import ExtraLyricsProviders

        lrc, est = ExtraLyricsProviders._qrc_estruturada("[1000,1000]Hello(1000,500) world(1500,500)")
        assert lrc == "[00:01.000]Hello world"
        assert [(p.texto, p.inicio_ms, p.fim_ms) for p in est.linhas[0].palavras] == [
            ("Hello", 1000, 1500),
            ("world", 1500, 2000),
        ]
        lrc1, est1 = ExtraLyricsProviders._qrc_estruturada("[1000,500]Solo(1000,500)")
        assert lrc1 == "[00:01.000]Solo"
        assert est1.linhas[0].palavras[0].texto == "Solo"

    def test_com_traducao_preserva_spans_e_fins(self):
        from ultra_core.letras.ttml import com_traducao

        base = LetraEstruturada(
            linhas=(
                LinhaLetra(
                    texto="Hello world",
                    inicio_ms=1000,
                    fim_ms=2000,
                    palavras=(PalavraLetra(texto="Hello", inicio_ms=1000, fim_ms=1500),),
                    agente="v1",
                    secao="verse",
                ),
            ),
            idioma_original="en",
            agentes={"v1": "person"},
        )
        nova = com_traducao(base, "[00:01.000]Olá mundo", idioma_traducao="pt", tipo_traducao="automatica")
        assert nova.linhas[0].traducao == "Olá mundo"
        assert nova.linhas[0].fim_ms == 2000
        assert nova.linhas[0].palavras[0].fim_ms == 1500
        assert nova.linhas[0].agente == "v1" and nova.linhas[0].secao == "verse"
        assert nova.tipo_traducao == "automatica"
        assert com_traducao(base, "[00:09.000]órfã", idioma_traducao="pt") is None

    def test_retroativo_ambiguo_informa_ttml_existente(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags

        audio = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            audio,
            {"LYRICS": PRINCIPAL, "LYRICS_LANG": "en+unknown", "LYRICS_BILINGUAL": "1"},
        )
        (tmp_path / "faixa.ttml").write_text("<tt/>", encoding="utf-8")
        resultado = aplicar_derivados_letra(audio, gravar_ttml=True)
        assert resultado.ttml == str(tmp_path / "faixa.ttml")
        assert resultado.alterou is False
        assert (tmp_path / "faixa.ttml").read_text(encoding="utf-8") == "<tt/>"

    def test_mp3_retroativo_preserva_valores_separados(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        audio = mp3_minimo(tmp_path / "faixa.mp3")
        gravar_tags(
            audio,
            {
                "ARTIST": ["Ana", "Bia"],
                "LYRICS": PRINCIPAL,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
            },
        )
        resultado = aplicar_derivados_letra(audio, forcar=True, lyrics_separate_translation=True)
        assert resultado.campo_acrescentado is True
        tags = ler_tags(audio)
        assert tags["ARTIST"] == ["Ana", "Bia"]
        assert tags["LYRICS"] == [ORIGINAL]
        assert tags["LYRICS-PT"] == [TRADUCAO]

    def test_mp3_principal_estavel_com_traducao_descrita(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        audio = mp3_minimo(tmp_path / "faixa.mp3")
        tag = id3.ID3(audio)
        tag.add(id3.USLT(encoding=3, lang="eng", desc="Qobuz", text="[00:01.000]old"))
        tag.add(id3.USLT(encoding=3, lang="por", desc="Português", text="[00:01.000]tradução"))
        tag.save(audio, v2_version=4)
        gravar_tags(audio, {"LYRICS": "[00:01.000]new original"})
        tags = ler_tags(audio)
        assert tags["LYRICS"] == ["[00:01.000]new original"]
        assert tags["LYRICS-PT"] == ["[00:01.000]tradução"]

    def test_mp3_remover_campo_nao_apaga_variante(self, tmp_path):
        from ultra_core.tags.escrita import OpcoesTags, gravar_tags, ler_tags

        audio = mp3_minimo(tmp_path / "faixa.mp3")
        tag = id3.ID3(audio)
        tag.add(id3.USLT(encoding=3, lang="eng", desc="Qobuz", text="[00:01.000]main"))
        tag.add(id3.USLT(encoding=3, lang="zho", desc="LYRICS-ZH", text="simplificado"))
        tag.add(id3.USLT(encoding=3, lang="zho", desc="LYRICS-ZH-HANT", text="tradicional"))
        tag.save(audio, v2_version=4)
        gravar_tags(audio, {}, opcoes=OpcoesTags(remover_chaves={"LYRICS-ZH"}))
        tags = ler_tags(audio)
        assert "LYRICS-ZH" not in tags
        assert tags["LYRICS-ZH-HANT"] == ["tradicional"]
        assert tags["LYRICS"] == ["[00:01.000]main"]


class TestDevin80Colisao:
    def test_mp3_principal_chave_livre_entre_lyrics_repetidos(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        audio = mp3_minimo(tmp_path / "faixa.mp3")
        tag = id3.ID3(audio)
        tag.add(id3.USLT(encoding=3, lang="eng", desc="LYRICS", text="[00:01.000]old main"))
        tag.add(id3.USLT(encoding=3, lang="por", desc="LYRICS", text="[00:01.000]tradução"))
        tag.add(id3.USLT(encoding=3, lang="xxx", desc="LYRICS", text="[00:01.000]sem idioma"))
        tag.save(audio, v2_version=4)
        gravar_tags(audio, {"LYRICS": "[00:01.000]new main"})
        tags = ler_tags(audio)
        assert tags["LYRICS"][0] == "[00:01.000]new main"
        textos = sorted(v for valores in tags.values() for v in valores)
        assert "[00:01.000]tradução" in textos
        assert "[00:01.000]sem idioma" in textos


class TestDevin80Main:
    def test_descricao_livre_lyrics_main_nao_e_principal(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        audio = mp3_minimo(tmp_path / "faixa.mp3")
        tag = id3.ID3(audio)
        tag.add(id3.USLT(encoding=3, lang="eng", desc="LYRICS", text="[00:01.000]old main"))
        tag.add(id3.USLT(encoding=3, lang="por", desc="LYRICS-MAIN (Português)", text="[00:01.000]tradução"))
        tag.save(audio, v2_version=4)
        gravar_tags(audio, {"LYRICS": "[00:01.000]new main"})
        tags = ler_tags(audio)
        assert tags["LYRICS"][0] == "[00:01.000]new main"
        textos = [v for valores in tags.values() for v in valores]
        assert "[00:01.000]tradução" in textos
        assert "[00:01.000]old main" not in textos

    def test_numero_main_novo_maior_que_preservados(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        audio = mp3_minimo(tmp_path / "faixa.mp3")
        tag = id3.ID3(audio)
        tag.add(id3.USLT(encoding=3, lang="eng", desc="LYRICS-MAIN-3", text="[00:01.000]old"))
        tag.add(id3.USLT(encoding=3, lang="por", desc="LYRICS-MAIN-2", text="[00:01.000]tradução"))
        tag.save(audio, v2_version=4)
        gravar_tags(audio, {"LYRICS": "[00:01.000]new main"})
        tags = ler_tags(audio)
        assert tags["LYRICS"][0] == "[00:01.000]new main"
        textos = [v for valores in tags.values() for v in valores]
        assert "[00:01.000]tradução" in textos


class TestFormatoLocal:
    def test_config_padrao_e_migracao(self, tmp_path):
        from ultra_core.configuracao import ler_config, ler_valores

        caminho = tmp_path / "config.ini"
        caminho.write_text("[teste]\n", encoding="utf-8")
        valores = ler_valores(ler_config(str(caminho)), "teste")
        assert valores["lyrics_format"] == "lrc"
        assert valores["lyrics_location"] == "embutida"
        caminho.write_text("[teste]\nlyrics_ttml = true\n", encoding="utf-8")
        valores = ler_valores(ler_config(str(caminho)), "teste")
        assert valores["lyrics_format"] == "ambos"
        assert valores["lyrics_location"] == "ambos"
        caminho.write_text("[teste]\nlyrics_format = ttml\nlyrics_ttml = true\n", encoding="utf-8")
        valores = ler_valores(ler_config(str(caminho)), "teste")
        assert valores["lyrics_format"] == "ttml"  # nova manda
        assert valores["lyrics_location"] == "ambos"
        caminho.write_text("[teste]\nlyrics = true\nsave_lrc = false\n", encoding="utf-8")
        assert ler_valores(ler_config(str(caminho)), "teste")["lyrics_location"] == "embutida"
        caminho.write_text("[teste]\nlyrics = false\nsave_lrc = true\n", encoding="utf-8")
        assert ler_valores(ler_config(str(caminho)), "teste")["lyrics_location"] == "arquivo"

    def test_opcoes_e_destinos(self):
        from ultra_core.letras import destinos_letra

        assert OpcoesLetra().destinos.lrc_embutida is True
        assert OpcoesLetra().destinos.ttml_arquivo is False
        legado = OpcoesLetra(lyrics_ttml=True)
        assert (legado.lyrics_format, legado.lyrics_location) == ("ambos", "ambos")
        matriz = destinos_letra("ttml", "arquivo")
        assert matriz.ttml_arquivo and not matriz.lrc_embutida and not matriz.ttml_embutida
        with pytest.raises(ValueError):
            OpcoesLetra(lyrics_format="xml")

    def _engine_matriz(self, tmp_path, formato, local):
        from ultra_core.letras.engine import LyricsEngine

        return LyricsEngine(
            session=MagicMock(),
            settings=OpcoesLetra(
                lyrics_format=formato, lyrics_location=local, lyrics_separate_translation=True
            ),
        )

    @pytest.mark.parametrize(
        ("formato", "local", "esperado"),
        [
            ("lrc", "embutida", {"LYRICS", "LYRICS-PT"}),
            ("lrc", "arquivo", {"arquivo.lrc"}),
            ("lrc", "ambos", {"LYRICS", "LYRICS-PT", "arquivo.lrc"}),
            ("ttml", "embutida", {"LYRICS_TTML"}),
            ("ttml", "arquivo", {"arquivo.ttml"}),
            ("ttml", "ambos", {"LYRICS_TTML", "arquivo.ttml"}),
            ("ambos", "embutida", {"LYRICS", "LYRICS-PT", "LYRICS_TTML"}),
            ("ambos", "arquivo", {"arquivo.lrc", "arquivo.ttml"}),
            (
                "ambos",
                "ambos",
                {"LYRICS", "LYRICS-PT", "LYRICS_TTML", "arquivo.lrc", "arquivo.ttml"},
            ),
        ],
    )
    def test_matriz_entrega(self, tmp_path, formato, local, esperado):
        from ultra_core.letras import destinos_letra
        from ultra_core.tags.escrita import ler_tags

        arquivo = flac_minimo(tmp_path / "arquivo.flac")
        engine = self._engine_matriz(tmp_path, formato, local)
        candidata = LyricsCandidate(
            PRINCIPAL,
            "Qobuz",
            True,
            language="en+pt",
            bilingual=True,
            translation_kind="humana",
            estruturada=estruturada(),
        )
        result = {
            "success": False,
            "embedded": False,
            "saved_external": False,
            "saved_ttml": False,
            "embedded_lrc": False,
            "embedded_ttml": False,
            "translation_field": None,
        }
        assert engine._deliver(
            arquivo,
            candidata,
            result,
            destinos=destinos_letra(formato, local, lyrics_separate_translation=True),
        )
        tags = ler_tags(arquivo)
        presentes = {chave for chave in ("LYRICS", "LYRICS-PT", "LYRICS_TTML") if chave in tags}
        presentes |= {nome for nome in ("arquivo.lrc", "arquivo.ttml") if (tmp_path / nome).exists()}
        assert presentes == esperado
        if "LYRICS_TTML" in esperado:
            assert 'xml:lang="pt-BR"' in tags["LYRICS_TTML"][0]
            assert result["embedded_ttml"] is True
        if "LYRICS" in esperado:
            assert tags["LYRICS"] == [ORIGINAL]  # separadas opt-in, sem duplicar
            assert tags["LYRICS-PT"] == [TRADUCAO]
        if "arquivo.lrc" in esperado:
            assert PRINCIPAL in (tmp_path / "arquivo.lrc").read_text(encoding="utf-8")  # sidecar juntas

    def test_ttml_embutido_nao_apaga_principal_existente(self, tmp_path):
        from ultra_core.letras import destinos_letra
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        arquivo = flac_minimo(tmp_path / "arquivo.flac")
        gravar_tags(arquivo, {"LYRICS": PRINCIPAL, "LYRICS-PT": TRADUCAO})
        engine = self._engine_matriz(tmp_path, "ttml", "embutida")
        candidata = LyricsCandidate(
            PRINCIPAL, "Qobuz", True, language="en+pt", bilingual=True, estruturada=estruturada()
        )
        result = {"success": False, "embedded": False, "saved_external": False, "saved_ttml": False}
        assert engine._deliver(arquivo, candidata, result, destinos=destinos_letra("ttml", "embutida"))
        tags = ler_tags(arquivo)
        assert tags["LYRICS"] == [PRINCIPAL]
        assert tags["LYRICS-PT"] == [TRADUCAO]
        assert "LYRICS_TTML" in tags

    def test_retroativo_matriz_e_idempotente(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {
                "LYRICS": PRINCIPAL,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
            },
        )
        resultado = aplicar_derivados_letra(
            arquivo, formato="ambos", local="ambos", forcar=True, lyrics_separate_translation=True
        )
        assert resultado.campo_acrescentado is True
        assert resultado.ttml_embutido_acrescentado is True
        assert resultado.ttml_acrescentado is True
        assert resultado.lrc_acrescentado is True
        tags = ler_tags(arquivo)
        assert tags["LYRICS"] == [ORIGINAL]
        assert tags["LYRICS-PT"] == [TRADUCAO]
        assert PRINCIPAL in (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
        assert 'xml:lang="pt-BR"' in tags["LYRICS_TTML"][0]
        assert "TTML embutido, TTML arquivo" in tags["COMMENT"][0]
        assert (tmp_path / "faixa.lrc").exists() and (tmp_path / "faixa.ttml").exists()
        de_novo = aplicar_derivados_letra(
            arquivo, formato="ambos", local="ambos", forcar=True, lyrics_separate_translation=True
        )
        assert de_novo.alterou is False

    def test_retroativo_ttml_embutido_gera_principal_lrc(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {
                "LYRICS_TTML": renderizar_ttml(estruturada()),
                "LYRICS_LANG": "en+pt",
                "LYRICS_SOURCE": "Qobuz",
            },
        )
        resultado = aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True
        )
        assert resultado.principal_acrescentada is True
        assert resultado.campo_acrescentado is True
        tags = ler_tags(arquivo)
        assert tags["LYRICS"] == [ORIGINAL]
        assert tags["LYRICS-PT"] == [TRADUCAO]


class TestDevinFormato:
    def test_legado_explicito_manda_sobre_padrao(self, tmp_path):
        from ultra_core.letras.engine import LyricsEngine

        arquivo = flac_minimo(tmp_path / "faixa.flac")
        engine = LyricsEngine(session=MagicMock(), settings=OpcoesLetra())
        engine._inject_metadata = MagicMock(return_value=True)
        engine._save_lrc_file = MagicMock(return_value=True)
        for provider in engine.PROVIDERS:
            setattr(engine, provider, MagicMock(return_value=None))
        engine._provider_lrclib = MagicMock(
            return_value=LyricsCandidate(ORIGINAL, "LRCLIB", True, language="en")
        )
        resultado = engine.fetch_and_inject(
            arquivo, "Art", "Tit", "Alb", embed_lyrics=False, save_lrc=True, quiet=True
        )
        assert resultado["saved_external"] is True
        assert resultado["embedded"] is False
        engine._inject_metadata.assert_not_called()

    def test_migracao_chaves_antigas_so_arquivo(self, tmp_path):
        from ultra_core.configuracao import ler_config, ler_valores

        caminho = tmp_path / "config.ini"
        caminho.write_text(
            "[teste]\nfetch_lyrics = true\nembed_lyrics = false\nno_lrc_files = false\n",
            encoding="utf-8",
        )
        valores = ler_valores(ler_config(str(caminho)), "teste")
        assert valores["lyrics"] is False
        assert valores["save_lrc"] is True
        assert valores["lyrics_location"] == "arquivo"

    def test_ttml_so_nao_rotula_lrc_antiga(self, tmp_path):
        from ultra_core.letras import destinos_letra
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {"LYRICS": PRINCIPAL, "LYRICS_LANG": "en+pt", "LYRICS_SOURCE": "Qobuz"},
        )
        engine = TestFormatoLocal()._engine_matriz(tmp_path, "ttml", "embutida")
        espanhola = letra_de_lrcs(
            ORIGINAL,
            "[00:01.000]Hola mundo\n[00:03.000]Otra vez",
            idioma_original="en",
            idioma_traducao="es",
            tipo_traducao="humana",
        )
        candidata = LyricsCandidate(
            ORIGINAL, "Outra", True, language="en+es", bilingual=True, estruturada=espanhola
        )
        result = {"success": False, "embedded": False, "saved_external": False, "saved_ttml": False}
        assert engine._deliver(arquivo, candidata, result, destinos=destinos_letra("ttml", "embutida"))
        tags = ler_tags(arquivo)
        assert tags["LYRICS_LANG"] == ["en+pt"]
        assert tags["LYRICS_SOURCE"] == ["Qobuz"]
        # Retroativo do campo usa o idioma da LRC, não o do TTML novo.
        resultado = aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", forcar=True, lyrics_separate_translation=True
        )
        assert resultado.campo_traducao == "LYRICS-PT"
        assert ler_tags(arquivo)["LYRICS"] == [ORIGINAL]

    def test_retroativo_sidecar_reaproveita_ttml_embutido(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags

        arquivo = flac_minimo(tmp_path / "faixa.flac")
        com_spans = LetraEstruturada(
            linhas=(
                LinhaLetra(
                    texto="Hello world",
                    inicio_ms=1000,
                    palavras=(PalavraLetra(texto="Hello", inicio_ms=1000, fim_ms=1500),),
                ),
            ),
            idioma_original="en",
        )
        xml = renderizar_ttml(com_spans)
        gravar_tags(
            arquivo,
            {"LYRICS": ORIGINAL, "LYRICS_TTML": xml, "LYRICS_LANG": "en"},
            opcoes=OpcoesTags(lyrics_word_sync=True),
        )
        # Padrão false: sidecar reaproveitado sai por linha, sem spans.
        resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo")
        assert resultado.ttml_acrescentado is True
        conteudo = (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
        assert 'timing="Line"' in conteudo
        assert "00:00:01.500" not in conteudo
        # Explícito true reaproveita o embutido como está.
        (tmp_path / "faixa.ttml").unlink()
        resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo", lyrics_word_sync=True)
        assert resultado.ttml_acrescentado is True
        assert (tmp_path / "faixa.ttml").read_text(encoding="utf-8").strip() == xml.strip()

    def test_retroativo_unica_traducao_ttml_e_sem_sync(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(arquivo, {"LYRICS_TTML": renderizar_ttml(estruturada())})
        resultado = aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True
        )
        assert resultado.campo_traducao == "LYRICS-PT"
        assert ler_tags(arquivo)["LYRICS"] == [ORIGINAL]

        plana = flac_minimo(tmp_path / "plana.flac")
        sem_tempo = LetraEstruturada(linhas=(LinhaLetra(texto="one"),), idioma_original="en")
        from mutagen.flac import FLAC

        audio = FLAC(plana)
        audio["LYRICS_TTML"] = renderizar_ttml(sem_tempo)  # existente de outro programa
        audio.save()
        resultado = aplicar_derivados_letra(plana, formato="lrc", local="ambos")
        assert resultado.principal_acrescentada is False
        assert resultado.lrc is None
        assert "sem fonte sincronizada" in resultado.motivo
        assert "LYRICS" not in ler_tags(plana)

    def test_retroativo_lrc_intercala_campo_separado(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags

        arquivo = mp3_minimo(tmp_path / "faixa.mp3")
        gravar_tags(
            arquivo,
            {"LYRICS": ORIGINAL, "LYRICS-PT": TRADUCAO, "LYRICS_LANG": "en"},
        )
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo")
        assert resultado.lrc_acrescentado is True
        conteudo = (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
        assert "[00:01.000]Hello world" in conteudo
        assert "[00:01.000]Olá mundo" in conteudo


class TestDevinFormato2:
    def test_save_ttml_isolado_nao_vira_legado(self, tmp_path):
        from ultra_core.letras.engine import LyricsEngine
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(arquivo, {"LYRICS": PRINCIPAL})
        engine = LyricsEngine(
            session=MagicMock(),
            settings=OpcoesLetra(lyrics_format="ttml", lyrics_location="embutida"),
        )
        for provider in engine.PROVIDERS:
            setattr(engine, provider, MagicMock(return_value=None))
        engine._provider_lrclib = MagicMock(
            return_value=LyricsCandidate(
                PRINCIPAL, "LRCLIB", True, language="en+pt", bilingual=True, estruturada=estruturada()
            )
        )
        resultado = engine.fetch_and_inject(arquivo, "Art", "Tit", "Alb", save_ttml=False, quiet=True)
        assert resultado["embedded_ttml"] is True
        assert resultado["saved_external"] is False
        tags = ler_tags(arquivo)
        assert tags["LYRICS"] == [PRINCIPAL]
        assert "LYRICS_TTML" in tags
        assert not (tmp_path / "faixa.lrc").exists()

    def test_ttml_embutido_invalido_nao_bloqueia_sidecar(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags, ler_tags

        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(arquivo, {"LYRICS": ORIGINAL, "LYRICS_LANG": "en"})
        from mutagen.flac import FLAC

        audio = FLAC(arquivo)
        audio["LYRICS_TTML"] = "<tt><body><div><p>truncado"  # inválido de outro programa
        audio.save()
        resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo")
        assert resultado.ttml_acrescentado is True
        assert (tmp_path / "faixa.ttml").exists()
        assert ler_tags(arquivo)["LYRICS_TTML"] == ["<tt><body><div><p>truncado"]

    def test_export_lrc_word_tags_so_com_escolha_explicita(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags

        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {
                "LYRICS": "[00:01.000]<00:01.000>Hello <00:01.300>world",
                "LYRICS-PT": "[00:01.000]Olá mundo",
                "LYRICS_LANG": "en",
            },
            opcoes=OpcoesTags(lyrics_word_sync=True),
        )
        # Padrão Neutron (linha por linha): word tags saem na exportação.
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo")
        assert resultado.lrc_acrescentado is True
        conteudo = (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
        assert "<00:01.300>" not in conteudo
        assert "[00:01.000]Hello world" in conteudo
        assert "[00:01.000]Olá mundo" in conteudo
        # Escolha explícita preserva as word tags.
        (tmp_path / "faixa.lrc").unlink()
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo", lyrics_word_sync=True)
        assert resultado.lrc_acrescentado is True
        conteudo = (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
        assert "<00:01.300>world" in conteudo
        assert "[00:01.000]Olá mundo" in conteudo


class TestDevinFormato3:
    def test_export_lrc_ocorrencias(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags

        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {
                "LYRICS": "[00:01.000][00:04.000]Hello\n[00:02.000]World",
                "LYRICS-PT": "[00:01.000]Olá\n[00:02.000]Mundo\n[00:04.000]Olá",
                "LYRICS_LANG": "en",
            },
        )
        assert aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo").lrc_acrescentado
        linhas = (tmp_path / "faixa.lrc").read_text(encoding="utf-8").splitlines()
        assert "[00:01.000]Olá" in linhas and "[00:04.000]Olá" in linhas
        assert linhas.index("[00:02.000]World") < linhas.index("[00:02.000]Mundo")

    def test_export_lrc_fonte_ttml_offset(self, tmp_path):
        from ultra_core.tags.escrita import gravar_tags

        arquivo = flac_minimo(tmp_path / "faixa.flac")
        estruturada_ttml = LetraEstruturada(
            linhas=(LinhaLetra(texto="Hello", inicio_ms=1500, traducao="Olá"),),
            idioma_original="en",
            idioma_traducao="pt",
            tipo_traducao="humana",
        )
        gravar_tags(
            arquivo,
            {
                "LYRICS": "[offset:+500]\n[00:01.000]Hello",
                "LYRICS-PT": "[00:01.500]Olá",
                "LYRICS_TTML": renderizar_ttml(estruturada_ttml),
                "LYRICS_LANG": "en",
            },
        )
        assert aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo").lrc_acrescentado
        conteudo = (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
        assert "[00:01.500]Hello" in conteudo
        assert "[00:01.500]Olá" in conteudo

    def test_export_lrc_word_span_parcial_preserva_texto_fora_dos_spans(self, tmp_path):
        # Span parcial: texto antes/depois do span temporizado fica na
        # posição original no LRC exportado com word-sync; reconstrução
        # incompleta (palavras sem o verso inteiro) cai no verso
        # inteiro no tempo da linha, sem omitir trecho.
        from ultra_core.letras.ttml import texto_principal_lrc
        from ultra_core.tags.escrita import gravar_tags

        ttml_parcial = (
            '<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="en"><body><div>'
            '<p begin="1.000" end="3.000">Hello '
            '<span begin="1.400" end="2.000">world</span>!</p>'
            "</div></body></tt>"
        )
        assert bl.to_word_lrc(bl.parse_ttml(ttml_parcial)) == "[00:01.000]Hello <00:01.400>world!"
        # Espaço dentro da borda do span (final do primeiro ou
        # inicial do segundo) separa os fragmentos igual ao espaço
        # fora deles: sem isso a reconstrução divergia do verso e a
        # exportação perdia a sincronia por palavra.
        for corpo in (
            '<span begin="1.000" end="1.300">Hello </span><span begin="1.300" end="2.000">world</span>',
            '<span begin="1.000" end="1.300">Hello</span><span begin="1.300" end="2.000"> world</span>',
        ):
            ttml_borda = (
                '<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="en"><body><div>'
                f'<p begin="1.000" end="2.000">{corpo}</p>'
                "</div></body></tt>"
            )
            assert bl.to_word_lrc(bl.parse_ttml(ttml_borda)) == "[00:01.000]<00:01.000>Hello <00:01.300>world"
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {"LYRICS_TTML": ttml_parcial, "LYRICS_LANG": "en"},
            opcoes=OpcoesTags(lyrics_word_sync=True),
        )
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo", lyrics_word_sync=True)
        assert resultado.lrc_acrescentado is True
        conteudo = (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
        assert "[00:01.000]Hello <00:01.400>world!" in conteudo
        incompleta = LetraEstruturada(
            linhas=(
                LinhaLetra(
                    texto="Hello world!",
                    inicio_ms=1000,
                    palavras=(PalavraLetra(texto="world", inicio_ms=1400),),
                ),
            ),
            idioma_original="en",
        )
        assert texto_principal_lrc(incompleta, com_palavras=True) == "[00:01.000]Hello world!"
