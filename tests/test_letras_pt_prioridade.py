"""Prioridade PT da tradução: hierarquia, reserva, upgrade e pendência.

Alvo padrão pt-BR (ausente), explícito preservado. Hierarquia:
PT humana > PT automática opt-in > EN/outra humana > monolíngue.
Bilíngue fora do alvo é reserva (não encerra a cascata), Qobuz só
entrega tradução no alvo, TTML EN rotulado PT não encerra, existente
es+en sobe p/ PT e ``--force`` nunca rebaixa PT gravada. O modo
``tags`` sinaliza a pendência sem rede.
"""

from __future__ import annotations

import struct
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ultra_core.configuracao import CHAVES_COMUNS, completar, faltando, ler_config
from ultra_core.letras import classe_traducao, decidir_substituicao_letra, pendencia_traducao_letra
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine, LyricsQuery
from ultra_core.letras.provedores import OpcoesLetra
from ultra_core.tags.escrita import gravar_tags, ler_tags

pytestmark = pytest.mark.unit

EN = "[00:01.000]I love you and I want you with me\n[00:05.000]You are the one I waited for"
PT = "[00:01.000]Eu amo você e quero você comigo\n[00:05.000]Você é quem eu esperei"
EN_PT = "[00:01.000]I love you and I want you with me\n[00:01.000]Eu amo você e quero você comigo"
ES_EN = "[00:01.000]Yo te quiero conmigo siempre\n[00:01.000]I love you and I want you with me"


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


def _cand(source, language="en", bilingual=False, tipo="", texto=None):
    return LyricsCandidate(
        texto or (EN_PT if bilingual else EN),
        source,
        True,
        language=language,
        bilingual=bilingual,
        translation_kind=tipo,
    )


def _engine(fontes, **opcoes):
    opcoes.setdefault("lyrics_translation_lang", "pt-BR")
    engine = LyricsEngine(session=MagicMock(), settings=OpcoesLetra(**opcoes))
    for provider in engine.PROVIDERS:
        setattr(engine, provider, MagicMock(return_value=None))
    for nome, candidata in fontes.items():
        setattr(engine, f"_provider_{nome}", MagicMock(return_value=candidata))
    return engine


# ---------------------------------------------------------- padrão pt-BR
def test_padrao_ausente_pt_br_explicito_preservado(tmp_path):
    assert OpcoesLetra().lyrics_translation_lang == "pt-BR"
    chave = next(c for c in CHAVES_COMUNS if c.nome == "lyrics_translation_lang")
    assert chave.padrao == "pt-BR"
    # Ausente no config.ini: completar acrescenta pt-BR.
    caminho = tmp_path / "config.ini"
    caminho.write_text("[geral]\n", encoding="utf-8")
    assert faltando(ler_config(str(caminho)), "geral")["lyrics_translation_lang"] == "pt-BR"
    # Explícito (outro idioma ou vazio) nunca é sobrescrito.
    for valor in ("en", ""):
        caminho.write_text(f"[geral]\nlyrics_translation_lang = {valor}\n", encoding="utf-8")
        assert "lyrics_translation_lang" not in faltando(ler_config(str(caminho)), "geral")
        completar(str(caminho), "geral")
        assert f"lyrics_translation_lang = {valor}" in caminho.read_text(encoding="utf-8")
    # Objeto antigo sem o atributo cai no padrão; "" explícito fica.
    engine = LyricsEngine.__new__(LyricsEngine)
    engine.settings = SimpleNamespace()
    assert engine._idioma_alvo() == "pt-BR"
    engine.settings = SimpleNamespace(lyrics_translation_lang="")
    assert engine._idioma_alvo() == ""
    engine.settings = SimpleNamespace(lyrics_translation_lang="es")
    assert engine._idioma_alvo() == "es"


def test_classe_hierarquia_completa():
    assert classe_traducao("en+pt-BR", True, "humana") == 0
    assert classe_traducao("pt", False, "") == 0  # já no alvo
    assert classe_traducao("en+pt", True, "automatica") == 1
    assert classe_traducao("en", False, "", traducao_automatica=True, assumida=True) == 1
    assert classe_traducao("es+en", True, "humana") == 2
    assert classe_traducao("en+es", True, "humana") == 2
    assert classe_traducao("en", False, "") == 3
    assert classe_traducao("en+es", True, "automatica") == 3
    # Alvo explícito diferente manda na hierarquia.
    assert classe_traducao("en+es", True, "humana", idioma_alvo="es") == 0
    assert classe_traducao("en+pt", True, "humana", idioma_alvo="es") == 2


# ------------------------------------------------------------- cascata
def test_bilingue_fora_do_alvo_reserva_e_pt_humana_vence(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = _engine(
        {
            "lrcred": _cand("LrcRed", "es+en", True, "humana", ES_EN),
            "musixmatch": _cand("Musixmatch", "en+pt", True, "humana"),
        }
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["source"] == "Musixmatch"
    assert resultado["language"] == "en+pt"
    assert resultado["translation_pending"] is False
    engine._provider_musixmatch.assert_called()


def test_bilingue_fora_do_alvo_sem_pt_entrega_reserva_e_sinaliza(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = _engine({"lrcred": _cand("LrcRed", "es+en", True, "humana", ES_EN)})
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    assert resultado["language"] == "es+en"
    assert resultado["translation_pending"] is True
    assert "pt-BR" in resultado["translation_pending_reason"]


def test_pt_automatica_optin_vence_en_humana(tmp_path, monkeypatch):
    import ultra_core.letras.engine as modulo
    from ultra_core.letras.traducao_automatica import TraducaoAutomatica

    monkeypatch.setattr(
        modulo,
        "traduzir_lrc_automatico",
        lambda *a, **k: TraducaoAutomatica(lrc=PT, idioma_origem="en", idioma_destino="pt-BR"),
    )
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = _engine(
        {
            "lrcred": _cand("LrcRed", "es+en", True, "humana", ES_EN),
            "lrclib": _cand("LRCLIB", "en"),
        },
        lyrics_auto_translation=True,
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["translation_kind"] == "automatica"
    assert resultado["language"] == "en+pt-BR"
    assert resultado["translation_pending"] is False


def test_sem_optin_en_humana_vence_monolingue(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = _engine(
        {
            "lrcred": _cand("LrcRed", "es+en", True, "humana", ES_EN),
            "lrclib": _cand("LRCLIB", "en"),
        }
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["source"] == "LrcRed"
    assert resultado["language"] == "es+en"


def test_qobuz_so_traducao_no_alvo():
    engine = LyricsEngine(session=MagicMock(), settings=OpcoesLetra(lyrics_translation_lang="pt-BR"))
    original = {
        "original": {
            "lang": "en",
            "lines": [
                {"start": 1000, "end": 4000, "line": "I love you and I want you with me"},
                {"start": 5000, "end": 8000, "line": "You are the one I waited for"},
            ],
        }
    }
    traducao_es = {
        "lang": "es",
        "lines": [
            {"start": 1000, "end": 4000, "line": "Yo te quiero conmigo siempre"},
            {"start": 5000, "end": 8000, "line": "Eres la persona que esperé"},
        ],
    }
    candidata = engine._provider_qobuz(
        LyricsQuery(
            artist="A",
            track="T",
            album="",
            qobuz_lyrics_response=original,
            qobuz_translation_response=traducao_es,
        )
    )
    # Fora do alvo não entra: monolíngue, cascata segue procurando PT.
    assert candidata is not None
    assert candidata.bilingual is False
    assert candidata.language == "en"
    traducao_pt = {
        "lang": "pt-BR",
        "lines": [
            {"start": 1000, "end": 4000, "line": "Eu amo você e quero você comigo"},
            {"start": 5000, "end": 8000, "line": "Você é quem eu esperei"},
        ],
    }
    candidata = engine._provider_qobuz(
        LyricsQuery(
            artist="A",
            track="T",
            album="",
            qobuz_lyrics_response=original,
            qobuz_translation_response=traducao_pt,
        )
    )
    assert candidata.bilingual is True
    assert candidata.language == "en+pt-br"


def test_ttml_en_rotulado_pt_nao_encerra(tmp_path):
    # Tradução rotulada PT mas texto EN: reconcilia p/ en+en, vira
    # reserva e a fonte seguinte com PT humana vence.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    rotulada = _cand(
        "BetterLyrics",
        "en+pt",
        True,
        "humana",
        "[00:01.000]I love you and I want you with me tonight\n"
        "[00:01.000]You are the one that I have been waiting for\n"
        "[00:05.000]When you are with me I know that it is right\n"
        "[00:05.000]All that I want is to be with you forever",
    )
    engine = _engine({"betterlyrics": rotulada, "musixmatch": _cand("Musixmatch", "en+pt", True, "humana")})
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["source"] == "Musixmatch"
    engine._provider_musixmatch.assert_called()


# ------------------------------------------- existente es+en / force PT
def _arquivo_com_letra(tmp_path, language, bilingual="1", source="LrcRed", texto=ES_EN):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": texto,
            "LYRICS_SOURCE": source,
            "LYRICS_BILINGUAL": bilingual,
            "LYRICS_LANG": language,
        },
    )
    return arquivo


def test_existente_es_en_upgrade_pt_humana_rank_pior(tmp_path):
    arquivo = _arquivo_com_letra(tmp_path, "es+en")
    engine = _engine({"lrclib": _cand("LRCLIB", "en+pt", True, "humana")})
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    assert ler_tags(arquivo)["LYRICS_LANG"] == ["en+pt"]


def test_existente_es_en_upgrade_pt_automatica_optin(tmp_path, monkeypatch):
    import ultra_core.letras.engine as modulo
    from ultra_core.letras.traducao_automatica import TraducaoAutomatica

    monkeypatch.setattr(
        modulo,
        "traduzir_lrc_automatico",
        lambda *a, **k: TraducaoAutomatica(lrc=PT, idioma_origem="en", idioma_destino="pt-BR"),
    )
    arquivo = _arquivo_com_letra(tmp_path, "es+en")
    engine = _engine({"lrclib": _cand("LRCLIB", "en")}, lyrics_auto_translation=True)
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    assert resultado["translation_kind"] == "automatica"
    assert ler_tags(arquivo)["LYRICS_LANG"] == ["en+pt-BR"]


def test_force_sem_rebaixar_pt_gravada(tmp_path):
    arquivo = _arquivo_com_letra(tmp_path, "en+pt", source="LRCLIB", texto=EN_PT)
    engine = _engine({"qobuz": _cand("Qobuz", "es+en", True, "humana", ES_EN)})
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    # Principal PT intacta (derivados locais podem completar campo/TTML).
    assert ler_tags(arquivo)["LYRICS"] == [EN_PT]
    assert ler_tags(arquivo)["LYRICS_LANG"] == ["en+pt"]
    assert resultado["translation_pending"] is False


def test_decidir_substituicao_classe_manda():
    es_en = _cand("Qobuz", "es+en", True, "humana", ES_EN)
    pt_auto = _cand("LRCLIB", "en+pt", True, "automatica")
    pt_humana = _cand("LRCLIB", "en+pt", True, "humana")
    mono = _cand("Qobuz", "en")
    assert decidir_substituicao_letra(es_en, pt_auto)
    assert decidir_substituicao_letra(es_en, pt_humana)
    assert not decidir_substituicao_letra(pt_humana, es_en, forcar=True)
    assert not decidir_substituicao_letra(pt_auto, es_en, forcar=True)
    assert not decidir_substituicao_letra(pt_humana, mono, forcar=True)


# ------------------------------------------------- tags sinaliza pendência
def test_tags_sinaliza_pendencia_sem_rede(tmp_path):
    arquivo = _arquivo_com_letra(tmp_path, "es+en")
    pendencia = pendencia_traducao_letra(arquivo)
    assert pendencia["pendente"] is True
    assert pendencia["classe"] == 2
    assert "pt-BR" in pendencia["motivo"]

    arquivo_pt = _arquivo_com_letra(tmp_path, "en+pt", texto=EN_PT)
    assert pendencia_traducao_letra(arquivo_pt)["pendente"] is False

    sem_letra = flac_minimo(tmp_path / "sem.flac")
    pendencia = pendencia_traducao_letra(sem_letra)
    assert pendencia["pendente"] is True
    assert "sem letra" in pendencia["motivo"]
