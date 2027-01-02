"""Contrato do mypy completo (2027-01-01): sem baseline, sem ignore.

O engine, os provedores extras e o HTTP resiliente ficaram fora do
mypy via ``ignore_errors`` desde 2026-12-13; a fatia que os tipou
também zerou os ``type: ignore`` de ``ultra_core/`` corrigindo a
causa (assinatura, estreitamento, stubs do tqdm). Este guarda
derruba a suíte se a baseline voltar ou um ignore novo entrar sem
passar pela correção na causa -- o ``warn_unused_ignores`` sozinho
não cobra ignore usado.
"""

from __future__ import annotations

import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def test_mypy_sem_baseline_e_com_corpo_sem_anotacao():
    pyproject = (RAIZ / "pyproject.toml").read_text(encoding="utf-8")
    secao = pyproject.split("[tool.mypy]", 1)[1]
    assert not re.search(r"^ignore_errors\s*=", secao, re.M)
    assert "check_untyped_defs = true" in secao
    assert "warn_unused_ignores = true" in secao
    # Stubs do tqdm no extra dev: sem eles o import volta a ser
    # import-untyped e alguém reintroduz o ignore.
    assert '"types-tqdm"' in pyproject


def test_nenhum_type_ignore_em_ultra_core():
    achados = []
    for caminho in sorted((RAIZ / "ultra_core").rglob("*.py")):
        for numero, linha in enumerate(caminho.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"#\s*type:\s*ignore", linha):
                achados.append(f"{caminho.relative_to(RAIZ)}:{numero}")
    assert achados == []


def test_qualidade_instala_stubs_do_tqdm():
    for rel in (".github/workflows/qualidade.yml", "docs/ci-colavel/qualidade.yml"):
        texto = (RAIZ / rel).read_text(encoding="utf-8")
        assert "types-tqdm" in texto, rel
        assert "mypy ultra_core" in texto, rel


def test_comportamento_das_linhas_que_perderam_ignore():
    # Regressão das correções de tipo: o comportamento é o de antes.
    from ultra_core.atalho import tela_etapa
    from ultra_core.letras.ttml import separar_principal_intercalada
    from ultra_core.plataforma import _habilitar_vt_windows
    from ultra_core.tags import VocabularioServico, urls_do_comentario

    assert tela_etapa("letra", faixa=7) == "Buscando letra · faixa 07"
    assert tela_etapa("esperando", programa="tidal") == "⚠ Tidal lento"
    # Offset não-zero no LRC intercalado continua ambíguo: None.
    assert separar_principal_intercalada("[offset:500]\n[00:01.00]ola\n[00:02.00]mundo") is None
    # Fora do Windows, ligar VT degrada para False sem levantar.
    import sys

    if sys.platform != "win32":
        assert _habilitar_vt_windows() is False
    # Rótulo legado sem slot do registro: URL sai pelo trecho cru,
    # com o comentário em texto ou em lista de valores.
    vocabulario = VocabularioServico(nome_fonte="Loja", links=(("Loja:", "LOJA_URL", "Loja"),))
    assert urls_do_comentario("Loja: https://loja.exemplo/x", vocabulario) == {
        "LOJA_URL": "https://loja.exemplo/x"
    }
    assert urls_do_comentario(["Loja: https://loja.exemplo/y"], vocabulario) == {
        "LOJA_URL": "https://loja.exemplo/y"
    }
