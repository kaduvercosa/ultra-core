"""Encoding UTF-8 na delegação e APIs removidas/deprecadas (2026-12-24).

Regressão do Windows cp1252: o pai roda com
``PYTHONIOENCODING=cp1252`` (simula o locale que corrompia acento/
emoji/``—``) e o filho -- programa dono delegado, sonda de versão e
captura -- tem de entregar UTF-8 mesmo assim, porque quem delega
pede ``PYTHONIOENCODING=utf-8`` e decodifica ``encoding="utf-8"``,
``errors="replace"``. O CI não força PYTHONUTF8/PYTHONIOENCODING
(isso mascararia o comportamento real); a simulação é aqui.

APIs removidas/deprecadas: busca no pacote inteiro pelos nomes que
somem/mudam entre 3.10 e 3.15 -- achado novo derruba o teste em vez
de quebrar só no Python novo do semanal.
"""

from __future__ import annotations

import os
import pathlib
import re
import sys
import warnings

import pytest

from ultra_core.orquestrador import programas

RAIZ = pathlib.Path(__file__).resolve().parent.parent
TEXTO = "KATSEYE — WILD · ÁLBUM 🎵 ção"


def test_capturado_filho_utf8_sob_pai_cp1252(monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    codigo, saida, _erro = programas.executar_capturado([sys.executable, "-c", f"print({TEXTO!r})"])
    assert codigo == 0
    assert saida.strip() == TEXTO


def test_versao_filho_utf8_sob_pai_cp1252(monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    # Comando novo (fora do cache da sonda): imprime a "versão" com
    # acento/emoji; sem pedir UTF-8 ao filho, a decodificação UTF-8
    # do pai receberia bytes cp1252 e devolveria �/mojibake.
    programas._IMPORT_OK.clear()
    comando = [sys.executable, "-c", f"print({TEXTO!r}) # versao-encoding"]
    assert programas.versao(comando) == TEXTO


def test_sonda_filho_utf8_sob_pai_cp1252(monkeypatch, tmp_path):
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    resultado = programas._sondar(
        [sys.executable, "-c", f"print({TEXTO!r})"],
        str(tmp_path),
        {**os.environ, "PYTHONIOENCODING": "cp1252"},
    )
    assert resultado == (True, "", TEXTO)


def test_ambiente_delegado_pede_utf8_mesmo_sem_extras(monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    assert programas._ambiente_extra(None)["PYTHONIOENCODING"] == "utf-8"
    assert programas._ambiente_extra({"X": "1"})["PYTHONIOENCODING"] == "utf-8"
    # Extra não sobrescreve o contrato UTF-8 da delegação.
    forcado = programas._ambiente_extra({"PYTHONIOENCODING": "cp1252"})
    assert forcado["PYTHONIOENCODING"] == "utf-8"


def test_sem_api_removida_ou_deprecada_no_pacote():
    padroes = [
        r"set_event_loop_policy",
        r"Windows\w*EventLoopPolicy",
        r"iscoroutinefunction",
        r"is_reserved",
        r"__loader__",
        r"utcnow",
        r"get_event_loop\s*\(",
    ]
    achados = []
    for caminho in sorted((RAIZ / "ultra_core").rglob("*.py")):
        texto = caminho.read_text(encoding="utf-8")
        for padrao in padroes:
            if re.search(padrao, texto):
                achados.append(f"{caminho.relative_to(RAIZ)}: {padrao}")
    assert achados == []


def test_workflow_python_futuro_colavel_sem_mascara():
    caminho = RAIZ / "docs" / "ci-colavel" / "python-futuro.yml"
    texto = caminho.read_text(encoding="utf-8")
    # Destino exato e estado honesto: modelo, não ativo.
    assert ".github/workflows/python-futuro.yml" in texto
    assert "NÃO está ativo" in texto
    # Só semanal/manual: nenhum minuto novo em PR/push.
    assert "schedule:" in texto and "workflow_dispatch:" in texto
    assert "pull_request" not in texto
    assert "\n  push:" not in texto
    # 3.15t free-threaded, 3.16-dev allow-failure, warning restrito
    # ao pacote, instalação mínima só com wheels no 3.15.
    assert "freethreaded: true" in texto
    assert '"3.16-dev"' in texto
    assert "continue-on-error: true" in texto
    # Filtro do pytest por regex (raiz + submódulos); o -W do
    # interpretador casa só o módulo exato e deixaria submódulo fora.
    assert "filterwarnings=error::DeprecationWarning:^ultra_core(\\.|$)" in texto
    assert "-W error" not in texto
    assert "--only-binary=:all:" in texto
    assert "pip install --only-binary=:all: . " in texto
    assert ".[covers" not in texto and ".[all]" not in texto
    # Sem máscara de encoding no CI (nem neste modelo, nem no
    # cross-platform ativo): forçar UTF-8 esconderia o cp1252 real.
    for nome in ("python-futuro.yml", "tests-crossplatform.yml"):
        modelo = (RAIZ / "docs" / "ci-colavel" / nome).read_text(encoding="utf-8")
        assert "PYTHONUTF8:" not in modelo
        assert "PYTHONIOENCODING:" not in modelo
    # Se Eduardo colar, o ativo tem de ser idêntico ao modelo
    # (normalizando CRLF de checkout Windows).
    colado = RAIZ / ".github" / "workflows" / "python-futuro.yml"
    if colado.exists():
        ativo = colado.read_bytes().replace(b"\r\n", b"\n")
        assert ativo == texto.encode("utf-8")


def test_filtro_deprecation_cobre_submodulo_e_nao_dependencia():
    """A regex do workflow futuro reprova o pacote, não a dependência."""
    with warnings.catch_warnings():
        warnings.simplefilter("always")
        warnings.filterwarnings("error", category=DeprecationWarning, module=r"^ultra_core(\.|$)")
        for nome in ("ultra_core", "ultra_core.orquestrador.programas"):
            with pytest.raises(DeprecationWarning):
                exec(
                    "import warnings; warnings.warn('x', DeprecationWarning)",
                    {"__name__": nome},
                )
        # Dependência (nome fora do pacote) não vira erro.
        with warnings.catch_warnings(record=True) as registradas:
            warnings.simplefilter("always")
            warnings.filterwarnings("error", category=DeprecationWarning, module=r"^ultra_core(\.|$)")
            exec(
                "import warnings; warnings.warn('x', DeprecationWarning)",
                {"__name__": "httpx._client"},
            )
        assert len(registradas) == 1
