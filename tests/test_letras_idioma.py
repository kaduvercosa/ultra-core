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


# ------------------------------------------------------------ TTML xml:lang
def test_ttml_pt_rotulada_en_sai_pt_br():
    from ultra_core.letras.ttml import renderizar_ttml

    estruturada = letra_de_lrcs(PT_LRC, idioma_original="en")
    ttml = renderizar_ttml(estruturada)
    assert 'xml:lang="pt-BR"' in ttml
    assert 'xml:lang="en"' not in ttml


def test_ttml_en_real_continua_en_e_pt_sem_regiao_vira_pt_br():
    from ultra_core.letras.ttml import renderizar_ttml

    assert 'xml:lang="en"' in renderizar_ttml(letra_de_lrcs(EN_LRC, idioma_original="en"))
    assert 'xml:lang="pt-BR"' in renderizar_ttml(letra_de_lrcs(PT_LRC, idioma_original="pt"))
    assert 'xml:lang="pt-PT"' in renderizar_ttml(letra_de_lrcs(PT_LRC, idioma_original="pt-PT"))


def test_ttml_bilingue_xml_lang_original_e_traducao_separados():
    from ultra_core.letras.ttml import renderizar_ttml

    estruturada = letra_de_lrcs(
        EN_LRC, PT_LRC, idioma_original="en", idioma_traducao="en", tipo_traducao="humana"
    )
    ttml = renderizar_ttml(estruturada)
    assert 'itunes:timing="Line" xml:lang="en"' in ttml
    assert '<ttm:translation type="subtitle" xml:lang="pt-BR"' in ttml


def test_ttml_unknown_sem_evidencia_sem_xml_lang():
    from ultra_core.letras.ttml import renderizar_ttml

    estruturada = letra_de_lrcs("[00:01.000]la la la\n[00:02.000]oh oh oh", idioma_original="")
    assert "xml:lang" not in renderizar_ttml(estruturada)
    # Unknown com texto PT confiante: detecta e sai pt-BR.
    assert 'xml:lang="pt-BR"' in renderizar_ttml(letra_de_lrcs(PT_LRC, idioma_original=""))


# ------------------------------------------------------- duração da candidata
def _consultar_com_duracao(engine, candidata, duracao):
    engine._provider_teste = lambda query: candidata
    return engine._consultar_fonte(
        "_provider_teste", LyricsQuery(artist="A", track="T", album="", duration=duracao), None
    )


def test_candidata_duracao_divergente_rejeitada():
    # Último verso aos 3:30 numa faixa de 3:00: outra versão, não grava.
    longa = LyricsCandidate(
        text="[00:01.000]começo\n[03:30.000]verso depois do fim",
        source="Teste",
        synchronized=True,
        language="pt",
    )
    assert _consultar_com_duracao(_engine(), longa, 180) is None


def test_candidata_dentro_da_tolerancia_aceita():
    # Fade/intro: último verso 4 s depois do fim nominal (folga de 5 s).
    dentro = LyricsCandidate(
        text=PT_LRC + "\n[03:04.000]eu não quero mais ficar sem você",
        source="Teste",
        synchronized=True,
        language="pt",
    )
    aceita = _consultar_com_duracao(_engine(), dentro, 180)
    assert aceita is not None
    # Mais curta que a faixa (outro longo) também não é rejeitada.
    curta = LyricsCandidate(text=PT_LRC, source="Teste", synchronized=True, language="pt")
    assert _consultar_com_duracao(_engine(), curta, 300) is not None
    # Sem duração conhecida, nada a checar.
    assert _consultar_com_duracao(_engine(), dentro, None) is not None


def test_candidata_ttml_fim_alem_da_faixa_rejeitada():
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra

    estruturada = LetraEstruturada(
        linhas=(
            LinhaLetra(texto="começo", inicio_ms=1000, fim_ms=3000),
            LinhaLetra(texto="verso tardio", inicio_ms=179000, fim_ms=210000),
        ),
        idioma_original="pt",
    )
    candidata = LyricsCandidate(
        text="[00:01.000]começo\n[02:59.000]verso tardio",
        source="Teste",
        synchronized=True,
        language="pt",
        estruturada=estruturada,
    )
    assert _consultar_com_duracao(_engine(), candidata, 180) is None


# ---------------------------------------------- apontamentos do devin (PR #85)
def test_opcoes_letra_posicional_publicado_preservado():
    # Terceiro posicional continua lyrics_translation_lang.
    opcoes = OpcoesLetra((), False, "")
    assert opcoes.lyrics_translation_lang == ""
    assert opcoes.only_synced_lyrics is True
    assert OpcoesLetra(only_synced_lyrics=False).only_synced_lyrics is True


def test_refrao_vocalizacao_nao_rotula_pt():
    # Versos japoneses + "na na na" não viram PT (nem pulam tradução).
    texto = (
        "[00:01.000]君の声が聞こえる夜に\n"
        "[00:05.000]星空の下で待っている\n"
        "[00:09.000]Na na na na na na\n"
        "[00:13.000]Na na na na na na"
    )
    candidata = LyricsCandidate(text=texto, source="LRCLIB", synchronized=True, language="unknown")
    assert _engine()._reconciliar_idioma(candidata).language == "unknown"


def test_traducao_coreana_refrao_ingles_nao_vira_en_no_ttml():
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, letra_de_ttml, renderizar_ttml

    estruturada = LetraEstruturada(
        linhas=(
            LinhaLetra(
                texto="Hello world again",
                inicio_ms=1000,
                traducao="너의 목소리가 들리는 밤에 별빛 아래에서 기다리고 있어",
            ),
            LinhaLetra(
                texto="I love you and I will always be with you",
                inicio_ms=5000,
                traducao="I love you and I will always be with you",
            ),
            LinhaLetra(
                texto="Stay with me tonight",
                inicio_ms=9000,
                traducao="오늘 밤 내 곁에 있어 줘 영원히 함께하고 싶어",
            ),
        ),
        idioma_original="en",
        idioma_traducao="ko",
        tipo_traducao="humana",
    )
    ttml = renderizar_ttml(estruturada)
    assert '<ttm:translation type="subtitle" xml:lang="ko"' in ttml
    relida = letra_de_ttml(ttml, idioma_traducao="ko")
    assert relida is not None and relida.bilingue


def test_palavra_alem_do_fim_rejeitada():
    candidata = LyricsCandidate(
        text="[02:59.000]<02:59.000>verso <03:10.000>tardio",
        source="Teste",
        synchronized=True,
        language="pt",
    )
    assert _consultar_com_duracao(_engine(), candidata, 180) is None


def test_ttml_incompativel_nao_bloqueia_alternativa_da_fonte():
    # BetterLyrics: Apple devolve TTML longo demais, QQ tem o certo.
    from ultra_core.letras.provedores_extra import ExtraLyricsProviders

    ttml_longo = (
        '<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="pt"><body><div>'
        '<p begin="1.000" end="3.000">começo</p>'
        '<p begin="209.000" end="210.000">verso de outra versão</p>'
        "</div></body></tt>"
    )
    lrc_certo = (
        '<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="pt"><body><div>'
        '<p begin="1.000" end="3.000">eu não quero mais ficar sem você aqui</p>'
        '<p begin="5.000" end="8.000">meu amor eu estou com você para sempre</p>'
        "</div></body></tt>"
    )

    class Resposta:
        def __init__(self, texto):
            self.status_code = 200
            self.text = texto

    class Sessao:
        def get(self, url, **kwargs):
            return Resposta(ttml_longo if "/qq/" not in url else lrc_certo)

    provedores = ExtraLyricsProviders(
        session=Sessao(),
        settings=OpcoesLetra(),
        candidate_factory=lambda text, source, synced, **kw: LyricsCandidate(text, source, synced, **kw),
        bilingual_builder=lambda original, traducao: original,
    )
    candidata = provedores.betterlyrics(LyricsQuery(artist="A", track="T", album="", duration=180))
    assert candidata is not None
    assert "outra versão" not in candidata.text


def test_retroativo_principal_plana_exporta_ttml_embutido_sincronizado(tmp_path):
    from ultra_core.letras.ttml import aplicar_derivados_letra, renderizar_ttml
    from ultra_core.tags.escrita import gravar_tags

    arquivo = flac_minimo(tmp_path / "faixa.flac")
    ttml = renderizar_ttml(letra_de_lrcs(PT_LRC, idioma_original="pt"))
    gravar_tags(arquivo, {"LYRICS_TTML": ttml})
    from mutagen.flac import FLAC

    audio = FLAC(arquivo)
    audio["LYRICS"] = "eu não quero mais ficar sem você"  # plana de outro programa
    audio.save()
    resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="arquivo")
    assert resultado.ttml_acrescentado is True
    assert (tmp_path / "faixa.ttml").read_text(encoding="utf-8").strip() == ttml.strip()
    # Principal plana continua intacta, sem campo derivado dela.
    assert ler_tags(arquivo)["LYRICS"] == ["eu não quero mais ficar sem você"]


def test_vocalizacao_token_externo_nao_trava():
    import time

    from ultra_core.letras.mxm_traducao import is_vocable_only

    inicio = time.monotonic()
    assert is_vocable_only("a" * 200 + "b") is False
    assert time.monotonic() - inicio < 1
    assert is_vocable_only("la la la") is True
    assert is_vocable_only("ohhh yeah") is True


def test_vocalizacoes_comuns_continuam_vocalizacao():
    from ultra_core.letras.mxm_traducao import is_vocable_only

    for linha in ("Ooh ooh", "aah aah", "yea yea", "woa woa", "oooh", "aaah"):
        assert is_vocable_only(linha) is True, linha
