"""Config unificado: tabela comum, migração dos dois programas, get/set/completar."""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path

import pytest

from ultra_core.configuracao import (
    CHAVES_COMUNS,
    ChaveConfig,
    ErroConfig,
    completar,
    definir,
    definir_no_texto,
    ler_config,
    ler_valores,
    obter,
    validar_valor,
)

pytestmark = pytest.mark.unit


def escrever(tmp_path, texto: str) -> str:
    caminho = tmp_path / "config.ini"
    caminho.write_text(texto, encoding="utf-8")
    return str(caminho)


def test_tabela_sem_nomes_duplicados_e_defaults_validos():
    nomes = [chave.nome for chave in CHAVES_COMUNS]
    assert len(nomes) == len(set(nomes))
    for chave in CHAVES_COMUNS:
        if chave.padrao is not None:
            validar_valor(chave, chave.padrao)  # default tem de validar


def test_leitura_defaults_unificados(tmp_path):
    caminho = escrever(tmp_path, "[tidal]\ndirectory = ~/Musica\n")
    valores = ler_valores(ler_config(caminho), "tidal")
    assert valores["directory"] == "~/Musica"
    assert valores["accent_color"] == "95;168;211"
    assert valores["max_workers"] == 3
    assert valores["allow_quality_fallback"] is True
    assert valores["lyrics"] is True
    # Padrão lrc + embutida: save_lrc legado deriva do local (false).
    assert valores["save_lrc"] is False
    assert valores["lyrics_format"] == "lrc"
    assert valores["lyrics_location"] == "embutida"
    assert valores["lyrics_word_sync"] is False
    assert valores["lyrics_translation_lang"] == "pt-BR"
    # Tradução automática é opt-in: desligada por padrão.
    assert valores["lyrics_auto_translation"] is False
    assert valores["embedded_art_size"] == "org"
    assert "quality" not in valores  # default é do serviço


def test_migracao_chaves_do_qobuz(tmp_path):
    caminho = escrever(
        tmp_path,
        "[qobuz]\n"
        "default_quality = 27\n"
        "no_fallback = true\n"
        "fetch_lyrics = true\n"
        "embed_lyrics = false\n"
        "no_lrc_files = true\n"
        "default_folder = ~/QobuzDownloads\n",
    )
    valores = ler_valores(ler_config(caminho), "qobuz")
    assert valores["quality"] == 27
    assert valores["allow_quality_fallback"] is False  # polaridade invertida
    assert valores["lyrics"] is False  # buscava mas não embutia
    assert valores["save_lrc"] is False
    assert valores["directory"] == "~/QobuzDownloads"


def test_migracao_chaves_do_tidal(tmp_path):
    caminho = escrever(
        tmp_path,
        "[tidal]\nquality = 4\ncover_size = 1280\nallow_quality_fallback = false\n",
    )
    valores = ler_valores(ler_config(caminho), "tidal")
    assert valores["quality"] == 4
    assert valores["embedded_art_size"] == "1280"
    assert valores["saved_art_size"] == "1280"
    assert valores["allow_quality_fallback"] is False


def test_chave_nova_manda_sobre_antiga(tmp_path):
    caminho = escrever(
        tmp_path,
        "[qobuz]\nquality = 6\ndefault_quality = 27\nno_fallback = true\nallow_quality_fallback = true\n",
    )
    valores = ler_valores(ler_config(caminho), "qobuz")
    assert valores["quality"] == 6
    assert valores["allow_quality_fallback"] is True


def test_valor_invalido_erro_claro(tmp_path):
    caminho = escrever(tmp_path, "[tidal]\nmax_workers = muitos\n")
    with pytest.raises(ErroConfig, match="max_workers"):
        ler_valores(ler_config(caminho), "tidal")
    caminho = escrever(tmp_path, "[tidal]\nmax_workers = 99\n")
    with pytest.raises(ErroConfig, match="máximo"):
        ler_valores(ler_config(caminho), "tidal")


def test_get_set_preserva_comentarios_e_0600(tmp_path):
    caminho = escrever(
        tmp_path,
        "# meu config\n[qobuz]\n# qualidade\ndefault_quality = 27\nmax_workers = 3\n",
    )
    assert obter(caminho, "qobuz", "quality") == "27"  # migrado no get
    assert obter(caminho, "qobuz", "accent_color") == "95;168;211"  # default
    antigo = definir(caminho, "qobuz", "max_workers", "4")
    assert antigo == "3"
    definir(caminho, "qobuz", "accent_color", "255;100;100")  # cria sozinha
    texto = Path(caminho).read_text(encoding="utf-8")
    assert "# meu config" in texto and "# qualidade" in texto
    assert "max_workers = 4" in texto
    assert "accent_color = 255;100;100" in texto
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(caminho).st_mode) == 0o600


def test_set_valida_e_recusa_sensivel_e_desconhecida(tmp_path):
    caminho = escrever(tmp_path, "[tidal]\nmax_workers = 1\npassword = segredo\n")
    with pytest.raises(ErroConfig, match=r"max_workers|inteiro"):
        definir(caminho, "tidal", "max_workers", "dois")
    with pytest.raises(ErroConfig, match="credencial"):
        definir(caminho, "tidal", "password", "outro")
    with pytest.raises(ErroConfig, match="desconhecida"):
        definir(caminho, "tidal", "chave_inventada", "x")
    definir(caminho, "tidal", "chave_inventada", "x", criar=True)
    assert obter(caminho, "tidal", "password") == "<redacted>"
    with pytest.raises(ErroConfig, match="interactive_layout"):
        definir(caminho, "tidal", "interactive_layout", "banana")


def test_completar_acrescenta_sem_mudar_comportamento(tmp_path):
    caminho = escrever(tmp_path, "[qobuz]\nno_fallback = true\ndirectory = ~/Musica\n")
    antes = ler_valores(ler_config(caminho), "qobuz")
    acrescentadas = completar(caminho, "qobuz")
    depois = ler_valores(ler_config(caminho), "qobuz")
    assert "accent_color" in acrescentadas
    assert "allow_quality_fallback" not in acrescentadas  # antiga presente
    assert "directory" not in acrescentadas  # sem default na tabela
    assert antes == depois
    assert completar(caminho, "qobuz") == []  # idempotente


def test_extras_do_programa(tmp_path):
    extras = [ChaveConfig("video_quality", "escolha", "HIGH", opcoes=("low", "high"))]
    caminho = escrever(tmp_path, "[tidal]\nvideo_quality = low\n")
    valores = ler_valores(ler_config(caminho), "tidal", extras=extras)
    assert valores["video_quality"] == "low"
    with pytest.raises(ErroConfig, match="video_quality"):
        validar_valor("video_quality", "ultra", extras=extras)


def test_accent_color_nomeado_normaliza_para_rgb(tmp_path):
    # Regressão: accent_color = red barrava o login (ErroConfig na
    # leitura). Nome válido em inglês ou pt-BR normaliza para R;G;B.
    for bruto, esperado in [
        ("red", "255;0;0"),
        ("vermelho", "255;0;0"),
        ("azul", "0;0;255"),
        ("Azul-Marinho", "0;0;128"),
        ("salmão", "250;128;114"),
        ("95;168;211", "95;168;211"),  # R;G;B bem formado, idêntico
        ("001;002;003", "001;002;003"),  # idem, zeros à esquerda inclusive
        ("", ""),  # vazio segue vazio (a UI cai no padrão)
    ]:
        caminho = escrever(tmp_path, f"[amazon]\naccent_color = {bruto}\n")
        valores = ler_valores(ler_config(caminho), "amazon")
        assert valores["accent_color"] == esperado, bruto
        assert validar_valor("accent_color", bruto) == esperado, bruto


def test_accent_color_invalido_degrada_com_aviso_sem_bloquear(tmp_path, caplog):
    # Cor é cosmética: inválido nunca levanta -- padrão + aviso no log.
    for bruto in ["lixo", "300;0;0", "1;2", "red!"]:
        caminho = escrever(tmp_path, f"[amazon]\naccent_color = {bruto}\n")
        with caplog.at_level(logging.WARNING, logger="ultra_core.configuracao"):
            valores = ler_valores(ler_config(caminho), "amazon")
        assert valores["accent_color"] == "95;168;211", bruto
        assert "accent_color inválido" in caplog.text
        caplog.clear()
        assert validar_valor("accent_color", bruto) == "95;168;211", bruto


def test_set_accent_color_nomeado_grava_rgb_canonico(tmp_path):
    caminho = escrever(tmp_path, "[amazon]\nmax_workers = 1\n")
    definir(caminho, "amazon", "accent_color", "red")
    assert "accent_color = 255;0;0" in Path(caminho).read_text(encoding="utf-8")
    definir(caminho, "amazon", "accent_color", "95;168;211")
    assert "accent_color = 95;168;211" in Path(caminho).read_text(encoding="utf-8")


def test_definir_no_texto_nao_apaga_opcao_recuada_seguinte():
    # Continuação é recuo MAIOR que o da chave: opção seguinte com o
    # mesmo recuo (config todo recuado) não pode sumir na troca.
    texto = "[qobuz]\n    max_workers = 3\n    quality = 27\n"
    novo, antigo = definir_no_texto(texto, "qobuz", "max_workers", "4")
    assert antigo == "3"
    assert "max_workers = 4" in novo
    assert "quality = 27" in novo


def test_definir_no_texto_remove_continuacao_apos_branco():
    # Branco/comentário no meio não encerra a continuação: a parte
    # recuada depois deles é do valor antigo e sai junto.
    texto = "[qobuz]\nuser_auth_token = parte1\n\n    parte2\n# comentário\n    parte3\nquality = 27\n"
    novo, _antigo = definir_no_texto(texto, "qobuz", "user_auth_token", "novo")
    assert "parte2" not in novo and "parte3" not in novo
    # Comentário do usuário entre continuações fica no arquivo.
    assert "# comentário" in novo
    assert "quality = 27" in novo


def test_toda_chave_comum_tem_descricao_e_completar_explica(tmp_path):
    # Inventário: nenhuma opção do config.ini sem explicação; o
    # completar grava a descrição como comentário no próprio arquivo.
    sem_descricao = [c.nome for c in CHAVES_COMUNS if not c.descricao.strip()]
    assert sem_descricao == []
    caminho = tmp_path / "config.ini"
    caminho.write_text("[qobuz]\n", encoding="utf-8")
    acrescentadas = completar(str(caminho), "qobuz")
    texto = caminho.read_text(encoding="utf-8")
    tabela = {c.nome: c for c in CHAVES_COMUNS}
    for nome in acrescentadas:
        assert f"# {nome}: {tabela[nome].descricao}" in texto
    assert completar(str(caminho), "qobuz") == []  # idempotente


def test_completar_extras_iterador_e_descricao_multilinha(tmp_path):
    from ultra_core.configuracao import ChaveConfig

    caminho = tmp_path / "config.ini"
    caminho.write_text("[qobuz]\n", encoding="utf-8")
    extras = iter([ChaveConfig("extra_x", "bool", "true", descricao="primeira linha\nsegunda linha")])
    acrescentadas = completar(str(caminho), "qobuz", extras=extras)
    assert "extra_x" in acrescentadas
    texto = caminho.read_text(encoding="utf-8")
    assert "# extra_x: primeira linha\n# segunda linha" in texto
    ler_config(str(caminho))  # continua INI válido
