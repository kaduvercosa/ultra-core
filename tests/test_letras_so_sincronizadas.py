"""Só letra sincronizada, em qualquer hipótese.

Regra absoluta (2027-01-01): ``only_synced_lyrics=false`` antigo não
reabre a plana (nem a nativa), o ``completar`` o corrige para
``true``, a cascata/entrega/sidecar/retroativo descartam
plana/TTML sem tempos e não achar sincronizada nunca apaga letra já
gravada -- existente plana não completa, só sobe com sincronizada.
Word-by-word desativado por padrão (``lyrics_word_sync=false`` na
ausência/config exemplo/docs); explícito ``true`` é preservado.
"""

from __future__ import annotations

import struct
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ultra_core.configuracao import CHAVES_COMUNS, completar, definir, ler_config, ler_valores, obter
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine, LyricsQuery
from ultra_core.letras.provedores import OpcoesLetra
from ultra_core.letras.ttml import (
    LetraEstruturada,
    LinhaLetra,
    aplicar_derivados_letra,
    gravar_sidecar_ttml,
    renderizar_ttml,
)
from ultra_core.tags.escrita import gravar_tags, ler_tags

pytestmark = pytest.mark.unit

SINCRONIZADA = "[00:01.000]Hello world\n[00:03.000]Again"
PLANA = "Hello world\nAgain"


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


def gravar_existente(arquivo, tags):
    """Existente de outro programa, direto no mutagen (tags recusa plana)."""
    from mutagen.flac import FLAC

    audio = FLAC(arquivo)
    for chave, valor in tags.items():
        audio[chave] = valor
    audio.save()


def estruturada_plana():
    return LetraEstruturada(
        linhas=(LinhaLetra(texto="Hello world", traducao="Olá mundo"),),
        idioma_original="en",
        idioma_traducao="pt",
        tipo_traducao="humana",
    )


# --------------------------------------------------------------- config
def test_chave_comum_padrao_ligado():
    chave = next(c for c in CHAVES_COMUNS if c.nome == "only_synced_lyrics")
    assert (chave.tipo, chave.padrao) == ("bool", "true")
    assert chave.entra_no_completar is True


def test_leitura_sem_chave_usa_padrao_true(tmp_path):
    caminho = tmp_path / "config.ini"
    caminho.write_text("[qobuz]\n", encoding="utf-8")
    valores = ler_valores(ler_config(str(caminho)), "qobuz")
    assert valores["only_synced_lyrics"] is True
    assert obter(str(caminho), "qobuz", "only_synced_lyrics") == "true"


def test_completar_acrescenta_faltante_com_true(tmp_path):
    caminho = tmp_path / "config.ini"
    caminho.write_text("[tidal]\nmax_workers = 3\n", encoding="utf-8")
    acrescentadas = completar(str(caminho), "tidal")
    assert "only_synced_lyrics" in acrescentadas
    assert "only_synced_lyrics = true" in caminho.read_text(encoding="utf-8")


def test_false_antigo_nao_reabre_e_completar_corrige(tmp_path):
    caminho = tmp_path / "config.ini"
    caminho.write_text("[deezer]\nonly_synced_lyrics = false\n", encoding="utf-8")
    # Leitura já trata como true antes de qualquer correção no arquivo.
    assert ler_valores(ler_config(str(caminho)), "deezer")["only_synced_lyrics"] is True
    assert obter(str(caminho), "deezer", "only_synced_lyrics") == "true"
    acrescentadas = completar(str(caminho), "deezer")
    assert "only_synced_lyrics" in acrescentadas
    texto = caminho.read_text(encoding="utf-8")
    assert "only_synced_lyrics = true" in texto
    assert "only_synced_lyrics = false" not in texto
    # Definir false também grava true: a chave não reabre a plana.
    definir(str(caminho), "deezer", "only_synced_lyrics", "false")
    assert "only_synced_lyrics = true" in caminho.read_text(encoding="utf-8")
    assert obter(str(caminho), "deezer", "only_synced_lyrics") == "true"


def test_word_sync_false_na_ausencia_e_true_explicito_preservado(tmp_path):
    caminho = tmp_path / "config.ini"
    caminho.write_text("[qobuz]\n", encoding="utf-8")
    chave = next(c for c in CHAVES_COMUNS if c.nome == "lyrics_word_sync")
    assert (chave.tipo, chave.padrao) == ("bool", "false")
    assert ler_valores(ler_config(str(caminho)), "qobuz")["lyrics_word_sync"] is False
    assert obter(str(caminho), "qobuz", "lyrics_word_sync") == "false"
    acrescentadas = completar(str(caminho), "qobuz")
    assert "lyrics_word_sync" in acrescentadas
    assert "lyrics_word_sync = false" in caminho.read_text(encoding="utf-8")
    # Explícito true fica: completar não sobrescreve a escolha.
    caminho.write_text("[qobuz]\nlyrics_word_sync = true\n", encoding="utf-8")
    completar(str(caminho), "qobuz")
    assert "lyrics_word_sync = true" in caminho.read_text(encoding="utf-8")
    assert ler_valores(ler_config(str(caminho)), "qobuz")["lyrics_word_sync"] is True
    assert obter(str(caminho), "qobuz", "lyrics_word_sync") == "true"


# -------------------------------------------------------------- contrato
def test_opcoes_letra_false_antigo_normalizado_e_word_padrao_false():
    assert OpcoesLetra().only_synced_lyrics is True
    assert OpcoesLetra(only_synced_lyrics=False).only_synced_lyrics is True
    opcoes = OpcoesLetra()
    assert opcoes.lyrics_auto_translation is False
    assert (opcoes.lyrics_format, opcoes.lyrics_location) == ("lrc", "embutida")
    # Word-by-word desativado por padrão; explícito true preservado.
    assert opcoes.lyrics_word_sync is False
    assert OpcoesLetra(lyrics_word_sync=True).lyrics_word_sync is True


def _engine(settings=None):
    return LyricsEngine(session=MagicMock(), settings=settings)


def _consultar(engine, candidata):
    engine._provider_teste = lambda query: candidata
    return engine._consultar_fonte("_provider_teste", LyricsQuery(artist="A", track="T", album=""), None)


def test_candidata_plana_descartada_no_padrao():
    engine = _engine()
    assert engine._somente_sincronizadas() is True
    plana = LyricsCandidate(text=PLANA, source="Teste", synchronized=False)
    assert _consultar(engine, plana) is None
    # Mesmo se a fonte mentir o synchronized, sem timestamp não passa.
    mentirosa = LyricsCandidate(text=PLANA, source="Teste", synchronized=True)
    assert _consultar(engine, mentirosa) is None


def test_settings_antigo_sem_atributo_cai_no_padrao_true():
    antigo = SimpleNamespace(lyrics_providers=(), lyrics_word_sync=False, lyrics_translation_lang="pt")
    engine = _engine(settings=antigo)
    assert engine._somente_sincronizadas() is True
    plana = LyricsCandidate(text=PLANA, source="Teste", synchronized=False)
    assert _consultar(engine, plana) is None


def test_false_explicito_nao_libera_plana_na_cascata_do_nucleo():
    engine = _engine(settings=OpcoesLetra(only_synced_lyrics=False))
    assert engine._somente_sincronizadas() is True
    plana = LyricsCandidate(text=PLANA, source="Teste", synchronized=False)
    assert _consultar(engine, plana) is None


def test_candidata_sincronizada_aceita():
    for settings in (None, OpcoesLetra(only_synced_lyrics=False)):
        engine = _engine(settings=settings)
        candidata = LyricsCandidate(text=SINCRONIZADA, source="Teste", synchronized=True)
        aceita = _consultar(engine, candidata)
        assert aceita is not None
        assert "[00:01.000]Hello world" in aceita.text


# ------------------------------------------------------------ TTML plano
def test_estruturada_plana_nao_alimenta_ttml_nem_campo():
    candidata = LyricsCandidate(
        text=SINCRONIZADA,
        source="Teste",
        synchronized=True,
        language="en+pt",
        bilingual=True,
        estruturada=estruturada_plana(),
    )
    derivada = LyricsEngine._estruturada_da_candidata(candidata)
    # Deriva do texto sincronizado, nunca da estruturada sem tempos.
    assert derivada is not None and derivada.sincronizada
    assert derivada.campo_traducao is None


def test_candidata_so_plana_sem_estruturada_derivavel():
    candidata = LyricsCandidate(text=PLANA, source="Teste", synchronized=False)
    assert LyricsEngine._estruturada_da_candidata(candidata) is None


def test_inject_ttml_sem_tempos_recusado_e_existente_preservado(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(arquivo, {"LYRICS": SINCRONIZADA, "LYRICS_TTML": "<tt>existente</tt>"})
    engine = _engine()
    ttml_plano = renderizar_ttml(estruturada_plana())
    assert 'itunes:timing="None"' in ttml_plano
    assert engine._inject_metadata(arquivo, "", texto_ttml=ttml_plano) is False
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [SINCRONIZADA]
    assert tags["LYRICS_TTML"] == ["<tt>existente</tt>"]


def test_inject_principal_sincronizada_com_ttml_plano_grava_so_principal(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    engine = _engine()
    ttml_plano = renderizar_ttml(estruturada_plana())
    assert engine._inject_metadata(arquivo, SINCRONIZADA, source="Teste", texto_ttml=ttml_plano) is True
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [SINCRONIZADA]
    assert "LYRICS_TTML" not in tags


def test_sidecar_ttml_plano_recusado_sempre(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    assert gravar_sidecar_ttml(arquivo, estruturada_plana()) is False
    assert gravar_sidecar_ttml(arquivo, estruturada_plana(), only_synced_lyrics=False) is False
    assert not (tmp_path / "faixa.ttml").exists()


def test_retroativo_plana_nao_gera_derivados_e_preserva_existente(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(
        arquivo,
        {
            "LYRICS": PLANA,
            "LYRICS-PT": "Olá mundo\nDe novo",
            "LYRICS_LANG": "en",
            "LYRICS_SOURCE": "Teste",
        },
    )
    resultado = aplicar_derivados_letra(arquivo, formato="ambos", local="ambos")
    assert resultado.ttml_acrescentado is False
    assert resultado.ttml_embutido_acrescentado is False
    assert resultado.campo_acrescentado is False
    assert "only_synced_lyrics" in resultado.motivo
    assert not (tmp_path / "faixa.ttml").exists()
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [PLANA]  # existente intacta
    assert tags["LYRICS-PT"] == ["Olá mundo\nDe novo"]
    assert "LYRICS_TTML" not in tags
    # False antigo também não gera derivado plano nenhum.
    liberado = aplicar_derivados_letra(arquivo, formato="ambos", local="ambos", only_synced_lyrics=False)
    assert liberado.ttml_embutido_acrescentado is False
    assert liberado.ttml_acrescentado is False
    assert "LYRICS_TTML" not in ler_tags(arquivo)
    assert ler_tags(arquivo)["LYRICS"] == [PLANA]


# ------------------------------------------------- existente nunca apaga
def test_sem_sincronizada_nao_apaga_letra_existente(tmp_path, monkeypatch):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(arquivo, {"LYRICS": SINCRONIZADA, "LYRICS_SOURCE": "Teste"})
    engine = _engine(settings=OpcoesLetra(lyrics_providers=("lrclib",)))
    monkeypatch.setattr(
        engine.session,
        "get",
        lambda *a, **k: MagicMock(status_code=200, json=lambda: {"plainLyrics": PLANA}),
        raising=False,
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is False
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [SINCRONIZADA]
    assert not (tmp_path / "faixa.lrc").exists()
