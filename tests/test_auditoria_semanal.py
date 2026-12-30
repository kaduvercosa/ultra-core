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
