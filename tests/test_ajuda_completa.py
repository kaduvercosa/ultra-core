"""Ajuda completa do udl/ultra_core: inventário parser x home.

Nenhum comando, subcomando, alias ou flag do orquestrador (e das
portas leves) pode ficar escondido, repetido ou com descrição longa/
genérica: cada item aparece uma vez, com descrição concisa, na home
que ``udl``/``--help`` mostra -- e cabe no iPhone estreito.
"""

from __future__ import annotations

import re
from collections import Counter

import pytest

from ultra_core.orquestrador import cli
from ultra_core.orquestrador.config import Config
from ultra_core.orquestrador.home import COMANDOS, FLAGS, GRUPOS_FLAGS, MODOS, SUBCOMANDOS, home_texto
from ultra_core.ui import TerminalUI
from ultra_core.ui.texto import largura_celulas

# Aliases do despacho (main/_fila/_config/_completion) fora das
# constantes do cli: a ajuda tem de mostrar todos, uma vez cada.
ALIASES_DESPACHO = {
    "download",
    "baixar",
    "buscar",
    "compare",
    "qdl",
    "tdl",
    "dzdl",
    "queue",
    "add",
    "home",
    "ajuda",
    "help",
    "version",
    "list",
    "ls",
    "rodar",
    "run",
    "remove",
    "rm",
    "clear",
    "mostrar",
    "pwsh",
}

# Flags que o orquestrador/portas leves interpretam (não as do dono,
# que vão repassadas): cada uma uma vez nos painéis de flags.
FLAGS_ESPERADAS = {
    "--perfil",
    "--em",
    "--em=",
    "--simular",
    "--version",
    "-V",
    "--",
    "-h",
    "--help",
    "@fila",
    "@lista.txt",
    "--atalho",
    "--atalho-json",
    "--tentativas",
    "--espera",
    "-t",
    "--type",
    "--tipo",
    "-l",
    "--limit",
    "--filter-label",
    "-sd",
    "--sort-date",
    "-sq",
    "--skip-quality",
    "--completo",
    "--json",
    "--fix",
    "--dry-run",
    "--quiet",
    "-q",
    "--check",
    "--dir",
    "-o",
    "--saida",
    "--abrir",
}

GENERICA = ("modo compartilhado", "programa escolhido", "comando do programa", "faz a ação")


def _nomes_e_aliases() -> Counter:
    contagem: Counter = Counter()
    for comando in (*COMANDOS, *MODOS):
        contagem[comando.nome] += 1
        for alias in comando.aliases.split(", "):
            if alias:
                contagem[alias] += 1
    for comando in SUBCOMANDOS:
        # Subcomando conta pelo nome completo e pelos aliases; o
        # primeiro termo (fila/config/...) já é comando principal.
        contagem[comando.nome] += 1
        for alias in comando.aliases.split(", "):
            if alias:
                contagem[alias] += 1
    return contagem


def test_todo_comando_e_alias_aparece_uma_vez():
    contagem = _nomes_e_aliases()
    esperados = set(cli._COMANDOS) | set(cli._ALIASES_PROGRAMA) | ALIASES_DESPACHO
    # perfil/perfis: comando principal + subcomando de config contam
    # como duas portas reais (udl perfil e udl config perfis).
    for nome in esperados:
        assert contagem[nome] >= 1, f"escondido na ajuda: {nome}"
    # add/perfil/perfis são duas portas reais (solto e subcomando).
    repetidos = {nome: n for nome, n in contagem.items() if n > 1 and nome not in {"add", "perfil", "perfis"}}
    assert not repetidos, f"repetido na ajuda: {repetidos}"
    # Nenhum modo compartilhado fora da lista (parser x ajuda).
    assert {c.nome for c in MODOS} == set(cli._COMPARTILHADOS)
    # Subcomandos próprios completos.
    assert {c.nome for c in SUBCOMANDOS} == {
        "fila adicionar",
        "fila listar",
        "fila nome",
        "fila repetir",
        "fila retry",
        "fila baixar",
        "fila remover",
        "fila limpar",
        "config show",
        "config get",
        "config set",
        "config path",
        "config perfis",
        "config backup",
        "completion bash",
        "completion zsh",
        "completion fish",
        "completion powershell",
        "hooks exemplos",
    }


def test_toda_flag_aparece_sem_duplicata_com_descricao_concisa():
    rotulos = [flag for flag, _ in FLAGS]
    for _titulo, grupo in GRUPOS_FLAGS:
        rotulos += [flag for flag, _ in grupo]
    rotulos.append("-h, --help")  # render_home acrescenta
    # Nenhuma entrada duplicada (flag pode voltar em outro contexto,
    # ex.: --atalho em dl/retry/fila baixar, sempre com o contexto).
    assert len(rotulos) == len(set(rotulos)), rotulos
    texto = " ".join(rotulos)
    for flag in FLAGS_ESPERADAS:
        # Token inteiro (não prefixo de outra flag): --em não conta
        # dentro de --em=, --atalho não conta dentro de --atalho-json.
        padrao = re.escape(flag) + (r"(?=[\w])" if flag.endswith("=") else r"(?![\w-])")
        assert re.findall(padrao, texto), f"flag escondida: {flag} em {rotulos}"
    descricoes = [desc for _, desc in FLAGS]
    for _titulo, grupo in GRUPOS_FLAGS:
        descricoes += [desc for _, desc in grupo]
    for desc in descricoes:
        assert 8 <= largura_celulas(desc) <= 44, desc
        assert not any(generica in desc for generica in GENERICA), desc


def test_descricoes_de_comando_concisas_e_uso_curto():
    for comando in (*COMANDOS, *MODOS, *SUBCOMANDOS):
        assert 8 <= largura_celulas(comando.descricao) <= 44, comando
        assert not any(generica in comando.descricao for generica in GENERICA), comando
        assert comando.uso, comando
        assert largura_celulas(comando.uso) <= 40, comando
        assert largura_celulas(comando.exemplo) <= 32, comando


@pytest.mark.parametrize("largura", [110, 80, 48, 40, 37])
def test_home_completa_cabe_e_mostra_tudo(largura):
    terminal = TerminalUI(cor=False, unicode=True, largura=largura)
    texto = home_texto(Config(), largura=largura, terminal=terminal)
    assert "\x1b[" not in texto
    assert all(largura_celulas(linha) <= largura - 1 for linha in texto.splitlines())
    # Normalizado sem bordas/quebras: token partido na quebra junta.
    junto = "".join(texto.replace("│", " ").split())
    for comando in (*COMANDOS, *MODOS, *SUBCOMANDOS):
        assert comando.nome.replace(" ", "") in junto, (largura, comando.nome)
    for flag in ("--atalho", "--tentativas", "--completo", "--filter-label", "--check", "--dir"):
        assert flag in junto, (largura, flag)
    for painel in ("Comandos", "Modoscompartilhados", "Subcomandos", "Flagsglobais"):
        assert painel in junto, (largura, painel)


def test_home_comando_e_flag_em_accent_descricao_padrao():
    terminal = TerminalUI(accent="255;100;100", cor=True, unicode=True, largura=80)
    texto = home_texto(Config(), largura=80, terminal=terminal)
    trechos = re.findall(r"\033\[([0-9;]*)m([^\033]*)", texto)
    accent = "".join(trecho for codigo, trecho in trechos if codigo == "38;2;255;100;100")
    for esperado in ("dl", "tags [pasta] --em tidal", "fila adicionar <url> [flags]", "--atalho"):
        assert esperado in accent, esperado
    for descricao in ("baixa lote, até misto", "corrige tags/capas", "põe links na fila"):
        assert descricao not in accent, descricao


def test_ajuda_portas_leves_completa_e_concisa(capsys, monkeypatch):
    from ultra_core import fila as fila_mod

    with pytest.raises(SystemExit) as saida:
        fila_mod.main(["--help"])
    assert saida.value.code == 0
    texto = capsys.readouterr().out
    for trecho in ("uso:", "adicionar (add)", "baixar (rodar)", "--dir", "--perfil", "-h, --help"):
        assert trecho in texto, trecho
    assert "usage:" not in texto and "show this help" not in texto
    for acao in ("adicionar", "listar", "nome", "repetir", "retry", "limpar", "baixar", "remover"):
        with pytest.raises(SystemExit):
            fila_mod.main([acao, "--help"])
        ajuda = capsys.readouterr().out
        assert "uso:" in ajuda and "mostra esta ajuda e sai" in ajuda, acao
    with pytest.raises(SystemExit):
        fila_mod.main(["retry", "--help"])
    retry = capsys.readouterr().out
    for flag in ("--atalho", "--atalho-json", "--simular", "só o N-ésimo falho"):
        assert flag in retry, flag

    from ultra_core.auxiliares import report_viewer

    monkeypatch.setattr("sys.argv", ["report_viewer", "--help"])
    with pytest.raises(SystemExit) as saida:
        report_viewer.main()
    assert saida.value.code == 0
    texto = capsys.readouterr().out
    for trecho in ("uso:", "caminho", "-o", "--saida", "--abrir", "mostra esta ajuda e sai"):
        assert trecho in texto, trecho
    assert "usage:" not in texto


def test_rodar_repassa_perfil_e_atalho_como_baixar(monkeypatch, tmp_path):
    from ultra_core import fila as fila_mod

    chamadas = []
    monkeypatch.setattr(
        fila_mod,
        "executar",
        lambda acao, itens, fila, perfil=None: chamadas.append((acao, list(itens), perfil)) or 0,
    )
    for alias in ("baixar", "rodar"):
        codigo = fila_mod.main(
            ["--dir", str(tmp_path), "--perfil", "casa", alias, "--atalho", "--atalho-json"]
        )
        assert codigo == 0
    assert chamadas == [
        ("baixar", ["--atalho", "--atalho-json"], "casa"),
        ("baixar", ["--atalho", "--atalho-json"], "casa"),
    ]


def test_busca_tipo_alias_traduzido_sem_vazar_no_termo():
    termo, tidal = cli._args_busca("tidal", ["--tipo", "album", "artista"])
    assert termo == "artista"
    assert tidal == ["search", "--type", "album", "artista"]
    termo, deezer = cli._args_busca("deezer", ["--tipo=album", "artista"])
    assert termo == "artista"
    assert deezer == ["search", "--tipo=album", "artista"]
    termo, qobuz = cli._args_busca("qobuz", ["--tipo", "album", "artista"])
    assert termo == "artista"
    assert qobuz == ["search"]


def test_dl_sem_link_com_help_abre_home(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_mostrar_home", lambda config: 0)
    assert cli.main(["dl", "--help"]) == 0
    assert cli.main(["download", "-h"]) == 0
    assert cli.main(["baixar", "--help"]) == 0


def test_dl_help_apos_dois_tracos_nao_e_ajuda(capsys):
    assert cli.main(["dl", "--", "--help"]) == 2
