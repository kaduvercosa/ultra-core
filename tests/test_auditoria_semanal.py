"""Contrato da auditoria semanal compartilhada (tools/auditoria_semanal.py).

O script roda no repositório chamador sem instalar o ultra-core, então
o teste carrega o arquivo por caminho, como o workflow reutilizável faz.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

RAIZ = Path(__file__).resolve().parent.parent


def _carregar() -> ModuleType:
    caminho = RAIZ / "tools" / "auditoria_semanal.py"
    spec = importlib.util.spec_from_file_location("auditoria_semanal", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


auditoria = _carregar()


def _repo(tmp_path: Path, *, versao: str = "1.2.3", nome: str = "programa-ultra") -> Path:
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "{nome}"\nversion = "{versao}"\ndependencies = ["ultra-core>=0.10.6,<0.11"]\n',
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text(f"# Programa\n\nVersão {versao} publicada.\n", encoding="utf-8")
    (tmp_path / "SKILL.md").write_text(f"# Memória\n\nVersão {versao}.\n", encoding="utf-8")
    return tmp_path


def test_repo_limpo_sem_achados(tmp_path: Path) -> None:
    assert auditoria.auditar(_repo(tmp_path)) == []


def test_docs_sem_a_versao_atual_e_docs_ausente(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "README.md").write_text("# Programa\n\nVersão 1.0.0 publicada.\n", encoding="utf-8")
    (raiz / "SKILL.md").unlink()
    achados = auditoria.auditar(raiz)
    tipos = {(a["tipo"], a["arquivo"]) for a in achados}
    assert ("versao-docs", "README.md") in tipos
    assert ("docs", "SKILL.md") in tipos
    assert all(a["motivo"] and a["melhoria"] for a in achados)


def test_versao_dinamica_no_init(tmp_path: Path) -> None:
    raiz = _repo(tmp_path, nome="ultra-core")
    (raiz / "pyproject.toml").write_text(
        '[project]\nname = "ultra-core"\ndynamic = ["version"]\n', encoding="utf-8"
    )
    pacote = raiz / "ultra_core"
    pacote.mkdir()
    (pacote / "__init__.py").write_text('__version__ = "1.2.3"\n', encoding="utf-8")
    assert auditoria.versao_projeto(raiz) == "1.2.3"
    assert auditoria.auditar(raiz) == []


def test_marcadores_com_evidencia_arquivo_linha(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "modulo.py").write_text("# TODO: resolver depois\nvalor = 1  # FIXME\n", encoding="utf-8")
    achados = [a for a in auditoria.auditar(raiz) if a["tipo"] == "marcadores"]
    assert len(achados) == 1
    assert achados[0]["evidencia"] == ["modulo.py:1", "modulo.py:2"]


def test_marcador_em_string_nao_e_pendencia(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "modulo.py").write_text(
        'isrc = "BR-XXX-26-00001"\n# TODO: pendência de verdade\n', encoding="utf-8"
    )
    achados = [a for a in auditoria.auditar(raiz) if a["tipo"] == "marcadores"]
    assert len(achados) == 1
    assert achados[0]["evidencia"] == ["modulo.py:2"]


def test_contradicao_de_versao_do_pypi(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "README.md").write_text(
        "# Programa\n\nA 1.2.3 está publicada. Quem instala do PyPI recebe a 1.2.2 publicada.\n",
        encoding="utf-8",
    )
    achados = [a for a in auditoria.auditar(raiz) if a["tipo"] == "versao-docs"]
    assert len(achados) == 1
    assert "1.2.2" in achados[0]["motivo"]


def test_pypi_anterior_com_codigo_nao_lancado_e_legitimo(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "README.md").write_text(
        "# Programa\n\nVersão 1.2.3 preparada na master; o PyPI serve a 1.2.2.\n", encoding="utf-8"
    )
    assert auditoria.auditar(raiz) == []


def test_registro_historico_nao_e_contradicao(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "SKILL.md").write_text(
        "# Memória\n\nVersão 1.2.3 publicada no PyPI.\n\n"
        "## 5. Registro de alterações\n\n"
        "| 2026-01-01 | fatia antiga; PyPI segue 1.2.0 |\n"
        "| 2026-01-02 | outra fatia; PyPI segue 1.2.1 |\n",
        encoding="utf-8",
    )
    assert auditoria.auditar(raiz) == []


def test_workflow_sem_permissions_e_branch_movel(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    pasta = raiz / ".github" / "workflows"
    pasta.mkdir(parents=True)
    (pasta / "ci.yml").write_text(
        "name: CI\non: push\njobs:\n  teste:\n    uses: dono/repo/.github/workflows/x.yml@master\n",
        encoding="utf-8",
    )
    motivos = [a["motivo"] for a in auditoria.auditar(raiz) if a["tipo"] == "workflow"]
    assert any("permissions" in motivo for motivo in motivos)
    assert any("branch móvel" in motivo for motivo in motivos)


def test_pin_ultra_core_sem_faixa(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "pyproject.toml").write_text(
        '[project]\nname = "programa-ultra"\nversion = "1.2.3"\ndependencies = ["ultra-core"]\n',
        encoding="utf-8",
    )
    assert [a["tipo"] for a in auditoria.auditar(raiz)] == ["pin"]


def test_relatorio_e_json(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "modulo.py").write_text("# TODO: resolver\n", encoding="utf-8")
    saida = tmp_path / "saida" / "relatorio-auditoria.md"
    assert auditoria.main(["--raiz", str(raiz), "--saida", str(saida)]) == 0
    relatorio = saida.read_text(encoding="utf-8")
    assert "**Motivo:**" in relatorio and "**Melhoria:**" in relatorio
    assert "`modulo.py:1`" in relatorio
    achados = json.loads((saida.parent / "achados.json").read_text(encoding="utf-8"))
    assert achados[0]["tipo"] == "marcadores"


def test_workflows_da_auditoria_com_modelo_colavel() -> None:
    for nome in ("auditoria-reutilizavel.yml", "auditoria-semanal.yml"):
        ativo = (RAIZ / ".github" / "workflows" / nome).read_bytes()
        modelo = (RAIZ / "docs" / "ci-colavel" / nome).read_bytes()
        assert ativo == modelo
    reutilizavel = (RAIZ / ".github" / "workflows" / "auditoria-reutilizavel.yml").read_text(encoding="utf-8")
    assert "workflow_call:" in reutilizavel
    assert "job.workflow_sha" in reutilizavel
    assert "uses: kaduvercosa/ultra-core" not in reutilizavel
    # Base auditada é sempre a branch padrão e commit humano no PR de
    # auditoria nunca é descartado por force-push da rodada seguinte.
    assert "ref: ${{ github.event.repository.default_branch }}" in reutilizavel
    assert "origin/$branch" in reutilizavel
    assert "git apply" in reutilizavel
    # Worktree limpo: checkout com árvore suja carregaria as correções.
    assert "git worktree add" in reutilizavel
    # Branch com commit humano e sem PR aberto é preservada; rodada
    # usa branch datada, sem ressuscitar mudança de PR fechado.
    assert "auditoria/semanal-$(date +%Y%m%d%H%M%S)" in reutilizavel
    # PR datado aberto é reutilizado (sem duplicar), emenda do commit
    # do bot conta como humano (autor e committer) e patch parcial já
    # presente não bloqueia a parte nova; build/docker redisparados.
    assert 'test("^auditoria/semanal(-[0-9]{14})?$")' in reutilizavel
    assert "isCrossRepository" in reutilizavel
    assert "app/github-actions" in reutilizavel
    assert "pr_manual" in reutilizavel
    assert "'%ae %ce'" in reutilizavel
    assert 'grep -Fvx -- "$bot $bot"' in reutilizavel
    assert "ruff-patches" in reutilizavel
    assert "build.yml docker.yml" in reutilizavel
    chamador = (RAIZ / ".github" / "workflows" / "auditoria-semanal.yml").read_text(encoding="utf-8")
    assert 'cron: "0 12 * * 1"' in chamador
    assert "workflow_dispatch:" in chamador


def test_assincronicidade_bloqueios_pools_e_to_thread(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    pacote = raiz / "programa"
    pacote.mkdir()
    (pacote / "modulo.py").write_text(
        "import asyncio\n"
        "import shutil\n"
        "import subprocess\n"
        "import time\n"
        "from concurrent.futures import ThreadPoolExecutor\n"
        "from pathlib import Path\n"
        "\n"
        "def _limpar(pasta):\n"
        "    shutil.rmtree(pasta)\n"
        "\n"
        "def _texto(valor):\n"
        "    return ' '.join(valor.replace('a', 'b').split())\n"
        "\n"
        "async def _outra():\n"
        "    return 1\n"
        "\n"
        "async def baixar(caminho, itens):\n"
        "    time.sleep(1)\n"
        "    subprocess.run(['ffmpeg'])\n"
        "    dados = Path(caminho).read_bytes()\n"
        "    _limpar(caminho)\n"
        "    _texto('a b')\n"
        "    loop = asyncio.get_running_loop()\n"
        "    await loop.run_in_executor(None, _limpar, caminho)\n"
        "    await asyncio.to_thread(_outra)\n"
        "    fila = asyncio.Queue()\n"
        "    pool = ThreadPoolExecutor()\n"
        "    asyncio.create_task(_outra())\n"
        "    await asyncio.gather(*[_outra() for _ in itens])\n"
        "    return dados, fila, pool\n",
        encoding="utf-8",
    )
    achados, metricas = auditoria.auditar_assincronicidade(raiz)
    tipos = {a["tipo"] for a in achados}
    assert {
        "async-bloqueio",
        "async-io-sincrono",
        "async-bloqueio-indireto",
        "async-pool-padrao",
        "async-pool-sem-teto",
        "async-fila-sem-teto",
        "async-task-sem-referencia",
        "async-offload-errado",
        "async-concorrencia-sem-teto",
    } <= tipos
    # Helper puro com str.replace/join não é bloqueio (falso positivo).
    evidencias = " ".join(e for a in achados for e in a.get("evidencia", []))
    assert "_texto" not in evidencias
    assert metricas["funcoes_async"] == 2
    assert metricas["offloads_to_thread_rodar"] == 2
    relatorio = auditoria.relatorio_markdown(achados, metricas)
    assert "foco" in relatorio and "Inventário async" in relatorio
    assert "Funções async: 2" in relatorio


def test_async_correto_nao_gera_achado(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    pacote = raiz / "programa"
    pacote.mkdir()
    (pacote / "modulo.py").write_text(
        "import asyncio\n"
        "import shutil\n"
        "\n"
        "def _limpar(pasta):\n"
        "    shutil.rmtree(pasta)\n"
        "\n"
        "async def baixar(pasta, itens):\n"
        "    semaforo = asyncio.Semaphore(3)\n"
        "    fila = asyncio.Queue(maxsize=6)\n"
        "    await asyncio.to_thread(_limpar, pasta)\n"
        "    async with semaforo:\n"
        "        await asyncio.gather(*[fila.put(item) for item in itens])\n"
        "    tarefa = asyncio.create_task(fila.get())\n"
        "    return await tarefa\n",
        encoding="utf-8",
    )
    achados, metricas = auditoria.auditar_assincronicidade(raiz)
    assert achados == []
    assert metricas["semaforos"] == 1 and metricas["filas_com_teto"] == 1


def test_registro_historico_qualquer_numeracao(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "SKILL.md").write_text(
        "# Memória\n\nVersão 1.2.3 publicada no PyPI.\n\n"
        "## 13. Registro de alterações\n\n"
        "| 2026-01-01 | fatia antiga; PyPI segue 1.2.0 |\n",
        encoding="utf-8",
    )
    assert auditoria.auditar(raiz) == []


def test_pypi_em_citacao_quebrada_e_negacao(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    # Citação Markdown dividindo a frase: contradição tem que aparecer.
    (raiz / "README.md").write_text(
        "# Programa\n\n> A 1.2.3 está publicada no PyPI.\n"
        "> Quem instala do PyPI recebe\n> a 1.2.2 publicada.\n",
        encoding="utf-8",
    )
    achados = [a for a in auditoria.auditar(raiz) if a["tipo"] == "versao-docs"]
    assert len(achados) == 1 and "1.2.2" in achados[0]["motivo"]
    # Negação: código ainda não publicado + PyPI anterior é legítimo.
    (raiz / "README.md").write_text(
        "# Programa\n\nA 1.2.3 ainda não foi publicada; o PyPI serve a 1.2.2.\n",
        encoding="utf-8",
    )
    assert auditoria.auditar(raiz) == []


def test_async_path_cache_e_artwork_str(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    pacote = raiz / "programa"
    pacote.mkdir()
    (pacote / "modulo.py").write_text(
        "from pathlib import Path\n"
        "\n"
        "def _obter(cache: CacheCompartilhado | None, chave):\n"
        "    return cache.obter(chave) if cache else None\n"
        "\n"
        "async def buscar(root, artwork: str, cache):\n"
        "    root_path = Path(root)\n"
        "    if not root_path.is_dir():\n"
        "        return None\n"
        "    url = artwork.replace('100x100bb', '600x600bb')\n"
        "    return url, _obter(cache, 'k')\n",
        encoding="utf-8",
    )
    achados, _metricas = auditoria.auditar_assincronicidade(raiz)
    evidencias = " ".join(e for a in achados for e in a.get("evidencia", []))
    assert "root_path.is_dir" in evidencias
    assert "_obter" in evidencias
    assert "artwork.replace" not in evidencias


def test_pypi_foi_publicada_markdown(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "README.md").write_text(
        "# Programa\n\nA **1.2.3** foi publicada no PyPI. Quem instala do PyPI recebe a 1.2.2.\n",
        encoding="utf-8",
    )
    achados = [a for a in auditoria.auditar(raiz) if a["tipo"] == "versao-docs"]
    assert len(achados) == 1
    (raiz / "README.md").write_text(
        "# Programa\n\nA **1.2.3** não foi publicada; o PyPI serve a 1.2.2.\n",
        encoding="utf-8",
    )
    assert auditoria.auditar(raiz) == []


def test_publicada_no_github_nao_e_pypi(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "README.md").write_text(
        "# Programa\n\nA 1.2.3 foi publicada no GitHub; o PyPI serve a 1.2.2.\n",
        encoding="utf-8",
    )
    assert auditoria.auditar(raiz) == []
    (raiz / "README.md").write_text(
        "# Programa\n\nA 1.2.3 foi publicada no PyPI; o PyPI serve a 1.2.2.\n",
        encoding="utf-8",
    )
    assert [a["tipo"] for a in auditoria.auditar(raiz)] == ["versao-docs"]


def test_publicada_github_e_pypi_conta(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "README.md").write_text(
        "# Programa\n\nA 1.2.3 foi publicada no GitHub e no PyPI; o PyPI serve a 1.2.2.\n",
        encoding="utf-8",
    )
    assert [a["tipo"] for a in auditoria.auditar(raiz)] == ["versao-docs"]


def test_publicada_github_pypi_segue_anterior(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "README.md").write_text(
        "# Programa\n\nA 1.2.3 foi publicada no GitHub e no PyPI segue a 1.2.2.\n",
        encoding="utf-8",
    )
    assert auditoria.auditar(raiz) == []


def test_excecao_async_justificada_sai_dos_achados_e_aparece_no_relatorio(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    pacote = raiz / "programa"
    pacote.mkdir()
    arquivo = pacote / "modulo.py"
    arquivo.write_text(
        "import time\n"
        "\n"
        "async def aguardar():\n"
        "    # async-audit: accept[async-bloqueio] — o runtime legado exige execução na thread principal\n"
        "    time.sleep(0.01)\n",
        encoding="utf-8",
    )

    achados, metricas = auditoria.auditar_assincronicidade(raiz)

    assert achados == []
    assert metricas["excecoes_async"] == [
        "programa/modulo.py:5 async-bloqueio — o runtime legado exige execução na thread principal"
    ]
    relatorio = auditoria.relatorio_markdown(achados, metricas)
    assert "Exceções async justificadas" in relatorio
    assert "runtime legado exige execução na thread principal" in relatorio


def test_excecao_async_sem_motivo_nao_suprime_achado(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    pacote = raiz / "programa"
    pacote.mkdir()
    (pacote / "modulo.py").write_text(
        "import time\n"
        "\n"
        "async def aguardar():\n"
        "    # async-audit: accept[async-bloqueio]\n"
        "    time.sleep(0.01)\n",
        encoding="utf-8",
    )

    achados, metricas = auditoria.auditar_assincronicidade(raiz)

    assert any(a["tipo"] == "async-bloqueio" for a in achados)
    assert metricas["excecoes_async"] == []


def test_excecao_async_de_outra_categoria_nao_suprime_achado(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    pacote = raiz / "programa"
    pacote.mkdir()
    (pacote / "modulo.py").write_text(
        "import time\n"
        "\n"
        "async def aguardar():\n"
        "    # async-audit: accept[async-io-sincrono] — o runtime legado exige execução na thread principal\n"
        "    time.sleep(0.01)\n",
        encoding="utf-8",
    )

    achados, metricas = auditoria.auditar_assincronicidade(raiz)

    assert any(a["tipo"] == "async-bloqueio" for a in achados)
    assert metricas["excecoes_async"] == []


def test_excecoes_async_cobrem_todos_os_detectores(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    pacote = raiz / "programa"
    pacote.mkdir()
    (pacote / "modulo.py").write_text(
        "import asyncio\n"
        "from concurrent.futures import ThreadPoolExecutor\n"
        "\n"
        "async def _trabalho():\n"
        "    return 1\n"
        "\n"
        "async def executar():\n"
        "    # async-audit: accept[async-fila-sem-teto] — fila temporária de um produtor serializado\n"
        "    fila = asyncio.Queue()\n"
        "    # async-audit: accept[async-pool-sem-teto] — limite externo já restringe workers\n"
        "    pool = ThreadPoolExecutor()\n"
        "    loop = asyncio.get_running_loop()\n"
        "    # async-audit: accept[async-pool-padrao] — chamada curta sem acesso ao pool de disco do app\n"
        "    await loop.run_in_executor(None, lambda: None)\n"
        "    # async-audit: accept[async-offload-errado] — teste documenta wrapper antigo ainda suportado\n"
        "    await asyncio.to_thread(_trabalho)\n"
        "    return fila, pool\n",
        encoding="utf-8",
    )

    achados, metricas = auditoria.auditar_assincronicidade(raiz)

    assert achados == []
    assert {item.split()[1] for item in metricas["excecoes_async"]} == {
        "async-fila-sem-teto",
        "async-pool-sem-teto",
        "async-pool-padrao",
        "async-offload-errado",
    }


def test_exemplo_de_excecao_em_docstring_nao_e_comentario(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    pacote = raiz / "programa"
    pacote.mkdir()
    (pacote / "modulo.py").write_text(
        "import time\n"
        "\n"
        "async def aguardar():\n"
        '    """Exemplo:\n'
        '    # async-audit: accept[async-bloqueio] — texto de documentação, não supressão real."""\n'
        "    time.sleep(0.01)\n",
        encoding="utf-8",
    )

    achados, metricas = auditoria.auditar_assincronicidade(raiz)

    assert any(a["tipo"] == "async-bloqueio" for a in achados)
    assert metricas["excecoes_async"] == []


def test_excecao_async_usa_linha_fisica_com_separador_unicode(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    pacote = raiz / "programa"
    pacote.mkdir()
    (pacote / "modulo.py").write_text(
        '"""Documentação inicial\n'
        "texto\u2028continua\n"
        'fim\n"""\n'
        "import asyncio\n"
        "\n"
        "async def processar():\n"
        "    fila_local = asyncio.Queue()  # async-audit: accept[async-fila-sem-teto] — acesso serializado\n"
        "    fila_de_entrada = asyncio.Queue()\n",
        encoding="utf-8",
    )

    achados, metricas = auditoria.auditar_assincronicidade(raiz)

    filas = [a for a in achados if a["tipo"] == "async-fila-sem-teto"]
    assert len(filas) == 1
    assert filas[0]["evidencia"] == ["programa/modulo.py:9 asyncio.Queue() sem maxsize"]
    assert metricas["excecoes_async"] == ["programa/modulo.py:8 async-fila-sem-teto — acesso serializado"]


# --- Novidades externas (buscador falso, sem rede) --------------------


def _buscador_falso(respostas: dict[str, object]):  # type: ignore[no-untyped-def]
    def buscar(url: str, metodo: str = "GET", carga: object = None) -> object:
        for prefixo, resposta in respostas.items():
            if url.startswith(prefixo):
                if isinstance(resposta, Exception):
                    raise resposta
                return resposta
        raise AssertionError(f"URL inesperada no teste: {url}")

    return buscar


def _pypi(versao: str, *, pura: bool = True, requer_python: str = ">=3.10") -> dict[str, object]:
    arquivo = f"pacote-{versao}-py3-none-any.whl" if pura else f"pacote-{versao}-cp312-cp312-win_amd64.whl"
    return {
        "info": {
            "version": versao,
            "requires_python": requer_python,
            "project_urls": {"Changelog": "https://exemplo.invalid/changelog"},
        },
        "urls": [{"filename": arquivo}],
    }


def _repo_novidades(tmp_path: Path) -> Path:
    raiz = _repo(tmp_path)
    (raiz / "pyproject.toml").write_text(
        '[project]\nname = "programa-ultra"\nversion = "1.2.3"\n'
        'dependencies = ["httpx>=0.26", "mutagen>=1.45,<2", "compilado>=1.0"]\n'
        "[project.optional-dependencies]\n"
        "speed = [\"rapidfuzz; sys_platform != 'ios'\"]\n"
        'dev = ["pytest>=8"]\n'
        '[build-system]\nrequires = ["setuptools>=77"]\n',
        encoding="utf-8",
    )
    return raiz


def _respostas_base() -> dict[str, object]:
    return {
        "https://pypi.org/pypi/httpx/json": _pypi("0.28.1"),
        "https://pypi.org/pypi/mutagen/json": _pypi("2.0.0"),
        "https://pypi.org/pypi/compilado/json": _pypi("1.1.0", pura=False, requer_python=">=3.11"),
        "https://pypi.org/pypi/rapidfuzz/json": _pypi("3.14.0", pura=False),
        "https://pypi.org/pypi/pytest/json": _pypi("8.4.0"),
        "https://pypi.org/pypi/setuptools/json": _pypi("80.0.0"),
        "https://api.osv.dev/v1/querybatch": {"results": [{}, {}, {}, {}, {}, {}]},
        "https://endoflife.date/api/python.json": [
            {"cycle": "3.16", "latest": "3.16.0", "eol": "2032-10-31"},
            {"cycle": "3.15", "latest": "3.15.3", "eol": "2031-10-31"},
            {"cycle": "3.10", "latest": "3.10.22", "eol": "2026-10-01"},
        ],
        "https://api.github.com/repos/holzschu/a-shell/releases": [],
        "https://api.github.com/repos/holzschu/a-shell/commits": [],
    }


def test_novidades_dependencias_python_e_fingerprint(tmp_path: Path) -> None:
    from datetime import date

    raiz = _repo_novidades(tmp_path)
    novidades = auditoria.auditar_novidades(
        raiz, buscar=_buscador_falso(_respostas_base()), hoje=date(2026, 12, 31)
    )
    chaves = {item["chave"] for item in novidades["itens"]}
    # 0.x nova dentro da faixa, fora da faixa, sem wheel pura, Python
    # excluído, série nova e EOL vencido; rapidfuzz fora do iOS não gera
    # item de a-Shell e patch dentro da faixa (pytest) não gera ruído.
    assert "dep-major-na-faixa:httpx:0.28" in chaves
    assert "dep-fora-da-faixa:mutagen:2.0" in chaves
    assert "dep-ashell:compilado" in chaves
    assert "dep-python:compilado:3.10" in chaves
    assert "python-serie-nova:3.16" in chaves
    assert "python-eol:3.10:2026-10-01" in chaves
    assert not any("rapidfuzz" in chave or "pytest" in chave for chave in chaves)
    assert all(
        item["mudanca"] and item["impacto"] and item["risco"] and item["teste"] and item["recomendacao"]
        for item in novidades["itens"]
    )
    inventario = {d["nome"]: d for d in novidades["inventario_dependencias"]}
    assert inventario["rapidfuzz"]["ashell"] == "fora do iOS por marcador"
    assert any("streaming" in limitacao for limitacao in novidades["limitacoes"])
    # Fingerprint estável: mesma entrada, mesmo fingerprint (dedupe).
    de_novo = auditoria.auditar_novidades(
        raiz, buscar=_buscador_falso(_respostas_base()), hoje=date(2027, 1, 7)
    )
    assert de_novo["fingerprint"] == novidades["fingerprint"]
    texto = auditoria.relatorio_novidades_markdown(novidades)
    assert f"auditoria-novidades:fingerprint={novidades['fingerprint']}" in texto
    assert "Inventário de dependências" in texto


def test_novidades_vulnerabilidade_osv_so_quando_alcanca_faixa(tmp_path: Path) -> None:
    from datetime import date

    raiz = _repo_novidades(tmp_path)
    respostas = _respostas_base()
    respostas["https://api.osv.dev/v1/querybatch"] = {
        # Ordem alfabética das dependências: compilado, httpx, mutagen...
        "results": [
            {},
            {"vulns": [{"id": "GHSA-teste-1"}]},
            {"vulns": [{"id": "GHSA-teste-2"}]},
            {},
            {},
            {},
        ]
    }
    respostas["https://api.osv.dev/v1/vulns/GHSA-teste-1"] = {
        "summary": "falha de exemplo",
        "database_specific": {"severity": "HIGH"},
        "affected": [
            {
                "package": {"ecosystem": "PyPI"},
                "ranges": [{"events": [{"introduced": "0"}, {"fixed": "0.29.0"}]}],
            }
        ],
    }
    # Versão nova já corrigida: faixa antiga permitir a vulnerável
    # não vira item (o resolvedor instala a mais nova compatível).
    respostas["https://api.osv.dev/v1/vulns/GHSA-teste-2"] = {
        "summary": "falha antiga",
        "affected": [
            {
                "package": {"ecosystem": "PyPI"},
                "ranges": [{"events": [{"introduced": "0"}, {"fixed": "1.40"}]}],
            }
        ],
    }
    novidades = auditoria.auditar_novidades(raiz, buscar=_buscador_falso(respostas), hoje=date(2026, 12, 31))
    chaves = {item["chave"] for item in novidades["itens"]}
    assert "vuln:httpx:GHSA-teste-1" in chaves
    assert not any("GHSA-teste-2" in chave for chave in chaves)


def test_novidades_actions_e_ashell(tmp_path: Path) -> None:
    from datetime import date

    raiz = _repo_novidades(tmp_path)
    pasta = raiz / ".github" / "workflows"
    pasta.mkdir(parents=True)
    (pasta / "ci.yml").write_text(
        "name: CI\npermissions:\n  contents: read\njobs:\n  t:\n    steps:\n"
        "      - uses: actions/checkout@v7\n"
        "      - uses: pypa/gh-action-pypi-publish@release/v1\n"
        "  reutilizavel:\n"
        "    uses: kaduvercosa/ultra-core/.github/workflows/auditoria-reutilizavel.yml@" + "a" * 40 + "\n",
        encoding="utf-8",
    )
    respostas = _respostas_base()
    respostas["https://api.github.com/repos/actions/checkout/releases/latest"] = {
        "tag_name": "v8.0.0",
        "published_at": "2026-12-01T00:00:00Z",
        "html_url": "https://github.com/actions/checkout/releases/tag/v8.0.0",
    }
    respostas["https://api.github.com/repos/pypa/gh-action-pypi-publish/releases/latest"] = {
        "tag_name": "v1.14.0",
        "published_at": "2026-12-01T00:00:00Z",
        "html_url": "https://github.com/pypa/gh-action-pypi-publish/releases",
    }
    respostas["https://api.github.com/repos/kaduvercosa/ultra-core/branches/master"] = {
        "commit": {"sha": "b" * 40}
    }
    respostas["https://api.github.com/repos/kaduvercosa/ultra-core"] = {"default_branch": "master"}
    respostas["https://api.github.com/repos/holzschu/a-shell/releases"] = [
        {
            "tag_name": "1.17.0",
            "published_at": "2026-12-20T00:00:00Z",
            "html_url": "https://github.com/holzschu/a-shell/releases/tag/1.17.0",
        }
    ]
    respostas["https://api.github.com/repos/holzschu/a-shell/commits"] = [
        {
            "sha": "c" * 40,
            "html_url": "https://github.com/holzschu/a-shell/commit/" + "c" * 40,
            "commit": {"message": "Update embedded Python to 3.14"},
        },
        {
            "sha": "d" * 40,
            "html_url": "https://github.com/holzschu/a-shell/commit/" + "d" * 40,
            "commit": {"message": "Fix typo in README"},
        },
    ]
    novidades = auditoria.auditar_novidades(raiz, buscar=_buscador_falso(respostas), hoje=date(2026, 12, 31))
    chaves = {item["chave"] for item in novidades["itens"]}
    assert "action-major:actions/checkout:v8" in chaves
    assert "action-branch-movel:pypa/gh-action-pypi-publish@release/v1" in chaves
    assert any(chave.startswith("action-pin-atrasado:kaduvercosa/ultra-core") for chave in chaves)
    assert "ashell-release:1.17.0" in chaves
    assert any(chave.startswith("ashell-commits:") for chave in chaves)


def test_novidades_api_depreciada_e_fonte_fora_do_ar(tmp_path: Path) -> None:
    from datetime import date

    raiz = _repo_novidades(tmp_path)
    pacote = raiz / "programa"
    pacote.mkdir()
    (pacote / "modulo.py").write_text(
        "from datetime import datetime\n\n\ndef agora():\n    return datetime.utcnow()\n",
        encoding="utf-8",
    )
    respostas = _respostas_base()
    respostas["https://pypi.org/pypi/httpx/json"] = OSError("sem rede")
    novidades = auditoria.auditar_novidades(raiz, buscar=_buscador_falso(respostas), hoje=date(2026, 12, 31))
    chaves = {item["chave"] for item in novidades["itens"]}
    assert "python-api-depreciada:datetime.utcnow" in chaves
    assert any("httpx" in limitacao for limitacao in novidades["limitacoes"])


def test_versoes_e_faixas() -> None:
    assert auditoria._satisfaz("0.28.1", ">=0.26")
    assert not auditoria._satisfaz("2.0.0", ">=1.45,<2")
    assert auditoria._satisfaz("3.10", ">=3.10")
    assert not auditoria._satisfaz("3.10", ">=3.11")
    assert auditoria._satisfaz("1.4.5", "~=1.4.2")
    assert not auditoria._satisfaz("1.5.0", "~=1.4.2")
    assert auditoria._comparar_versoes("1.0.0rc1", "1.0.0") < 0


def test_vuln_osv_por_lista_de_versoes() -> None:
    vuln = {
        "affected": [
            {
                "package": {"ecosystem": "PyPI"},
                "versions": ["1.0", "1.1"],
                "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "1.2"}]}],
            }
        ]
    }
    assert auditoria._vuln_alcanca_faixa(vuln, [">=1.0"], "1.1") == "1.2"
    assert auditoria._vuln_alcanca_faixa(vuln, [">=1.0"], "1.2") is None


def test_vuln_osv_versoes_sem_intervalo_que_abrange() -> None:
    # fixed de outra série não vira correção confirmada desta versão.
    vuln = {
        "affected": [
            {
                "package": {"ecosystem": "PyPI"},
                "versions": ["2.0"],
                "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "3.0"}, {"fixed": "3.1"}]}],
            }
        ]
    }
    assert auditoria._vuln_alcanca_faixa(vuln, [">=2.0"], "2.0") == "sem correção publicada"
    sem_intervalo = {"affected": [{"package": {"ecosystem": "PyPI"}, "versions": ["2.0"]}]}
    assert auditoria._vuln_alcanca_faixa(sem_intervalo, [">=2.0"], "2.0") == "sem correção publicada"


def test_dependencias_aspas_simples_e_piso_teto_juntos(tmp_path: Path) -> None:
    raiz = _repo(tmp_path)
    (raiz / "pyproject.toml").write_text(
        '[project]\nname = "programa-ultra"\nversion = "1.2.3"\n'
        "dependencies = [\n"
        "    'tomli>=2.5.0; python_version < \"3.11\"',\n"
        '    "httpx[http2,socks]>=0.26",\n'
        "]\n"
        "[project.optional-dependencies]\n"
        'dev = ["ruff>=0.17.8", "ruff<0.18"]\n'
        "genius = [\"lyricsgenius>=3.0; python_version >= '3.11'\", "
        "\"lyricsgenius>=3.0,<3.7.4; python_version < '3.11'\"]\n",
        encoding="utf-8",
    )
    deps = {d["nome"]: d for d in auditoria.dependencias_declaradas(raiz)}
    assert deps["tomli"]["especificacoes"] == [">=2.5.0"]
    assert deps["httpx"]["especificacoes"] == [">=0.26"]
    # Piso e teto em entradas separadas valem juntos, não alternativas.
    assert deps["ruff"]["especificacoes"] == [">=0.17.8,<0.18"]
    assert not auditoria._satisfaz("0.18.0", deps["ruff"]["especificacoes"][0])
    # Marcadores diferentes continuam alternativas.
    assert len(deps["lyricsgenius"]["especificacoes"]) == 2
