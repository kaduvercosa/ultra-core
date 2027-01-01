"""LRC/Neutron no núcleo: padrão embutida, upgrade bilíngue e force local.

Contrato (2026-12-30): ``lyrics_format=lrc``, ``lyrics_location=embutida``
e ``lyrics_word_sync=false`` são o padrão; a principal bilíngue é
intercalada original/tradução com timestamps iguais (Neutron).
``save_lrc`` legado não entra no completar nem vaza destino arquivo com
local embutida. Existente monolíngue + tradução sincronizada sobe para
intercalada sem rebaixar; com ``--force``, TTML/campo separado/
timestamps diferentes convertem localmente quando nenhuma candidata
nova serve. Sidecar ``.lrc`` existente é fonte e, conforme o destino,
completado/subido -- fora do destino, fica intacto. Escolha explícita
ttml/ambos é preservada e nada existente é apagado com vazio.
"""

from __future__ import annotations

import struct
from unittest.mock import MagicMock

import pytest

from ultra_core.configuracao import completar, ler_config, ler_valores
from ultra_core.letras import (
    LyricsCandidate,
    LyricsEngine,
    OpcoesLetra,
    aplicar_derivados_letra,
    letra_de_lrcs,
    renderizar_ttml,
)
from ultra_core.tags.escrita import OpcoesTags, gravar_tags, ler_tags

pytestmark = pytest.mark.unit

ORIGINAL = "[00:01.000]Hello world\n[00:03.000]Again"
TRADUCAO = "[00:01.000]Olá mundo\n[00:03.000]De novo"
INTERCALADA = "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again\n[00:03.000]De novo"
TRADUCAO_TEMPOS_DIFERENTES = "[00:01.400]Olá mundo\n[00:03.400]De novo"
INTERCALADA_TEMPOS_DIFERENTES = (
    "[00:01.000]Hello world\n[00:01.400]Olá mundo\n[00:03.000]Again\n[00:03.400]De novo"
)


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


def ttml_bilingue() -> str:
    estruturada = letra_de_lrcs(ORIGINAL, TRADUCAO, idioma_original="en", idioma_traducao="pt")
    assert estruturada is not None
    return renderizar_ttml(estruturada, fonte="Qobuz")


# ------------------------------------------------------------ configuração
def test_completar_nao_grava_save_lrc(tmp_path):
    caminho = tmp_path / "config.ini"
    caminho.write_text("[tidal]\ndirectory = ~/Musica\n", encoding="utf-8")
    acrescentadas = completar(str(caminho), "tidal")
    texto = caminho.read_text(encoding="utf-8")
    assert "save_lrc" not in acrescentadas
    assert "save_lrc" not in texto
    assert "lyrics_format = lrc" in texto
    assert "lyrics_location = embutida" in texto
    assert "lyrics_word_sync = false" in texto
    valores = ler_valores(ler_config(str(caminho)), "tidal")
    assert valores["save_lrc"] is False


def test_save_lrc_deriva_do_local_e_explicito_antigo_migra(tmp_path):
    caminho = tmp_path / "config.ini"
    # Completar antigo gravou save_lrc=true, mas o local é embutida:
    # a leitura deriva false (destino arquivo não vaza).
    caminho.write_text("[tidal]\nlyrics_location = embutida\nsave_lrc = true\n", encoding="utf-8")
    assert ler_valores(ler_config(str(caminho)), "tidal")["save_lrc"] is False
    caminho.write_text("[tidal]\nlyrics_location = arquivo\n", encoding="utf-8")
    assert ler_valores(ler_config(str(caminho)), "tidal")["save_lrc"] is True
    caminho.write_text("[tidal]\nlyrics_location = ambos\nsave_lrc = false\n", encoding="utf-8")
    assert ler_valores(ler_config(str(caminho)), "tidal")["save_lrc"] is True
    # Explícito antigo sem local: preservado, migra o local.
    caminho.write_text("[tidal]\nsave_lrc = true\n", encoding="utf-8")
    valores = ler_valores(ler_config(str(caminho)), "tidal")
    assert valores["save_lrc"] is True
    assert valores["lyrics_location"] == "ambos"
    # Escolha explícita ttml/ambos preservada.
    caminho.write_text("[tidal]\nlyrics_format = ttml\nlyrics_location = ambos\n", encoding="utf-8")
    valores = ler_valores(ler_config(str(caminho)), "tidal")
    assert (valores["lyrics_format"], valores["lyrics_location"]) == ("ttml", "ambos")


# ------------------------------------------------------------- retroativo
def test_monolingue_mais_campo_sobe_para_intercalada(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": ORIGINAL,
            "LYRICS-PT": TRADUCAO,
            "LYRICS_LANG": "en",
            "LYRICS_SOURCE": "Qobuz",
            "LYRICS_BILINGUAL": "0",
        },
    )
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
    assert resultado.principal_atualizada is True
    assert resultado.bilingue is True
    lidas = ler_tags(arquivo)
    assert lidas["LYRICS"] == [INTERCALADA]
    assert lidas["LYRICS-PT"] == [TRADUCAO]  # campo preservado
    assert lidas["LYRICS_BILINGUAL"] == ["1"]
    assert lidas["LYRICS_LANG"] == ["en+pt"]
    assert not (tmp_path / "faixa.lrc").exists()  # local embutida: sem arquivo
    segunda = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
    assert segunda.alterou is False
    assert ler_tags(arquivo) == lidas


def test_sidecar_bilingue_completa_embutida_e_fica_intacto(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    sidecar = tmp_path / "faixa.lrc"
    conteudo = f"[by:Qobuz]\n[la:en+pt]\n{INTERCALADA}\n"
    sidecar.write_text(conteudo, encoding="utf-8")
    resultado = aplicar_derivados_letra(
        arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True
    )
    assert resultado.principal_acrescentada is True
    lidas = ler_tags(arquivo)
    assert lidas["LYRICS"] == [ORIGINAL]  # separadas; sidecar segue juntas
    assert lidas["LYRICS-PT"] == [TRADUCAO]
    assert sidecar.read_text(encoding="utf-8") == conteudo


def test_sidecar_monolingue_sobe_no_destino_arquivo(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {"LYRICS": INTERCALADA, "LYRICS_LANG": "en+pt", "LYRICS_SOURCE": "Qobuz"},
    )
    sidecar = tmp_path / "faixa.lrc"
    sidecar.write_text(f"[by:Qobuz]\n[la:en]\n{ORIGINAL}\n", encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="ambos")
    assert resultado.lrc_atualizado is True
    texto = sidecar.read_text(encoding="utf-8")
    assert "[la:en+pt]" in texto
    assert INTERCALADA in texto
    # Fora do destino (só embutida), o sidecar monolíngue fica intacto.
    sidecar.write_text(f"[by:Qobuz]\n[la:en]\n{ORIGINAL}\n", encoding="utf-8")
    aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
    assert sidecar.read_text(encoding="utf-8") == f"[by:Qobuz]\n[la:en]\n{ORIGINAL}\n"


def test_ttml_embutido_sobe_principal_e_escolha_ttml_preservada(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    ttml = ttml_bilingue()
    gravar_tags(
        arquivo,
        {"LYRICS": ORIGINAL, "LYRICS_TTML": ttml, "LYRICS_LANG": "en"},
    )
    # Formato ttml explícito: a principal LRC não é tocada.
    resultado_ttml = aplicar_derivados_letra(arquivo, formato="ttml", local="embutida")
    assert resultado_ttml.principal_atualizada is False
    assert ler_tags(arquivo)["LYRICS"] == [ORIGINAL]
    # Formato lrc: converte do TTML local, sem apagar o TTML.
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
    assert resultado.principal_atualizada is True
    lidas = ler_tags(arquivo)
    assert lidas["LYRICS"] == [INTERCALADA]
    assert lidas["LYRICS_TTML"][0].strip() == ttml.strip()


def test_force_converte_timestamps_diferentes(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": ORIGINAL,
            "LYRICS-PT": TRADUCAO_TEMPOS_DIFERENTES,
            "LYRICS_LANG": "en",
            "LYRICS_SOURCE": "Qobuz",
        },
    )
    sem_force = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
    assert sem_force.principal_atualizada is False
    assert ler_tags(arquivo)["LYRICS"] == [ORIGINAL]
    com_force = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", forcar=True)
    assert com_force.principal_atualizada is True
    lidas = ler_tags(arquivo)
    assert lidas["LYRICS"] == [INTERCALADA]  # timestamps iguais
    assert lidas["LYRICS-PT"] == [TRADUCAO_TEMPOS_DIFERENTES]  # campo intacto


def test_force_converte_intercalada_com_timestamps_diferentes(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": INTERCALADA_TEMPOS_DIFERENTES,
            "LYRICS_LANG": "en+pt",
            "LYRICS_SOURCE": "Qobuz",
        },
    )
    sem_force = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
    assert sem_force.principal_atualizada is False
    com_force = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", forcar=True)
    assert com_force.principal_atualizada is True
    assert ler_tags(arquivo)["LYRICS"] == [INTERCALADA]


# ------------------------------------------------------------------ motor
def _engine(candidata):
    engine = LyricsEngine(session=MagicMock(), settings=OpcoesLetra(lyrics_providers=("lrclib",)))
    engine._provider_lrclib = MagicMock(return_value=candidata)
    return engine


def test_motor_nao_rebaixa_monolingue_com_campo_e_converte_local(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": ORIGINAL,
            "LYRICS-PT": TRADUCAO,
            "LYRICS_LANG": "en",
            "LYRICS_SOURCE": "Qobuz",
        },
    )
    candidata = LyricsCandidate(
        text="[00:02.000]Hello world\n[00:04.000]Again",
        source="LRCLIB",
        synchronized=True,
    )
    resultado = _engine(candidata).fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True
    )
    assert resultado["success"] is True
    assert resultado["bilingual"] is True
    lidas = ler_tags(arquivo)
    assert lidas["LYRICS"] == [INTERCALADA]
    # --force sem opt-in: campo exatamente igual à tradução já
    # intercalada sai; a principal bilíngue fica intacta.
    assert "LYRICS-PT" not in lidas
    assert not (tmp_path / "faixa.lrc").exists()


def test_motor_usa_sidecar_quando_nenhuma_candidata_serve(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    sidecar = tmp_path / "faixa.lrc"
    conteudo = f"[by:Qobuz]\n[la:en+pt]\n{INTERCALADA}\n"
    sidecar.write_text(conteudo, encoding="utf-8")
    resultado = _engine(None).fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    assert resultado["embedded_lrc"] is True
    assert ler_tags(arquivo)["LYRICS"] == [INTERCALADA]
    assert sidecar.read_text(encoding="utf-8") == conteudo


def test_motor_force_converte_ttml_quando_nenhuma_candidata_serve(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    ttml = ttml_bilingue()
    gravar_tags(arquivo, {"LYRICS_TTML": ttml})
    resultado = _engine(None).fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["success"] is True
    lidas = ler_tags(arquivo)
    assert lidas["LYRICS"] == [INTERCALADA]
    assert lidas["LYRICS_TTML"][0].strip() == ttml.strip()
    assert not (tmp_path / "faixa.lrc").exists()
    assert not (tmp_path / "faixa.ttml").exists()


def test_upgrade_preserva_word_sync_so_com_escolha_explicita(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    principal = "[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:02.000]♪ ♪ ♪\n[00:03.000]<00:03.000>Again"
    gravar_tags(
        arquivo,
        {
            "LYRICS": principal,
            "LYRICS-PT": TRADUCAO,
            "LYRICS_LANG": "en",
            "LYRICS_SOURCE": "Qobuz",
        },
        opcoes=OpcoesTags(lyrics_word_sync=True),
    )
    sidecar = tmp_path / "faixa.lrc"
    sidecar.write_text(f"[by:Qobuz]\n[la:en]\n{principal}\n", encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="ambos", lyrics_word_sync=True)
    assert resultado.principal_atualizada is True
    assert resultado.lrc_atualizado is True
    esperado = (
        "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
        "[00:01.000]Olá mundo\n"
        "[00:02.000]♪ ♪ ♪\n"
        "[00:03.000]<00:03.000>Again\n"
        "[00:03.000]De novo"
    )
    assert ler_tags(arquivo)["LYRICS"] == [esperado]
    assert esperado in sidecar.read_text(encoding="utf-8")


def test_save_lrc_deriva_de_lyrics_ttml_legado(tmp_path):
    caminho = tmp_path / "config.ini"
    caminho.write_text("[tidal]\nlyrics_ttml = true\n", encoding="utf-8")
    valores = ler_valores(ler_config(str(caminho)), "tidal")
    assert valores["save_lrc"] is True
    assert (valores["lyrics_format"], valores["lyrics_location"]) == ("ambos", "ambos")


def test_motor_legado_arquivo_converte_do_sidecar(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    sidecar = tmp_path / "faixa.lrc"
    sidecar.write_text(f"[by:Qobuz]\n[la:en]\n{ORIGINAL}\n", encoding="utf-8")
    gravar_tags(arquivo, {"LYRICS-PT": TRADUCAO, "LYRICS_LANG": "en"})
    engine = LyricsEngine(
        session=MagicMock(),
        settings=MagicMock(
            lyrics_providers=("lrclib",),
            lyrics_word_sync=False,
            lyrics_translation_lang="pt",
            lyrics_auto_translation=False,
            lyrics_ttml=False,
            only_synced_lyrics=True,
            spec_set=[
                "lyrics_providers",
                "lyrics_word_sync",
                "lyrics_translation_lang",
                "lyrics_auto_translation",
                "lyrics_ttml",
                "only_synced_lyrics",
            ],
        ),
    )
    engine._provider_lrclib = MagicMock(return_value=None)
    resultado = engine.fetch_and_inject(
        arquivo,
        "Artista",
        "Faixa",
        "Álbum",
        quiet=True,
        embed_lyrics=False,
        save_lrc=True,
        forcar=True,
    )
    assert resultado["success"] is True
    assert resultado["saved_external"] is True
    assert INTERCALADA in sidecar.read_text(encoding="utf-8")
    assert "LYRICS" not in ler_tags(arquivo)


def test_padrao_remove_word_sync_da_existente_e_do_force(tmp_path):
    # Neutron é linha por linha: no padrão (lyrics_word_sync=false),
    # conversão e --force removem tags de palavra/letra da existente.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    principal = (
        "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
        "[00:01.000]Olá mundo\n"
        "[00:03.000]<00:03.000>Again\n"
        "[00:03.000]De novo"
    )
    gravar_tags(
        arquivo,
        {"LYRICS": principal, "LYRICS_LANG": "en+pt", "LYRICS_SOURCE": "Qobuz"},
        opcoes=OpcoesTags(lyrics_word_sync=True),  # existente com word tags
    )
    sidecar = tmp_path / "faixa.lrc"
    sidecar.write_text(f"[by:Qobuz]\n[la:en+pt]\n{principal}\n", encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="ambos", forcar=True)
    assert resultado.principal_atualizada is True
    assert resultado.lrc_atualizado is True
    assert ler_tags(arquivo)["LYRICS"] == [INTERCALADA]
    assert "<00:" not in sidecar.read_text(encoding="utf-8")
    assert INTERCALADA in sidecar.read_text(encoding="utf-8")


def test_motor_remove_word_sync_da_candidata_no_padrao(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    candidata = LyricsCandidate(
        text="[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:03.000]Again",
        source="LRCLIB",
        synchronized=True,
        language="en",
    )
    resultado = _engine(candidata).fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    assert ler_tags(arquivo)["LYRICS"] == [ORIGINAL]


def test_motor_preserva_word_sync_com_escolha_explicita(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    texto = "[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:03.000]Again"
    candidata = LyricsCandidate(text=texto, source="LRCLIB", synchronized=True, language="en")
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(lyrics_providers=("lrclib",), lyrics_word_sync=True),
    )
    engine._provider_lrclib = MagicMock(return_value=candidata)
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    assert ler_tags(arquivo)["LYRICS"] == [texto]


def test_automatica_nao_substitui_humana_existente(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": ORIGINAL,
            "LYRICS-PT": TRADUCAO_TEMPOS_DIFERENTES,
            "LYRICS_LANG": "en",
            "LYRICS_SOURCE": "Qobuz",
        },
    )
    sidecar = tmp_path / "faixa.lrc"
    sidecar.write_text(
        "[by:LrcRed]\n[la:en+pt]\n[tr:automatica]\n"
        "[00:01.000]Hello world\n[00:01.000]Olá, mundo automático\n"
        "[00:03.000]Again\n[00:03.000]Novamente automático\n",
        encoding="utf-8",
    )
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
    assert resultado.alterou is False
    assert "humana" in resultado.motivo
    assert ler_tags(arquivo)["LYRICS"] == [ORIGINAL]


def test_conversao_local_respeita_duracao(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    sidecar = tmp_path / "faixa.lrc"
    sidecar.write_text("[by:Qobuz]\n[la:en]\n[09:59.000]Longe demais\n", encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", duracao=180)
    assert resultado.alterou is False
    assert "duração" in resultado.motivo
    assert "LYRICS" not in ler_tags(arquivo)


def test_exportacao_lrc_nova_alinhada_sem_word_sync(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": (
                "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
                "[00:01.400]Olá mundo\n"
                "[00:03.000]Again\n"
                "[00:03.400]De novo"
            ),
            "LYRICS_LANG": "en+pt",
            "LYRICS_SOURCE": "Qobuz",
        },
    )
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo", forcar=True)
    assert resultado.lrc_acrescentado is True
    texto = (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
    assert INTERCALADA in texto
    assert "<00:" not in texto


def test_ttml_da_candidata_lrc_estendido_padrao_linha_e_true_preserva_spans(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    candidata = LyricsCandidate(
        text="[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:03.000]Again",
        source="LRCLIB",
        synchronized=True,
        language="en",
    )
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(lyrics_providers=("lrclib",), lyrics_format="ttml", lyrics_location="embutida"),
    )
    engine._provider_lrclib = MagicMock(return_value=candidata)
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado["success"] is True
    ttml = ler_tags(arquivo)["LYRICS_TTML"][0]
    # Padrão lyrics_word_sync=false: TTML por linha, sem span de palavra.
    assert "00:00:01.300" not in ttml
    assert 'timing="Line"' in ttml
    assert "LYRICS" not in ler_tags(arquivo)
    # Explícito true preserva os spans.
    arquivo_word = flac_minimo(tmp_path / "word.flac")
    candidata_word = LyricsCandidate(
        text="[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:03.000]Again",
        source="LRCLIB",
        synchronized=True,
        language="en",
    )
    engine_word = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(
            lyrics_providers=("lrclib",),
            lyrics_format="ttml",
            lyrics_location="embutida",
            lyrics_word_sync=True,
        ),
    )
    engine_word._provider_lrclib = MagicMock(return_value=candidata_word)
    resultado_word = engine_word.fetch_and_inject(arquivo_word, "Artista", "Faixa", "Álbum", quiet=True)
    assert resultado_word["success"] is True
    assert "00:00:01.300" in ler_tags(arquivo_word)["LYRICS_TTML"][0]


def test_automatica_ttml_nao_troca_sidecar_humano(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(arquivo, {"LYRICS_TTML": ttml_bilingue()})
    # TTML de teste é humano; marca automática no COMMENT não basta:
    # usa sidecar humano intercalado desalinhado + TTML automático.
    from ultra_core.letras import letra_de_lrcs, renderizar_ttml

    automatica = letra_de_lrcs(
        ORIGINAL,
        "[00:01.000]Olá, mundo automático\n[00:03.000]Novamente automático",
        idioma_original="en",
        idioma_traducao="pt",
        tipo_traducao="automatica",
    )
    assert automatica is not None
    gravar_tags(arquivo, {"LYRICS_TTML": renderizar_ttml(automatica, fonte="LrcRed")})
    sidecar = tmp_path / "faixa.lrc"
    humano = (
        "[by:Qobuz]\n[la:en+pt]\n"
        "[00:01.000]Hello world\n[00:01.400]Olá mundo\n"
        "[00:03.000]Again\n[00:03.400]De novo\n"
    )
    sidecar.write_text(humano, encoding="utf-8")
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo")
    assert resultado.alterou is False
    assert sidecar.read_text(encoding="utf-8") == humano


def test_exportacao_monolingue_word_sync_explicito(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    principal = "[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:03.000]Again"
    gravar_tags(
        arquivo,
        {"LYRICS": principal, "LYRICS_LANG": "en"},
        opcoes=OpcoesTags(lyrics_word_sync=True),
    )
    resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="arquivo", lyrics_word_sync=True)
    assert resultado.lrc_acrescentado is True
    assert principal in (tmp_path / "faixa.lrc").read_text(encoding="utf-8")


def test_campo_nos_tempos_da_principal(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": "[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:03.000]Again",
            "LYRICS_LANG": "en",
            "LYRICS_SOURCE": "Qobuz",
        },
    )
    sidecar = tmp_path / "faixa.lrc"
    sidecar.write_text(
        "[by:Qobuz]\n[la:en+pt]\n"
        "[00:02.000]Hello world\n[00:02.000]Olá mundo\n"
        "[00:04.000]Again\n[00:04.000]De novo\n",
        encoding="utf-8",
    )
    resultado = aplicar_derivados_letra(
        arquivo,
        formato="lrc",
        local="embutida",
        lyrics_word_sync=True,
        lyrics_separate_translation=True,
    )
    # Separadas: principal já é o original word; fica byte a byte e
    # o campo nasce nos tempos dela.
    assert resultado.principal_atualizada is False
    assert resultado.campo_acrescentado is True
    lidas = ler_tags(arquivo)
    assert "Olá mundo" not in lidas["LYRICS"][0]  # separadas, sem duplicar
    assert lidas["LYRICS"] == [ORIGINAL]
    assert lidas["LYRICS-PT"] == [TRADUCAO]


def test_campo_nos_tempos_da_principal_no_padrao(tmp_path):
    # Padrão sem word-sync nas separadas: principal original vira
    # linha nos tempos dela e o campo acompanha esses tempos.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": "[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:03.000]Again",
            "LYRICS_LANG": "en",
            "LYRICS_SOURCE": "Qobuz",
        },
    )
    (tmp_path / "faixa.lrc").write_text(
        "[by:Qobuz]\n[la:en+pt]\n"
        "[00:02.000]Hello world\n[00:02.000]Olá mundo\n"
        "[00:04.000]Again\n[00:04.000]De novo\n",
        encoding="utf-8",
    )
    aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True)
    lidas = ler_tags(arquivo)
    assert "[00:01.000]Hello world" in lidas["LYRICS"][0]
    assert "<00:01.000>" not in lidas["LYRICS"][0]
    assert lidas["LYRICS-PT"] == [TRADUCAO]


def test_campo_nao_confunde_versos_simultaneos_sem_traducao(tmp_path):
    from ultra_core.letras import LetraEstruturada, LinhaLetra, renderizar_ttml

    arquivo = flac_minimo(tmp_path / "faixa.flac")
    estruturada = LetraEstruturada(
        linhas=(
            LinhaLetra(texto="Sing with me", inicio_ms=1000),
            LinhaLetra(texto="Hear my voice", inicio_ms=1000),
            LinhaLetra(texto="Again", inicio_ms=3000, traducao="De novo"),
        ),
        idioma_original="en",
        idioma_traducao="pt",
    )
    gravar_tags(arquivo, {"LYRICS_TTML": renderizar_ttml(estruturada, fonte="Qobuz")})
    resultado = aplicar_derivados_letra(
        arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True
    )
    assert resultado.principal_acrescentada is True
    lidas = ler_tags(arquivo)
    assert "Hear my voice" in lidas["LYRICS"][0]
    assert lidas["LYRICS-PT"] == ["[00:03.000]De novo"]
