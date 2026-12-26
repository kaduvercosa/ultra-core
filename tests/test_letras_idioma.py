"""Idioma rotulado = idioma da letra entregue, nunca chute da fonte.

Letra em português rotulada EN pelo provedor vira PT (language,
estruturada/campo ``LYRICS-<LANG>``, COMMENT slot 07, ``LYRICS_LANG``);
bilíngue EN+PT continua EN+PT; sem evidência, ``unknown`` fica
``unknown`` e o rótulo da fonte não é trocado por chute nosso.
"""

from __future__ import annotations

import struct
from unittest.mock import MagicMock

import pytest

from ultra_core.letras import comentario as lc
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine, LyricsQuery
from ultra_core.letras.provedores import OpcoesLetra
from ultra_core.letras.ttml import letra_de_lrcs
from ultra_core.tags.escrita import ler_tags

pytestmark = pytest.mark.unit

PT_LINHAS = [
    "eu não quero mais ficar sem você aqui",
    "meu amor eu estou com você para sempre",
    "quando você está comigo eu não tenho medo",
    "tudo que eu quero é ficar com você",
]
EN_LINHAS = [
    "i love you and i want you with me tonight",
    "you are the one that i have been waiting for",
    "when you are with me i know that it is right",
    "all that i want is to be with you",
]


def _lrc(linhas):
    return "\n".join(f"[00:{indice + 1:02d}.000]{linha}" for indice, linha in enumerate(linhas))


PT_LRC = _lrc(PT_LINHAS)
EN_LRC = _lrc(EN_LINHAS)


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


def _engine(settings=None):
    return LyricsEngine(session=MagicMock(), settings=settings)


def test_pt_rotulada_en_vira_pt():
    candidata = LyricsCandidate(text=PT_LRC, source="Teste", synchronized=True, language="en")
    reconciliada = _engine()._reconciliar_idioma(candidata)
    assert reconciliada.language == "pt"


def test_pt_sem_idioma_do_provedor_vira_pt_e_unknown_sem_evidencia_fica():
    candidata = LyricsCandidate(text=PT_LRC, source="Teste", synchronized=True, language="unknown")
    assert _engine()._reconciliar_idioma(candidata).language == "pt"
    curta = LyricsCandidate(
        text="[00:01.000]la la la\n[00:02.000]oh oh oh",
        source="Teste",
        synchronized=True,
        language="unknown",
    )
    assert _engine()._reconciliar_idioma(curta).language == "unknown"
    # Sem evidência também não trocamos o rótulo da fonte por chute.
    curta_en = LyricsCandidate(
        text="[00:01.000]la la la\n[00:02.000]oh oh oh",
        source="Teste",
        synchronized=True,
        language="en",
    )
    assert _engine()._reconciliar_idioma(curta_en).language == "en"


def test_en_de_verdade_continua_en_e_regiao_preservada():
    candidata = LyricsCandidate(text=EN_LRC, source="Teste", synchronized=True, language="en-US")
    assert _engine()._reconciliar_idioma(candidata).language == "en-US"
    pt_br = LyricsCandidate(text=PT_LRC, source="Teste", synchronized=True, language="pt-BR")
    assert _engine()._reconciliar_idioma(pt_br).language == "pt-BR"


def test_bilingue_en_pt_continua_en_pt_e_campo_pt():
    estruturada = letra_de_lrcs(
        EN_LRC, PT_LRC, idioma_original="en", idioma_traducao="pt", tipo_traducao="humana"
    )
    candidata = LyricsCandidate(
        text=_lrc(EN_LINHAS),  # principal intercalada não importa aqui
        source="Teste",
        synchronized=True,
        language="en+pt",
        bilingual=True,
        translation_kind="humana",
        estruturada=estruturada,
    )
    reconciliada = _engine()._reconciliar_idioma(candidata)
    assert reconciliada.language == "en+pt"
    assert reconciliada.estruturada.idioma_original == "en"
    assert reconciliada.estruturada.idioma_traducao == "pt"
    assert reconciliada.estruturada.campo_traducao == "LYRICS-PT"


def test_bilingue_rotulo_trocado_corrige_original_traducao_e_campo():
    # Original PT + tradução EN, provedor rotulou en+pt (trocado):
    # campo tem que ser LYRICS-EN, não LYRICS-PT.
    estruturada = letra_de_lrcs(
        PT_LRC, EN_LRC, idioma_original="en", idioma_traducao="pt", tipo_traducao="humana"
    )
    candidata = LyricsCandidate(
        text=PT_LRC,
        source="Teste",
        synchronized=True,
        language="en+pt",
        bilingual=True,
        translation_kind="humana",
        estruturada=estruturada,
    )
    reconciliada = _engine()._reconciliar_idioma(candidata)
    assert reconciliada.language == "pt+en"
    assert reconciliada.estruturada.idioma_original == "pt"
    assert reconciliada.estruturada.idioma_traducao == "en"
    assert reconciliada.estruturada.campo_traducao == "LYRICS-EN"


def test_qobuz_sem_lang_nao_chuta_en():
    engine = _engine()
    resposta = {
        "original": {
            "lines": [{"start": (indice + 1) * 1000, "line": linha} for indice, linha in enumerate(PT_LINHAS)]
        }
    }
    extraido = engine.extract_qobuz_lyrics(resposta)
    assert extraido["lang"] == "unknown"
    candidata = engine._provider_qobuz(
        LyricsQuery(artist="A", track="T", album="", qobuz_lyrics_response=resposta)
    )
    assert candidata is not None
    assert _engine()._reconciliar_idioma(candidata).language == "pt"


def test_entrega_pt_rotulada_en_grava_pt_no_comment_e_lyrics_lang(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = _engine(settings=OpcoesLetra(lyrics_providers=("lrclib",)))
    engine.session.get = lambda *a, **k: MagicMock(
        status_code=200, json=lambda: {"syncedLyrics": PT_LRC, "duration": 10}
    )
    # LRCLIB não informa idioma (unknown): detecção rotula PT.
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, duration=10)
    assert resultado["success"] is True
    assert resultado["language"] == "pt"
    tags = ler_tags(arquivo)
    assert tags["LYRICS_LANG"] == ["pt"]
    assert any("Letra: LRCLIB (sincronizada, PT)" in linha for linha in tags["COMMENT"])


def test_comment_parte_desconhecida_nao_vira_rotulo():
    assert lc.build_line("Qobuz", bilingual=True, language="en+unknown") == (
        "Letra: Qobuz (sincronizada, bilíngue EN)"
    )
    assert lc.build_line("Qobuz", language="unknown") == "Letra: Qobuz (sincronizada)"
    assert lc.build_line("Qobuz", bilingual=True, language="en+pt") == (
        "Letra: Qobuz (sincronizada, bilíngue EN+PT)"
    )


def test_traducao_automatica_nao_traduz_pt_rotulada_en(monkeypatch):
    engine = _engine(settings=OpcoesLetra(lyrics_auto_translation=True, lyrics_translation_lang="pt"))
    chamou = []
    monkeypatch.setattr(
        "ultra_core.letras.engine.traduzir_lrc_automatico",
        lambda *a, **k: chamou.append(1),
    )
    candidata = LyricsCandidate(text=PT_LRC, source="Teste", synchronized=True, language="en")
    resultado = engine._com_traducao_automatica(candidata)
    assert chamou == []  # já está em PT: Google nem é chamado
    assert resultado.language == "pt"
    assert resultado.bilingual is False
