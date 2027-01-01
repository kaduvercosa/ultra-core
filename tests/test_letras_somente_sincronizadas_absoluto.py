"""Regra absoluta: só letra sincronizada, word-by-word só explícito.

Cobre os caminhos do núcleo que download/fila/retry/Atalho/delegado
usam (motor de letras), ``lyrics``/``tags``/``--force``/existente/
sidecar/``UNSYNCEDLYRICS``, fontes planas (LRCLIB, TTML sem tempos,
nativa sem sincronia, Google sobre plana), matching LrcRed com
identidade forte e ``lyrics_word_sync=false`` por padrão em toda
ausência (config/completar/objetos), com ``true`` explícito preservado.
"""

from __future__ import annotations

import struct
from types import SimpleNamespace
from unittest.mock import MagicMock

import mutagen.id3 as id3
import pytest
from mutagen.flac import FLAC
from mutagen.mp4 import MP4, MP4FreeForm

from ultra_core.configuracao import completar, ler_config, ler_valores, obter
from ultra_core.letras import binilyrics
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine, LyricsQuery
from ultra_core.letras.provedores import OpcoesLetra
from ultra_core.letras.provedores_extra import ExtraLyricsProviders
from ultra_core.letras.traducao_automatica import traduzir_lrc_automatico
from ultra_core.letras.ttml import (
    LetraEstruturada,
    LinhaLetra,
    PalavraLetra,
    aplicar_derivados_letra,
    renderizar_ttml,
)
from ultra_core.tags import LetraEmbutida, OpcoesTags, SessaoArquivo, gravar_tags, ler_tags

pytestmark = pytest.mark.unit

SINCRONIZADA = "[00:01.000]Hello world\n[00:03.000]Again"
PLANA = "Hello world\nAgain"
WORD_LRC = "[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:03.000]Again"
TRADUCAO = "[00:01.000]Olá mundo\n[00:03.000]De novo"


def _box(tipo, payload):
    return struct.pack(">I", 8 + len(payload)) + tipo + payload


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


def m4a_minimo(caminho):
    caminho.write_bytes(_box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42") + _box(b"moov", b""))
    return str(caminho)


CRIADORES = {"flac": flac_minimo, "mp3": mp3_minimo, "m4a": m4a_minimo}


def gravar_existente(arquivo, formato, tags):
    """Existente de outro programa, direto no mutagen (tags recusa plana)."""
    if formato == "flac":
        audio = FLAC(arquivo)
        for chave, valor in tags.items():
            audio[chave] = valor
        audio.save()
    elif formato == "mp3":
        audio = id3.ID3(arquivo)
        for chave, valor in tags.items():
            if chave == "LYRICS":
                audio.add(id3.USLT(encoding=3, lang="eng", desc="OutraFonte", text=valor))
            elif chave == "UNSYNCEDLYRICS":
                audio.add(id3.USLT(encoding=3, lang="eng", desc="UNSYNCEDLYRICS", text=valor))
            else:
                audio.add(id3.TXXX(encoding=3, desc=chave, text=valor))
        audio.save(arquivo)
    else:
        audio = MP4(arquivo)
        if audio.tags is None:
            audio.add_tags()
        for chave, valor in tags.items():
            if chave == "LYRICS":
                audio["©lyr"] = [valor]
            else:
                audio[f"----:com.apple.iTunes:{chave}"] = [MP4FreeForm(valor.encode("utf-8"))]
        audio.save()


def estruturada_word():
    return LetraEstruturada(
        linhas=(
            LinhaLetra(
                texto="Hello world",
                inicio_ms=1000,
                fim_ms=2000,
                traducao="Olá mundo",
                palavras=(
                    PalavraLetra(texto="Hello", inicio_ms=1000, fim_ms=1300, espaco_apos=True),
                    PalavraLetra(texto="world", inicio_ms=1300, fim_ms=2000),
                ),
            ),
            LinhaLetra(texto="Again", inicio_ms=3000, traducao="De novo"),
        ),
        idioma_original="en",
        idioma_traducao="pt",
        tipo_traducao="humana",
    )


def ttml_word():
    return renderizar_ttml(estruturada_word(), fonte="Teste")


def ttml_plano():
    return renderizar_ttml(LetraEstruturada(linhas=(LinhaLetra(texto="Hello world"),), idioma_original="en"))


# ------------------------------------------------- word-sync: padrão false
def test_word_sync_false_em_toda_ausencia_e_true_explicito_preservado(tmp_path):
    caminho = tmp_path / "config.ini"
    caminho.write_text("[qobuz]\n", encoding="utf-8")
    assert ler_valores(ler_config(str(caminho)), "qobuz")["lyrics_word_sync"] is False
    assert obter(str(caminho), "qobuz", "lyrics_word_sync") == "false"
    completar(str(caminho), "qobuz")  # config exemplo/completar nasce false
    assert "lyrics_word_sync = false" in caminho.read_text(encoding="utf-8")
    caminho.write_text("[qobuz]\nlyrics_word_sync = true\n", encoding="utf-8")
    completar(str(caminho), "qobuz")
    assert "lyrics_word_sync = true" in caminho.read_text(encoding="utf-8")
    assert ler_valores(ler_config(str(caminho)), "qobuz")["lyrics_word_sync"] is True

    assert OpcoesLetra().lyrics_word_sync is False
    assert OpcoesLetra(lyrics_word_sync=True).lyrics_word_sync is True
    assert OpcoesTags().lyrics_word_sync is False
    assert OpcoesTags(lyrics_word_sync=True).lyrics_word_sync is True
    assert LetraEmbutida(texto=SINCRONIZADA).lyrics_word_sync is False
    assert LetraEmbutida(texto=SINCRONIZADA, lyrics_word_sync=True).lyrics_word_sync is True
    # Settings antigo sem o atributo e sem settings: padrão desligado.
    assert LyricsEngine._word_sync_ligado(None) is False
    antigo = SimpleNamespace(lyrics_providers=(), lyrics_translation_lang="pt")
    assert LyricsEngine(session=MagicMock(), settings=antigo)._word_sync_ligado() is False
    extra = ExtraLyricsProviders(MagicMock(), antigo, LyricsCandidate, lambda a, b: a)
    assert extra._word_sync is False


# ------------------------------------------------------------------- tags
@pytest.mark.parametrize("formato", ["flac", "mp3", "m4a"])
def test_tags_recusam_plana_ttml_plano_campo_plano_e_unsynced(formato, tmp_path):
    arquivo = CRIADORES[formato](tmp_path / f"faixa.{formato}")
    gravar_existente(
        arquivo,
        formato,
        {"LYRICS": SINCRONIZADA, "LYRICS-PT": TRADUCAO, "UNSYNCEDLYRICS": PLANA},
    )
    gravar_tags(
        arquivo,
        {
            "LYRICS": PLANA,
            "LYRICS-PT": "Olá mundo\nDe novo",
            "LYRICS_TTML": ttml_plano(),
            "UNSYNCEDLYRICS": "outra plana",
            "TITLE": "Título",
        },
    )
    lidas = ler_tags(arquivo)
    assert lidas["TITLE"] == ["Título"]  # o resto grava normalmente
    assert lidas["LYRICS"] == [SINCRONIZADA]  # filtrar não apaga existente
    assert lidas["LYRICS-PT"] == [TRADUCAO]
    assert lidas["UNSYNCEDLYRICS"] == [PLANA]  # sem principal nova, fica
    assert "LYRICS_TTML" not in lidas


@pytest.mark.parametrize("formato", ["flac", "mp3", "m4a"])
def test_tags_principal_sincronizada_aposenta_unsynced(formato, tmp_path):
    arquivo = CRIADORES[formato](tmp_path / f"faixa.{formato}")
    gravar_existente(arquivo, formato, {"LYRICS": PLANA, "UNSYNCEDLYRICS": PLANA})
    gravar_tags(arquivo, {"LYRICS": SINCRONIZADA, "UNSYNCEDLYRICS": "nova plana"})
    lidas = ler_tags(arquivo)
    assert lidas["LYRICS"] == [SINCRONIZADA]
    assert "UNSYNCEDLYRICS" not in lidas


@pytest.mark.parametrize("formato", ["flac", "mp3", "m4a"])
def test_tags_word_padrao_linha_e_true_preserva(formato, tmp_path):
    arquivo = CRIADORES[formato](tmp_path / f"faixa.{formato}")
    gravar_tags(
        arquivo,
        {
            "LYRICS": WORD_LRC,
            "LYRICS-PT": "[00:01.000]<00:01.000>Olá <00:01.300>mundo",
            "LYRICS_TTML": ttml_word(),
        },
    )
    lidas = ler_tags(arquivo)
    assert lidas["LYRICS"] == [SINCRONIZADA]
    assert lidas["LYRICS-PT"] == ["[00:01.000]Olá mundo"]
    assert "00:00:01.300" not in lidas["LYRICS_TTML"][0]
    assert 'timing="Line"' in lidas["LYRICS_TTML"][0]

    arquivo_word = CRIADORES[formato](tmp_path / f"word.{formato}")
    gravar_tags(
        arquivo_word,
        {"LYRICS": WORD_LRC, "LYRICS_TTML": ttml_word()},
        opcoes=OpcoesTags(lyrics_word_sync=True),
    )
    lidas_word = ler_tags(arquivo_word)
    assert lidas_word["LYRICS"] == [WORD_LRC]
    assert "00:00:01.300" in lidas_word["LYRICS_TTML"][0]


@pytest.mark.parametrize("formato", ["flac", "mp3", "m4a"])
def test_sessao_plana_nao_grava_e_sincronizada_aposenta_unsynced(formato, tmp_path):
    arquivo = CRIADORES[formato](tmp_path / f"faixa.{formato}")
    gravar_existente(arquivo, formato, {"LYRICS": SINCRONIZADA, "UNSYNCEDLYRICS": PLANA})
    antes = (tmp_path / f"faixa.{formato}").read_bytes()
    SessaoArquivo(arquivo).gravar(
        letra=LetraEmbutida(
            texto=PLANA, texto_ttml=ttml_plano(), campo_traducao="LYRICS-PT", texto_traducao=PLANA
        )
    )
    assert (tmp_path / f"faixa.{formato}").read_bytes() == antes  # nada novo grava
    # Plana ao lado de tags: grava só as tags, descarta a letra plana.
    SessaoArquivo(arquivo).gravar({"TITLE": "Novo"}, letra=PLANA)
    lidas = ler_tags(arquivo)
    assert lidas["TITLE"] == ["Novo"]
    assert lidas["LYRICS"] == [SINCRONIZADA]
    assert lidas["UNSYNCEDLYRICS"] == [PLANA]
    # Sincronizada sobe e aposenta o UNSYNCEDLYRICS.
    SessaoArquivo(arquivo).gravar(letra=LetraEmbutida(texto=WORD_LRC, fonte="Teste", idioma="en"))
    lidas = ler_tags(arquivo)
    assert lidas["LYRICS"] == [SINCRONIZADA]  # word padrão false: linha
    assert "UNSYNCEDLYRICS" not in lidas


def test_sessao_word_true_preserva_palavra(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    SessaoArquivo(arquivo).gravar(
        letra=LetraEmbutida(texto=WORD_LRC, texto_ttml=ttml_word(), lyrics_word_sync=True)
    )
    lidas = ler_tags(arquivo)
    assert lidas["LYRICS"] == [WORD_LRC]
    assert "00:00:01.300" in lidas["LYRICS_TTML"][0]


# ------------------------------------------------------------------ motor
def _engine(candidata=None, **opcoes):
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(lyrics_providers=("lrclib",), **opcoes),
    )
    engine._provider_lrclib = MagicMock(return_value=candidata)
    return engine


def test_entrega_direta_plana_recusada_nada_grava(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = _engine()
    resultado = {"success": True}
    ok = engine._deliver(
        arquivo,
        LyricsCandidate(text=PLANA, source="Nativa", synchronized=False),
        resultado,
        embed_lyrics=True,
        save_lrc=True,
        save_ttml=True,
    )
    assert ok is False
    assert resultado["success"] is False
    assert "LYRICS" not in ler_tags(arquivo)
    assert not (tmp_path / "faixa.lrc").exists()
    assert not (tmp_path / "faixa.ttml").exists()


def test_motor_word_padrao_linha_traducao_mesmo_timestamp_e_true_preserva(tmp_path):
    for word, esperado_word in ((False, False), (True, True)):
        arquivo = flac_minimo(tmp_path / f"faixa-{word}.flac")
        candidata = LyricsCandidate(
            text=(
                "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
                "[00:01.000]Olá mundo\n[00:03.000]Again\n[00:03.000]De novo"
            ),
            source="LRCLIB",
            synchronized=True,
            language="en+pt",
            bilingual=True,
            estruturada=estruturada_word(),
        )
        engine = _engine(
            candidata,
            lyrics_format="ambos",
            lyrics_location="ambos",
            lyrics_word_sync=word,
            lyrics_separate_translation=True,
        )
        resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
        assert resultado["success"] is True
        lidas = ler_tags(arquivo)
        assert ("<00:01.300>" in lidas["LYRICS"][0]) is esperado_word
        assert "Olá mundo" not in lidas["LYRICS"][0]  # separadas opt-in
        assert lidas["LYRICS-PT"] == [TRADUCAO]
        assert ("00:00:01.300" in lidas["LYRICS_TTML"][0]) is esperado_word
        sidecar_ttml = (tmp_path / f"faixa-{word}.ttml").read_text(encoding="utf-8")
        assert ("00:00:01.300" in sidecar_ttml) is esperado_word
        sidecar_lrc = (tmp_path / f"faixa-{word}.lrc").read_text(encoding="utf-8")
        assert ("<00:01.300>" in sidecar_lrc) is esperado_word
        assert "[00:01.000]Olá mundo" in sidecar_lrc


def test_lrclib_so_plain_recusado_e_nada_grava(tmp_path, monkeypatch):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = _engine()
    engine._provider_lrclib = LyricsEngine._provider_lrclib.__get__(engine)
    resposta = MagicMock(
        status_code=200,
        json=lambda: {"plainLyrics": PLANA, "trackName": "Faixa", "artistName": "Artista"},
    )
    monkeypatch.setattr("ultra_core.letras.engine.request_sync", lambda *a, **k: resposta)
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is False
    assert "LYRICS" not in ler_tags(arquivo)


def test_nativa_sem_sincronia_e_traducao_plana_recusadas():
    engine = _engine()
    sem_tempo = {"original": {"lang": "en", "lines": [{"line": "Hello world"}]}}
    assert engine.extract_qobuz_lyrics(sem_tempo) is None
    com_tempo = {"original": {"lang": "en", "lines": [{"line": "Hello world", "start": 1000, "end": 2000}]}}
    traducao_plana = {"lang": "pt", "lines": [{"line": "Olá mundo"}]}
    extraida = engine.extract_qobuz_lyrics(com_tempo, traducao_plana)
    assert extraida["plain"] is None
    assert extraida["translations"] == []
    assert "Hello world" in extraida["synced"]


def test_google_sobre_plana_nao_chama_rede():
    sessao = MagicMock()
    assert traduzir_lrc_automatico(sessao, PLANA, "pt") is None
    sessao.get.assert_not_called()
    sessao.request.assert_not_called()


def test_existente_plana_nao_completa_upgrade_seguro(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(arquivo, "flac", {"LYRICS": PLANA, "UNSYNCEDLYRICS": PLANA})
    resultado = _engine(None).fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is False
    assert resultado["kept_existing"] is False
    assert ler_tags(arquivo)["LYRICS"] == [PLANA]
    assert ler_tags(arquivo)["UNSYNCEDLYRICS"] == [PLANA]

    candidata = LyricsCandidate(text=SINCRONIZADA, source="LRCLIB", synchronized=True, language="en")
    resultado = _engine(candidata).fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    assert ler_tags(arquivo)["LYRICS"] == [SINCRONIZADA]
    assert "UNSYNCEDLYRICS" not in ler_tags(arquivo)


def test_sidecars_planos_nao_completam_e_sobem_com_sincronizada(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    (tmp_path / "faixa.lrc").write_text(PLANA + "\n", encoding="utf-8")
    (tmp_path / "faixa.ttml").write_text(ttml_plano(), encoding="utf-8")
    resultado = _engine(None, lyrics_format="ambos", lyrics_location="arquivo").fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True
    )
    assert resultado["success"] is False
    assert resultado["kept_existing"] is False
    assert (tmp_path / "faixa.lrc").read_text(encoding="utf-8") == PLANA + "\n"
    assert (tmp_path / "faixa.ttml").read_text(encoding="utf-8") == ttml_plano()

    candidata = LyricsCandidate(
        text=SINCRONIZADA,
        source="LRCLIB",
        synchronized=True,
        language="en+pt",
        bilingual=True,
        estruturada=estruturada_word(),
    )
    resultado = _engine(candidata, lyrics_format="ambos", lyrics_location="arquivo").fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True
    )
    assert resultado["success"] is True
    assert SINCRONIZADA in (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
    assert 'timing="Line"' in (tmp_path / "faixa.ttml").read_text(encoding="utf-8")


def test_campo_plano_sobe_e_campo_sincronizado_preservado(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": SINCRONIZADA,
            "LYRICS-PT": "Olá mundo\nDe novo",
            "LYRICS_LANG": "en+pt",
            "LYRICS_SOURCE": "Qobuz",
        },
    )
    resultado = aplicar_derivados_letra(
        arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True
    )
    assert resultado.campo_atualizado is True
    assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO]
    # Já sincronizado: retroativo não mexe nem rebaixa.
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
    assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO]


# ------------------------------------------------------------- LrcRed forte
class _Resposta:
    def __init__(self, payload=None, text="", status=200):
        self.status_code = status
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload


def _adapter(word=False):
    return ExtraLyricsProviders(
        MagicMock(),
        SimpleNamespace(lyrics_translation_lang="pt", lyrics_word_sync=word),
        LyricsCandidate,
        lambda original, traducao: f"{original}\n{traducao}",
    )


def _ttml_priscilla():
    estruturada = LetraEstruturada(
        linhas=(
            LinhaLetra(
                texto="Hello world",
                inicio_ms=1000,
                fim_ms=2000,
                traducao="Olá mundo",
                palavras=(PalavraLetra(texto="Hello", inicio_ms=1000, fim_ms=1300),),
            ),
            LinhaLetra(texto="Again", inicio_ms=140000, fim_ms=145000, traducao="De novo"),
        ),
        idioma_original="en",
        idioma_traducao="pt",
        tipo_traducao="humana",
    )
    return renderizar_ttml(estruturada)


def _query_priscilla(**kw):
    base = {
        "artist": "Artista",
        "track": "PRISCILLA HIGH",
        "album": "Álbum",
        "duration": 132,  # arquivo 2:12
        "isrc": None,
        "upc": None,
        "video_id": None,
    }
    base.update(kw)
    return LyricsQuery(**base)


def test_lrcred_identidade_forte_vence_duracao_212_vs_228():
    adapter = _adapter()
    busca = {
        "hits": [
            {
                "isrc": "BRABC2600001",
                "title": "PRISCILLA HIGH",
                "artist": "Artista",
                "album": "Álbum",
                "duration": 148,  # LrcRed declara 2:28
            }
        ]
    }
    adapter._get = MagicMock(side_effect=[_Resposta(payload=busca), _Resposta(text=_ttml_priscilla())])
    candidata = adapter.lrc_red(_query_priscilla())
    assert candidata is not None
    assert candidata.source == "LrcRed"
    assert "[02:20.000]Again" in candidata.text  # timestamp além do arquivo aceito
    assert "[00:01.000]Olá mundo" in candidata.text  # tradução no mesmo timestamp
    assert candidata.estruturada.linhas[0].palavras == ()  # word padrão false


@pytest.mark.parametrize("album", ["Outro Álbum", ""])
def test_lrcred_homonimo_sem_album_conferindo_recusa_duracao_divergente(album):
    adapter = _adapter()
    busca = {
        "hits": [
            {
                "isrc": "BRABC2600001",
                "title": "PRISCILLA HIGH",
                "artist": "Artista",
                "album": album,
                "duration": 148,
            }
        ]
    }
    adapter._get = MagicMock(return_value=_Resposta(payload=busca))
    assert adapter.lrc_red(_query_priscilla()) is None
    adapter._get.assert_called_once()  # nem baixa o TTML do homônimo


def test_lrcred_isrc_exato_vence_duracao_e_timestamps():
    adapter = _adapter()
    adapter._get = MagicMock(return_value=_Resposta(text=_ttml_priscilla()))
    candidata = adapter.lrc_red(_query_priscilla(isrc="BRABC2600001"))
    assert candidata is not None
    assert "[02:20.000]Again" in candidata.text


def test_sem_identidade_forte_timestamps_alem_da_duracao_recusam():
    adapter = _adapter()
    query = _query_priscilla()
    fraca = {"track": "PRISCILLA HIGH", "artist": "Artista", "album": "Outro", "duration": 148}
    assert adapter._ttml_candidate(_ttml_priscilla(), "LrcRed", query, identidade=fraca) is None
    assert adapter._lrc_candidate("[02:20.000]Again", "Teste", query, identidade=fraca) is None
    forte = {"track": "PRISCILLA HIGH", "artist": "Artista", "album": "Álbum", "duration": 148}
    assert adapter._lrc_candidate("[02:20.000]Again", "Teste", query, identidade=forte) is not None


def test_identidade_forte_unidade():
    consulta = {"track": "PRISCILLA HIGH", "artist": "Artista", "album": "Álbum", "duration": 132}
    forte = {"track": "PRISCILLA HIGH", "artist": "Artista", "album": "Álbum Deluxe", "duration": 148}
    assert binilyrics.identidade_forte(forte, consulta) is True
    assert binilyrics.identidade_compativel(forte, consulta) is True
    sem_album = {"track": "PRISCILLA HIGH", "artist": "Artista", "album": "", "duration": 148}
    assert binilyrics.identidade_forte(sem_album, consulta) is False
    assert binilyrics.identidade_compativel(sem_album, consulta) is False
    isrc = {"isrc": "BRABC2600001", "duration": 148}
    assert binilyrics.identidade_forte(isrc, {**consulta, "isrc": "BRABC2600001"}) is True


def test_provedores_extra_plana_e_word_padrao():
    adapter = _adapter()
    query = _query_priscilla(duration=200)
    assert adapter._lrc_candidate(PLANA, "Teste", query) is None
    assert adapter._lrc_candidate("[00:01.000]\n[00:03.000]♪ ♪ ♪", "Teste", query) is None
    assert adapter._ttml_candidate(ttml_plano(), "Teste", query) is None
    candidata = adapter._lrc_candidate(WORD_LRC, "Teste", query)
    assert candidata.text == SINCRONIZADA
    assert candidata.estruturada.linhas[0].palavras == ()
    candidata_word = _adapter(word=True)._lrc_candidate(WORD_LRC, "Teste", query)
    assert candidata_word.text == WORD_LRC
    assert candidata_word.estruturada.linhas[0].palavras


def test_binilyrics_plain_nunca_selecionada_nem_com_isrc():
    plain = {
        "lyricsUrl": "https://exemplo.invalid/plain.ttml",
        "isrc": "BRABC2600001",
        "track_name": "PRISCILLA HIGH",
        "artist_name": "Artista",
        "album_name": "Álbum",
        "duration": 132,
        "timing_type": "plain",
    }
    line = {**plain, "lyricsUrl": "https://exemplo.invalid/line.ttml", "timing_type": "line"}
    assert binilyrics.select_candidate([plain], isrc="BRABC2600001", title="PRISCILLA HIGH") is None
    assert binilyrics.select_candidate([plain, line], isrc="BRABC2600001", title="PRISCILLA HIGH") is line


def test_retroativo_ttml_campo_e_sidecar_planos_ou_word_sobem_por_destino(tmp_path):
    from ultra_core.letras.ttml import (
        derivar_de_principal,
        gravar_sidecar_ttml,
        ttml_sem_sincronizacao_palavra,
        ttml_sincronizado_valido,
    )

    assert ttml_sem_sincronizacao_palavra("") is None
    assert ttml_sem_sincronizacao_palavra("<tt>quebrado") is None
    assert ttml_sem_sincronizacao_palavra(ttml_plano()) is None
    convertido = ttml_sem_sincronizacao_palavra(ttml_word())
    assert convertido is not None and ttml_sincronizado_valido(convertido)
    assert "00:00:01.300" not in convertido
    assert "ultra-core:fonte=Teste" in convertido  # fonte preservada

    # Sidecar TTML: padrão linha, explícito true mantém palavra.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    assert gravar_sidecar_ttml(arquivo, estruturada_word(), fonte="Teste") is True
    assert "00:00:01.300" not in (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
    assert (
        gravar_sidecar_ttml(
            arquivo, estruturada_word(), fonte="Teste", substituir=True, lyrics_word_sync=True
        )
        is True
    )
    assert "00:00:01.300" in (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
    # Retroativo no destino arquivo converte o sidecar word p/ linha.
    gravar_existente(arquivo, "flac", {"LYRICS": SINCRONIZADA, "LYRICS_LANG": "en"})
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo")
    assert resultado.ttml_atualizado is True
    assert "00:00:01.300" not in (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
    # Sidecar plano sobe p/ sincronizado no destino pedido.
    (tmp_path / "faixa.ttml").write_text(ttml_plano(), encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo")
    assert resultado.ttml_atualizado is True
    assert ttml_sincronizado_valido((tmp_path / "faixa.ttml").read_text(encoding="utf-8"))

    # TTML embutido plano sobe; word embutido vira linha no padrão.
    embutido = flac_minimo(tmp_path / "embutido.flac")
    gravar_existente(
        embutido,
        "flac",
        {"LYRICS": SINCRONIZADA, "LYRICS_TTML": ttml_plano(), "LYRICS_LANG": "en"},
    )
    resultado = aplicar_derivados_letra(embutido, formato="ttml", local="embutida")
    assert resultado.ttml_embutido_atualizado is True
    assert ttml_sincronizado_valido(ler_tags(embutido)["LYRICS_TTML"][0])
    gravar_tags(embutido, {"LYRICS_TTML": ttml_word()}, opcoes=OpcoesTags(lyrics_word_sync=True))
    resultado = aplicar_derivados_letra(embutido, formato="ttml", local="embutida")
    assert resultado.ttml_embutido_atualizado is True
    assert "00:00:01.300" not in ler_tags(embutido)["LYRICS_TTML"][0]

    # Campo por palavra vira linha; principal intercalada + campo
    # plano concordando sobe o campo p/ sincronizado.
    campo = flac_minimo(tmp_path / "campo.flac")
    gravar_existente(
        campo,
        "flac",
        {
            "LYRICS": SINCRONIZADA,
            "LYRICS-PT": "[00:01.000]<00:01.000>Olá <00:01.300>mundo\n[00:03.000]De novo",
            "LYRICS_LANG": "en+pt",
        },
    )
    resultado = aplicar_derivados_letra(
        campo, formato="lrc", local="embutida", lyrics_separate_translation=True
    )
    assert resultado.campo_atualizado is True
    assert ler_tags(campo)["LYRICS-PT"] == [TRADUCAO]

    intercalada = "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again\n[00:03.000]De novo"
    derivada = derivar_de_principal(
        intercalada, idioma="en+pt", traducao="Olá mundo\nDe novo", idioma_traducao="pt"
    )
    assert derivada is not None and derivada.bilingue
    assert derivada.texto_traducao() == TRADUCAO


def test_ttml_multilingue_linha_preservado_e_word_sem_apagar_traducoes(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra, ttml_sem_sincronizacao_palavra

    cabeca = (
        '<head><metadata><iTunesMetadata xmlns="http://music.apple.com/lyric-ttml-internal">'
        "<translations>"
        '<translation type="subtitle" xml:lang="pt"><text for="L1">Olá mundo</text></translation>'
        '<translation type="subtitle" xml:lang="es"><text for="L1">Hola mundo</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
    )
    linha = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" '
        'itunes:timing="Line" xml:lang="en">'
        + cabeca
        + '<body><div><p begin="1.000" end="2.000" itunes:key="L1">Hello world</p></div></body></tt>'
    )
    # Sem palavra: byte a byte, traduções intactas.
    assert ttml_sem_sincronizacao_palavra(linha) == linha
    palavra = linha.replace('timing="Line"', 'timing="Word"').replace(
        "Hello world",
        '<span begin="1.000" end="1.300">Hello </span><span begin="1.300" end="2.000">world</span>',
    )
    convertido = ttml_sem_sincronizacao_palavra(palavra)
    assert convertido is not None
    assert "Olá mundo" in convertido and "Hola mundo" in convertido
    assert "<span" not in convertido and "Hello world" in convertido
    assert 'timing="Line"' in convertido
    # Retroativo sidecar multilíngue por linha não reescreve.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(arquivo, "flac", {"LYRICS": SINCRONIZADA, "LYRICS_LANG": "en"})
    (tmp_path / "faixa.ttml").write_text(linha, encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo")
    assert resultado.ttml_atualizado is False
    assert (tmp_path / "faixa.ttml").read_text(encoding="utf-8") == linha


def test_existente_lrcred_alem_da_duracao_nao_rebaixa_na_proxima(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    bilingue = "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[02:20.000]Again\n[02:20.000]De novo"
    gravar_tags(
        arquivo,
        {
            "LYRICS": bilingue,
            "LYRICS_SOURCE": "LrcRed",
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
        },
    )
    monolingue = LyricsCandidate(text=SINCRONIZADA, source="LRCLIB", synchronized=True, language="en")
    resultado = _engine(monolingue).fetch_and_inject(
        arquivo, "Artista", "PRISCILLA HIGH", "Álbum", quiet=True, duration=132
    )
    # Mantida: nunca rebaixada p/ monolíngue e campo separado não
    # nasce por padrão (sem opt-in, nada novo a gravar).
    assert resultado["kept_existing"] is True
    assert resultado["bilingual"] is True
    assert "LYRICS-PT" not in ler_tags(arquivo)
    assert ler_tags(arquivo)["LYRICS"] == [bilingue]


def test_lrcred_album_correto_vence_album_errado_com_duracao_exata():
    adapter = _adapter()
    busca = {
        "hits": [
            {
                "isrc": "BRABC2600002",
                "title": "PRISCILLA HIGH",
                "artist": "Artista",
                "album": "Outro Álbum",
                "duration": 132,
            },
            {
                "isrc": "BRABC2600001",
                "title": "PRISCILLA HIGH",
                "artist": "Artista",
                "album": "Álbum",
                "duration": 148,
            },
        ]
    }
    adapter._get = MagicMock(side_effect=[_Resposta(payload=busca), _Resposta(text=_ttml_priscilla())])
    candidata = adapter.lrc_red(_query_priscilla())
    assert candidata is not None
    assert "[02:20.000]Again" in candidata.text


def test_completar_false_herdado_de_default(tmp_path):
    caminho = tmp_path / "config.ini"
    caminho.write_text(
        "[DEFAULT]\nonly_synced_lyrics = false\n\n[qobuz]\nmax_workers = 3\n",
        encoding="utf-8",
    )
    acrescentadas = completar(str(caminho), "qobuz")
    assert "only_synced_lyrics" in acrescentadas
    texto = caminho.read_text(encoding="utf-8")
    assert "[qobuz]" in texto and "only_synced_lyrics = true" in texto.split("[qobuz]", 1)[1]
    assert ler_valores(ler_config(str(caminho)), "qobuz")["only_synced_lyrics"] is True
    assert ler_valores(ler_config(str(caminho)), "qobuz")["lyrics_word_sync"] is False


def test_export_ttml_multivalor_exporta_o_sincronizado(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(
        arquivo,
        "flac",
        {"LYRICS": SINCRONIZADA, "LYRICS_LANG": "en", "LYRICS_TTML": [ttml_plano(), ttml_word()]},
    )
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo")
    assert resultado.ttml_acrescentado is True
    conteudo = (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
    assert 'timing="Line"' in conteudo
    assert "Hello world" in conteudo
    # No destino embutida, fica só o sincronizado (plano sai).
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="embutida")
    assert resultado.ttml_embutido_atualizado is True
    valores = ler_tags(arquivo)["LYRICS_TTML"]
    assert len(valores) == 1 and 'timing="Line"' in valores[0]


def test_ttml_inline_br_e_ns0_na_conversao_para_linha(tmp_path):
    from ultra_core.letras import binilyrics
    from ultra_core.letras.ttml import letra_de_ttml, ttml_sem_sincronizacao_palavra

    inline = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" '
        'xmlns:ttm="http://www.w3.org/ns/ttml#metadata" '
        'itunes:timing="Word" xml:lang="en"><body><div>'
        '<p begin="1.000" end="2.000" itunes:key="L1">'
        '<span begin="1.000" end="1.300">Hello </span><br/>'
        '<span begin="1.300" end="2.000">world</span>'
        '<span ttm:role="x-translation" xml:lang="pt">Olá mundo</span>'
        '<span ttm:role="x-roman">helo wârld</span>'
        "</p></div></body></tt>"
    )
    convertido = ttml_sem_sincronizacao_palavra(inline)
    assert convertido is not None
    assert "<br" in convertido
    doc = binilyrics.parse_ttml(convertido)
    assert doc.lines[0].text.replace("\n", " ").split() == ["Hello", "world"]
    assert "Olá mundo" not in doc.lines[0].text
    assert doc.translations.get("pt", {}).get("L1") == "Olá mundo"
    estruturada = letra_de_ttml(convertido, idioma_traducao="pt")
    assert estruturada is not None and estruturada.linhas[0].traducao == "Olá mundo"

    ns0 = (
        '<ns0:tt xmlns:ns0="http://www.w3.org/ns/ttml" '
        'xmlns:ns1="http://music.apple.com/lyric-ttml-internal" '
        'ns1:timing="Word" xml:lang="en"><ns0:body><ns0:div>'
        '<ns0:p begin="1.000" end="2.000" ns1:key="L1">'
        '<ns0:span begin="1.000" end="1.300">Hello </ns0:span>'
        '<ns0:span begin="1.300" end="2.000">world</ns0:span>'
        "</ns0:p></ns0:div></ns0:body></ns0:tt>"
    )
    convertido_ns0 = ttml_sem_sincronizacao_palavra(ns0)
    assert convertido_ns0 is not None
    assert "Hello world" in convertido_ns0
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(arquivo, "flac", {"LYRICS": SINCRONIZADA, "LYRICS_LANG": "en", "LYRICS_TTML": ns0})
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo")
    assert resultado.ttml_acrescentado is True
    assert "Hello world" in (tmp_path / "faixa.ttml").read_text(encoding="utf-8")


def test_ttml_multivalor_preserva_sincronizados_e_exporta_valido_na_duracao(tmp_path):
    monolingue = renderizar_ttml(
        LetraEstruturada(linhas=(LinhaLetra(texto="Hello world", inicio_ms=1000),), idioma_original="en")
    )
    bilingue_longo = renderizar_ttml(
        LetraEstruturada(
            linhas=(
                LinhaLetra(texto="Hello world", inicio_ms=1000, traducao="Olá mundo"),
                LinhaLetra(texto="Again", inicio_ms=210000, traducao="De novo"),
            ),
            idioma_original="en",
            idioma_traducao="pt",
            tipo_traducao="humana",
        )
    )
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": SINCRONIZADA,
            "LYRICS_LANG": "en",
            "LYRICS_TTML": [monolingue, bilingue_longo],
        },
    )
    # Exportação escolhe o válido na duração, não o bilíngue longo.
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo", duracao=120)
    assert resultado.ttml_acrescentado is True
    assert "210" not in (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
    # Destino embutida sem word: os dois sincronizados ficam.
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="embutida", lyrics_word_sync=True)
    assert resultado.ttml_embutido_atualizado is False
    assert len(ler_tags(arquivo)["LYRICS_TTML"]) == 2
    # Com plano ao lado, só o plano sai; sincronizados preservados.
    gravar_existente(arquivo, "flac", {"LYRICS_TTML": [ttml_plano(), monolingue, bilingue_longo]})
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="embutida", lyrics_word_sync=True)
    assert resultado.ttml_embutido_atualizado is True
    valores = ler_tags(arquivo)["LYRICS_TTML"]
    assert len(valores) == 2
    assert any("Olá mundo" in valor for valor in valores)


def test_retroativo_word_principal_bilingue_nao_rebaixa_por_ttml_monolingue(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    bilingue_word = (
        "[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:01.000]Olá mundo\n"
        "[02:20.000]Again\n[02:20.000]De novo"
    )
    monolingue = renderizar_ttml(
        LetraEstruturada(linhas=(LinhaLetra(texto="Hello world", inicio_ms=1000),), idioma_original="en")
    )
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": bilingue_word,
            "LYRICS_SOURCE": "LrcRed",
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_TTML": monolingue,
        },
    )
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", duracao=132)
    assert resultado.principal_atualizada is True
    principal = ler_tags(arquivo)["LYRICS"][0]
    assert "<00:" not in principal
    assert "[00:01.000]Olá mundo" in principal
    assert "[02:20.000]De novo" in principal
    assert ler_tags(arquivo)["LYRICS_LANG"] == ["en+pt"]
    assert ler_tags(arquivo)["LYRICS_BILINGUAL"] == ["1"]


def test_export_ttml_incompativel_renderiza_do_lrc_valido(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    longo = renderizar_ttml(
        LetraEstruturada(linhas=(LinhaLetra(texto="Longe", inicio_ms=210000),), idioma_original="en"),
        fonte="OutraFonte",
    )
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": "[00:01.000]Hello world\n[01:50.000]Again",
            "LYRICS_LANG": "en",
            "LYRICS_SOURCE": "LRCLIB",
            "LYRICS_TTML": longo,
        },
    )
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo", duracao=120)
    assert resultado.ttml_acrescentado is True
    conteudo = (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
    assert "Hello world" in conteudo
    assert "210" not in conteudo and "Longe" not in conteudo
    assert ler_tags(arquivo)["LYRICS_TTML"] == [longo]  # tag existente fica


def test_sidecar_ttml_sem_fonte_nao_herda_excecao_lrcred(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": "[02:20.000]Again",
            "LYRICS_LANG": "en",
            "LYRICS_SOURCE": "LrcRed",
        },
    )
    externo = renderizar_ttml(
        LetraEstruturada(
            linhas=(LinhaLetra(texto="Again", inicio_ms=140000, traducao="De novo"),),
            idioma_original="en",
            idioma_traducao="pt",
            tipo_traducao="humana",
        )
    )
    (tmp_path / "faixa.ttml").write_text(externo, encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo", duracao=120)
    assert resultado.lrc_acrescentado is False
    assert not (tmp_path / "faixa.lrc").exists()


def test_retroativo_word_principal_fora_da_duracao_usa_ttml_valido(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    ttml_valido = renderizar_ttml(
        LetraEstruturada(
            linhas=(
                LinhaLetra(texto="Hello world", inicio_ms=1000),
                LinhaLetra(texto="Again", inicio_ms=110000),
            ),
            idioma_original="en",
        )
    )
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": "[00:01.000]<00:01.000>Hello <00:01.300>world\n[03:30.000]Again",
            "LYRICS_SOURCE": "LRCLIB",
            "LYRICS_LANG": "en",
            "LYRICS_TTML": ttml_valido,
        },
    )
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", duracao=120)
    assert resultado.principal_atualizada is True
    principal = ler_tags(arquivo)["LYRICS"][0]
    assert "[01:50.000]Again" in principal
    assert "03:30" not in principal and "<00:" not in principal


def test_retroativo_bilingue_fora_da_duracao_reaproveita_traducao(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    ttml_valido = renderizar_ttml(
        LetraEstruturada(
            linhas=(
                LinhaLetra(texto="Hello world", inicio_ms=1000),
                LinhaLetra(texto="Again", inicio_ms=110000),
            ),
            idioma_original="en",
        )
    )
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": (
                "[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:01.000]Olá mundo\n"
                "[02:07.000]Again\n[02:07.000]De novo"
            ),
            "LYRICS_SOURCE": "LRCLIB",
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_TTML": ttml_valido,
        },
    )
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", duracao=120)
    assert resultado.principal_atualizada is True
    principal = ler_tags(arquivo)["LYRICS"][0]
    assert "[01:50.000]Again" in principal
    assert "[01:50.000]De novo" in principal
    assert "[00:01.000]Olá mundo" in principal
    assert "02:07" not in principal and "<00:" not in principal


def test_retroativo_bilingue_fora_da_duracao_word_true_renderiza_candidata(tmp_path):
    # Variação com lyrics_word_sync=true: o reparo não reaproveita os
    # tempos do LRC bilíngue antigo além da duração (principal_cabe
    # falso); a candidata válida entra com os tempos próprios dela.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    ttml_valido = renderizar_ttml(
        LetraEstruturada(
            linhas=(
                LinhaLetra(
                    texto="Hello world",
                    inicio_ms=1000,
                    traducao="Olá mundo",
                    palavras=(
                        PalavraLetra(texto="Hello", inicio_ms=1000, fim_ms=1300, espaco_apos=True),
                        PalavraLetra(texto="world", inicio_ms=1300, fim_ms=2000),
                    ),
                ),
                LinhaLetra(
                    texto="Again",
                    inicio_ms=110000,
                    traducao="De novo",
                    palavras=(PalavraLetra(texto="Again", inicio_ms=110000, fim_ms=111000),),
                ),
            ),
            idioma_original="en",
            idioma_traducao="pt",
            tipo_traducao="humana",
        )
    )
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": (
                "[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:01.000]Olá mundo\n"
                "[02:07.000]Again\n[02:07.000]De novo"
            ),
            "LYRICS_SOURCE": "LRCLIB",
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_TTML": ttml_valido,
        },
    )
    resultado = aplicar_derivados_letra(
        arquivo, formato="lrc", local="embutida", duracao=120, lyrics_word_sync=True
    )
    assert resultado.principal_atualizada is True
    principal = ler_tags(arquivo)["LYRICS"][0]
    assert "[01:50.000]<01:50.000>Again" in principal
    assert "[01:50.000]De novo" in principal
    assert "02:07" not in principal


def test_retroativo_bom_na_principal_recupera_do_ttml(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    ttml_valido = renderizar_ttml(
        LetraEstruturada(linhas=(LinhaLetra(texto="Hello", inicio_ms=1000),), idioma_original="en")
    )
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": "\ufeff[00:01.000]<00:01.000>Hello\n[00:05.000]",
            "LYRICS_LANG": "en",
            "LYRICS_TTML": ttml_valido,
        },
    )
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", duracao=120)
    assert resultado.principal_atualizada is True
    assert ler_tags(arquivo)["LYRICS"] == ["[00:01.000]Hello\n[00:05.000]"]


def test_retroativo_bom_word_true_separadas_original_e_campo(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    ttml_bilingue = renderizar_ttml(estruturada_word(), fonte="Teste")
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": "\ufeff[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:03.000]Again",
            "LYRICS_LANG": "en",
            "LYRICS_TTML": ttml_bilingue,
        },
    )
    resultado = aplicar_derivados_letra(
        arquivo, formato="lrc", local="embutida", lyrics_word_sync=True, lyrics_separate_translation=True
    )
    assert resultado.principal_atualizada is True
    principal = ler_tags(arquivo)["LYRICS"][0]
    assert "Olá mundo" not in principal and "De novo" not in principal
    assert principal.index("Hello") < principal.index("Again")
    assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO]


def test_retroativo_bilingue_linha_fora_da_duracao_corrige_principal_e_campo(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    ttml_valido = renderizar_ttml(
        LetraEstruturada(
            linhas=(
                LinhaLetra(texto="Hello world", inicio_ms=1000),
                LinhaLetra(texto="Again", inicio_ms=110000),
            ),
            idioma_original="en",
        )
    )
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[02:07.000]Again\n[02:07.000]De novo",
            "LYRICS_SOURCE": "LRCLIB",
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_TTML": ttml_valido,
        },
    )
    resultado = aplicar_derivados_letra(
        arquivo, formato="lrc", local="embutida", duracao=120, lyrics_separate_translation=True
    )
    assert resultado.principal_atualizada is True
    principal = ler_tags(arquivo)["LYRICS"][0]
    assert "[01:50.000]Again" in principal
    assert "De novo" not in principal  # separadas: tradução só no campo
    assert "02:07" not in principal
    assert ler_tags(arquivo)["LYRICS-PT"] == ["[00:01.000]Olá mundo\n[01:50.000]De novo"]


def test_retroativo_par_identico_remove_palavra_no_padrao(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    monolingue = renderizar_ttml(
        LetraEstruturada(
            linhas=(
                LinhaLetra(texto="Hello", inicio_ms=1000),
                LinhaLetra(texto="Again", inicio_ms=3000),
            ),
            idioma_original="en",
        )
    )
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": (
                "[00:01.000]<00:01.000>Hello\n[00:01.000]Olá\n[00:03.000]<00:03.000>Again\n[00:03.000]Again"
            ),
            "LYRICS_SOURCE": "LRCLIB",
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_TTML": monolingue,
        },
    )
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", duracao=120)
    assert resultado.principal_atualizada is True
    principal = ler_tags(arquivo)["LYRICS"][0]
    assert "<00:" not in principal
    assert "[00:01.000]Olá" in principal
    assert principal.count("[00:03.000]Again") == 2


def test_retroativo_corrige_principal_e_campo_nos_mesmos_tempos(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    ttml_bilingue = renderizar_ttml(
        LetraEstruturada(
            linhas=(
                LinhaLetra(texto="Hello world", inicio_ms=1000, traducao="Olá mundo"),
                LinhaLetra(texto="Again", inicio_ms=110000, traducao="De novo"),
            ),
            idioma_original="en",
            idioma_traducao="pt",
            tipo_traducao="humana",
        )
    )
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[02:07.000]Again\n[02:07.000]De novo",
            "LYRICS-PT": "[00:01.000]Olá mundo\n[02:07.000]De novo",
            "LYRICS_SOURCE": "LRCLIB",
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_TTML": ttml_bilingue,
        },
    )
    resultado = aplicar_derivados_letra(
        arquivo, formato="lrc", local="embutida", duracao=120, lyrics_separate_translation=True
    )
    assert resultado.principal_atualizada is True
    assert resultado.campo_atualizado is True
    assert "De novo" not in ler_tags(arquivo)["LYRICS"][0]
    assert "[01:50.000]Again" in ler_tags(arquivo)["LYRICS"][0]
    assert ler_tags(arquivo)["LYRICS-PT"] == ["[00:01.000]Olá mundo\n[01:50.000]De novo"]


def _ttml_bilingue_valido():
    return renderizar_ttml(
        LetraEstruturada(
            linhas=(
                LinhaLetra(texto="Hello world", inicio_ms=1000, traducao="Olá mundo"),
                LinhaLetra(texto="Again", inicio_ms=110000, traducao="De novo"),
            ),
            idioma_original="en",
            idioma_traducao="pt",
            tipo_traducao="humana",
        )
    )


def test_campo_realinhado_preserva_traducao_alternativa_flac(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    alternativa = "[00:01.000]Oi mundo\n[01:50.000]Outra vez"
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[02:07.000]Again\n[02:07.000]De novo",
            "LYRICS-PT": ["[00:01.000]Olá mundo\n[02:07.000]De novo", alternativa],
            "LYRICS_SOURCE": "LRCLIB",
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_TTML": _ttml_bilingue_valido(),
        },
    )
    resultado = aplicar_derivados_letra(
        arquivo, formato="lrc", local="embutida", duracao=120, lyrics_separate_translation=True
    )
    assert resultado.campo_atualizado is True
    assert ler_tags(arquivo)["LYRICS-PT"] == [
        "[00:01.000]Olá mundo\n[01:50.000]De novo",
        alternativa,
    ]


def test_campo_nao_realinhado_se_ttml_sem_tempo_de_verso(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    ttml_parcial = renderizar_ttml(
        LetraEstruturada(
            linhas=(
                LinhaLetra(texto="Hello world", inicio_ms=1000, traducao="Olá mundo"),
                LinhaLetra(texto="Again", traducao="De novo"),
            ),
            idioma_original="en",
            idioma_traducao="pt",
            tipo_traducao="humana",
        )
    )
    campo = "[00:01.000]Olá mundo\n[02:07.000]De novo"
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[02:07.000]Again\n[02:07.000]De novo",
            "LYRICS-PT": campo,
            "LYRICS_SOURCE": "LRCLIB",
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_TTML": ttml_parcial,
        },
    )
    aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", duracao=120)
    assert ler_tags(arquivo)["LYRICS-PT"] == [campo]


def test_remover_palavra_lrcred_nao_desalinha_campo(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    campo = "[00:01.000]Olá mundo\n[02:07.000]De novo"
    gravar_existente(
        arquivo,
        "flac",
        {
            "LYRICS": (
                "[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:01.000]Olá mundo\n"
                "[02:07.000]Again\n[02:07.000]De novo"
            ),
            "LYRICS-PT": campo,
            "LYRICS_SOURCE": "LrcRed",
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_TTML": _ttml_bilingue_valido(),
        },
    )
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", duracao=120)
    assert resultado.principal_atualizada is True
    assert "[02:07.000]De novo" in ler_tags(arquivo)["LYRICS"][0]
    assert ler_tags(arquivo)["LYRICS-PT"] == [campo]
