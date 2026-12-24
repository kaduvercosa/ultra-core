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

import ast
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


def _apis_proibidas(texto: str) -> list[str]:
    # Via AST (nome/atributo usado de verdade), não regex no texto:
    # citar o nome em comentário/docstring/string não é usar a API.
    proibidos = {
        "set_event_loop_policy",
        "get_event_loop_policy",
        "commonprefix",
        "iscoroutinefunction",
        "is_reserved",
        "__loader__",
        "utcnow",
        "get_event_loop",
    }
    achados = []
    for no in ast.walk(ast.parse(texto)):
        nome = None
        if isinstance(no, ast.Attribute):
            nome = no.attr
        elif isinstance(no, ast.Name):
            nome = no.id
        elif isinstance(no, ast.alias):
            nome = (no.asname or no.name).rsplit(".", 1)[-1]
        if nome in proibidos or (nome and re.fullmatch(r"Windows\w*EventLoopPolicy", nome)):
            achados.append(f"{no.lineno}: {nome}")
    return achados


def test_sem_api_removida_ou_deprecada_no_pacote():
    achados = []
    for caminho in sorted((RAIZ / "ultra_core").rglob("*.py")):
        for achado in _apis_proibidas(caminho.read_text(encoding="utf-8")):
            achados.append(f"{caminho.relative_to(RAIZ)}:{achado}")
    assert achados == []


def test_guarda_de_apis_pega_uso_e_ignora_citacao():
    uso = "import os, asyncio\nos.path.commonprefix([])\nasyncio.get_event_loop_policy()\n"
    assert _apis_proibidas(uso) == ["2: commonprefix", "3: get_event_loop_policy"]
    citacao = "# commonprefix e get_event_loop_policy\nX = 'commonprefix get_event_loop()'\n"
    assert _apis_proibidas(citacao) == []


def test_workflow_python_futuro_colavel_sem_mascara():
    caminho = RAIZ / "docs" / "ci-colavel" / "python-futuro.yml"
    texto = caminho.read_text(encoding="utf-8")
    # Destino exato e estado honesto: ativo desde 2026-12-24,
    # modelo idêntico ao workflow que roda.
    assert ".github/workflows/python-futuro.yml" in texto
    assert "ATIVO desde 2026-12-24" in texto
    ativo = RAIZ / ".github" / "workflows" / "python-futuro.yml"
    assert ativo.read_text(encoding="utf-8") == texto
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


def test_workflow_ruff_unificado_modelo_e_ativo():
    """Um só ruff.yml: conferir (lint + formato) e corrigir manual.

    Unificação de 2026-12-24: o Ruff saiu do qualidade.yml (que fica
    com mypy/Vulture) e ganhou o gate de formatação que faltava, sem
    enfraquecer o lint. Modelo e ativo idênticos, triggers só na
    master (branch padrão renomeada; a main antiga não volta).
    """
    modelo = (RAIZ / "docs" / "ci-colavel" / "ruff.yml").read_text(encoding="utf-8")
    ativo = (RAIZ / ".github" / "workflows" / "ruff.yml").read_text(encoding="utf-8")
    assert ativo == modelo
    # Conferir: push/PR/semanal/manual sem corrigir, só leitura.
    assert "branches: [master]" in modelo
    assert "[main" not in modelo and "branches: [main" not in modelo
    assert "run: ruff check ." in modelo
    assert "run: ruff format --check ." in modelo
    assert "contents: read" in modelo
    # Corrigir: só manual com input, imports + autofix + formatação.
    assert "corrigir:" in modelo and "inputs.corrigir" in modelo
    assert "run: ruff check --select I --fix --exit-zero" in modelo
    assert "run: ruff check . --fix --exit-zero" in modelo
    assert "run: ruff format ." in modelo
    assert "contents: write" in modelo
    # Commit com GITHUB_TOKEN não dispara push: o corrigir redispara
    # a validação (ruff/tests/qualidade) na branch após commitar.
    assert "actions: write" in modelo
    assert "gh workflow run ruff.yml" in modelo
    assert "gh workflow run tests.yml" in modelo
    assert "gh workflow run qualidade.yml" in modelo
    assert "gh workflow run tests-crossplatform.yml" in modelo
    # Qualidade sem Ruff: mypy/Vulture continuam bloqueantes lá.
    qualidade = (RAIZ / ".github" / "workflows" / "qualidade.yml").read_text(encoding="utf-8")
    assert "run: ruff" not in qualidade
    assert "pip install ruff" not in qualidade
    assert "run: mypy ultra_core" in qualidade
    assert "run: vulture ultra_core" in qualidade


def test_pre_commit_ruff_rev_e_piso_em_sincronia():
    """Hook local do Ruff em paridade, rev = piso do extra dev.

    Faltava o .pre-commit-config.yaml neste repositório e o piso era
    ruff>=0.6, enquanto o CI já rodava o Ruff mais novo sem pin
    (provado v0.17.8). Rev e piso sobem juntos: divergir derruba
    aqui, não no commit de quem desenvolve.
    """
    config = (RAIZ / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    assert "repo: https://github.com/astral-sh/ruff-pre-commit" in config
    rev = re.search(r"^\s*rev:\s*v(\d+\.\d+\.\d+)\s*$", config, re.MULTILINE)
    assert rev, ".pre-commit-config.yaml sem rev vX.Y.Z"
    assert "- id: ruff-check" in config
    assert "args: [--fix]" in config
    assert "- id: ruff-format" in config
    pyproject = (RAIZ / "pyproject.toml").read_text(encoding="utf-8")
    assert f'"ruff>={rev.group(1)}"' in pyproject
    assert '"pre-commit"' in pyproject


def test_workflow_publicar_wiki_checkout_v7_modelo_e_ativo():
    """Publicar wiki em checkout@v7, modelo idêntico ao ativo.

    Era o último workflow em @v4 (major revisado em 2026-12-24:
    sem pull_request_target/workflow_run e com token explícito,
    nada do major quebra aqui). O sparse checkout só de
    wiki-temp/ e as guardas antes do rsync --delete ficam.
    """
    modelo = (RAIZ / "docs" / "ci-colavel" / "publicar-wiki.yml").read_text(encoding="utf-8")
    ativo = (RAIZ / ".github" / "workflows" / "publicar-wiki.yml").read_text(encoding="utf-8")
    assert ativo == modelo
    assert "uses: actions/checkout@v7" in modelo
    assert "sparse-checkout: wiki-temp" in modelo
    assert "ref: wiki-publicacao-temp" in modelo
    assert "workflow_dispatch" in modelo
    # Nenhum checkout antigo residual em workflow ativo ou modelo.
    for pasta in (RAIZ / ".github" / "workflows", RAIZ / "docs" / "ci-colavel"):
        for arquivo in sorted(pasta.glob("*.yml")):
            texto = arquivo.read_text(encoding="utf-8")
            assert "actions/checkout@v4" not in texto, arquivo


def test_todos_workflows_tem_modelo_colavel_identico():
    """Todo workflow ativo tem modelo em docs/ci-colavel/, idêntico.

    Faltavam tests/qualidade/pypi/changelog (qobuz/tidal já tinham
    todos). Modelo e ativo byte a byte iguais (CRLF de checkout
    Windows normalizado): workflow novo sem modelo, ou edição num
    só dos dois, derruba aqui em vez de virar doc vencida.
    """
    ativos = {caminho.name: caminho for caminho in (RAIZ / ".github" / "workflows").glob("*.yml")}
    modelos = {caminho.name: caminho for caminho in (RAIZ / "docs" / "ci-colavel").glob("*.yml")}
    assert set(modelos) == set(ativos)
    for nome, ativo in sorted(ativos.items()):
        esperado = ativo.read_bytes().replace(b"\r\n", b"\n")
        modelo = modelos[nome].read_bytes().replace(b"\r\n", b"\n")
        assert modelo == esperado, nome
    # Portões que o modelo não pode enfraquecer ao ser colado.
    testes = modelos["tests.yml"].read_text(encoding="utf-8")
    assert '"3.10"' in testes and '"3.15"' in testes
    qualidade = modelos["qualidade.yml"].read_text(encoding="utf-8")
    assert "run: mypy ultra_core" in qualidade
    assert "run: vulture ultra_core" in qualidade
    pypi = modelos["pypi.yml"].read_text(encoding="utf-8")
    assert "uses: ./.github/workflows/tests.yml" in pypi
    assert "needs: testes" in pypi
    changelog = modelos["changelog.yml"].read_text(encoding="utf-8")
    assert "qobuz-dl-ultra/.github/workflows/changelog.yml@" in changelog
    assert "changelog.yml@master" not in changelog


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
