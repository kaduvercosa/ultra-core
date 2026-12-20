"""Sincronia de versão: código, README, CHANGELOG e SKILL.md dizem o mesmo.

A versão vive em ``ultra_core.__version__`` (o ``pyproject.toml`` a lê de
lá, ``dynamic = ["version"]``) e é repetida à mão em três documentos.
Este teste derruba a suíte quando um deles fica para trás num bump --
foi assim que documento já anunciou versão diferente da publicada.
"""

import re
from pathlib import Path

import pytest

import ultra_core

pytestmark = pytest.mark.unit

RAIZ = Path(__file__).resolve().parents[1]


def _ler(nome: str) -> str:
    return (RAIZ / nome).read_text(encoding="utf-8")


def test_readme_anuncia_a_versao_do_codigo():
    achado = re.search(r"^## O que tem aqui \(([^)]+)\)", _ler("README.md"), re.MULTILINE)
    assert achado, "README sem o título '## O que tem aqui (<versão>)'"
    assert achado.group(1) == ultra_core.__version__


def test_changelog_ultima_secao_datada_e_a_versao_do_codigo():
    # A seção "Em desenvolvimento" fica por cima; a primeira seção com
    # número de versão é a última fechada e tem de ser a do código.
    achado = re.search(r"^## (\d+\.\d+\.\d+) - ", _ler("CHANGELOG.md"), re.MULTILINE)
    assert achado, "CHANGELOG sem seção datada '## X.Y.Z - AAAA-MM-DD'"
    assert achado.group(1) == ultra_core.__version__


def test_skill_registra_a_versao_do_codigo():
    achado = re.search(r"versão `([^`]+)` no código", _ler("SKILL.md"))
    assert achado, "SKILL.md sem o registro 'versão `X.Y.Z` no código' na §1"
    assert achado.group(1) == ultra_core.__version__


def test_pyproject_le_a_versao_do_codigo():
    texto = _ler("pyproject.toml")
    assert 'dynamic = ["version"]' in texto
    assert 'version = { attr = "ultra_core.__version__" }' in texto
