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
import json
import re
import sys
from pathlib import Path
from typing import Any

IGNORAR = {".git", ".venv", "venv", "__pycache__", "node_modules", "dist", "build", ".auditoria-ultra"}
# O próprio auditor e o teste dele citam os marcadores como texto; sem
# esta exclusão, a auditoria do ultra-core acusaria a si mesma toda semana.
EXCLUIR = {"tools/auditoria_semanal.py", "tests/test_auditoria_semanal.py"}
PADRAO_MARCADOR = re.compile(r"\b(TODO|FIXME|XXX|HACK)\b")
PADRAO_VERSAO = re.compile(r"\b(\d+\.\d+\.\d+)\b")
PADRAO_BRANCH_MOVEL = re.compile(r"uses:\s*[\w.-]+/[\w./-]+@(main|master)\b")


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
            citadas = set(PADRAO_VERSAO.findall(_texto(caminho)))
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

    # 2) Marcadores de trabalho pendente acumulados no código.
    marcadores: list[str] = []
    for caminho in _arquivos(raiz, (".py",)):
        for numero, linha in enumerate(_texto(caminho).splitlines(), 1):
            if PADRAO_MARCADOR.search(linha):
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
    return achados


def relatorio_markdown(achados: list[dict[str, Any]]) -> str:
    linhas = [
        "# Auditoria semanal ultra",
        "",
        "Verificação determinística compartilhada (ultra-core): documentação,",
        "marcadores pendentes, workflows e pin do núcleo. A única alteração",
        "automática deste PR é correção segura do Ruff; achado sem correção",
        "automática entra aqui com motivo e melhoria para decisão humana.",
        "Nunca há merge automático: CI, Devin zero e aprovação do Eduardo",
        "continuam obrigatórios.",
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
    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(relatorio_markdown(achados), encoding="utf-8")
    saida.with_name("achados.json").write_text(
        json.dumps(achados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"{len(achados)} achado(s); relatório em {saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
