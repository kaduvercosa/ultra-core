"""Matriz ``--force`` das rotas compartilhadas do núcleo.

Critério (Eduardo, 2026-12-30): em qualquer modo, ``--force``
sobrescreve/completa pela configuração atual, sem apagar com vazio
nem rebaixar sem substituto válido; destrutivo exige flag própria;
dry-run não grava; repetir é idempotente. Cada rota compartilhada
tem aqui a sua linha da matriz provada.
"""

from __future__ import annotations

from pathlib import Path

from tests.test_letras_lrc_neutron import flac_minimo as _flac
from ultra_core.letras.ttml import aplicar_derivados_letra
from ultra_core.pipeline import ItemPlano, decisao_existente, selecionar_retry
from ultra_core.tags import OpcoesTags, gravar_tags, ler_tags


def test_download_existente_matriz_force():
    # Completo pula, incompleto completa, --force rebaixa (sobrescreve
    # pela configuração atual); ausente baixa com ou sem force.
    assert decisao_existente(ItemPlano(1, existente="completo")) == "pular"
    assert decisao_existente(ItemPlano(1, existente="incompleto")) == "completar"
    assert decisao_existente(ItemPlano(1, existente="ausente")) == "baixar"
    for existente in ("completo", "incompleto", "ausente"):
        assert decisao_existente(ItemPlano(1, existente=existente, forcar=True)) == "baixar"


def test_retry_so_falha_e_parcial():
    from ultra_core.pipeline import ResultadoPipeline

    resultados = [
        ResultadoPipeline(1, estado="pronta"),
        ResultadoPipeline(2, estado="ja_existia"),
        ResultadoPipeline(3, estado="parcial"),
        ResultadoPipeline(4, estado="falha"),
    ]
    assert selecionar_retry(resultados) == [3, 4]


def test_tags_vazio_nunca_apaga_remocao_e_flag_propria(tmp_path: Path):
    arquivo = _flac(tmp_path / "faixa.flac")
    gravar_tags(arquivo, {"TITLE": "X", "GENRE": "Rock", "COMMENT": "nota"})
    gravar_tags(arquivo, {"GENRE": "", "COMMENT": "", "TITLE": "Y"})
    lidas = ler_tags(arquivo)
    assert lidas["TITLE"] == ["Y"]  # sobrescreve com valor novo
    assert lidas["GENRE"] == ["Rock"]  # vazio não apaga
    assert "nota" in lidas["COMMENT"][0]
    gravar_tags(arquivo, {}, opcoes=OpcoesTags(remover_chaves={"GENRE"}))
    assert "GENRE" not in ler_tags(arquivo)


def test_conversao_local_force_idempotente(tmp_path: Path):
    arquivo = _flac(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {
            "LYRICS": "[00:01.000]one\n[00:03.000]two\n",
            "LYRICS-PT": "[00:01.500]um\n[00:03.500]dois\n",
        },
    )
    primeira = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", forcar=True)
    assert primeira.alterou
    depois = ler_tags(arquivo)
    segunda = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", forcar=True)
    assert not segunda.alterou  # idempotente: sem mudança fantasma
    assert ler_tags(arquivo) == depois
