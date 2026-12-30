#!/usr/bin/env python3
"""Auditoria determinística semanal dos repositórios ultra.

Só lê o repositório auditado e escreve o relatório em Markdown mais
``achados.json`` ao lado dele. Não altera código: a única correção
automática (Ruff seguro) é do workflow reutilizável
``.github/workflows/auditoria-reutilizavel.yml``, e qualquer PR nasce
para revisão humana -- nunca com merge automático.

Só biblioteca padrão e compatível com Python 3.10+: o script roda no
repositório chamador sem instalar o ultra-core.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import sys
import tokenize
from pathlib import Path
from typing import Any

IGNORAR = {".git", ".venv", "venv", "__pycache__", "node_modules", "dist", "build", ".auditoria-ultra"}
# O próprio auditor e o teste dele citam os marcadores como texto; sem
# esta exclusão, a auditoria do ultra-core acusaria a si mesma toda semana.
EXCLUIR = {"tools/auditoria_semanal.py", "tests/test_auditoria_semanal.py"}
PADRAO_MARCADOR = re.compile(r"\b(TODO|FIXME|XXX|HACK)\b")
PADRAO_VERSAO = re.compile(r"\b(\d+\.\d+\.\d+)\b")
PADRAO_BRANCH_MOVEL = re.compile(r"uses:\s*[\w.-]+/[\w./-]+@(main|master)\b")
# Declarações de estado atual do PyPI (não histórico): "quem instala do
# PyPI recebe a X", "o PyPI serve/segue em X", "última publicada é a X".
PADROES_PYPI_ATUAL = (
    re.compile(r"instala do PyPI recebe\s+(?:a\s+)?(\d+\.\d+\.\d+)"),
    re.compile(r"PyPI\s+(?:serve|instala|segue em|segue|está em)\s+(?:a\s+)?(\d+\.\d+\.\d+)"),
    re.compile(r"última publicada[^0-9]{0,40}?(\d+\.\d+\.\d+)"),
)


def _arquivos(raiz: Path, sufixos: tuple[str, ...]) -> list[Path]:
    return sorted(
        caminho
        for caminho in raiz.rglob("*")
        if caminho.is_file()
        and caminho.suffix in sufixos
        and not any(parte in IGNORAR for parte in caminho.parts)
        and caminho.relative_to(raiz).as_posix() not in EXCLUIR
    )


def _texto(caminho: Path) -> str:
    return caminho.read_text(encoding="utf-8", errors="ignore") if caminho.exists() else ""


def nome_projeto(raiz: Path) -> str | None:
    """Nome do ``[project]`` do pyproject, sem depender de tomllib (3.11+)."""
    secao = ""
    for linha in _texto(raiz / "pyproject.toml").splitlines():
        cabecalho = re.match(r"\s*\[([^\]]+)\]", linha)
        if cabecalho:
            secao = cabecalho.group(1).strip()
            continue
        if secao == "project":
            achado = re.match(r'\s*name\s*=\s*"([^"]+)"', linha)
            if achado:
                return achado.group(1)
    return None


def versao_projeto(raiz: Path) -> str | None:
    """Versão do projeto: ``[project] version`` ou ``__version__`` dinâmico."""
    secao = ""
    for linha in _texto(raiz / "pyproject.toml").splitlines():
        cabecalho = re.match(r"\s*\[([^\]]+)\]", linha)
        if cabecalho:
            secao = cabecalho.group(1).strip()
            continue
        if secao == "project":
            achado = re.match(r'\s*version\s*=\s*"([^"]+)"', linha)
            if achado:
                return achado.group(1)
    # Versão dinâmica (ultra-core e programas): __version__ no __init__ do pacote.
    for init in sorted(raiz.glob("*/__init__.py")):
        achado = re.search(r'(?m)^__version__\s*=\s*"([^"]+)"', _texto(init))
        if achado:
            return achado.group(1)
    return None


def _achado(
    tipo: str, arquivo: str, motivo: str, melhoria: str, evidencia: list[str] | None = None
) -> dict[str, Any]:
    achado: dict[str, Any] = {"tipo": tipo, "arquivo": arquivo, "motivo": motivo, "melhoria": melhoria}
    if evidencia:
        achado["evidencia"] = evidencia
    return achado


def _marcadores_em_comentarios(caminho: Path) -> list[int]:
    """Linhas com marcador pendente em comentário (string não conta).

    ``XXX`` dentro de um ISRC de teste é dado, não pendência; por isso a
    busca usa ``tokenize`` e só olha tokens COMMENT. Arquivo que não
    tokeniza (sintaxe quebrada) cai para a busca por linha de comentário.
    """
    linhas: list[int] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(_texto(caminho)).readline)
        for token in tokens:
            if token.type == tokenize.COMMENT and PADRAO_MARCADOR.search(token.string):
                linhas.append(token.start[0])
    except (tokenize.TokenError, SyntaxError, IndentationError):
        for numero, linha in enumerate(_texto(caminho).splitlines(), 1):
            comentario = linha.split("#", 1)[1] if "#" in linha else ""
            if PADRAO_MARCADOR.search(comentario):
                linhas.append(numero)
    return linhas


def _versoes_pypi_declaradas(texto: str) -> set[str]:
    # Registro histórico (seção Registro do SKILL.md) declara o estado da época de cada
    # fatia; só o estado atual, antes do registro, pode contradizer.
    atual = re.split(r"(?m)^##\s+.*Registro.*$", texto, maxsplit=1)[0]
    # Citação Markdown divide a frase entre linhas com "> " no começo;
    # sem tirar o prefixo, "instala do PyPI recebe\n> a X" não casa.
    sem_citacao = re.sub(r"(?m)^\s*>\s?", "", atual)
    normalizado = re.sub(r"\s+", " ", sem_citacao)
    return {versao for padrao in PADROES_PYPI_ATUAL for versao in padrao.findall(normalizado)}


# --- Assincronicidade: foco principal da auditoria ---------------------
# Análise AST determinística do código de produção (fora testes, tools,
# benchmarks e docs): bloqueio direto/indireto no laço de eventos, I/O
# síncrono em função async, pools/filas sem teto, task sem referência e
# offload errado (to_thread de função async). Achado é evidência para
# revisão humana com motivo/melhoria -- nunca correção automática além
# do Ruff seguro do workflow.
_FORA_PRODUCAO = {"tests", "tools", "benchmarks", "docs", "skills"}
_BLOQUEIO_DIRETO = {
    "time.sleep",
    "subprocess.run",
    "subprocess.call",
    "subprocess.check_call",
    "subprocess.check_output",
    "os.system",
    "input",
    "requests.get",
    "requests.post",
    "requests.put",
    "requests.delete",
    "requests.head",
    "urllib.request.urlopen",
    "shutil.rmtree",
    "shutil.copytree",
    "shutil.move",
    "os.walk",
    "os.scandir",
    "httpx.Client",
    "socket.create_connection",
}
_IO_SINCRONO = {
    "open",
    "os.listdir",
    "os.makedirs",
    "os.rename",
    "os.replace",
    "os.remove",
    "os.unlink",
    "os.rmdir",
}
_IO_SINCRONO_ATRIBUTO = {
    "read_text",
    "write_text",
    "read_bytes",
    "write_bytes",
    "rglob",
    "glob",
    "mkdir",
    "unlink",
    "rename",
    "replace",
    "rmdir",
    "touch",
    "is_dir",
    "is_file",
    "exists",
    "stat",
    "lstat",
    "iterdir",
}
_LOOP_ANINHADO = {"asyncio.run", "asyncio.new_event_loop", "asyncio.get_event_loop"}
# Métodos com o mesmo nome em str/dict (replace/join) só são I/O quando o
# receptor parece caminho; sem isso, helper puro viraria falso positivo.
_RECEPTOR_CAMINHO = (
    "caminho",
    "path",
    "arquivo",
    "destino",
    "origem",
    "pasta",
    "dir",
    "tmp",
    "temporario",
    "temporário",
)


def _nome_chamada(func: ast.expr) -> str:
    partes: list[str] = []
    atual: ast.expr = func
    while isinstance(atual, ast.Attribute):
        partes.append(atual.attr)
        atual = atual.value
    if isinstance(atual, ast.Name):
        partes.append(atual.id)
    return ".".join(reversed(partes))


def _escopo_proprio(no: ast.AST) -> list[ast.AST]:
    """Nós do escopo da função, sem descer em função/classe aninhada."""
    resultado: list[ast.AST] = []
    for filho in ast.iter_child_nodes(no):
        if isinstance(filho, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        resultado.append(filho)
        resultado.extend(_escopo_proprio(filho))
    return resultado


def _caminhos_locais(no: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """Variáveis provadamente Path: anotação, ``Path(...)`` ou ``caminho / x``."""
    caminhos: set[str] = set()
    for arg in [*no.args.args, *no.args.kwonlyargs]:
        if arg.annotation is not None and "Path" in ast.dump(arg.annotation):
            caminhos.add(arg.arg)
    escopo = _escopo_proprio(no)
    for _ in range(3):
        for filho in escopo:
            valor: ast.expr | None = None
            alvos: list[ast.expr] = []
            if isinstance(filho, ast.Assign):
                valor, alvos = filho.value, list(filho.targets)
            elif isinstance(filho, ast.AnnAssign):
                valor, alvos = filho.value, [filho.target]
            if valor is None:
                continue
            eh_caminho = (
                isinstance(valor, ast.Call) and _nome_chamada(valor.func) in {"Path", "pathlib.Path"}
            ) or (
                isinstance(valor, ast.BinOp)
                and isinstance(valor.op, ast.Div)
                and isinstance(valor.left, ast.Name)
                and valor.left.id in caminhos
            )
            if eh_caminho:
                caminhos.update(alvo.id for alvo in alvos if isinstance(alvo, ast.Name))
    return caminhos


def _params_cache_disco(no: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """Parâmetros anotados CacheCompartilhado: obter/gravar é disco síncrono."""
    return {
        arg.arg
        for arg in [*no.args.args, *no.args.kwonlyargs]
        if arg.annotation is not None and "CacheCompartilhado" in ast.dump(arg.annotation)
    }


_CATEGORIAS_ASYNC = {
    "async-bloqueio",
    "async-io-sincrono",
    "async-bloqueio-indireto",
    "async-loop-aninhado",
    "async-pool-padrao",
    "async-pool-sem-teto",
    "async-fila-sem-teto",
    "async-task-sem-referencia",
    "async-offload-errado",
    "async-concorrencia-sem-teto",
}
_PADRAO_EXCECAO_ASYNC = re.compile(
    r"async-audit:\s*accept\[(?P<tipo>async-[a-z-]+)\]\s*(?:--|—|:)\s*(?P<motivo>.+?)\s*$"
)


def _anotacoes_async(caminho: Path) -> dict[tuple[int, str], str]:
    """Anotações explícitas, com motivo, para uma ocorrência async justificada.

    A anotação fica na própria linha ou imediatamente antes da chamada:
    ``# async-audit: accept[async-bloqueio] — motivo e restrição``.
    Anotação sem categoria conhecida ou sem motivo útil não suprime nada.
    """
    texto = _texto(caminho)
    linhas = texto.splitlines()
    anotacoes: dict[tuple[int, str], str] = {}
    try:
        tokens = tokenize.generate_tokens(io.StringIO(texto).readline)
        comentarios = (token for token in tokens if token.type == tokenize.COMMENT)
        for token in comentarios:
            numero = token.start[0]
            prefixo = linhas[numero - 1][: token.start[1]]
            achado = _PADRAO_EXCECAO_ASYNC.search(token.string)
            if not achado:
                continue
            tipo = achado.group("tipo")
            motivo = achado.group("motivo").strip()
            if tipo not in _CATEGORIAS_ASYNC or len(motivo) < 12:
                continue
            alvo = numero if prefixo.strip() else numero + 1
            anotacoes[(alvo, tipo)] = motivo
    except (tokenize.TokenError, IndentationError, SyntaxError):
        # Em arquivo que não tokeniza, não confiar em uma possível
        # supressão; os avisos originais continuam visíveis.
        return {}
    return anotacoes


def _categoria_bloqueio(
    nome: str, chamada: ast.Call | None = None, caminhos: set[str] | None = None
) -> str | None:
    if nome in _BLOQUEIO_DIRETO:
        return "async-bloqueio"
    if nome in _IO_SINCRONO:
        return "async-io-sincrono"
    atributo = nome.rsplit(".", 1)[-1]
    if atributo in {"read_text", "write_text", "read_bytes", "write_bytes"}:
        return "async-io-sincrono"
    if atributo in _IO_SINCRONO_ATRIBUTO:
        receptor = nome.rsplit(".", 1)[0].lower() if "." in nome else ""
        if caminhos and receptor.split(".")[0] in caminhos:
            return "async-io-sincrono"
        if any(token in receptor for token in _RECEPTOR_CAMINHO):
            return "async-io-sincrono"
        if (
            chamada is not None
            and isinstance(chamada.func, ast.Attribute)
            and isinstance(chamada.func.value, ast.Call)
            and _nome_chamada(chamada.func.value.func) in {"Path", "pathlib.Path"}
        ):
            return "async-io-sincrono"
    return None


def auditar_assincronicidade(raiz: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Achados async + inventário (async def, offloads, pools, filas)."""
    raiz = raiz.resolve()
    evidencias: dict[str, list[str]] = {}
    excecoes: set[str] = set()
    metricas: dict[str, Any] = {
        "funcoes_async": 0,
        "offloads_to_thread_rodar": 0,
        "semaforos": 0,
        "filas_com_teto": 0,
        "taskgroups_gathers": 0,
        "excecoes_async": [],
    }

    def registrar(tipo: str, evidencia: str) -> None:
        evidencias.setdefault(tipo, []).append(evidencia)

    def registrar_async(
        tipo: str, evidencia: str, *, linha: int, relativo: str, anotacoes: dict[tuple[int, str], str]
    ) -> None:
        motivo = anotacoes.get((linha, tipo))
        if motivo:
            excecoes.add(f"{relativo}:{linha} {tipo} — {motivo}")
            return
        registrar(tipo, evidencia)

    for caminho in _arquivos(raiz, (".py",)):
        relativo = caminho.relative_to(raiz).as_posix()
        if any(parte in _FORA_PRODUCAO for parte in caminho.relative_to(raiz).parts):
            continue
        anotacoes = _anotacoes_async(caminho)
        try:
            arvore = ast.parse(_texto(caminho))
        except SyntaxError:
            continue
        nomes_async = {no.name for no in ast.walk(arvore) if isinstance(no, ast.AsyncFunctionDef)}
        # Funções síncronas locais que bloqueiam: chamá-las direto de uma
        # async bloqueia o laço do mesmo jeito (indireto).
        sincronas_bloqueantes: dict[str, str] = {}
        for no in ast.walk(arvore):
            if isinstance(no, ast.FunctionDef):
                caminhos_sync = _caminhos_locais(no)
                cache_sync = _params_cache_disco(no)
                for filho in _escopo_proprio(no):
                    if isinstance(filho, ast.Call):
                        nome_sync = _nome_chamada(filho.func)
                        if nome_sync.split(".")[0] in cache_sync and nome_sync.rsplit(".", 1)[-1] in {
                            "obter",
                            "gravar",
                        }:
                            sincronas_bloqueantes[no.name] = "async-io-sincrono"
                            break
                        categoria = _categoria_bloqueio(nome_sync, filho, caminhos_sync)
                        if categoria:
                            sincronas_bloqueantes[no.name] = categoria
                            break
        for no in ast.walk(arvore):
            if isinstance(no, ast.Call):
                nome = _nome_chamada(no.func)
                atributo = nome.rsplit(".", 1)[-1]
                if atributo in {"to_thread", "rodar", "run_in_executor"}:
                    metricas["offloads_to_thread_rodar"] += 1
                if atributo in {"Semaphore", "BoundedSemaphore"}:
                    metricas["semaforos"] += 1
                    if (
                        no.args
                        and isinstance(no.args[0], ast.Constant)
                        and isinstance(no.args[0].value, int)
                        and (no.args[0].value == 0 or no.args[0].value > 64)
                    ):
                        registrar_async(
                            "async-pool-sem-teto",
                            f"{relativo}:{no.lineno} {nome}({no.args[0].value})",
                            linha=no.lineno,
                            relativo=relativo,
                            anotacoes=anotacoes,
                        )
                if nome in {"asyncio.Queue", "queue.Queue"}:
                    if no.args or any(chave.arg == "maxsize" for chave in no.keywords):
                        metricas["filas_com_teto"] += 1
                    else:
                        registrar_async(
                            "async-fila-sem-teto",
                            f"{relativo}:{no.lineno} {nome}() sem maxsize",
                            linha=no.lineno,
                            relativo=relativo,
                            anotacoes=anotacoes,
                        )
                if atributo in {"ThreadPoolExecutor", "ProcessPoolExecutor"}:
                    maximo = next((c.value for c in no.keywords if c.arg == "max_workers"), None)
                    if maximo is None and not no.args:
                        registrar_async(
                            "async-pool-sem-teto",
                            f"{relativo}:{no.lineno} {nome}() sem max_workers",
                            linha=no.lineno,
                            relativo=relativo,
                            anotacoes=anotacoes,
                        )
                    elif isinstance(maximo, ast.Constant) and (
                        maximo.value is None or (isinstance(maximo.value, int) and maximo.value > 32)
                    ):
                        registrar_async(
                            "async-pool-sem-teto",
                            f"{relativo}:{no.lineno} {nome}(max_workers={maximo.value})",
                            linha=no.lineno,
                            relativo=relativo,
                            anotacoes=anotacoes,
                        )
                if atributo == "run_in_executor" and no.args:
                    primeiro = no.args[0]
                    if isinstance(primeiro, ast.Constant) and primeiro.value is None:
                        registrar_async(
                            "async-pool-padrao",
                            f"{relativo}:{no.lineno} run_in_executor(None, ...) pool padrão compartilhado",
                            linha=no.lineno,
                            relativo=relativo,
                            anotacoes=anotacoes,
                        )
                    if len(no.args) > 1 and isinstance(no.args[1], ast.Name) and no.args[1].id in nomes_async:
                        registrar_async(
                            "async-offload-errado",
                            f"{relativo}:{no.lineno} run_in_executor de função async {no.args[1].id}",
                            linha=no.lineno,
                            relativo=relativo,
                            anotacoes=anotacoes,
                        )
                if (
                    atributo == "to_thread"
                    and no.args
                    and isinstance(no.args[0], ast.Name)
                    and no.args[0].id in nomes_async
                ):
                    registrar_async(
                        "async-offload-errado",
                        f"{relativo}:{no.lineno} to_thread de função async {no.args[0].id}",
                        linha=no.lineno,
                        relativo=relativo,
                        anotacoes=anotacoes,
                    )
            if not isinstance(no, ast.AsyncFunctionDef):
                continue
            metricas["funcoes_async"] += 1
            escopo = _escopo_proprio(no)
            caminhos_async = _caminhos_locais(no)
            cache_async = _params_cache_disco(no)
            nomes_escopo = {filho.id for filho in escopo if isinstance(filho, ast.Name)} | {
                filho.attr for filho in escopo if isinstance(filho, ast.Attribute)
            }
            tem_teto = bool(
                nomes_escopo & {"Semaphore", "BoundedSemaphore", "TaskGroup", "semaforo", "semaphore"}
            )
            for filho in escopo:
                if (
                    isinstance(filho, ast.Expr)
                    and isinstance(filho.value, ast.Call)
                    and _nome_chamada(filho.value.func).rsplit(".", 1)[-1] == "create_task"
                ):
                    registrar_async(
                        "async-task-sem-referencia",
                        f"{relativo}:{filho.lineno} create_task sem guardar referência em {no.name}",
                        linha=filho.lineno,
                        relativo=relativo,
                        anotacoes=anotacoes,
                    )
                if not isinstance(filho, ast.Call):
                    continue
                nome = _nome_chamada(filho.func)
                atributo = nome.rsplit(".", 1)[-1]
                if atributo in {"gather", "TaskGroup"}:
                    metricas["taskgroups_gathers"] += 1
                if nome in _LOOP_ANINHADO or atributo == "run_until_complete":
                    registrar_async(
                        "async-loop-aninhado",
                        f"{relativo}:{filho.lineno} {nome} dentro de async {no.name}",
                        linha=filho.lineno,
                        relativo=relativo,
                        anotacoes=anotacoes,
                    )
                    continue
                if nome.split(".")[0] in cache_async and atributo in {"obter", "gravar"}:
                    registrar_async(
                        "async-io-sincrono",
                        f"{relativo}:{filho.lineno} {nome} (cache em disco) em async {no.name}",
                        linha=filho.lineno,
                        relativo=relativo,
                        anotacoes=anotacoes,
                    )
                    continue
                categoria = _categoria_bloqueio(nome, filho, caminhos_async)
                if categoria:
                    registrar_async(
                        categoria,
                        f"{relativo}:{filho.lineno} {nome} em async {no.name}",
                        linha=filho.lineno,
                        relativo=relativo,
                        anotacoes=anotacoes,
                    )
                elif nome in sincronas_bloqueantes:
                    registrar_async(
                        "async-bloqueio-indireto",
                        f"{relativo}:{filho.lineno} {nome}() síncrona bloqueante chamada de async {no.name}",
                        linha=filho.lineno,
                        relativo=relativo,
                        anotacoes=anotacoes,
                    )
                if (
                    atributo == "gather"
                    and filho.args
                    and isinstance(filho.args[0], ast.Starred)
                    and isinstance(filho.args[0].value, (ast.ListComp, ast.GeneratorExp))
                    and not tem_teto
                ):
                    registrar_async(
                        "async-concorrencia-sem-teto",
                        f"{relativo}:{filho.lineno} gather(*compreensão) sem semáforo/pool em {no.name}",
                        linha=filho.lineno,
                        relativo=relativo,
                        anotacoes=anotacoes,
                    )

    metricas["excecoes_async"] = sorted(excecoes)

    descricoes = {
        "async-bloqueio": (
            "chamada bloqueante direta dentro de função async trava o laço de eventos inteiro",
            "usar a variante async (asyncio.sleep/create_subprocess_exec/httpx.AsyncClient) "
            "ou offload com pool limitado (asyncio.to_thread/rodar), nunca direto no laço",
        ),
        "async-io-sincrono": (
            "I/O síncrono de disco dentro de função async segura o laço enquanto lê/escreve/varre",
            "mover para pool de disco limitado (to_thread/rodar) ou ler uma vez fora do caminho quente",
        ),
        "async-bloqueio-indireto": (
            "função síncrona local que bloqueia é chamada direto de função async",
            "chamar via asyncio.to_thread/rodar com pool limitado, ou tornar a função async de verdade",
        ),
        "async-loop-aninhado": (
            "laço de eventos aninhado/depreciado dentro de função async",
            "usar get_running_loop e await; asyncio.run só na borda síncrona da CLI",
        ),
        "async-pool-padrao": (
            "run_in_executor(None) usa o pool padrão compartilhado, sem teto próprio nem categoria",
            "usar pool dedicado limitado por categoria (disco/rede/cpu) via rodar/to_thread",
        ),
        "async-pool-sem-teto": (
            "pool/semáforo sem teto declarado ou teto exagerado pode explodir threads/concorrência",
            "declarar max_workers/semáforo com teto pequeno e justificado pela categoria do trabalho",
        ),
        "async-fila-sem-teto": (
            "fila sem maxsize não tem backpressure: produtor rápido acumula sem limite",
            "declarar maxsize proporcional aos workers (ex.: workers * 2)",
        ),
        "async-task-sem-referencia": (
            "create_task sem guardar referência pode ser coletado/cancelado e some o erro",
            "guardar a task (atributo/conjunto) e aguardar/cancelar no encerramento",
        ),
        "async-offload-errado": (
            "to_thread/run_in_executor de função async não executa a corrotina como esperado",
            "await direto na função async; to_thread só para função síncrona bloqueante",
        ),
        "async-concorrencia-sem-teto": (
            "gather sobre compreensão sem semáforo/pool dispara concorrência proporcional à entrada",
            "limitar com semáforo/pool de workers e backpressure, como o pipeline de downloads",
        ),
    }
    achados = []
    for tipo in sorted(evidencias):
        motivo, melhoria = descricoes[tipo]
        itens = sorted(set(evidencias[tipo]))
        achados.append(
            _achado(
                tipo,
                itens[0].rsplit(":", 1)[0].split(" ")[0],
                f"{len(itens)} ocorrência(s): {motivo}",
                melhoria,
                itens[:20],
            )
        )
    return achados, metricas


def auditar(raiz: Path) -> list[dict[str, Any]]:
    """Achados determinísticos do repositório, cada um com motivo e melhoria."""
    raiz = raiz.resolve()
    achados: list[dict[str, Any]] = []
    versao = versao_projeto(raiz)

    # 1) Documentação ausente ou sem citar a versão atual do código.
    for nome in ("README.md", "SKILL.md"):
        caminho = raiz / nome
        if not caminho.exists():
            achados.append(
                _achado("docs", nome, f"{nome} não existe", f"criar {nome} alinhado aos repositórios irmãos")
            )
            continue
        if versao:
            texto = _texto(caminho)
            citadas = set(PADRAO_VERSAO.findall(texto))
            if citadas and versao not in citadas:
                outras = ", ".join(sorted(citadas)[:3])
                achados.append(
                    _achado(
                        "versao-docs",
                        nome,
                        f"{nome} cita {outras}, mas a versão do código é {versao}",
                        "sincronizar a documentação com a versão atual, distinguindo PyPI de branch padrão",
                    )
                )
            # Contradição de estado atual: declarar duas versões vigentes
            # do PyPI, ou declarar a versão do código publicada e ao mesmo
            # tempo outra como a que o PyPI serve. Versão do código ainda
            # não lançada com PyPI anterior declarada é estado legítimo.
            declaradas = _versoes_pypi_declaradas(texto)
            # Só construção afirmativa explícita conta: "a X ainda não foi
            # publicada" com PyPI anterior declarado é estado legítimo,
            # não contradição (proximidade de "publicada" não basta).
            corpo_atual = re.sub(
                r"\s+",
                " ",
                re.sub(
                    r"[*`]",
                    "",
                    re.sub(
                        r"(?m)^\s*>\s?",
                        "",
                        re.split(r"(?m)^##\s+.*Registro.*$", texto, maxsplit=1)[0],
                    ),
                ),
            )
            codigo_publicado = bool(
                re.search(
                    rf"{re.escape(versao)}\s+(?:(?:está|foi)\s+)?publicada"
                    rf"(?!\s+(?:no|na|em)\s+(?:GitHub|release)(?!\s+e\s+(?:no|na|em)\s+PyPI(?!\s+(?:segue|serve|está))))"
                    rf"|versão\s+{re.escape(versao)}\s+(?:(?:está|foi)\s+)?publicada"
                    rf"(?!\s+(?:no|na|em)\s+(?:GitHub|release)(?!\s+e\s+(?:no|na|em)\s+PyPI(?!\s+(?:segue|serve|está))))",
                    corpo_atual,
                    re.IGNORECASE,
                )
            )
            if len(declaradas) > 1 or (codigo_publicado and declaradas - {versao}):
                achados.append(
                    _achado(
                        "versao-docs",
                        nome,
                        f"{nome} declara o PyPI em {', '.join(sorted(declaradas))}, "
                        f"mas a versão do código é {versao}",
                        "deixar uma única declaração de estado atual do PyPI, igual à publicada de verdade",
                    )
                )

    # 2) Marcadores de trabalho pendente acumulados no código.
    marcadores: list[str] = []
    for caminho in _arquivos(raiz, (".py",)):
        for numero in _marcadores_em_comentarios(caminho):
            marcadores.append(f"{caminho.relative_to(raiz).as_posix()}:{numero}")
    if marcadores:
        achados.append(
            _achado(
                "marcadores",
                marcadores[0].rsplit(":", 1)[0],
                f"{len(marcadores)} marcador(es) de trabalho pendente no código",
                "resolver cada um ou converter em issue com contexto, para não virar dívida esquecida",
                marcadores[:20],
            )
        )

    # 3) Workflows sem permissions mínimas ou com action em branch móvel.
    pasta = raiz / ".github" / "workflows"
    if pasta.exists():
        for workflow in sorted(pasta.glob("*.y*ml")):
            texto = _texto(workflow)
            relativo = workflow.relative_to(raiz).as_posix()
            if "permissions:" not in texto:
                achados.append(
                    _achado(
                        "workflow",
                        relativo,
                        "workflow sem bloco permissions: (token mais amplo que o necessário)",
                        "declarar permissions mínimas, no workflow ou em cada job",
                    )
                )
            if PADRAO_BRANCH_MOVEL.search(texto):
                achados.append(
                    _achado(
                        "workflow",
                        relativo,
                        "action ou workflow reutilizável fixado em branch móvel (main/master)",
                        "fixar em tag ou SHA revisado, para mudança externa não entrar sozinha",
                    )
                )

    # 4) Pin do ultra-core nos programas (não se aplica ao próprio núcleo).
    pyproject = _texto(raiz / "pyproject.toml")
    if (
        pyproject
        and nome_projeto(raiz) != "ultra-core"
        and "ultra-core" in pyproject
        and not re.search(r"ultra-core\s*>=\s*[\d.]+\s*,\s*<\s*[\d.]+", pyproject)
    ):
        achados.append(
            _achado(
                "pin",
                "pyproject.toml",
                "dependência ultra-core sem faixa >=,< declarada",
                "declarar piso e teto compatíveis provados nos testes",
            )
        )
    # 5) Assincronicidade (foco principal): bloqueios, pools e to_thread.
    achados_async, _metricas = auditar_assincronicidade(raiz)
    achados.extend(achados_async)
    return achados


def relatorio_markdown(achados: list[dict[str, Any]], metricas: dict[str, Any] | None = None) -> str:
    linhas = [
        "# Auditoria semanal ultra",
        "",
        "Verificação determinística compartilhada (ultra-core), com foco",
        "principal em assincronicidade: bloqueios no laço de eventos,",
        "pools/filas sem teto, tasks e offload com to_thread/rodar; além",
        "de documentação, marcadores pendentes, workflows e pin do núcleo.",
        "A única alteração automática deste PR é correção segura do Ruff;",
        "achado sem correção automática entra aqui com motivo e melhoria",
        "para decisão humana. Nunca há merge automático: CI, Devin zero e",
        "aprovação do Eduardo continuam obrigatórios.",
        "",
    ]
    if metricas:
        linhas += [
            "## Inventário async",
            "",
            f"- Funções async: {metricas['funcoes_async']}",
            f"- Offloads (to_thread/rodar/run_in_executor): {metricas['offloads_to_thread_rodar']}",
            f"- Semáforos: {metricas['semaforos']}; filas com teto: {metricas['filas_com_teto']}",
            f"- TaskGroup/gather: {metricas['taskgroups_gathers']}",
            "",
        ]
        excecoes = metricas.get("excecoes_async", [])
        if excecoes:
            linhas += [
                "## Exceções async justificadas",
                "",
                "Estas ocorrências foram mantidas por uma restrição explícita; não são achados abertos.",
                *[f"- `{item}`" for item in excecoes],
                "",
            ]
    if not achados:
        linhas.append("Nenhum achado determinístico nesta semana.")
    for achado in achados:
        linhas += [
            f"## {achado['tipo']} — `{achado['arquivo']}`",
            "",
            f"- **Motivo:** {achado['motivo']}",
            f"- **Melhoria:** {achado['melhoria']}",
        ]
        if achado.get("evidencia"):
            linhas.append("- **Evidência:** " + ", ".join(f"`{item}`" for item in achado["evidencia"]))
        linhas.append("")
    return "\n".join(linhas) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Auditoria determinística semanal dos repositórios ultra.")
    parser.add_argument("--raiz", default=".", help="raiz do repositório auditado")
    parser.add_argument("--saida", default="relatorio-auditoria.md", help="caminho do relatório Markdown")
    args = parser.parse_args(argv)
    achados = auditar(Path(args.raiz))
    _achados_async, metricas = auditar_assincronicidade(Path(args.raiz))
    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(relatorio_markdown(achados, metricas), encoding="utf-8")
    saida.with_name("achados.json").write_text(
        json.dumps(achados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"{len(achados)} achado(s); relatório em {saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
