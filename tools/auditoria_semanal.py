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
import hashlib
import io
import json
import os
import re
import sys
import tokenize
import urllib.request
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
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
    anotacoes: dict[tuple[int, str], str] = {}
    try:
        tokens = tokenize.generate_tokens(io.StringIO(texto).readline)
        comentarios = (token for token in tokens if token.type == tokenize.COMMENT)
        for token in comentarios:
            numero = token.start[0]
            prefixo = token.line[: token.start[1]]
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


# --- Novidades externas: dependências, Python, Actions, a-Shell -------
# Relatório deduplicado: só entra item que exige decisão (versão fora da
# faixa, major/0.x nova dentro da faixa, vulnerabilidade que alcança a
# faixa, Python suportado excluído, wheel sem pureza p/ o a-Shell, EOL,
# action major nova/branch móvel, a-Shell recente relevante, API Python
# depreciada no código). O restante vira inventário no corpo da issue,
# sem mudar o fingerprint -- patch dentro da faixa não gera ruído
# semanal. Nada é atualizado automaticamente: item traz mudança,
# impacto, risco, teste necessário e recomendação p/ decisão humana.
# Fontes oficiais/automatizáveis: PyPI JSON, OSV, API do GitHub e
# endoflife.date (ciclo/EOL do Python, cruzado com o devguide). Serviço
# de streaming sem fonte oficial automatizável vira limitação registrada,
# nunca endpoint inventado; o canary de cada programa cobre a quebra.
PY_SUPORTADOS = ("3.10", "3.11", "3.12", "3.13", "3.14", "3.15")
Buscador = Callable[[str, str, dict[str, Any] | None], Any]


def _buscar_padrao(url: str, metodo: str = "GET", carga: dict[str, Any] | None = None) -> Any:
    dados = json.dumps(carga).encode("utf-8") if carga is not None else None
    pedido = urllib.request.Request(
        url,
        data=dados,
        method=metodo,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "auditoria-semanal-ultra",
        },
    )
    if url.startswith("https://api.github.com/"):
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if token:
            pedido.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(pedido, timeout=20) as resposta:
        return json.loads(resposta.read().decode("utf-8"))


def _versao_tupla(versao: str) -> tuple[tuple[int, ...], int]:
    """Tupla comparável simples (PEP 440 reduzido): pré-release < release."""
    achado = re.match(r"(\d+(?:\.\d+)*)(.*)", versao.strip().lstrip("v"))
    if not achado:
        return (0,), 0
    numeros = tuple(int(parte) for parte in achado.group(1).split("."))
    resto = achado.group(2).lower()
    pre = 0 if re.search(r"(a|b|rc|alpha|beta|dev|pre)", resto) else 1
    return numeros, pre


def _comparar_versoes(a: str, b: str) -> int:
    ta, pa = _versao_tupla(a)
    tb, pb = _versao_tupla(b)
    tamanho = max(len(ta), len(tb))
    ta += (0,) * (tamanho - len(ta))
    tb += (0,) * (tamanho - len(tb))
    if ta != tb:
        return -1 if ta < tb else 1
    return (pa > pb) - (pa < pb)


def _satisfaz(versao: str, especificacao: str) -> bool:
    """Avalia cláusulas >=,<=,>,<,==,!=,~= (suficiente p/ os pins ultra)."""
    for clausula in especificacao.split(","):
        clausula = clausula.strip()
        if not clausula:
            continue
        achado = re.match(r"(===|==|!=|>=|<=|~=|>|<)\s*([^\s;]+)", clausula)
        if not achado:
            return False
        operador, alvo = achado.groups()
        alvo = alvo.rstrip(".*")
        cmp = _comparar_versoes(versao, alvo)
        if operador == ">=" and cmp < 0:
            return False
        if operador == ">" and cmp <= 0:
            return False
        if operador == "<=" and cmp > 0:
            return False
        if operador == "<" and cmp >= 0:
            return False
        if operador in {"==", "==="} and cmp != 0:
            return False
        if operador == "!=" and cmp == 0:
            return False
        if operador == "~=":
            partes = alvo.split(".")
            teto = ".".join([*partes[:-2], str(int(partes[-2]) + 1)]) if len(partes) > 1 else alvo
            if cmp < 0 or _comparar_versoes(versao, teto) >= 0:
                return False
    return True


def _piso(especificacao: str) -> str | None:
    pisos = re.findall(r"(?:>=|~=|==)\s*([0-9][^\s,;]*)", especificacao)
    if not pisos:
        return None
    return max(pisos, key=lambda v: (_versao_tupla(v)[0], _versao_tupla(v)[1]))


def _normalizar_nome(nome: str) -> str:
    return re.sub(r"[-_.]+", "-", nome).lower()


def dependencias_declaradas(raiz: Path) -> list[dict[str, Any]]:
    """Dependências do pyproject (runtime, opcionais e build), sem tomllib."""
    texto = _texto(raiz / "pyproject.toml")
    projeto = _normalizar_nome(nome_projeto(raiz) or "")
    brutas: list[tuple[str, str]] = []  # (requisito, origem)
    secao = ""
    linhas = texto.splitlines()
    indice = 0
    while indice < len(linhas):
        linha = linhas[indice]
        cabecalho = re.match(r"\s*\[([^\]]+)\]", linha)
        if cabecalho:
            secao = cabecalho.group(1).strip()
            indice += 1
            continue
        chave = re.match(r"\s*([\w-]+)\s*=\s*\[(.*)", linha)
        if chave and secao in {"project", "project.optional-dependencies", "build-system"}:
            corpo = chave.group(2)
            # Extras (httpx[http2,socks]) têm ] dentro da string: só o
            # colchete fora de aspas fecha o array.
            while "]" not in re.sub(r'"[^"]*"|\'[^\']*\'', "", corpo) and indice + 1 < len(linhas):
                indice += 1
                corpo += " " + linhas[indice]
            origem = (
                "runtime"
                if secao == "project" and chave.group(1) == "dependencies"
                else "build"
                if secao == "build-system"
                else f"opcional:{chave.group(1)}"
                if secao == "project.optional-dependencies"
                else ""
            )
            if origem:
                brutas.extend(
                    (req, origem)
                    for dupla, simples in re.findall(r'"([^"]+)"|\'([^\']+)\'', corpo)
                    for req in (dupla or simples,)
                )
        indice += 1
    agrupadas: dict[str, dict[str, Any]] = {}
    for requisito, origem in brutas:
        achado = re.match(r"\s*([A-Za-z0-9_.-]+)(\[[^\]]*\])?\s*([^;]*?)\s*(?:;(.*))?$", requisito)
        if not achado:
            continue
        nome = _normalizar_nome(achado.group(1))
        if nome == projeto:
            continue
        item = agrupadas.setdefault(
            nome,
            {
                "nome": nome,
                "especificacoes": [],
                "origens": [],
                "marcadores": [],
                "requisitos": [],
                "_conjuntos": {},
            },
        )
        especificacao = achado.group(3).strip()
        # Mesma origem e mesmo marcador: piso e teto em entradas
        # separadas valem juntos (ruff>=0.17.8 + ruff<0.18), não como
        # alternativas. Marcador diferente é alternativa de verdade.
        chave_conjunto = (origem, (achado.group(4) or "").strip())
        conjunto = item["_conjuntos"].setdefault(chave_conjunto, [])
        if especificacao and especificacao not in conjunto:
            conjunto.append(especificacao)
        if origem not in item["origens"]:
            item["origens"].append(origem)
        if achado.group(4) and achado.group(4).strip() not in item["marcadores"]:
            item["marcadores"].append(achado.group(4).strip())
        item["requisitos"].append(requisito)
    for item in agrupadas.values():
        item["especificacoes"] = [",".join(partes) for partes in item.pop("_conjuntos").values() if partes]
    return [agrupadas[nome] for nome in sorted(agrupadas)]


def _item_novidade(
    chave: str,
    tipo: str,
    titulo: str,
    mudanca: str,
    impacto: str,
    risco: str,
    teste: str,
    recomendacao: str,
    fonte: str,
) -> dict[str, Any]:
    return {
        "chave": chave,
        "tipo": tipo,
        "titulo": titulo,
        "mudanca": mudanca,
        "impacto": impacto,
        "risco": risco,
        "teste": teste,
        "recomendacao": recomendacao,
        "fonte": fonte,
    }


def _link_changelog(info: dict[str, Any]) -> str:
    urls = info.get("project_urls") or {}
    for chave in ("Changelog", "Change Log", "Release notes", "Release Notes", "History", "Releases"):
        if urls.get(chave):
            return str(urls[chave])
    for chave in ("Source", "Source Code", "Repository", "Homepage", "Home"):
        if urls.get(chave):
            return str(urls[chave])
    return str(info.get("home_page") or "")


def _wheel_pura(arquivos: list[dict[str, Any]]) -> tuple[bool, bool]:
    """(tem wheel pura py3-none-any, tem algum arquivo) da versão nova."""
    pura = any(str(a.get("filename", "")).endswith("-none-any.whl") for a in arquivos)
    return pura, bool(arquivos)


def _novidades_dependencias(
    raiz: Path, buscar: Buscador, limitacoes: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    dependencias = dependencias_declaradas(raiz)
    itens: list[dict[str, Any]] = []
    inventario: list[dict[str, Any]] = []
    detalhes: dict[str, dict[str, Any]] = {}
    for dep in dependencias:
        try:
            dados = buscar(f"https://pypi.org/pypi/{dep['nome']}/json", "GET", None)
        except Exception as erro:  # fonte fora do ar não derruba a auditoria
            limitacoes.append(f"PyPI indisponível para `{dep['nome']}` ({type(erro).__name__}).")
            continue
        info = dados.get("info") or {}
        nova = str(info.get("version") or "")
        if not nova:
            continue
        detalhes[dep["nome"]] = dados
        especificacoes = dep["especificacoes"] or [""]
        dentro = any(_satisfaz(nova, esp) for esp in especificacoes)
        piso = max(
            (p for esp in especificacoes if (p := _piso(esp))),
            key=lambda v: _versao_tupla(v)[0],
            default=None,
        )
        pura, tem_arquivo = _wheel_pura(dados.get("urls") or [])
        exclui_ios = bool(dep["marcadores"]) and all("ios" in m for m in dep["marcadores"])
        ashell = (
            "fora do iOS por marcador"
            if exclui_ios
            else "wheel pura (provável instalação sem compilar)"
            if pura
            else "sem wheel pura: risco de compilação no a-Shell"
            if tem_arquivo
            else "sem arquivos publicados na versão"
        )
        inventario.append(
            {
                "nome": dep["nome"],
                "origens": ", ".join(dep["origens"]),
                "faixa": " ou ".join(especificacoes) or "sem faixa declarada",
                "nova": nova,
                "ashell": ashell,
            }
        )
        fonte = f"https://pypi.org/project/{dep['nome']}/{nova}/"
        changelog = _link_changelog(info)
        if changelog:
            fonte += f" · changelog/release notes: {changelog}"
        teste = (
            "suíte completa + Ruff/mypy/Vulture, instalação limpa e, sendo runtime, "
            "instalação/uso no a-Shell (iPhone) antes de subir o piso"
        )
        if not dentro:
            numeros = _versao_tupla(nova)[0]
            serie = numeros[1] if numeros[0] == 0 and len(numeros) > 1 else 0
            itens.append(
                _item_novidade(
                    f"dep-fora-da-faixa:{dep['nome']}:{numeros[0]}.{serie}",
                    "dependência",
                    f"`{dep['nome']}` {nova} fora da faixa declarada",
                    f"faixa atual {' ou '.join(especificacoes)} ({', '.join(dep['origens'])}); "
                    f"PyPI já serve {nova}",
                    "usuário não recebe a versão nova; correções e segurança dela ficam de fora "
                    "até decisão de ampliar a faixa",
                    "médio (alto se houver vulnerabilidade corrigida só nela)",
                    teste,
                    "ler changelog/release notes, testar a faixa ampliada em PR próprio "
                    "nos irmãos que usam o pacote e só então ajustar o pin; sem auto-update",
                    fonte,
                )
            )
        elif piso:
            numeros_nova, _ = _versao_tupla(nova)
            numeros_piso, _ = _versao_tupla(piso)
            major_nova = numeros_nova[0] > numeros_piso[0] or (
                numeros_piso[0] == 0 and len(numeros_nova) > 1 and numeros_nova[1] > numeros_piso[1]
            )
            if major_nova:
                serie = numeros_nova[1] if numeros_nova[0] == 0 and len(numeros_nova) > 1 else 0
                itens.append(
                    _item_novidade(
                        f"dep-major-na-faixa:{dep['nome']}:{numeros_nova[0]}.{serie}",
                        "dependência",
                        f"`{dep['nome']}` {nova}: major/0.x nova dentro da faixa",
                        f"piso {piso}, faixa {' ou '.join(especificacoes)} já permite {nova}",
                        "instalação nova/atualizada já pode receber mudança incompatível sem PR que a valide",
                        "médio",
                        teste,
                        "validar contra a versão nova e subir o piso (ou pôr teto) em PR "
                        "próprio, conferindo breaking/depreciação no changelog",
                        fonte,
                    )
                )
        requer_python = str(info.get("requires_python") or "")
        if requer_python:
            excluidos = [py for py in PY_SUPORTADOS if not _satisfaz(py, requer_python)]
            if excluidos and dentro:
                itens.append(
                    _item_novidade(
                        f"dep-python:{dep['nome']}:{'+'.join(excluidos)}",
                        "dependência",
                        f"`{dep['nome']}` {nova} exclui Python {', '.join(excluidos)}",
                        f"requires-python da versão nova: `{requer_python}`; suporte ultra: "
                        f"{PY_SUPORTADOS[0]}–{PY_SUPORTADOS[-1]}",
                        "nesses Pythons o resolvedor volta p/ versão antiga do pacote ou falha; "
                        "a-Shell e matriz 3.10–3.15 podem divergir",
                        "médio",
                        "matriz CI 3.10–3.15 + instalação no a-Shell; conferir marcador "
                        "python_version por faixa",
                        "declarar marcador/faixa por Python ou segurar o piso até o suporte "
                        "à versão excluída ser revisto pelo Eduardo",
                        fonte,
                    )
                )
        if "runtime" in dep["origens"] and not pura and not exclui_ios and tem_arquivo:
            itens.append(
                _item_novidade(
                    f"dep-ashell:{dep['nome']}",
                    "a-Shell",
                    f"`{dep['nome']}` {nova} sem wheel pura",
                    f"arquivos da versão nova não trazem wheel `-none-any` ({ashell})",
                    "no a-Shell/iOS a instalação pode exigir compilação e quebrar, "
                    "como já ocorreu com extensão compilada",
                    "alto p/ o a-Shell",
                    "instalar limpo no a-Shell real; sem aparelho, não declarar instalável",
                    "segurar piso/teto na última versão com wheel pura ou marcador "
                    "sys_platform, com fallback Python puro quando houver",
                    fonte,
                )
            )
    ultimas = {d["nome"]: d["nova"] for d in inventario}
    itens.extend(_novidades_vulnerabilidades(dependencias, ultimas, buscar, limitacoes))
    return itens, inventario


def _intervalo(especificacao: str) -> tuple[str | None, str | None]:
    piso = _piso(especificacao)
    tetos = re.findall(r"<\s*([0-9][^\s,;]*)", especificacao)
    teto = min(tetos, key=lambda v: _versao_tupla(v)[0]) if tetos else None
    return piso, teto


def _vuln_alcanca_faixa(vuln: dict[str, Any], especificacoes: list[str], ultima: str) -> str | None:
    """Correção se a versão nova do PyPI está afetada e a faixa a alcança.

    Faixa antiga permitir versão vulnerável não vira item: o resolvedor
    instala a mais nova compatível. Item é quando nem a mais nova está
    corrigida, ou a correção ficou fora da faixa declarada.
    """
    for afetado in vuln.get("affected") or []:
        pacote = (afetado.get("package") or {}).get("ecosystem")
        if pacote and pacote != "PyPI":
            continue
        if ultima and ultima in (afetado.get("versions") or []):
            # Correção só do intervalo que abrange a versão; fixed de
            # outra série não é correção confirmada desta.
            corrigidas: list[str] = []
            for faixa in afetado.get("ranges") or []:
                if faixa.get("type") not in (None, "ECOSYSTEM", "SEMVER"):
                    continue
                introduzida_v: str | None = None
                for evento in faixa.get("events") or []:
                    if "introduced" in evento:
                        introduzida_v = str(evento["introduced"])
                    if "fixed" in evento:
                        fixa = str(evento["fixed"])
                        abrange = (
                            introduzida_v in (None, "0") or _comparar_versoes(ultima, introduzida_v) >= 0
                        ) and _comparar_versoes(ultima, fixa) < 0
                        if abrange:
                            corrigidas.append(fixa)
                        introduzida_v = None
            return min(corrigidas, key=lambda v: _versao_tupla(v)[0], default="sem correção publicada")
        for faixa in afetado.get("ranges") or []:
            # Range GIT traz hash de commit, não versão do PyPI.
            if faixa.get("type") not in (None, "ECOSYSTEM", "SEMVER"):
                continue
            introduzida: str | None = None
            for evento in faixa.get("events") or []:
                if "introduced" in evento:
                    introduzida = str(evento["introduced"])
                if "fixed" in evento or evento is (faixa.get("events") or [None])[-1]:
                    corrigida = str(evento["fixed"]) if "fixed" in evento else None
                    for especificacao in especificacoes or [""]:
                        piso, teto = _intervalo(especificacao)
                        baixo = max(
                            [v for v in (piso, introduzida) if v and v != "0"],
                            key=lambda v: _versao_tupla(v)[0],
                            default=None,
                        )
                        alto = min(
                            [v for v in (teto, corrigida) if v],
                            key=lambda v: _versao_tupla(v)[0],
                            default=None,
                        )
                        afetada = (
                            introduzida in (None, "0") or _comparar_versoes(ultima, introduzida) >= 0
                        ) and (corrigida is None or _comparar_versoes(ultima, corrigida) < 0)
                        if afetada and (baixo is None or alto is None or _comparar_versoes(baixo, alto) < 0):
                            return corrigida or "sem correção publicada"
                    introduzida = None
    return None


def _novidades_vulnerabilidades(
    dependencias: list[dict[str, Any]],
    ultimas: dict[str, str],
    buscar: Buscador,
    limitacoes: list[str],
) -> list[dict[str, Any]]:
    if not dependencias:
        return []
    try:
        resposta = buscar(
            "https://api.osv.dev/v1/querybatch",
            "POST",
            {
                # Só a versão nova: histórico inteiro seria lento e ruidoso.
                "queries": [
                    {
                        "package": {"name": dep["nome"], "ecosystem": "PyPI"},
                        "version": ultimas.get(dep["nome"], ""),
                    }
                    for dep in dependencias
                    if ultimas.get(dep["nome"])
                ]
            },
        )
    except Exception as erro:
        limitacoes.append(f"OSV indisponível nesta rodada ({type(erro).__name__}).")
        return []
    itens: list[dict[str, Any]] = []
    resultados = resposta.get("results") or []
    consultadas = 0
    consultaveis = [dep for dep in dependencias if ultimas.get(dep["nome"])]
    for dep, resultado in zip(consultaveis, resultados, strict=False):
        for resumo in (resultado or {}).get("vulns") or []:
            if consultadas >= 60:
                limitacoes.append("OSV: teto de 60 detalhes por rodada atingido.")
                return itens
            consultadas += 1
            try:
                vuln = buscar(f"https://api.osv.dev/v1/vulns/{resumo['id']}", "GET", None)
            except Exception:
                continue
            corrigida = _vuln_alcanca_faixa(vuln, dep["especificacoes"], ultimas.get(dep["nome"], ""))
            if corrigida is None:
                continue
            severidade = str((vuln.get("database_specific") or {}).get("severity") or "não informada")
            itens.append(
                _item_novidade(
                    f"vuln:{dep['nome']}:{resumo['id']}",
                    "vulnerabilidade",
                    f"`{dep['nome']}`: {resumo['id']} afeta a versão nova do PyPI",
                    f"{vuln.get('summary') or 'sem resumo no OSV'}; severidade {severidade}; "
                    f"corrigida em {corrigida}",
                    "instalação dentro da faixa atual pode trazer a versão afetada",
                    "alto" if severidade.upper() in {"HIGH", "CRITICAL"} else "médio",
                    "suíte completa + pip-audit/OSV limpo após subir o piso; a-Shell se runtime",
                    "subir o piso p/ a versão corrigida em PR próprio (irmãos conferidos), "
                    "sem auto-update silencioso",
                    f"https://osv.dev/vulnerability/{resumo['id']}",
                )
            )
    return itens


_APIS_DEPRECIADAS = {
    "datetime.utcnow": "depreciado desde 3.12; usar datetime.now(timezone.utc)",
    "datetime.utcfromtimestamp": "depreciado desde 3.12; usar fromtimestamp com tz",
    "asyncio.get_event_loop": "depreciado sem laço rodando; usar get_running_loop",
    "pkg_resources": "depreciado; usar importlib.metadata/resources",
    "distutils": "removido no 3.12; usar setuptools/packaging",
    "inspect.getargspec": "removido no 3.11; usar inspect.signature",
    "threading.currentThread": "alias depreciado; usar current_thread",
    "ssl.wrap_socket": "depreciado; usar SSLContext.wrap_socket",
    "locale.getdefaultlocale": "depreciado desde 3.11; usar locale.getlocale",
    "unittest.makeSuite": "removido no 3.13; usar TestLoader.loadTestsFromTestCase",
}


def _novidades_python_codigo(raiz: Path) -> list[dict[str, Any]]:
    evidencias: dict[str, list[str]] = {}
    for caminho in _arquivos(raiz, (".py",)):
        relativo = caminho.relative_to(raiz).as_posix()
        if any(parte in _FORA_PRODUCAO for parte in caminho.relative_to(raiz).parts):
            continue
        try:
            arvore = ast.parse(_texto(caminho))
        except SyntaxError:
            continue
        for no in ast.walk(arvore):
            nome = ""
            if isinstance(no, ast.Attribute):
                nome = _nome_chamada(no)
            elif isinstance(no, ast.Import):
                nome = no.names[0].name.split(".")[0] if no.names else ""
            elif isinstance(no, ast.ImportFrom) and no.module:
                nome = no.module.split(".")[0]
            for api in _APIS_DEPRECIADAS:
                if nome == api or nome.endswith("." + api):
                    evidencias.setdefault(api, []).append(f"{relativo}:{getattr(no, 'lineno', 0)}")
    return [
        _item_novidade(
            f"python-api-depreciada:{api}",
            "Python",
            f"API depreciada no código: `{api}`",
            _APIS_DEPRECIADAS[api],
            "quebra ou warning na matriz 3.10–3.15 e no Python embutido do a-Shell",
            "médio",
            "suíte na matriz 3.10–3.15 sem warnings novos + a-Shell",
            "migrar p/ a substituta com detecção de recurso, mantendo 3.10",
            "https://docs.python.org/3/whatsnew/ · evidência: " + ", ".join(sorted(set(locais))[:10]),
        )
        for api, locais in sorted(evidencias.items())
    ]


def _novidades_python(
    buscar: Buscador, limitacoes: list[str], hoje: date
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        ciclos = buscar("https://endoflife.date/api/python.json", "GET", None)
    except Exception as erro:
        limitacoes.append(f"endoflife.date indisponível nesta rodada ({type(erro).__name__}).")
        return [], []
    itens: list[dict[str, Any]] = []
    inventario: list[dict[str, Any]] = []
    for ciclo in ciclos:
        serie = str(ciclo.get("cycle") or "")
        if serie not in PY_SUPORTADOS and _comparar_versoes(serie, PY_SUPORTADOS[-1]) <= 0:
            continue
        inventario.append(
            {
                "serie": serie,
                "ultima": str(ciclo.get("latest") or ""),
                "eol": str(ciclo.get("eol") or ""),
            }
        )
        if serie not in PY_SUPORTADOS:
            itens.append(
                _item_novidade(
                    f"python-serie-nova:{serie}",
                    "Python",
                    f"Python {serie} publicado, fora do suporte declarado",
                    f"série {serie} (última {ciclo.get('latest')}, EOL {ciclo.get('eol')}); "
                    f"suporte ultra declarado {PY_SUPORTADOS[0]}–{PY_SUPORTADOS[-1]}",
                    "classifiers, matriz CI e dependências podem ficar atrás da série nova",
                    "baixo",
                    "matriz CI com a série nova + a-Shell (Python embutido) antes de declarar",
                    "decidir ampliar o suporte em PR próprio; sem declarar sem testar",
                    "https://endoflife.date/python · https://devguide.python.org/versions/",
                )
            )
            continue
        try:
            eol = date.fromisoformat(str(ciclo.get("eol")))
        except ValueError:
            continue
        if eol <= hoje + timedelta(days=180):
            estado = "já passou" if eol <= hoje else "está próximo"
            itens.append(
                _item_novidade(
                    f"python-eol:{serie}:{eol.isoformat()}",
                    "Python",
                    f"EOL do Python {serie} {estado} ({eol.isoformat()})",
                    f"série suportada {serie}, última {ciclo.get('latest')}, EOL {eol.isoformat()}",
                    "sem correções de segurança do CPython; dependências passam a excluir "
                    "a série e o a-Shell pode ficar nela",
                    "médio",
                    "matriz 3.10–3.15 + instalação no a-Shell antes de qualquer remoção",
                    "Eduardo decide manter (compatibilidade a-Shell) ou remover a série; "
                    "a auditoria não remove suporte sozinha",
                    "https://endoflife.date/python · https://devguide.python.org/versions/",
                )
            )
    return itens, inventario


def _novidades_actions(raiz: Path, buscar: Buscador, limitacoes: list[str]) -> list[dict[str, Any]]:
    usos: dict[str, set[str]] = {}
    pasta = raiz / ".github" / "workflows"
    if pasta.exists():
        for workflow in sorted(pasta.glob("*.y*ml")):
            for linha in _texto(workflow).splitlines():
                if linha.lstrip().startswith("#"):
                    continue
                achado = re.search(r"uses:\s*([\w.-]+/[\w.-]+)(?:/[\w./-]+)?@([^\s#]+)", linha)
                if achado:
                    usos.setdefault(achado.group(1), set()).add(achado.group(2))
            if re.search(r"(?m)^\s*permissions:\s*write-all\s*$", _texto(workflow)):
                usos.setdefault("__write-all__", set()).add(workflow.name)
    itens: list[dict[str, Any]] = []
    for repo, refs in sorted(usos.items()):
        if repo == "__write-all__":
            itens.append(
                _item_novidade(
                    f"action-write-all:{','.join(sorted(refs))}",
                    "GitHub Actions",
                    "Workflow com `permissions: write-all`",
                    f"workflows: {', '.join(sorted(refs))}",
                    "token mais amplo que o necessário em caso de action comprometida",
                    "médio",
                    "rodar o workflow manual/CI após restringir",
                    "declarar permissions mínimas por job",
                    "https://docs.github.com/actions/security-guides/automatic-token-authentication",
                )
            )
            continue
        for ref in sorted(refs):
            if ref in {"main", "master"} or ref.startswith("release/"):
                itens.append(
                    _item_novidade(
                        f"action-branch-movel:{repo}@{ref}",
                        "GitHub Actions",
                        f"`{repo}@{ref}` em branch móvel",
                        "a referência muda sem PR neste repositório",
                        "mudança externa entra sozinha no CI/publicação (supply chain)",
                        "médio",
                        "CI completo do workflow afetado após fixar",
                        "avaliar fixar por tag major revisada ou SHA, como os demais pins",
                        f"https://github.com/{repo}",
                    )
                )
        try:
            if repo.startswith("kaduvercosa/"):
                dados = buscar(f"https://api.github.com/repos/{repo}", "GET", None)
                padrao = str(dados.get("default_branch") or "master")
                branch = buscar(f"https://api.github.com/repos/{repo}/branches/{padrao}", "GET", None)
                cabeca = str((branch.get("commit") or {}).get("sha") or "")
                for ref in sorted(refs):
                    if re.fullmatch(r"[0-9a-f]{40}", ref) and cabeca and ref != cabeca:
                        itens.append(
                            _item_novidade(
                                f"action-pin-atrasado:{repo}:{cabeca[:12]}",
                                "GitHub Actions",
                                f"Pin de `{repo}` atrás da branch padrão",
                                f"pin {ref[:12]}…; {padrao} em {cabeca[:12]}…",
                                "correções do workflow compartilhado não chegam até o bump deliberado",
                                "baixo",
                                "disparo manual da auditoria/changelog após o bump + CI",
                                "revisar o diff do reutilizável e bumpar o SHA em PR próprio",
                                f"https://github.com/{repo}/compare/{ref}...{cabeca}",
                            )
                        )
                continue
            release = buscar(f"https://api.github.com/repos/{repo}/releases/latest", "GET", None)
        except Exception as erro:
            limitacoes.append(f"GitHub indisponível para `{repo}` ({type(erro).__name__}).")
            continue
        tag = str(release.get("tag_name") or "")
        major_nova = re.match(r"v?(\d+)", tag)
        if not major_nova:
            continue
        for ref in sorted(refs):
            major_atual = re.fullmatch(r"v(\d+)", ref)
            if major_atual and int(major_nova.group(1)) > int(major_atual.group(1)):
                itens.append(
                    _item_novidade(
                        f"action-major:{repo}:v{major_nova.group(1)}",
                        "GitHub Actions",
                        f"`{repo}` {tag}: major nova (uso atual @{ref})",
                        f"release {tag} publicada em {str(release.get('published_at') or '')[:10]}",
                        "major de action pode mudar runtime, permissões e comportamento do CI",
                        "médio",
                        "CI completo + disparo manual dos workflows que usam a action",
                        "ler release notes, bumpar em PR próprio conferindo permissions; sem auto-update",
                        str(release.get("html_url") or f"https://github.com/{repo}/releases"),
                    )
                )
    return itens


_PALAVRAS_ASHELL = ("python", "subprocess", "shortcut", "atalho", "pip", "ios_system")


def _novidades_ashell(buscar: Buscador, limitacoes: list[str], hoje: date) -> list[dict[str, Any]]:
    itens: list[dict[str, Any]] = []
    desde = (hoje - timedelta(days=90)).isoformat()
    try:
        releases = buscar("https://api.github.com/repos/holzschu/a-shell/releases?per_page=5", "GET", None)
        commits = buscar(
            f"https://api.github.com/repos/holzschu/a-shell/commits?since={desde}T00:00:00Z&per_page=50",
            "GET",
            None,
        )
    except Exception as erro:
        limitacoes.append(f"GitHub indisponível para holzschu/a-shell ({type(erro).__name__}).")
        return itens
    for release in releases if isinstance(releases, list) else []:
        publicado = str(release.get("published_at") or "")[:10]
        try:
            recente = date.fromisoformat(publicado) >= hoje - timedelta(days=90)
        except ValueError:
            recente = False
        if recente:
            itens.append(
                _item_novidade(
                    f"ashell-release:{release.get('tag_name')}",
                    "a-Shell",
                    f"a-Shell {release.get('tag_name')} publicado em {publicado}",
                    "release nova do ambiente de teste no iPhone (Python embutido, "
                    "subprocesso/Atalho, arquivos e rede podem mudar)",
                    "comportamento no aparelho pode divergir do CI Linux/Windows",
                    "médio",
                    "validar no iPhone/a-Shell real: instalação editável, download, "
                    "Atalho e fila antes de declarar compatível",
                    "ler as release notes e testar no aparelho; sem presumir pelo CI",
                    str(release.get("html_url") or "https://github.com/holzschu/a-shell/releases"),
                )
            )
    relevantes = []
    for commit in commits if isinstance(commits, list) else []:
        mensagem = str((commit.get("commit") or {}).get("message") or "").splitlines()
        primeira = mensagem[0] if mensagem else ""
        if any(palavra in primeira.lower() for palavra in _PALAVRAS_ASHELL):
            relevantes.append(
                f"{str(commit.get('sha') or '')[:7]} {primeira[:90]} ({commit.get('html_url') or ''})"
            )
    if relevantes:
        itens.append(
            _item_novidade(
                "ashell-commits:" + hashlib.sha256("\n".join(relevantes).encode()).hexdigest()[:12],
                "a-Shell",
                "Commits recentes do a-Shell em Python/subprocesso/Atalho/pip",
                "; ".join(relevantes[:5]),
                "mudança no ambiente do iPhone pode afetar partida, banner do Atalho, "
                "subprocesso e instalação editável",
                "médio",
                "teste no aparelho real (Atalho direto e delegado, fila, download) após atualizar o a-Shell",
                "acompanhar até virar release e validar no iPhone; nada muda no código só pelo commit",
                "https://github.com/holzschu/a-shell/commits",
            )
        )
    return itens


def auditar_novidades(
    raiz: Path, buscar: Buscador = _buscar_padrao, hoje: date | None = None
) -> dict[str, Any]:
    """Novidades que exigem decisão + inventário + limitações das fontes."""
    raiz = raiz.resolve()
    hoje = hoje or datetime.now(timezone.utc).date()
    limitacoes = [
        "Plataformas/serviços de streaming: sem fonte oficial automatizável de "
        "changelog de API identificada; a auditoria não inventa endpoint. "
        "Quebra de catálogo/login é coberta pelo canary do programa e por "
        "validação com conta real do Eduardo.",
        "Versão instalada de cada dependência não é conhecida no CI: a "
        "comparação é faixa declarada no pyproject × versão nova do PyPI.",
        "Breaking/depreciação de dependência só é afirmado com evidência; "
        "sem leitura do changelog, o item traz o link p/ conferência humana.",
    ]
    itens_dep, inventario_dep = _novidades_dependencias(raiz, buscar, limitacoes)
    itens_py, inventario_py = _novidades_python(buscar, limitacoes, hoje)
    itens = (
        itens_dep
        + itens_py
        + _novidades_python_codigo(raiz)
        + _novidades_actions(raiz, buscar, limitacoes)
        + _novidades_ashell(buscar, limitacoes, hoje)
    )
    # Deduplica por chave (mesma novidade vinda de duas origens = um item).
    unicos = {item["chave"]: item for item in itens}
    itens = [unicos[chave] for chave in sorted(unicos)]
    base = json.dumps([i["chave"] for i in itens], ensure_ascii=False, sort_keys=True)
    return {
        "itens": itens,
        "inventario_dependencias": inventario_dep,
        "inventario_python": inventario_py,
        "limitacoes": limitacoes,
        "fingerprint": hashlib.sha256(base.encode("utf-8")).hexdigest(),
        "gerado_em": hoje.isoformat(),
    }


def relatorio_novidades_markdown(novidades: dict[str, Any]) -> str:
    linhas = [
        f"<!-- auditoria-novidades:fingerprint={novidades['fingerprint']} -->",
        "<!-- auditoria-novidades:chaves=" + ",".join(item["chave"] for item in novidades["itens"]) + " -->",
        "",
        "## Novidades que exigem decisão",
        "",
        "Relatório deduplicado da auditoria semanal: uma única issue por",
        "programa, atualizada só quando este fingerprint muda. Nada é",
        "atualizado automaticamente; cada item espera decisão do Eduardo.",
        "",
    ]
    if not novidades["itens"]:
        linhas += ["Nenhuma novidade que exija decisão nesta rodada.", ""]
    for item in novidades["itens"]:
        linhas += [
            f"### [{item['tipo']}] {item['titulo']}",
            "",
            f"- **Mudança:** {item['mudanca']}",
            f"- **Impacto:** {item['impacto']}",
            f"- **Risco:** {item['risco']}",
            f"- **Teste necessário:** {item['teste']}",
            f"- **Recomendação:** {item['recomendacao']}",
            f"- **Fonte:** {item['fonte']}",
            "",
        ]
    if novidades["inventario_dependencias"]:
        linhas += [
            "## Inventário de dependências (faixa × PyPI × a-Shell)",
            "",
            "| Pacote | Origem | Faixa declarada | Nova no PyPI | a-Shell |",
            "|---|---|---|---|---|",
        ]
        linhas += [
            f"| `{d['nome']}` | {d['origens']} | `{d['faixa']}` | {d['nova']} | {d['ashell']} |"
            for d in novidades["inventario_dependencias"]
        ]
        linhas.append("")
    if novidades["inventario_python"]:
        linhas += ["## Inventário Python", ""]
        linhas += [
            f"- {p['serie']}: última {p['ultima']}, EOL {p['eol']}" for p in novidades["inventario_python"]
        ]
        linhas.append("")
    linhas += ["## Limitações das fontes", ""]
    linhas += [f"- {limitacao}" for limitacao in novidades["limitacoes"]]
    linhas.append("")
    return "\n".join(linhas)


def relatorio_markdown(
    achados: list[dict[str, Any]],
    metricas: dict[str, Any] | None = None,
    novidades: dict[str, Any] | None = None,
) -> str:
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
    texto = "\n".join(linhas) + "\n"
    if novidades is not None:
        texto += "\n" + relatorio_novidades_markdown(novidades)
    return texto


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Auditoria determinística semanal dos repositórios ultra.")
    parser.add_argument("--raiz", default=".", help="raiz do repositório auditado")
    parser.add_argument("--saida", default="relatorio-auditoria.md", help="caminho do relatório Markdown")
    parser.add_argument(
        "--novidades",
        action="store_true",
        help="consultar PyPI/OSV/GitHub/endoflife.date e gerar o relatório de novidades",
    )
    args = parser.parse_args(argv)
    achados = auditar(Path(args.raiz))
    _achados_async, metricas = auditar_assincronicidade(Path(args.raiz))
    novidades = auditar_novidades(Path(args.raiz)) if args.novidades else None
    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(relatorio_markdown(achados, metricas, novidades), encoding="utf-8")
    saida.with_name("achados.json").write_text(
        json.dumps(achados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if novidades is not None:
        saida.with_name("novidades.json").write_text(
            json.dumps(novidades, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        saida.with_name("novidades-issue.md").write_text(
            "# Auditoria semanal: novidades e riscos\n\n" + relatorio_novidades_markdown(novidades),
            encoding="utf-8",
        )
        print(
            f"{len(achados)} achado(s), {len(novidades['itens'])} novidade(s) "
            f"(fingerprint {novidades['fingerprint'][:12]}); relatório em {saida}"
        )
    else:
        print(f"{len(achados)} achado(s); relatório em {saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
