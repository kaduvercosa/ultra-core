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
from ultra_core.tags import OpcoesTags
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
    # Automática PT só promove sobre humana fora do alvo com opt-in.
    assert not decidir_substituicao_letra(es_en, pt_auto)
    assert decidir_substituicao_letra(es_en, pt_auto, traducao_automatica=True)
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


# ------------------------------------- Devin #124: cinco achados
def test_local_sidecar_pt_humana_vence_principal_en_sem_rede(tmp_path):
    # Principal es+en humana + sidecar .lrc en+pt humana: o
    # retroativo local sobe a principal sem consultar fonte nenhuma
    # e sem --force; sidecar fora do destino fica intacto.
    arquivo = _arquivo_com_letra(tmp_path, "es+en")
    sidecar = tmp_path / "faixa.lrc"
    conteudo_sidecar = f"[by:Musixmatch]\n[la:en+pt]\n{EN_PT}\n"
    sidecar.write_text(conteudo_sidecar, encoding="utf-8")
    engine = _engine({"lrcred": _cand("LrcRed", "es+en", True, "humana", ES_EN)})
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    assert resultado["language"] == "en+pt"
    assert resultado["translation_pending"] is False
    assert ler_tags(arquivo)["LYRICS"] == [EN_PT]
    assert ler_tags(arquivo)["LYRICS_LANG"] == ["en+pt"]
    assert sidecar.read_text(encoding="utf-8") == conteudo_sidecar
    for provider in engine.PROVIDERS:
        getattr(engine, provider).assert_not_called()


def test_local_conversao_alvo_ordenacao_e_destinos(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    arquivo = _arquivo_com_letra(tmp_path, "es+en")
    sidecar = tmp_path / "faixa.lrc"
    sidecar.write_text(f"[by:Musixmatch]\n[la:en+pt]\n{EN_PT}\n", encoding="utf-8")
    # Destino ambos: principal sobe p/ PT, sidecar já PT fica.
    # lyrics_separate_translation=false (padrão): sem campo separado.
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="ambos", idioma_alvo="pt-BR")
    assert resultado.principal_atualizada is True
    assert ler_tags(arquivo)["LYRICS"] == [EN_PT]
    assert "LYRICS-PT" not in ler_tags(arquivo)
    # Idempotência: segunda vez não altera.
    assert aplicar_derivados_letra(arquivo, formato="lrc", local="ambos").alterou is False
    # Separadas (opt-in): sem --force, juntas existente fica juntas
    # e nenhum campo duplicado nasce; com --force migra sem duplicar:
    # principal só original, tradução só no LYRICS-PT.
    aplicar_derivados_letra(
        arquivo, formato="lrc", local="ambos", idioma_alvo="pt-BR", lyrics_separate_translation=True
    )
    assert ler_tags(arquivo)["LYRICS"] == [EN_PT]
    assert "LYRICS-PT" not in ler_tags(arquivo)
    aplicar_derivados_letra(
        arquivo,
        formato="lrc",
        local="ambos",
        idioma_alvo="pt-BR",
        lyrics_separate_translation=True,
        forcar=True,
    )
    assert ler_tags(arquivo)["LYRICS"] == ["[00:01.000]I love you and I want you with me"]
    assert ler_tags(arquivo)["LYRICS-PT"] == ["[00:01.000]Eu amo você e quero você comigo"]


def test_local_sidecar_ttml_pt_vence_principal_mono_en(tmp_path):
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, renderizar_ttml

    arquivo = _arquivo_com_letra(tmp_path, "en", bilingual="0", texto=EN)
    estruturada = LetraEstruturada(
        linhas=(
            LinhaLetra(
                texto="I love you and I want you with me",
                inicio_ms=1000,
                traducao="Eu amo você e quero você comigo",
            ),
            LinhaLetra(
                texto="You are the one I waited for", inicio_ms=5000, traducao="Você é quem eu esperei"
            ),
        ),
        idioma_original="en",
        idioma_traducao="pt-BR",
        tipo_traducao="humana",
    )
    (tmp_path / "faixa.ttml").write_text(renderizar_ttml(estruturada, fonte="LrcRed"), encoding="utf-8")
    engine = _engine({})
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    assert ler_tags(arquivo)["LYRICS_LANG"] == ["en+pt-br"]
    for provider in engine.PROVIDERS:
        getattr(engine, provider).assert_not_called()


def test_desconhecida_en_unknown_classe_nao_comprovada(tmp_path):
    desconhecida = _cand("LrcRed", "en+unknown", True, "humana")
    pt_auto = _cand("LRCLIB", "en+pt", True, "automatica")
    es_en = _cand("Qobuz", "es+en", True, "humana", ES_EN)
    pt_humana_pior = _cand("LRCLIB", "en+pt", True, "humana")
    pt_humana_melhor = _cand("Qobuz", "en+pt", True, "humana")
    # Pode já ser PT humana: automática opt-in e humana fora do
    # alvo não apagam; PT humana provada disputa por rank.
    assert not decidir_substituicao_letra(desconhecida, pt_auto, traducao_automatica=True)
    assert not decidir_substituicao_letra(desconhecida, es_en, forcar=True)
    assert not decidir_substituicao_letra(desconhecida, pt_humana_pior)
    assert decidir_substituicao_letra(desconhecida, pt_humana_melhor)
    # Pendência não é provada.
    arquivo = _arquivo_com_letra(tmp_path, "en+unknown", texto=EN_PT)
    assert pendencia_traducao_letra(arquivo)["pendente"] is False


def test_desconhecida_reserva_vence_automatica_optin(tmp_path, monkeypatch):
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
            "lrcred": _cand("LrcRed", "en+unknown", True, "humana"),
            "lrclib": _cand("LRCLIB", "en"),
        },
        lyrics_auto_translation=True,
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["source"] == "LrcRed"
    assert resultado["language"] == "en+unknown"
    assert resultado["translation_kind"] == "humana"
    assert resultado["translation_pending"] is False


def test_ttml_automatica_pt_sem_optin_nao_promove_sobre_humana(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = _engine(
        {
            "lrcred": _cand("LrcRed", "en+pt", True, "automatica"),
            "musixmatch": _cand("Musixmatch", "es+en", True, "humana", ES_EN),
        }
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["source"] == "Musixmatch"
    assert resultado["language"] == "es+en"
    # Sozinha, a automática TTML ainda entra como último recurso.
    arquivo2 = flac_minimo(tmp_path / "outra.flac")
    engine2 = _engine({"lrcred": _cand("LrcRed", "en+pt", True, "automatica")})
    resultado2 = engine2.fetch_and_inject(arquivo2, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado2["translation_kind"] == "automatica"
    assert resultado2["translation_pending"] is False


def test_existente_automatica_pt_protegida_de_humana_fora(tmp_path):
    arquivo = _arquivo_com_letra(tmp_path, "en+pt", source="LrcRed", texto=EN_PT)
    # Marca automática no COMMENT via tipo gravado: usa decidir e a
    # cascata com candidata humana fora do alvo de rank melhor.
    gravar_tags(arquivo, {"COMMENT": ["Letra: LrcRed · tradução automática PT"]})
    engine = _engine({"qobuz": _cand("Qobuz", "es+en", True, "humana", ES_EN)})
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert ler_tags(arquivo)["LYRICS"] == [EN_PT]
    assert resultado["translation_pending"] is False


def test_cascata_nao_pula_lrclib_original_pt_vence_reserva(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = _engine(
        {
            "lrcred": _cand("LrcRed", "es+en", True, "humana", ES_EN),
            "lrclib": _cand("LRCLIB", "pt", texto=PT),
        }
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    engine._provider_lrclib.assert_called()
    assert resultado["source"] == "LRCLIB"
    assert resultado["language"] == "pt"
    assert resultado["translation_pending"] is False


def _ttml_com_traducoes(traducoes):
    blocos = "".join(
        '<translation type="subtitle"{} xml:lang="{}"><text for="L1">{}</text></translation>'.format(
            ' automaticallyCreated="true"' if automatica else "", lang, texto
        )
        for lang, texto, automatica in traducoes
    )
    return (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" xml:lang="en">'
        f"<head><metadata><iTunesMetadata><translations>{blocos}</translations>"
        "</iTunesMetadata></metadata></head>"
        '<body><div><p begin="1.000" end="4.000" itunes:key="L1">'
        "I love you and I want you with me</p></div></body></tt>"
    )


def test_adaptadores_ttml_humana_fora_do_alvo_reserva():
    from ultra_core.letras import binilyrics
    from ultra_core.letras.provedores_extra import ExtraLyricsProviders

    doc = binilyrics.parse_ttml(
        _ttml_com_traducoes([("es", "Yo te quiero conmigo siempre", False), ("fr", "Je te veux", False)])
    )
    # Sem PT: humana fora do alvo como reserva (EN preferida quando há).
    assert binilyrics.pick_translation_lang(doc, "pt-BR") == "es"
    assert binilyrics.pick_translation_lang(doc, "") is None
    doc_en = binilyrics.parse_ttml(
        _ttml_com_traducoes([("es", "Yo te quiero", False), ("en-US", "I want you", False)])
    )
    # Original en: en-US é o próprio original, não tradução.
    assert binilyrics.pick_translation_lang(doc_en, "pt-BR") == "es"
    # Automática PT x humana fora: sem opt-in humana, com opt-in PT.
    doc_auto = binilyrics.parse_ttml(
        _ttml_com_traducoes([("pt-BR", "Eu amo você", True), ("es", "Yo te quiero conmigo siempre", False)])
    )
    assert binilyrics.pick_translation_lang(doc_auto, "pt-BR") == "es"
    assert binilyrics.pick_translation_lang(doc_auto, "pt-BR", automatica_optin=True) == "pt-BR"
    # Adaptador comum devolve a reserva bilíngue humana; alvo vazio, mono.
    query = LyricsQuery(artist="A", track="T", album="")
    for alvo, bilingue, idioma in (("pt-BR", True, "en+es"), ("", False, "en")):
        adaptador = ExtraLyricsProviders(
            MagicMock(),
            OpcoesLetra(lyrics_translation_lang=alvo),
            LyricsCandidate,
            lambda original, traducao: original + "\n" + traducao,
        )
        candidata = adaptador._ttml_candidate(
            _ttml_com_traducoes([("es", "Yo te quiero conmigo siempre", False)]), "LrcRed", query
        )
        assert candidata is not None
        assert candidata.bilingual is bilingue
        assert candidata.language == idioma
        if bilingue:
            assert candidata.translation_kind == "humana"


# ------------------------------------- Devin #126: cinco achados
ES_EN2 = (
    "[00:01.000]Yo te quiero conmigo siempre\n"
    "[00:01.000]I love you and I want you with me\n"
    "[00:05.000]Eres la persona que esperé\n"
    "[00:05.000]You are the one I waited for"
)
ES_PT2 = (
    "[00:01.000]Yo te quiero conmigo siempre\n"
    "[00:01.000]Eu amo você e quero você comigo\n"
    "[00:05.000]Eres la persona que esperé\n"
    "[00:05.000]Você é quem eu esperei"
)
PT2 = "[00:01.000]Eu amo você e quero você comigo\n[00:05.000]Você é quem eu esperei"
EN2 = "[00:01.000]I love you and I want you with me\n[00:05.000]You are the one I waited for"


def test_bilingue_fora_do_alvo_empate_elegivel_automatica_nao_descarta(tmp_path, monkeypatch):
    # Existente es+en e candidata es+en da mesma fonte (empate de
    # classe/rank/tipo): com opt-in, a seleção presume a classe da
    # entrega automática (1) e traduz o original em vez de descartar.
    import ultra_core.letras.engine as modulo
    from ultra_core.letras import classe_traducao as _classe
    from ultra_core.letras.traducao_automatica import TraducaoAutomatica

    assert _classe("es+en", True, "humana", traducao_automatica=True, assumida=True) == 1
    assert _classe("es+en", True, "humana", traducao_automatica=True) == 2
    assert _classe("en+unknown", True, "humana", traducao_automatica=True, assumida=True) == 2
    es_en = _cand("LrcRed", "es+en", True, "humana", ES_EN2)
    assert not decidir_substituicao_letra(es_en, _cand("LrcRed", "es+en", True, "humana", ES_EN2))
    assert decidir_substituicao_letra(
        es_en, _cand("LrcRed", "es+en", True, "humana", ES_EN2), traducao_automatica=True
    )
    # PT automática gravada não cai p/ a presumida em empate.
    pt_auto = _cand("LrcRed", "en+pt", True, "automatica")
    assert not decidir_substituicao_letra(
        pt_auto, _cand("LrcRed", "es+en", True, "humana", ES_EN2), traducao_automatica=True
    )
    monkeypatch.setattr(
        modulo,
        "traduzir_lrc_automatico",
        lambda *a, **k: TraducaoAutomatica(lrc=PT2, idioma_origem="es", idioma_destino="pt-BR"),
    )
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    engine = _engine(
        {"lrcred": _cand("LrcRed", "es+en", True, "humana", ES_EN2)},
        lyrics_auto_translation=True,
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    assert resultado["translation_kind"] == "automatica"
    assert resultado["language"] == "es+pt-BR"
    assert ler_tags(arquivo)["LYRICS"] == [ES_PT2]
    assert ler_tags(arquivo)["LYRICS_LANG"] == ["es+pt-BR"]


def test_bilingue_fora_do_alvo_falha_automatica_nao_piora(tmp_path, monkeypatch):
    # Google falha: a candidata empatada volta à classe real e a
    # existente es+en fica byte a byte (kept_existing, pendência).
    import ultra_core.letras.engine as modulo

    monkeypatch.setattr(modulo, "traduzir_lrc_automatico", lambda *a, **k: None)
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    engine = _engine(
        {"lrcred": _cand("LrcRed", "es+en", True, "humana", ES_EN2)},
        lyrics_auto_translation=True,
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["kept_existing"] is True
    assert resultado["translation_pending"] is True
    assert ler_tags(arquivo)["LYRICS"] == [ES_EN2]
    assert ler_tags(arquivo)["LYRICS_LANG"] == ["es+en"]


def _candidata_ttml_bilingue():
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, PalavraLetra

    estruturada = LetraEstruturada(
        linhas=(
            LinhaLetra(
                texto="I love you and I want you with me",
                inicio_ms=1000,
                fim_ms=4000,
                traducao="Yo te quiero conmigo siempre",
                palavras=(
                    PalavraLetra(texto="I", inicio_ms=1000, fim_ms=1400, espaco_apos=True),
                    PalavraLetra(texto="love", inicio_ms=1400, fim_ms=2000, espaco_apos=True),
                    PalavraLetra(texto="you", inicio_ms=2000, fim_ms=4000),
                ),
                agente="v1",
                secao="Verse",
            ),
            LinhaLetra(
                texto="You are the one I waited for",
                inicio_ms=5000,
                fim_ms=8000,
                traducao="Eres la persona que esperé",
                palavras=(
                    PalavraLetra(texto="You", inicio_ms=5000, fim_ms=5600, espaco_apos=True),
                    PalavraLetra(texto="are", inicio_ms=5600, fim_ms=8000),
                ),
                agente="v1",
                secao="Verse",
            ),
        ),
        idioma_original="en",
        idioma_traducao="es",
        tipo_traducao="humana",
        agentes={"v1": "person"},
    )
    candidata = _cand(
        "LrcRed",
        "en+es",
        True,
        "humana",
        "[00:01.000]I love you and I want you with me\n"
        "[00:01.000]Yo te quiero conmigo siempre\n"
        "[00:05.000]You are the one I waited for\n"
        "[00:05.000]Eres la persona que esperé",
    )
    candidata.estruturada = estruturada
    return candidata


def test_automatica_sobre_ttml_bilingue_preserva_estrutura_word_sync(tmp_path, monkeypatch):
    # Automática sobre TTML bilíngue: palavras/fins/agentes/seções
    # sobrevivem no TTML e o LRC sai no nível da configuração.
    import ultra_core.letras.engine as modulo
    from ultra_core.letras.traducao_automatica import TraducaoAutomatica

    monkeypatch.setattr(
        modulo,
        "traduzir_lrc_automatico",
        lambda *a, **k: TraducaoAutomatica(lrc=PT2, idioma_origem="en", idioma_destino="pt-BR"),
    )
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = _engine(
        {"lrcred": _candidata_ttml_bilingue()},
        lyrics_auto_translation=True,
        lyrics_word_sync=True,
        lyrics_format="ambos",
        lyrics_location="ambos",
        lyrics_separate_translation=True,
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    assert resultado["translation_kind"] == "automatica"
    tags = ler_tags(arquivo)
    assert "<00:01.000>I <00:01.400>love <00:02.000>you" in tags["LYRICS"][0]
    # Separadas: principal só original (word-sync), tradução só no
    # campo -- sem duplicar a PT na principal.
    assert "Eu amo você" not in tags["LYRICS"][0]
    assert tags["LYRICS-PT"] == [PT2]
    ttml = (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
    assert 'itunes:timing="Word"' in ttml
    assert '<span begin="00:00:01.000" end="00:00:01.400">I</span>' in ttml
    assert '<span begin="00:00:02.000" end="00:00:04.000">you</span>' in ttml
    assert 'ttm:agent="v1"' in ttml
    assert 'itunes:song-part="Verse"' in ttml
    assert 'xml:lang="pt-BR"' in ttml
    assert "Eu amo você e quero você comigo" in ttml
    assert tags["LYRICS_TTML"][0] == ttml or "Eu amo você" in tags["LYRICS_TTML"][0]

    # word-sync desligado (padrão): LRC e TTML por linha, PT fica.
    arquivo2 = flac_minimo(tmp_path / "outra.flac")
    engine2 = _engine(
        {"lrcred": _candidata_ttml_bilingue()},
        lyrics_auto_translation=True,
        lyrics_format="ambos",
        lyrics_location="ambos",
    )
    resultado2 = engine2.fetch_and_inject(arquivo2, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado2["success"] is True
    assert "<00:" not in ler_tags(arquivo2)["LYRICS"][0]
    assert "[00:01.000]Eu amo você e quero você comigo" in ler_tags(arquivo2)["LYRICS"][0]
    ttml2 = (tmp_path / "outra.ttml").read_text(encoding="utf-8")
    assert 'itunes:timing="Line"' in ttml2
    assert "<span" not in ttml2
    assert "Eu amo você e quero você comigo" in ttml2
    assert "LYRICS-PT" not in ler_tags(arquivo2)  # separate=false padrão


def test_pendencia_compara_quatro_destinos(tmp_path):
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, renderizar_ttml

    estruturada_pt = LetraEstruturada(
        linhas=(
            LinhaLetra(
                texto="I love you and I want you with me",
                inicio_ms=1000,
                traducao="Eu amo você e quero você comigo",
            ),
            LinhaLetra(
                texto="You are the one I waited for", inicio_ms=5000, traducao="Você é quem eu esperei"
            ),
        ),
        idioma_original="en",
        idioma_traducao="pt-BR",
        tipo_traducao="humana",
    )
    # Principal es+en + TTML arquivo en+pt: sem pendência.
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    (tmp_path / "faixa.ttml").write_text(renderizar_ttml(estruturada_pt, fonte="LrcRed"), encoding="utf-8")
    pendencia = pendencia_traducao_letra(arquivo)
    assert pendencia["pendente"] is False
    assert pendencia["classe"] == 0
    assert pendencia["destino"] == "ttml_arquivo"
    # Restringindo ao destino pedido, a principal es+en é pendência
    # e o TTML PT pedido não é ausência.
    assert pendencia_traducao_letra(arquivo, destinos={"lrc_embutida"})["pendente"] is True
    assert pendencia_traducao_letra(arquivo, destinos={"ttml_arquivo"})["pendente"] is False
    # TTML embutido PT e sidecar .lrc PT também contam.
    (tmp_path / "faixa.ttml").unlink()
    arquivo2 = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    gravar_tags(arquivo2, {"LYRICS_TTML": renderizar_ttml(estruturada_pt, fonte="LrcRed")})
    pendencia2 = pendencia_traducao_letra(arquivo2)
    assert pendencia2["pendente"] is False
    assert pendencia2["destino"] == "ttml_embutida"
    (tmp_path / "faixa.lrc").write_text(f"[by:Musixmatch]\n[la:en+pt]\n{EN_PT}\n", encoding="utf-8")
    pendencia3 = pendencia_traducao_letra(arquivo2)
    assert pendencia3["pendente"] is False
    assert pendencia3["destino"] in {"lrc_arquivo", "ttml_embutida"}
    assert pendencia_traducao_letra(arquivo2, destinos={"lrc_arquivo"})["destino"] == "lrc_arquivo"


def test_fetch_kept_existing_destino_ttml_pt_nao_ausente(tmp_path):
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, renderizar_ttml

    # Principal es+en fora do destino + TTML arquivo PT no destino
    # pedido, COMMENT já certo: nada muda, kept_existing classifica
    # o TTML PT (não é ausência nem pendência).
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    gravar_tags(arquivo, {"COMMENT": ["Letra: LrcRed (sincronizada, bilíngue EN+PT-BR, TTML arquivo)"]})
    estruturada_pt = LetraEstruturada(
        linhas=(
            LinhaLetra(
                texto="I love you and I want you with me",
                inicio_ms=1000,
                traducao="Eu amo você e quero você comigo",
            ),
        ),
        idioma_original="en",
        idioma_traducao="pt-BR",
        tipo_traducao="humana",
    )
    (tmp_path / "faixa.ttml").write_text(renderizar_ttml(estruturada_pt, fonte="LrcRed"), encoding="utf-8")
    engine = _engine({}, lyrics_format="ttml", lyrics_location="arquivo")
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["kept_existing"] is True
    assert resultado["translation_pending"] is False
    assert resultado["language"] == "en+pt-br"


def test_criar_lrc_de_ttml_mono_pt_cabecalho_fonte_corpo(tmp_path):
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, aplicar_derivados_letra, renderizar_ttml

    mono_pt = LetraEstruturada(
        linhas=(
            LinhaLetra(texto="Eu amo você e quero você comigo", inicio_ms=1000),
            LinhaLetra(texto="Você é quem eu esperei", inicio_ms=5000),
        ),
        idioma_original="pt",
    )
    # Destino só arquivo: principal es+en preservada fora do destino,
    # .lrc nasce do TTML mono PT com cabeçalho/idioma/fonte/corpo dele.
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    (tmp_path / "faixa.ttml").write_text(renderizar_ttml(mono_pt, fonte="Musixmatch"), encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo", idioma_alvo="pt-BR")
    assert resultado.lrc_acrescentado is True
    assert (tmp_path / "faixa.lrc").read_text(encoding="utf-8") == f"[by:Musixmatch]\n[la:pt-br]\n{PT2}\n"
    assert ler_tags(arquivo)["LYRICS"] == [ES_EN2]
    assert ler_tags(arquivo)["LYRICS_LANG"] == ["es+en"]
    # TTML sem marca de fonte: não herda a fonte da principal.
    (tmp_path / "faixa.lrc").unlink()
    (tmp_path / "faixa.ttml").write_text(renderizar_ttml(mono_pt), encoding="utf-8")
    aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo", idioma_alvo="pt-BR")
    conteudo = (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
    assert conteudo == f"[la:pt-br]\n{PT2}\n"


def test_campo_pt_alternativo_sobre_es_en_retroativo_local(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # Principal es+en + LYRICS-PT alternativo pareado: classe decide
    # a principal (es+pt), campo preservado mesmo com --force e
    # separate=false.
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    gravar_tags(arquivo, {"LYRICS-PT": PT2})
    assert pendencia_traducao_letra(arquivo)["pendente"] is False
    resultado = aplicar_derivados_letra(
        arquivo, formato="lrc", local="embutida", idioma_alvo="pt-BR", forcar=True
    )
    assert resultado.principal_atualizada is True
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [ES_PT2]
    assert tags["LYRICS_LANG"] == ["es+pt"]
    assert tags["LYRICS-PT"] == [PT2]
    # Idempotência: segunda vez não altera nem apaga o campo.
    assert aplicar_derivados_letra(arquivo, formato="lrc", local="embutida").alterou is False
    assert ler_tags(arquivo)["LYRICS-PT"] == [PT2]

    # Fetch antecipa o retroativo local sem rede.
    arquivo2 = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    gravar_tags(arquivo2, {"LYRICS-PT": PT2})
    engine = _engine({"lrcred": _cand("LrcRed", "es+en", True, "humana", ES_EN2)})
    resultado2 = engine.fetch_and_inject(arquivo2, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado2["success"] is True
    assert resultado2["language"] == "es+pt"
    assert ler_tags(arquivo2)["LYRICS"] == [ES_PT2]
    assert ler_tags(arquivo2)["LYRICS-PT"] == [PT2]
    for provider in engine.PROVIDERS:
        getattr(engine, provider).assert_not_called()


def test_campo_pt_sobre_es_en_word_sync_preserva_tempos_palavra(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # Devin #126: promover o LYRICS-PT sobre a principal es+en com
    # lyrics_word_sync=true intercala sobre os originais pareados --
    # os tempos por palavra do original ficam, a tradução EN antiga
    # sai e a PT entra no mesmo timestamp (LRC embutido).
    es_en_word = (
        "[00:01.000]<00:01.000>Yo <00:01.400>te <00:01.800>quiero conmigo siempre\n"
        "[00:01.000]I love you and I want you with me\n"
        "[00:05.000]<00:05.000>Eres <00:05.600>la persona que esperé\n"
        "[00:05.000]You are the one I waited for"
    )
    es_pt_word = (
        "[00:01.000]<00:01.000>Yo <00:01.400>te <00:01.800>quiero conmigo siempre\n"
        "[00:01.000]Eu amo você e quero você comigo\n"
        "[00:05.000]<00:05.000>Eres <00:05.600>la persona que esperé\n"
        "[00:05.000]Você é quem eu esperei"
    )
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": es_en_word,
            "LYRICS_SOURCE": "LrcRed",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_LANG": "es+en",
            "LYRICS-PT": PT2,
        },
        opcoes=OpcoesTags(lyrics_word_sync=True),
    )
    resultado = aplicar_derivados_letra(
        arquivo, formato="lrc", local="embutida", idioma_alvo="pt-BR", lyrics_word_sync=True
    )
    assert resultado.principal_atualizada is True
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [es_pt_word]
    assert tags["LYRICS_LANG"] == ["es+pt"]
    assert tags["LYRICS-PT"] == [PT2]
    # Idempotência: segunda vez não altera nem perde as palavras.
    assert (
        aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", idioma_alvo="pt-BR", lyrics_word_sync=True
        ).alterou
        is False
    )
    assert ler_tags(arquivo)["LYRICS"] == [es_pt_word]


def test_campo_alternativo_ambiguo_ou_pior_nao_mexe_principal(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # Pareamento incompleto (só um timestamp): não é candidata.
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    gravar_tags(arquivo, {"LYRICS-PT": "[00:01.000]Eu amo você e quero você comigo"})
    aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", idioma_alvo="pt-BR")
    assert ler_tags(arquivo)["LYRICS"] == [ES_EN2]
    assert ler_tags(arquivo)["LYRICS-PT"] == ["[00:01.000]Eu amo você e quero você comigo"]
    assert pendencia_traducao_letra(arquivo)["pendente"] is True
    # Campo de classe pior (EN sobre es+pt): principal fica, campo fica.
    arquivo2 = _arquivo_com_letra(tmp_path, "es+pt", texto=ES_PT2)
    gravar_tags(arquivo2, {"LYRICS-EN": EN2})
    aplicar_derivados_letra(arquivo2, formato="ambos", local="ambos", idioma_alvo="pt-BR")
    assert ler_tags(arquivo2)["LYRICS"] == [ES_PT2]
    assert ler_tags(arquivo2)["LYRICS-EN"] == [EN2]


# ------------------------------------- Devin #128: quatro achados
def test_local_lrc_bilingue_sem_la_classe_incerta_protegida(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # .lrc intercalado sem [la:]: pares sincronizados são bilíngue de
    # classe incerta (pode já ser PT) -- a principal es+en não o
    # sobrescreve nem apaga a tradução, e ele não prova PT p/ subir.
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    sidecar = tmp_path / "faixa.lrc"
    conteudo = ES_PT2 + "\n"
    sidecar.write_text(conteudo, encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="ambos", idioma_alvo="pt-BR")
    assert resultado.lrc_atualizado is False
    assert sidecar.read_text(encoding="utf-8") == conteudo
    assert ler_tags(arquivo)["LYRICS"] == [ES_EN2]
    assert ler_tags(arquivo)["LYRICS_LANG"] == ["es+en"]
    # Pendência do destino .lrc também enxerga a classe incerta.
    assert pendencia_traducao_letra(arquivo, destinos={"lrc_arquivo"})["pendente"] is False


def test_local_idioma_so_no_comentario_protege_original_pt(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # Sem LYRICS_LANG, o PT declarado no COMMENT é o idioma da
    # existente (mesmo fallback do motor): sidecar es+en não substitui
    # o original em português.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": PT2,
            "LYRICS_BILINGUAL": "0",
            "LYRICS_SOURCE": "LRCLIB",
            "COMMENT": ["Letra: LRCLIB (sincronizada, PT)"],
        },
    )
    (tmp_path / "faixa.lrc").write_text(f"[la:es+en]\n{ES_EN2}\n", encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="ambos", idioma_alvo="pt-BR")
    assert resultado.principal_atualizada is False
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [PT2]
    assert tags.get("LYRICS_LANG") in (None, ["pt"])


def test_local_separadas_upgrade_pt_sem_force_preserva_juntas(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # Separadas ligadas + upgrade PT local sem --force: a principal
    # continua juntas (migração de representação é só com --force),
    # trocando só a tradução vencedora; nenhum campo nasce.
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    (tmp_path / "faixa.lrc").write_text(f"[la:es+pt]\n{ES_PT2}\n", encoding="utf-8")
    resultado = aplicar_derivados_letra(
        arquivo,
        formato="lrc",
        local="embutida",
        idioma_alvo="pt-BR",
        lyrics_separate_translation=True,
    )
    assert resultado.principal_atualizada is True
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [ES_PT2]
    assert tags["LYRICS_LANG"] == ["es+pt"]
    assert "LYRICS-PT" not in tags
    assert "LYRICS-EN" not in tags
    # Idempotência: segunda vez não migra nem altera.
    assert (
        aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", idioma_alvo="pt-BR", lyrics_separate_translation=True
        ).alterou
        is False
    )


def test_local_separadas_upgrade_pt_force_grava_vencedora(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # Com --force separa gravando a tradução VENCEDORA (PT do sidecar)
    # nos tempos do original final; a antiga EN não vira campo.
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    (tmp_path / "faixa.lrc").write_text(f"[la:es+pt]\n{ES_PT2}\n", encoding="utf-8")
    resultado = aplicar_derivados_letra(
        arquivo,
        formato="lrc",
        local="embutida",
        idioma_alvo="pt-BR",
        lyrics_separate_translation=True,
        forcar=True,
    )
    assert resultado.principal_atualizada is True
    assert resultado.campo_traducao == "LYRICS-PT"
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [
        "[00:01.000]Yo te quiero conmigo siempre\n[00:05.000]Eres la persona que esperé"
    ]
    assert tags["LYRICS_LANG"] == ["es+pt"]
    assert tags["LYRICS-PT"] == [PT2]
    assert "LYRICS-EN" not in tags
    # Idempotência nas separadas.
    assert (
        aplicar_derivados_letra(
            arquivo,
            formato="lrc",
            local="embutida",
            idioma_alvo="pt-BR",
            lyrics_separate_translation=True,
            forcar=True,
        ).alterou
        is False
    )


def test_local_ttml_rotulado_pt_versos_en_nao_promove(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # TTML local com tradução EN rotulada pt-BR: a reconciliação pelo
    # texto (a mesma do motor) rebaixa o rótulo antes da classe, então
    # ele não ganha prioridade nem substitui a es+en gravada.
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" '
        'xmlns:ttm="http://www.w3.org/ns/ttml#metadata" xml:lang="es">'
        "<head><metadata>"
        '<ttm:translation type="subtitle" xml:lang="pt-BR" automaticallyCreated="false">'
        '<text for="L1">I love you and I want you with me tonight</text>'
        '<text for="L2">You are the one that I have been waiting for</text>'
        "</ttm:translation></metadata></head>"
        "<body><div>"
        '<p begin="1.000" end="4.000" itunes:key="L1">Yo te quiero conmigo siempre</p>'
        '<p begin="5.000" end="8.000" itunes:key="L2">Eres la persona que esperé</p>'
        "</div></body></tt>"
    )
    (tmp_path / "faixa.ttml").write_text(ttml, encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", idioma_alvo="pt-BR")
    assert resultado.principal_atualizada is False
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [ES_EN2]
    assert tags["LYRICS_LANG"] == ["es+en"]
    # Pendência também não confia no rótulo: destino TTML continua
    # pendente de PT de verdade.
    assert pendencia_traducao_letra(arquivo, destinos={"ttml_arquivo"})["pendente"] is True


def test_local_separadas_campo_pt_vencedora_juntas_e_force(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # Campo PT alternativo é a vencedora: sem --force juntas trocando
    # a tradução (campo preservado); com --force separa original +
    # campo PT já existente, sem gravar a EN antiga.
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    gravar_tags(arquivo, {"LYRICS-PT": PT2})
    aplicar_derivados_letra(
        arquivo, formato="lrc", local="embutida", idioma_alvo="pt-BR", lyrics_separate_translation=True
    )
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [ES_PT2]
    assert tags["LYRICS_LANG"] == ["es+pt"]
    assert tags["LYRICS-PT"] == [PT2]
    assert "LYRICS-EN" not in tags

    arquivo2 = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    gravar_tags(arquivo2, {"LYRICS-PT": PT2})
    aplicar_derivados_letra(
        arquivo2,
        formato="lrc",
        local="embutida",
        idioma_alvo="pt-BR",
        lyrics_separate_translation=True,
        forcar=True,
    )
    tags2 = ler_tags(arquivo2)
    assert tags2["LYRICS"] == [
        "[00:01.000]Yo te quiero conmigo siempre\n[00:05.000]Eres la persona que esperé"
    ]
    assert tags2["LYRICS_LANG"] == ["es+pt"]
    assert tags2["LYRICS-PT"] == [PT2]
    assert "LYRICS-EN" not in tags2


def test_local_ttml_raiz_rotulada_pt_versos_en_traducao_pt(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # Raiz xml:lang=pt-BR mas versos EN e tradução PT de verdade: a
    # reconciliação da raiz libera a tradução PT (sem ela, o pick
    # achava que a música já estava no alvo e descartava a tradução).
    arquivo = _arquivo_com_letra(tmp_path, "es+en", texto=ES_EN2)
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" '
        'xmlns:ttm="http://www.w3.org/ns/ttml#metadata" xml:lang="pt-BR">'
        "<head><metadata>"
        '<ttm:translation type="subtitle" xml:lang="pt-BR" automaticallyCreated="false">'
        '<text for="L1">Eu amo você e quero você comigo</text>'
        '<text for="L2">Você é quem eu esperei</text>'
        "</ttm:translation></metadata></head>"
        "<body><div>"
        '<p begin="1.000" end="4.000" itunes:key="L1">I love you and I want you with me</p>'
        '<p begin="5.000" end="8.000" itunes:key="L2">You are the one I waited for</p>'
        "</div></body></tt>"
    )
    (tmp_path / "faixa.ttml").write_text(ttml, encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", idioma_alvo="pt-BR")
    assert resultado.principal_atualizada is True
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [
        "[00:01.000]I love you and I want you with me\n"
        "[00:01.000]Eu amo você e quero você comigo\n"
        "[00:05.000]You are the one I waited for\n"
        "[00:05.000]Você é quem eu esperei"
    ]
    assert tags["LYRICS_LANG"] == ["en+pt-br"]


def test_local_separadas_alternativa_mesma_classe_nao_apaga_intercalada(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # Campo PT completo divergente vence a intercalada PT parcial da
    # mesma classe: migração separadas com --force continua bloqueada
    # e nenhum verso intercalado some.
    parcial = (
        "[00:01.000]Yo te quiero conmigo siempre\n"
        "[00:01.000]Eu te amo e quero que fique ao meu lado\n"
        "[00:05.000]Eres la persona que esperé"
    )
    arquivo = _arquivo_com_letra(tmp_path, "es+pt", texto=parcial)
    gravar_tags(arquivo, {"LYRICS-PT": PT2})
    aplicar_derivados_letra(
        arquivo,
        formato="lrc",
        local="embutida",
        idioma_alvo="pt-BR",
        lyrics_separate_translation=True,
        forcar=True,
    )
    tags = ler_tags(arquivo)
    assert "Eu te amo e quero que fique ao meu lado" in tags["LYRICS"][0]
    assert tags["LYRICS-PT"] == [PT2]


def test_reconciliar_ttml_colisao_humana_vence_automatica():
    from ultra_core.letras import binilyrics
    from ultra_core.letras.ttml import reconciliar_idiomas_ttml

    # Humana pt parcial + automática rotulada es com versos PT
    # completos: reconciliadas p/ pt, a humana fica (antes de
    # cobertura), com o meta dela.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" '
        'xmlns:ttm="http://www.w3.org/ns/ttml#metadata" xml:lang="en">'
        "<head><metadata>"
        '<ttm:translation type="subtitle" xml:lang="pt" automaticallyCreated="false">'
        '<text for="L1">Eu amo você e quero você comigo</text>'
        "</ttm:translation>"
        '<ttm:translation type="subtitle" xml:lang="es" automaticallyCreated="true">'
        '<text for="L1">Eu amo você e quero você comigo sempre</text>'
        '<text for="L2">Você é quem eu esperei por tanto tempo</text>'
        "</ttm:translation></metadata></head>"
        "<body><div>"
        '<p begin="1.000" end="4.000" itunes:key="L1">I love you and I want you with me</p>'
        '<p begin="5.000" end="8.000" itunes:key="L2">You are the one I waited for</p>'
        "</div></body></tt>"
    )
    doc = reconciliar_idiomas_ttml(binilyrics.parse_ttml(ttml))
    assert list(doc.translations) == ["pt"]
    assert doc.translations["pt"] == {"L1": "Eu amo você e quero você comigo"}
    assert binilyrics.translation_is_automatic(doc, "pt") is False


def test_local_ttml_exporta_traducao_sem_la_detectavel(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # .lrc bilíngue sem [la:] com tradução PT detectável pelo texto:
    # TTML derivado nasce com a tradução (mesma resolução do
    # renderizador), sem promover a classe incerta p/ outros destinos.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    (tmp_path / "faixa.lrc").write_text(
        "[00:01.000]I love you and I want you with me\n"
        "[00:01.000]Eu amo você e quero você comigo\n"
        "[00:05.000]You are the one I waited for\n"
        "[00:05.000]Você é quem eu esperei\n",
        encoding="utf-8",
    )
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="ambos", idioma_alvo="pt-BR")
    assert resultado.ttml_acrescentado is True
    conteudo = (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
    assert 'xml:lang="pt-BR"' in conteudo
    assert "Eu amo você e quero você comigo" in conteudo


def test_local_lrc_dueto_monolingue_preserva_segunda_voz(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # [la:en] com dois versos EN simultâneos (dueto): classificação
    # monolíngue, mas o destino fica protegido -- sobrescrever com a
    # en+pt da principal apagaria os versos exclusivos da segunda voz.
    en_pt = (
        "[00:01.000]I love you and I want you with me\n"
        "[00:01.000]Eu amo você e quero você comigo\n"
        "[00:05.000]You are the one I waited for\n"
        "[00:05.000]Você é quem eu esperei"
    )
    arquivo = _arquivo_com_letra(tmp_path, "en+pt", texto=en_pt)
    (tmp_path / "faixa.lrc").write_text(
        "[la:en]\n"
        "[00:01.000]I love you and I want you with me\n"
        "[00:01.000]And I will stay with you forever\n"
        "[00:05.000]You are the one I waited for\n"
        "[00:05.000]All that I want is to be with you\n",
        encoding="utf-8",
    )
    conteudo_original = (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="ambos", idioma_alvo="pt-BR")
    assert resultado.lrc_atualizado is False
    assert (tmp_path / "faixa.lrc").read_text(encoding="utf-8") == conteudo_original
    assert "And I will stay with you forever" in conteudo_original
    assert ler_tags(arquivo)["LYRICS"] == [en_pt]


def test_reconciliar_ttml_humana_vazia_nao_elimina_automatica():
    from ultra_core.letras import binilyrics
    from ultra_core.letras.ttml import reconciliar_idiomas_ttml

    # Bloco humano pt vazio + automática rotulada es com versos PT:
    # a automática reconciliada p/ pt fica disponível.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" '
        'xmlns:ttm="http://www.w3.org/ns/ttml#metadata" xml:lang="en">'
        "<head><metadata>"
        '<ttm:translation type="subtitle" xml:lang="pt" automaticallyCreated="false">'
        "</ttm:translation>"
        '<ttm:translation type="subtitle" xml:lang="es" automaticallyCreated="true">'
        '<text for="L1">Eu amo você e quero você comigo sempre</text>'
        '<text for="L2">Você é quem eu esperei por tanto tempo</text>'
        "</ttm:translation></metadata></head>"
        "<body><div>"
        '<p begin="1.000" end="4.000" itunes:key="L1">I love you and I want you with me</p>'
        '<p begin="5.000" end="8.000" itunes:key="L2">You are the one I waited for</p>'
        "</div></body></tt>"
    )
    doc = reconciliar_idiomas_ttml(binilyrics.parse_ttml(ttml))
    assert list(doc.translations) == ["pt"]
    assert doc.translations["pt"]["L1"] == "Eu amo você e quero você comigo sempre"
    assert binilyrics.translation_is_automatic(doc, "pt") is True


def test_local_ttml_dueto_sem_la_nao_vira_legenda(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # Dueto EN sem [la:]: segunda voz no mesmo idioma detectado do
    # original não vira tradução TTML (a leitura local a omitiria);
    # exportação bloqueada como classe incerta.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    (tmp_path / "faixa.lrc").write_text(
        "[00:01.000]I love you and I want you with me\n"
        "[00:01.000]And I will stay with you forever\n"
        "[00:05.000]You are the one I waited for\n"
        "[00:05.000]All that I want is to be with you\n",
        encoding="utf-8",
    )
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="ambos", idioma_alvo="pt-BR")
    assert resultado.ttml_acrescentado is False
    assert not (tmp_path / "faixa.ttml").exists()
    assert "classe incerta" in resultado.motivo


def test_local_ttml_escritas_distintas_nao_e_dueto(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # [la:zh-Hant+zh-Hans]: mesma base, escritas distintas declaradas
    # não são dueto -- TTML preserva os dois xml:lang e versos.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    (tmp_path / "faixa.lrc").write_text(
        "[la:zh-Hant+zh-Hans]\n"
        "[00:01.000]我愛你我想和你在一起\n"
        "[00:01.000]我爱你我想和你在一起\n"
        "[00:05.000]你是我等待了很久的人\n"
        "[00:05.000]你是我等待了很久的人啊\n",
        encoding="utf-8",
    )
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="ambos", idioma_alvo="pt-BR")
    assert resultado.ttml_acrescentado is True
    conteudo = (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
    assert 'xml:lang="zh-Hant"' in conteudo
    assert 'xml:lang="zh-Hans"' in conteudo
    assert "我愛你我想和你在一起" in conteudo
    assert "我爱你我想和你在一起" in conteudo


def test_local_ttml_escritas_distintas_ida_e_volta_lrc(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra

    # Ida e volta: LRC zh-Hant+zh-Hans -> TTML -> LRC com alvo padrão
    # mantém a segunda escrita como reserva humana fora do alvo.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    (tmp_path / "faixa.lrc").write_text(
        "[la:zh-Hant+zh-Hans]\n"
        "[00:01.000]我愛你我想和你在一起\n"
        "[00:01.000]我爱你我想和你在一起\n"
        "[00:05.000]你是我等待了很久的人\n"
        "[00:05.000]你是我等待了很久的人啊\n",
        encoding="utf-8",
    )
    ida = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo", idioma_alvo="pt-BR")
    assert ida.ttml_acrescentado is True
    (tmp_path / "faixa.lrc").unlink()
    volta = aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo", idioma_alvo="pt-BR")
    assert volta.lrc_acrescentado is True
    assert volta.bilingue is True
    assert volta.idioma == "zh-hant+zh-hans"
    conteudo = (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
    assert "[la:zh-hant+zh-hans]" in conteudo
    assert "我愛你我想和你在一起" in conteudo
    assert "我爱你我想和你在一起" in conteudo


def test_pick_escrita_pedida_exige_declaracao_e_sem_romanizacao():
    from ultra_core.letras import binilyrics

    def doc_zh(traducoes):
        blocos = "".join(
            '<translation type="subtitle"{} xml:lang="{}"><text for="L1">{}</text></translation>'.format(
                ' automaticallyCreated="true"' if automatica else "", lang, texto
            )
            for lang, texto, automatica in traducoes
        )
        return binilyrics.parse_ttml(
            '<tt xmlns="http://www.w3.org/ns/ttml" '
            'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" xml:lang="zh-Hant">'
            f"<head><metadata><iTunesMetadata><translations>{blocos}</translations>"
            "</iTunesMetadata></metadata></head>"
            '<body><div><p begin="1.000" end="4.000" itunes:key="L1">'
            "我愛你我想和你在一起</p></div></body></tt>"
        )

    # Legenda genérica zh (humana) não substitui a escrita pedida:
    # com opt-in, a automática zh-Hans declarada vence.
    doc = doc_zh([("zh", "我愛你我想和你在一起", False), ("zh-Hans", "我爱你我想和你在一起", True)])
    assert binilyrics.pick_translation_lang(doc, "zh-Hans", automatica_optin=True) == "zh-Hans"
    # Romanização não entra nem quando é o alvo pedido.
    doc_latn = doc_zh([("zh-Latn", "Wǒ ài nǐ", False)])
    assert binilyrics.pick_translation_lang(doc_latn, "zh-Latn", automatica_optin=True) is None


def test_pick_pt_latn_br_e_traducao_valida():
    from ultra_core.letras import binilyrics

    # pt-Latn-BR sobre original EN: Latn é o alfabeto normal do PT,
    # não romanização -- tradução válida no alvo padrão.
    doc = binilyrics.parse_ttml(_ttml_com_traducoes([("pt-Latn-BR", "Eu amo você", False)]))
    assert binilyrics.pick_translation_lang(doc, "pt-BR") == "pt-Latn-BR"


def test_engine_sidecar_dueto_preserva_segunda_voz(tmp_path):
    # Rota do motor: sidecar [la:en] dueto + candidata en+pt humana
    # não sobrescreve o .lrc (apagaria a segunda voz exclusiva).
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    dueto = (
        "[la:en]\n"
        "[00:01.000]I love you and I want you with me\n"
        "[00:01.000]And I will stay with you forever\n"
        "[00:05.000]You are the one I waited for\n"
        "[00:05.000]All that I want is to be with you\n"
    )
    (tmp_path / "faixa.lrc").write_text(dueto, encoding="utf-8")
    engine = _engine(
        {"lrclib": _cand("LRCLIB", "en+pt", True, "humana", EN_PT)},
        lyrics_location="ambos",
    )
    engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert (tmp_path / "faixa.lrc").read_text(encoding="utf-8") == dueto


def test_pick_romanizacao_idioma_so_no_corpo_ttml():
    from ultra_core.letras import binilyrics

    # Idioma só no <body>: ja-Latn é romanização do original ja,
    # não reserva humana p/ o alvo pt-BR.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal">'
        "<head><metadata><iTunesMetadata><translations>"
        '<translation type="subtitle" xml:lang="ja-Latn">'
        '<text for="L1">Kimi ga suki</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
        '<body xml:lang="ja"><div>'
        '<p begin="1.000" end="4.000" itunes:key="L1">君が好き</p>'
        "</div></body></tt>"
    )
    doc = binilyrics.parse_ttml(ttml)
    assert doc.language == "ja"
    assert binilyrics.pick_translation_lang(doc, "pt-BR") is None
    # Original desconhecido: legenda Latn fora do alvo pode ser
    # romanização dele e não entra como reserva.
    doc_sem_idioma = binilyrics.parse_ttml(ttml.replace(' xml:lang="ja"', ""))
    assert doc_sem_idioma.language is None
    assert binilyrics.pick_translation_lang(doc_sem_idioma, "pt-BR") is None


def test_pick_div_sobrescreve_idioma_do_corpo_ttml():
    from ultra_core.letras import binilyrics

    # body pt-BR + div es com todos os versos: idioma efetivo é es
    # (herança, declaração mais próxima vence) e a tradução humana
    # pt-BR continua selecionável no alvo padrão.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal">'
        "<head><metadata><iTunesMetadata><translations>"
        '<translation type="subtitle" xml:lang="pt-BR">'
        '<text for="L1">Eu te amo e quero você comigo</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
        '<body xml:lang="pt-BR"><div xml:lang="es">'
        '<p begin="1.000" end="4.000" itunes:key="L1">Yo te quiero conmigo siempre</p>'
        "</div></body></tt>"
    )
    doc = binilyrics.parse_ttml(ttml)
    assert doc.language == "es"
    assert binilyrics.pick_translation_lang(doc, "pt-BR") == "pt-BR"


def test_pick_caixa_do_idioma_e_legenda_do_proprio_verso():
    from ultra_core.letras import binilyrics

    # pt-BR na raiz + pt-br num verso: mesmo idioma, documento pt e
    # nenhuma reserva entra (original já está no alvo).
    ttml_caixa = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" xml:lang="pt-BR">'
        "<head><metadata><iTunesMetadata><translations>"
        '<translation type="subtitle" xml:lang="en">'
        '<text for="L1">I love you</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
        "<body><div>"
        '<p begin="1.000" end="4.000" itunes:key="L1" xml:lang="pt-br">Eu te amo</p>'
        '<p begin="5.000" end="8.000" itunes:key="L2">Quero você comigo</p>'
        "</div></body></tt>"
    )
    doc_caixa = binilyrics.parse_ttml(ttml_caixa)
    assert (doc_caixa.language or "").lower() == "pt-br"
    assert binilyrics.pick_translation_lang(doc_caixa, "pt-BR") is None

    # Faixa ja+en: legenda ja só sobre o verso ja não traduz nada e
    # não entra como reserva; cobrindo o verso en, entra.
    def doc_misto(cobre):
        return binilyrics.parse_ttml(
            '<tt xmlns="http://www.w3.org/ns/ttml" '
            'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" xml:lang="ja">'
            "<head><metadata><iTunesMetadata><translations>"
            f'<translation type="subtitle" xml:lang="ja">'
            f'<text for="{cobre}">きみがすき</text></translation>'
            "</translations></iTunesMetadata></metadata></head>"
            "<body><div>"
            '<p begin="1.000" end="4.000" itunes:key="L1">君が好き</p>'
            '<p begin="5.000" end="8.000" itunes:key="L2" xml:lang="en">I love you</p>'
            "</div></body></tt>"
        )

    assert binilyrics.pick_translation_lang(doc_misto("L1"), "pt-BR") is None
    assert binilyrics.pick_translation_lang(doc_misto("L2"), "pt-BR") == "ja"


def test_reconciliar_raiz_errada_verso_en_explicito_traducao_parcial():
    from ultra_core.letras import binilyrics
    from ultra_core.letras.ttml import reconciliar_idiomas_ttml

    # Raiz pt-BR errada, versos EN (um herda, outro declara en) e
    # tradução PT parcial só no verso herdado: reconciliação corrige
    # o herdado p/ en e a tradução continua selecionável.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" xml:lang="pt-BR">'
        "<head><metadata><iTunesMetadata><translations>"
        '<translation type="subtitle" xml:lang="pt-BR">'
        '<text for="L1">Eu amo você e quero você comigo</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
        "<body><div>"
        '<p begin="1.000" end="4.000" itunes:key="L1">I love you and I want you with me</p>'
        '<p begin="5.000" end="8.000" itunes:key="L2" xml:lang="en">You are the one I waited for</p>'
        "</div></body></tt>"
    )
    doc = reconciliar_idiomas_ttml(binilyrics.parse_ttml(ttml))
    assert doc.language == "en"
    assert [linha.idioma for linha in doc.lines] == ["en", "en"]
    assert binilyrics.pick_translation_lang(doc, "pt-BR") == "pt-BR"


def test_reconciliar_preserva_verso_pt_explicito_igual_raiz():
    from ultra_core.letras import binilyrics
    from ultra_core.letras.ttml import reconciliar_idiomas_ttml

    # Raiz e 1º verso declaram pt-BR, demais en, texto predominante
    # EN: o verso pt explícito não vira en e a legenda pt que só o
    # repete não entra como tradução.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal" xml:lang="pt-BR">'
        "<head><metadata><iTunesMetadata><translations>"
        '<translation type="subtitle" xml:lang="pt-BR">'
        '<text for="L1">Eu amo você e quero você comigo</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
        "<body><div>"
        '<p begin="1.000" end="4.000" itunes:key="L1" xml:lang="pt-BR">'
        "Eu amo você e quero você comigo</p>"
        '<p begin="5.000" end="8.000" itunes:key="L2" xml:lang="en">'
        "I love you and I want you with me</p>"
        '<p begin="9.000" end="12.000" itunes:key="L3" xml:lang="en">'
        "You are the one I waited for so long</p>"
        "</div></body></tt>"
    )
    doc = reconciliar_idiomas_ttml(binilyrics.parse_ttml(ttml))
    assert [linha.idioma for linha in doc.lines] == ["pt-BR", "en", "en"]
    assert binilyrics.pick_translation_lang(doc, "pt-BR") is None


def test_reconciliar_corpo_com_idioma_errado_traducao_real():
    from ultra_core.letras import binilyrics
    from ultra_core.letras.ttml import reconciliar_idiomas_ttml

    # body pt-BR errado, versos EN herdando e tradução PT real:
    # detecção corrige documento e versos herdados unânimes.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal">'
        "<head><metadata><iTunesMetadata><translations>"
        '<translation type="subtitle" xml:lang="pt-BR">'
        '<text for="L1">Eu amo você e quero você comigo</text>'
        '<text for="L2">Você é quem eu esperei</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
        '<body xml:lang="pt-BR"><div>'
        '<p begin="1.000" end="4.000" itunes:key="L1">I love you and I want you with me</p>'
        '<p begin="5.000" end="8.000" itunes:key="L2">You are the one I waited for</p>'
        "</div></body></tt>"
    )
    doc = reconciliar_idiomas_ttml(binilyrics.parse_ttml(ttml))
    assert doc.language == "en"
    assert [linha.idioma for linha in doc.lines] == ["en", "en"]
    assert binilyrics.pick_translation_lang(doc, "pt-BR") == "pt-BR"


def test_reconciliar_refrao_pt_em_div_preservado():
    from ultra_core.letras import binilyrics
    from ultra_core.letras.ttml import reconciliar_idiomas_ttml

    # body pt-BR, div pt-BR com refrão PT real e outro div com versos
    # EN longos herdando pt-BR: conjunto detecta EN, mas o refrão
    # fica PT e a legenda que só o repete não entra como tradução.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal">'
        "<head><metadata><iTunesMetadata><translations>"
        '<translation type="subtitle" xml:lang="pt-BR">'
        '<text for="L1">Eu amo você e quero você comigo</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
        '<body xml:lang="pt-BR">'
        '<div xml:lang="pt-BR">'
        '<p begin="1.000" end="4.000" itunes:key="L1">Eu amo você e quero você comigo</p>'
        "</div><div>"
        '<p begin="5.000" end="8.000" itunes:key="L2">I love you and I want you with me forever</p>'
        '<p begin="9.000" end="12.000" itunes:key="L3">You are the one I waited for so long</p>'
        "</div></body></tt>"
    )
    doc = reconciliar_idiomas_ttml(binilyrics.parse_ttml(ttml))
    assert [linha.idioma for linha in doc.lines] == ["pt-BR", "en", "en"]
    assert binilyrics.pick_translation_lang(doc, "pt-BR") is None


def test_reconciliar_secoes_curtas_agregado():
    from ultra_core.letras import binilyrics
    from ultra_core.letras.ttml import reconciliar_idiomas_ttml

    # Duas seções curtas EN rotuladas pt-BR: nenhuma atinge o limiar
    # sozinha, juntas detectam EN e a tradução PT completa entra.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal">'
        "<head><metadata><iTunesMetadata><translations>"
        '<translation type="subtitle" xml:lang="pt-BR">'
        '<text for="L1">Fique comigo</text><text for="L2">Eu amo você</text>'
        '<text for="L3">Você e eu</text><text for="L4">Somos um</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
        "<body>"
        '<div xml:lang="pt-BR">'
        '<p begin="1.000" end="2.000" itunes:key="L1">Stay with me</p>'
        '<p begin="3.000" end="4.000" itunes:key="L2">I love you</p></div>'
        '<div xml:lang="pt-BR">'
        '<p begin="5.000" end="6.000" itunes:key="L3">You and I</p>'
        '<p begin="7.000" end="8.000" itunes:key="L4">We are one</p></div>'
        "</body></tt>"
    )
    doc = reconciliar_idiomas_ttml(binilyrics.parse_ttml(ttml))
    assert [linha.idioma for linha in doc.lines] == ["en", "en", "en", "en"]
    assert binilyrics.pick_translation_lang(doc, "pt-BR") == "pt-BR"


def test_reconciliar_refrao_pt_curto_nao_vira_en_no_agregado():
    from ultra_core.letras import binilyrics
    from ultra_core.letras.ttml import reconciliar_idiomas_ttml

    # Duas seções EN curtas + refrão PT curto, todos rotulados pt-BR:
    # agregado corrige as EN, refrão preserva PT e a legenda que só
    # o repete não entra como tradução.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal">'
        "<head><metadata><iTunesMetadata><translations>"
        '<translation type="subtitle" xml:lang="pt-BR">'
        '<text for="L5">Eu te amo</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
        "<body>"
        '<div xml:lang="pt-BR">'
        '<p begin="1.000" end="2.000" itunes:key="L1">Stay with me</p>'
        '<p begin="3.000" end="4.000" itunes:key="L2">I love you</p></div>'
        '<div xml:lang="pt-BR">'
        '<p begin="5.000" end="6.000" itunes:key="L3">You and I</p>'
        '<p begin="7.000" end="8.000" itunes:key="L4">We are one</p></div>'
        '<div xml:lang="pt-BR">'
        '<p begin="9.000" end="10.000" itunes:key="L5">Eu te amo</p></div>'
        "</body></tt>"
    )
    doc = reconciliar_idiomas_ttml(binilyrics.parse_ttml(ttml))
    assert [linha.idioma for linha in doc.lines] == ["en", "en", "en", "en", "pt-BR"]
    assert binilyrics.pick_translation_lang(doc, "pt-BR") is None


def test_reconciliar_vocalizacao_nao_segura_rotulo_errado():
    from ultra_core.letras import binilyrics
    from ultra_core.letras.ttml import reconciliar_idiomas_ttml

    # Seções EN rotuladas pt-BR com vocalização "na na na": a
    # vocalização não conta como evidência PT na triagem local.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal">'
        "<head><metadata><iTunesMetadata><translations>"
        '<translation type="subtitle" xml:lang="pt-BR">'
        '<text for="L2">Fique comigo</text><text for="L4">Você e eu</text>'
        '<text for="L5">Somos um</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
        "<body>"
        '<div xml:lang="pt-BR">'
        '<p begin="1.000" end="2.000" itunes:key="L1">Na na na na</p>'
        '<p begin="3.000" end="4.000" itunes:key="L2">Stay with me</p></div>'
        '<div xml:lang="pt-BR">'
        '<p begin="5.000" end="6.000" itunes:key="L3">Na na na</p>'
        '<p begin="7.000" end="8.000" itunes:key="L4">You and I</p>'
        '<p begin="9.000" end="10.000" itunes:key="L5">We are one</p></div>'
        "</body></tt>"
    )
    doc = reconciliar_idiomas_ttml(binilyrics.parse_ttml(ttml))
    assert binilyrics.pick_translation_lang(doc, "pt-BR") == "pt-BR"


def test_reconciliar_secao_so_vocalizacao_preserva_rotulo():
    from ultra_core.letras import binilyrics
    from ultra_core.letras.ttml import reconciliar_idiomas_ttml

    # Dois blocos EN curtos rotulados pt-BR são corrigidos; o bloco
    # só "Na na na na" preserva pt-BR e a legenda que só o repete
    # não entra como tradução.
    ttml = (
        '<tt xmlns="http://www.w3.org/ns/ttml" '
        'xmlns:itunes="http://music.apple.com/lyric-ttml-internal">'
        "<head><metadata><iTunesMetadata><translations>"
        '<translation type="subtitle" xml:lang="pt-BR">'
        '<text for="L5">Na na na na</text></translation>'
        "</translations></iTunesMetadata></metadata></head>"
        "<body>"
        '<div xml:lang="pt-BR">'
        '<p begin="1.000" end="2.000" itunes:key="L1">Stay with me</p>'
        '<p begin="3.000" end="4.000" itunes:key="L2">I love you</p></div>'
        '<div xml:lang="pt-BR">'
        '<p begin="5.000" end="6.000" itunes:key="L3">You and I</p>'
        '<p begin="7.000" end="8.000" itunes:key="L4">We are one</p></div>'
        '<div xml:lang="pt-BR">'
        '<p begin="9.000" end="10.000" itunes:key="L5">Na na na na</p></div>'
        "</body></tt>"
    )
    doc = reconciliar_idiomas_ttml(binilyrics.parse_ttml(ttml))
    assert [linha.idioma for linha in doc.lines] == ["en", "en", "en", "en", "pt-BR"]
    assert binilyrics.pick_translation_lang(doc, "pt-BR") is None
