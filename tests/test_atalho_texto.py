"""Contrato do Atalho iOS: tudo que volta como resultado é texto puro.

Pedido do Eduardo (2026-12-23): "Tudo o que for devolvido como
resultado pro atalho tem que vir em texto" e "Eu só não quero mudar
antes de testar, então gere testes para o atalho". Esta suíte é
caracterização ANTES de qualquer correção: prova o contrato nas
superfícies que o Atalho roda (porta leve ``python3 -m
ultra_core.fila ...``, ``udl fila ...``, ``udl dl --atalho @fila``,
``udl dl LINK @fila``) e no contrato interno entre programas
(sessão externa ``ULTRA_DL_FILA_SESSAO``/``POSICAO`` e a linha
``--atalho-json`` do dono, que só o programa pai captura).

Texto puro aqui quer dizer, no stdout que o Atalho recebe como
resultado: pt-BR legível, sem JSON cru, sem ANSI/cor, sem traceback
e sem token/query de URL. Erro de uso vai para o stderr (também em
texto, sem traceback) com código de saída próprio; o JSON interno
só aparece quando o pai pede ``--atalho --atalho-json`` para
capturar -- nunca no ``--atalho`` sozinho, que é o comando do
Atalho (Long Command).

Regra de 2026-12-24: no baixar/retry do Atalho, stdout/stderr
finais são só o resumo total da fila, qualquer que seja o tipo de
conteúdo; barra/aviso/log intermediário não vaza e erro fatal sem
resumo vira texto final legível, nunca vazio nem traceback.

Programas irmãos são scripts falsos (argv/ambiente gravados, banner,
resumo do link e linha JSON como os de verdade): nenhum teste toca
rede nem baixa nada.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from ultra_core import fila as fila_core
from ultra_core.fila import FilaCompartilhada, Item, Resultado, executar, publicar_andamento
from ultra_core.orquestrador import programas
from ultra_core.orquestrador.cli import main
from ultra_core.orquestrador.consumo import baixar_fila, motivo_do_stderr, resumo_texto

Q1 = "https://www.qobuz.com/br-pt/album/x/abc123"
Q_QUERY = "https://play.qobuz.com/album/abc123?token=SEGREDO123"
T1 = "https://tidal.com/album/111/u"
T_QUERY = "https://tidal.com/album/111?code=SEGREDO123"
INVALIDO = "https://exemplo.com/x"
INVALIDO_QUERY = "https://exemplo.com/x?code=SEGREDO123"
SEGREDO = "SEGREDO123"
MARCADOR_FILHO = "marcador-interno-do-filho"


def assert_texto_puro(saida: str, *, sem_url: bool = False) -> None:
    """O resultado do Atalho: texto legível, nada de máquina vazando."""
    assert "\x1b" not in saida, f"ANSI/cor no resultado: {saida!r}"
    assert "Traceback" not in saida, f"traceback no resultado: {saida!r}"
    assert SEGREDO not in saida, f"token/query no resultado: {saida!r}"
    assert MARCADOR_FILHO not in saida, f"JSON do filho vazou: {saida!r}"
    if sem_url:
        assert "http://" not in saida and "https://" not in saida, f"URL crua: {saida!r}"
    for linha in saida.splitlines():
        texto = linha.strip().strip("│").strip()
        if texto.startswith(("{", "[")) and texto.endswith(("}", "]")) and ":" in texto:
            try:
                dados = json.loads(texto)
            except ValueError:
                continue
            raise AssertionError(f"linha JSON crua no resultado: {linha!r} -> {dados!r}")


def _programa_falso(bin_dir: Path, nome: str, corpo: str) -> Path:
    if sys.platform == "win32":
        (bin_dir / f"{nome}.py").write_text(corpo, encoding="utf-8")
        lancador = bin_dir / f"{nome}.bat"
        lancador.write_text(
            f'@echo off\r\n"{sys.executable}" "%~dp0{nome}.py" %*\r\nexit /b %ERRORLEVEL%\r\n',
            encoding="utf-8",
            newline="",
        )
        return lancador
    script = bin_dir / nome
    script.write_text("#!/usr/bin/env python3\n" + corpo, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


@pytest.fixture()
def ambiente(tmp_path, monkeypatch):
    """Config isolada + qdl/tdl falsos no desenho do contrato real.

    O dono imprime banner e resumo do link no stdout, aviso no
    stderr com ``--aviso`` e a linha JSON só com ``--atalho-json``
    (com marcador interno para provar que ela não vaza). Com
    ``--barulhento`` ele despeja ANSI/traceback/JSON no stdout e
    ANSI/traceback no stderr, para provar o que o pai suprime.
    """
    config_dir = tmp_path / "config"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    registro = tmp_path / "chamadas.jsonl"
    for nome in ("qdl", "tdl"):
        _programa_falso(
            bin_dir,
            nome,
            "import json, os, sys\n"
            "sys.exit(0) if '--version' in sys.argv else None\n"
            "sys.exit(0) if sys.argv[1:3] == ['fila', 'nome'] else None\n"
            "with open(os.environ['UDL_REGISTRO'], 'a', encoding='utf-8') as f:\n"
            f"    f.write(json.dumps(['{nome}', *sys.argv[1:], "
            "os.environ.get('ULTRA_DL_FILA_SESSAO', ''), "
            "os.environ.get('ULTRA_DL_FILA_POSICAO', '')]) + '\\n')\n"
            "if '--barulhento' in sys.argv:\n"
            "    print('\\x1b[31mbanner colorido do dono\\x1b[0m')\n"
            "    print('Traceback (most recent call last):')\n"
            f"    print(json.dumps({{'marcador': '{MARCADOR_FILHO}'}}))\n"
            "    print('\\x1b[31mTraceback cru do dono\\x1b[0m', file=sys.stderr)\n"
            "else:\n"
            "    print('banner do dono')\n"
            "    print('resumo do link (deve ser suprimido no atalho)')\n"
            "if '--aviso' in sys.argv:\n"
            "    print('aviso do dono: rede lenta', file=sys.stderr)\n"
            "if '--barra' in sys.argv:\n"
            "    print('  0%|          | 0.00/30.0M [00:00<?, ?B/s]', file=sys.stderr)\n"
            "    print('100%|██████████| 30.0M/30.0M [00:01<00:00, 30MB/s]', file=sys.stderr)\n"
            "if '--atalho-json' in sys.argv:\n"
            "    print(json.dumps({'ok': '--falhar' not in sys.argv, 'albuns': 1, "
            "'novas': 2, 'falhas': 1 if '--falhar' in sys.argv else 0, "
            f"'marcador': '{MARCADOR_FILHO}'}}))\n"
            "sys.exit(3 if '--falhar' in sys.argv else 0)\n",
        )
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    # Isolamento total: sem migração e HOME temporário, para nenhum
    # teste importar (e marcar) a fila legada real de quem executa.
    monkeypatch.setenv("ULTRA_DL_FILA_SEM_MIGRACAO", "1")
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "casa"))
    monkeypatch.setenv("UDL_REGISTRO", str(registro))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    return registro


@pytest.fixture(autouse=True)
def _isolamento(tmp_path, monkeypatch):
    """Nenhum teste toca a fila legada real de quem executa.

    Sem isto, criar uma fila temporária com migração automática
    importaria os downloads reais e marcaria a origem como já
    importada para a pasta do pytest (achado do devin no PR #51).
    """
    monkeypatch.setenv("ULTRA_DL_FILA_SEM_MIGRACAO", "1")
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "casa"))


def chamadas(registro: Path) -> list[list[str]]:
    if not registro.exists():
        return []
    return [json.loads(linha) for linha in registro.read_text(encoding="utf-8").splitlines()]


# --- porta leve: python3 -m ultra_core.fila AÇÃO ------------------------------


def test_leve_adicionar_valido_texto_puro_sem_url_crua(tmp_path, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("adicionar", [Q_QUERY, T_QUERY], fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.err == ""
    assert "Na fila: posição 1" in saida.out
    assert "[ QOBUZ · ÁLBUM ] abc123" in saida.out
    assert "[ TIDAL · ÁLBUM ] 111" in saida.out
    assert "Nenhum download rodando: inicie o Long Command." in saida.out


def test_leve_adicionar_repetido_e_andamento_texto(tmp_path, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("adicionar", [Q1], fila) == 0
    capsys.readouterr()
    assert executar("adicionar", [Q1], fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "Já está na fila (posição 1)" in saida.out
    assert fila.reivindicar() is not None
    assert executar("adicionar", [Q1], fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "Já está sendo baixado agora" in saida.out


def test_leve_adicionar_invalido_texto_no_stdout_codigo_2(tmp_path, capsys):
    # Caracterização: na porta leve o link inválido é resultado do
    # Atalho (stdout, texto pt-BR) com código 2 -- não é stderr.
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("adicionar", [INVALIDO], fila) == 2
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert saida.err == ""
    assert "Link não reconhecido: só link do Qobuz ou do Tidal" in saida.out
    assert fila.todos() == []


def test_leve_adicionar_invalido_nao_vaza_query(tmp_path, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("adicionar", [INVALIDO_QUERY], fila) == 2
    assert_texto_puro(capsys.readouterr().out)


def test_leve_nome_valido_e_invalido_texto(tmp_path, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("nome", [Q_QUERY, T_QUERY], fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "[ QOBUZ · ÁLBUM ] abc123" in saida.out
    assert "[ TIDAL · ÁLBUM ] 111" in saida.out
    assert executar("nome", [INVALIDO], fila) == 2
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert "Link não reconhecido:" in saida.out


def test_leve_nome_invalido_nao_vaza_query(tmp_path, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("nome", [INVALIDO_QUERY], fila) == 2
    assert_texto_puro(capsys.readouterr().out)


def test_leve_listar_vazia_e_com_itens_texto(tmp_path, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("listar", (), fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "Fila: 0 esperando" in saida.out
    assert "Nenhum download rodando." in saida.out
    fila.adicionar_varios([Q_QUERY, T_QUERY], perfil="casa")
    item = fila.reivindicar()
    assert item is not None
    fila.falhar(item, "rede caiu", codigo=3)
    assert executar("listar", (), fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "1 esperando" in saida.out and "1 falhou" in saida.out
    assert "Esperando" in saida.out and "Falharam" in saida.out
    assert "perfil casa" in saida.out and "rede caiu" in saida.out


def test_leve_listar_banner_andamento_texto(tmp_path, capsys):
    # andamento.json é JSON interno do banner; o listar devolve texto.
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(Q1)
    publicar_andamento(
        "Fila 1/1 · [ QOBUZ · ÁLBUM ] abc123",
        "Artista — Título",
        fila,
        programa="qobuz",
        posicao="1/1",
    )
    assert executar("listar", (), fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "Download em andamento." in saida.out
    # Desenho 32 caracteres: "Fila 1/1 ·" não informa e sai.
    assert "Agora: Artista — Título" in saida.out
    assert "Fila 1/1" not in saida.out


def test_leve_repetir_limpar_remover_texto(tmp_path, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar_varios([Q_QUERY, T_QUERY])
    item = fila.reivindicar()
    assert item is not None
    fila.falhar(item, "rede caiu", codigo=3)
    assert executar("repetir", (), fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "1 link(s) voltaram para a fila." in saida.out
    assert executar("remover", ["1"], fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "Removido da fila: [ QOBUZ · ÁLBUM ] abc123" in saida.out
    assert executar("limpar", ["tudo"], fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "1 link(s) apagados da fila." in saida.out
    assert executar("limpar", (), fila) == 0
    assert "0 link(s) apagados da fila." in capsys.readouterr().out


def test_leve_uso_errado_stderr_texto_stdout_vazio_codigo_2(tmp_path, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    for acao, argumentos in (
        ("adicionar", ()),
        ("nome", ()),
        ("listar", ("extra",)),
        ("repetir", ("extra",)),
        ("limpar", ("inventado",)),
        ("remover", ("abc",)),
        ("remover", ("99",)),
        ("baixar", ("extra",)),
        ("inventada", ()),
    ):
        assert executar(acao, argumentos, fila) == 2, acao
        saida = capsys.readouterr()
        assert saida.out == "", acao
        assert_texto_puro(saida.err)
        assert saida.err.strip(), acao


def test_leve_main_help_e_erro_argparse_sem_traceback(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ULTRA_DL_FILA_DIR", str(tmp_path / "fila"))
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "irmaos"))
    monkeypatch.setenv("ULTRA_DL_FILA_SEM_MIGRACAO", "1")
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    with pytest.raises(SystemExit) as ajuda:
        fila_core.main(["--help"])
    assert ajuda.value.code == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert "Fila única compartilhada" in saida.out
    with pytest.raises(SystemExit) as erro:
        fila_core.main(["adicionar"])  # sem LINK: argparse, stderr, código 2
    assert erro.value.code == 2
    saida = capsys.readouterr()
    assert saida.out == ""
    assert_texto_puro(saida.err)


def test_leve_modulo_real_stdout_stderr_e_codigo(tmp_path):
    # Processo de verdade, como o Atalho roda: stdout é o resultado.
    raiz = Path(__file__).resolve().parents[1]
    ambiente_real = {
        **os.environ,
        "PYTHONPATH": str(raiz),
        "ULTRA_DL_FILA_DIR": str(tmp_path / "fila"),
        "ULTRA_DL_CONFIG_DIR": str(tmp_path / "config"),
        "CONFIG_DIR": str(tmp_path / "irmaos"),
        "NO_COLOR": "1",
        "PYTHONIOENCODING": "utf-8",
        "ULTRA_DL_FILA_SEM_MIGRACAO": "1",
        "HOME": str(tmp_path / "casa"),
        "USERPROFILE": str(tmp_path / "casa"),
    }
    comando = [sys.executable, "-m", "ultra_core.fila"]
    feito = subprocess.run(
        [*comando, "adicionar", Q_QUERY],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=ambiente_real,
        check=False,
    )
    assert feito.returncode == 0
    assert_texto_puro(feito.stdout, sem_url=True)
    assert feito.stderr == ""
    assert "Na fila: posição 1" in feito.stdout
    feito = subprocess.run(
        [*comando, "adicionar", INVALIDO],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=ambiente_real,
        check=False,
    )
    assert feito.returncode == 2
    assert_texto_puro(feito.stdout)
    assert "Link não reconhecido" in feito.stdout
    feito = subprocess.run(
        [*comando, "listar"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=ambiente_real,
        check=False,
    )
    assert feito.returncode == 0
    assert_texto_puro(feito.stdout, sem_url=True)
    assert "1 esperando" in feito.stdout


# --- baixar na porta leve e fila vazia/ocupada --------------------------------


def test_baixar_atalho_fila_vazia_resumo_texto(ambiente, capsys):
    fila = FilaCompartilhada()
    assert executar("baixar", ["--atalho"], fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.out.strip() == "✓ Fila vazia: nada para baixar"
    assert saida.err == ""
    assert chamadas(ambiente) == []


def test_baixar_sem_atalho_fila_vazia_texto(ambiente, capsys):
    fila = FilaCompartilhada()
    assert executar("baixar", (), fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.out.strip() == "Fila vazia: nada para baixar."


def test_baixar_atalho_json_sozinho_nao_devolve_json(ambiente, capsys):
    # --atalho-json sem --atalho não é comando do Atalho nem do pai:
    # nenhum JSON pode sair no stdout, nem com a fila vazia...
    fila = FilaCompartilhada()
    assert executar("baixar", ["--atalho-json"], fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.out.strip() == "Fila vazia: nada para baixar."
    # ...nem com item baixado (o JSON do filho é capturado e some).
    fila.adicionar(Q1)
    assert executar("baixar", ["--atalho-json"], fila) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "resumo do link" not in saida.out
    assert "Fila: 1 link(s) baixados, 0 falharam" in saida.out
    feita = chamadas(ambiente)[0]
    assert "--atalho-json" in feita and "--atalho" not in feita


def test_baixar_atalho_mais_json_interno_do_pai(ambiente, capsys):
    # Contrato interno: pai pede --atalho --atalho-json para capturar;
    # resumo em texto primeiro e UMA linha JSON agregada no fim. O
    # JSON individual do filho (marcador) não é ecoado.
    fila = FilaCompartilhada()
    fila.adicionar_varios([Q1, T1])
    assert executar("baixar", ["--atalho", "--atalho-json"], fila) == 0
    saida = capsys.readouterr()
    assert "\x1b" not in saida.out and "Traceback" not in saida.out
    assert MARCADOR_FILHO not in saida.out
    assert "resumo do link" not in saida.out
    linhas = [linha for linha in saida.out.splitlines() if linha.strip()]
    assert linhas[0] == "✓ Fila: 2 link(s) baixados"
    agregado = json.loads(linhas[-1])
    assert agregado["ok"] is True
    assert agregado["links"] == 2 and agregado["albuns"] == 2 and agregado["novas"] == 4
    assert sum(1 for linha in linhas if linha.strip().startswith("{")) == 1


def test_baixar_atalho_fila_ocupada_texto_codigo_0(ambiente, capsys):
    fila = FilaCompartilhada()
    fila.adicionar(Q1)
    rodando = FilaCompartilhada()
    rodando.adquirir_ativo()
    try:
        assert executar("baixar", ["--atalho"], fila) == 0
        saida = capsys.readouterr()
        assert_texto_puro(saida.out, sem_url=True)
        assert "Outro download da fila já está rodando" in saida.out
        assert chamadas(ambiente) == []
    finally:
        rodando.limpar_ativo()


# --- udl fila ... ---------------------------------------------------------------


def test_udl_fila_adicionar_listar_nome_texto_sem_cor(ambiente, capsys, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)  # pipe (sem TTY) também não colore
    assert main(["fila", "adicionar", Q1]) == 0  # com slug, o listar usa o rótulo
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "1 item(ns) na fila compartilhada (total 1)" in saida.out
    assert main(["fila", "listar"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert "FILA COMPARTILHADA" in saida.out
    assert main(["fila", "nome", Q_QUERY, T_QUERY]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "[ QOBUZ · ÁLBUM ] abc123" in saida.out
    assert "[ TIDAL · ÁLBUM ] 111" in saida.out


def test_udl_fila_listar_nao_vaza_link_com_query(ambiente, capsys):
    assert main(["fila", "adicionar", T_QUERY]) == 0
    capsys.readouterr()
    assert main(["fila", "listar"]) == 0
    assert_texto_puro(capsys.readouterr().out, sem_url=True)


def test_udl_fila_repetir_limpar_texto(ambiente, capsys):
    assert main(["fila", "adicionar", Q1, T1]) == 0
    capsys.readouterr()
    assert main(["fila", "repetir"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "0 link(s) voltaram para a fila." in saida.out
    assert main(["fila", "limpar", "pendentes"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "Fila limpa (2 item(ns) removidos)." in saida.out
    assert main(["fila", "listar"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "vazia" in saida.out


def test_udl_fila_remover_texto(ambiente, capsys):
    assert main(["fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    assert main(["fila", "remover", "1"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert "Removido da fila:" in saida.out


def test_udl_fila_remover_nao_vaza_query(ambiente, capsys):
    assert main(["fila", "adicionar", Q_QUERY]) == 0
    capsys.readouterr()
    assert main(["fila", "remover", "1"]) == 0
    assert_texto_puro(capsys.readouterr().out, sem_url=True)


def test_udl_fila_erros_stderr_texto_codigo_2(ambiente, capsys):
    for argumentos in (
        ["fila", "adicionar"],
        ["fila", "adicionar", INVALIDO],
        ["fila", "nome"],
        ["fila", "listar", "extra"],
        ["fila", "repetir", "extra"],
        ["fila", "limpar", "inventado"],
        ["fila", "remover", "abc"],
        ["fila", "remover", "99"],
        ["fila", "baixar", "extra"],
        ["fila", "inventada"],
    ):
        assert main(argumentos) == 2, argumentos
        saida = capsys.readouterr()
        assert saida.out == "", argumentos
        assert_texto_puro(saida.err)
        assert saida.err.startswith("[!] "), argumentos


def test_udl_fila_adicionar_invalido_nao_vaza_query(ambiente, capsys):
    assert main(["fila", "adicionar", INVALIDO_QUERY]) == 2
    assert_texto_puro(capsys.readouterr().err)


def test_udl_fila_adicionar_programa_ausente_avisa_stderr_e_grava(ambiente, capsys, monkeypatch):
    monkeypatch.setenv("ULTRA_DL_TIDAL_CMD", "/nao/existe/tdl")
    assert main(["fila", "adicionar", T1]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "1 item(ns) na fila compartilhada" in saida.out
    assert_texto_puro(saida.err)
    assert saida.err.startswith("[!] ")


def test_udl_fila_baixar_atalho_vazia_e_ocupada_texto(ambiente, capsys):
    assert main(["fila", "baixar", "--atalho"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.out.strip() == "✓ Fila vazia: nada para baixar"
    assert main(["fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    rodando = FilaCompartilhada()
    rodando.adquirir_ativo()
    try:
        assert main(["fila", "baixar", "--atalho"]) == 0
        saida = capsys.readouterr()
        assert_texto_puro(saida.out, sem_url=True)
        assert "Outro download da fila já está rodando" in saida.out
        assert chamadas(ambiente) == []
    finally:
        rodando.limpar_ativo()


# --- udl dl --atalho @fila / LINK @fila (o Long Command) -----------------------


def test_udl_dl_atalho_fila_so_resumo_texto(ambiente, capsys):
    assert main(["fila", "adicionar", T_QUERY, Q_QUERY]) == 0
    capsys.readouterr()
    assert main(["dl", "--atalho", "@fila"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.err == ""
    assert "resumo do link" not in saida.out  # resumo do dono suprimido
    assert "banner do dono" not in saida.out  # stdout do filho capturado
    linhas = saida.out.strip().splitlines()
    assert linhas[0] == "✓ Fila: 2 link(s) baixados"
    assert "[ TIDAL · ÁLBUM ] 111" in saida.out
    assert "[ QOBUZ · ÁLBUM ] abc123" in saida.out
    feitas = chamadas(ambiente)
    # --atalho sozinho pede o JSON como canal interno capturado
    # (desenho 32: nome/parcial/motivo vêm dele mesmo com código 1),
    # abre a sessão externa e imprime só o resumo final em texto.
    assert all("--atalho" in c and "--atalho-json" in c for c in feitas)
    assert [c[-2:] for c in feitas] == [["1", "1/2"], ["1", "2/2"]]


def test_udl_dl_atalho_fila_falha_resumo_texto_codigo_do_filho(ambiente, capsys):
    fila = FilaCompartilhada()
    fila.adicionar(Q1)
    fila.adicionar(T1, flags=["--falhar"])
    assert main(["dl", "--atalho", "@fila"]) == 3
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "⚠ Fila: 1 de 2 link(s) baixados, 1 falharam" in saida.out
    # O JSON do dono (2 novas, 1 falha, código 3) é parcial: bloco
    # próprio com X/Y, nunca "saiu com código" nem falha total.
    assert "[ TIDAL · ÁLBUM ]" in saida.out
    assert "2/3 prontas" in saida.out
    assert "código 3" not in saida.out
    assert [item.estado for item in fila.todos()] == ["falhou"]


def test_udl_dl_atalho_aviso_do_filho_nao_vaza_so_resumo(ambiente, capsys):
    fila = FilaCompartilhada()
    fila.adicionar(Q1, flags=["--aviso", "--barra"])
    assert main(["dl", "--atalho", "@fila"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.out.splitlines()[0] == "✓ Fila: 1 link(s) baixados"
    assert "aviso do dono" not in saida.out and "%|" not in saida.out
    assert saida.err == ""


def test_udl_dl_atalho_filho_barulhento_stdout_suprimido(ambiente, capsys):
    # Filho despejando ANSI/traceback/JSON no stdout: o pai captura e
    # o resultado do Atalho continua só o resumo em texto.
    fila = FilaCompartilhada()
    fila.adicionar(Q1, flags=["--barulhento"])
    assert main(["dl", "--atalho", "@fila"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "✓ Fila: 1 link(s) baixados" in saida.out


def test_udl_dl_atalho_stderr_do_filho_nao_vaza(ambiente, capsys):
    fila = FilaCompartilhada()
    fila.adicionar(Q1, flags=["--barulhento"])
    assert main(["dl", "--atalho", "@fila"]) == 0
    saida = capsys.readouterr()
    assert saida.out.splitlines()[0] == "✓ Fila: 1 link(s) baixados"
    assert saida.err == ""


def test_udl_dl_link_mais_fila_atalho_texto(ambiente, capsys):
    assert main(["fila", "adicionar", Q_QUERY]) == 0
    capsys.readouterr()
    assert main(["dl", "--atalho", T_QUERY, "@fila"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "✓ Fila: 2 link(s) baixados" in saida.out
    assert [c[0] for c in chamadas(ambiente)] == ["tdl", "qdl"]  # direto, depois a fila
    # Outra ordem das flags, mesmo contrato.
    assert main(["fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    assert main(["dl", T1, "@fila", "--atalho"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "✓ Fila: 2 link(s) baixados" in saida.out


def test_udl_dl_link_mais_fila_sem_atalho_texto_sem_json(ambiente, capsys):
    assert main(["fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    assert main(["dl", T1, "@fila"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert "Fila: 2 link(s) baixados, 0 falharam, 0 restante(s) na fila." in saida.out
    feitas = chamadas(ambiente)
    assert all("--atalho-json" not in c for c in feitas)
    assert [c[-2:] for c in feitas] == [["1", "1/2"], ["1", "2/2"]]  # sessão externa sempre


def test_udl_dl_atalho_fila_vazia_e_ocupada_texto(ambiente, capsys):
    assert main(["dl", "--atalho", "@fila"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.out.strip() == "✓ Fila vazia: nada para baixar"
    assert main(["fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    rodando = FilaCompartilhada()
    rodando.adquirir_ativo()
    try:
        assert main(["dl", "--atalho", "@fila"]) == 0
        saida = capsys.readouterr()
        assert_texto_puro(saida.out, sem_url=True)
        assert "Outro download da fila já está rodando" in saida.out
        assert chamadas(ambiente) == []
    finally:
        rodando.limpar_ativo()


def test_udl_dl_link_invalido_com_fila_stderr_codigo_2_fila_intacta(ambiente, capsys):
    assert main(["fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    assert main(["dl", "--atalho", INVALIDO, "@fila"]) == 2
    saida = capsys.readouterr()
    assert saida.out == ""
    assert_texto_puro(saida.err)
    assert saida.err.startswith("[!] ")
    assert chamadas(ambiente) == []
    assert len(FilaCompartilhada().todos()) == 1


def test_udl_dl_link_invalido_nao_vaza_query(ambiente, capsys):
    assert main(["dl", "--atalho", INVALIDO_QUERY, "@fila"]) == 2
    assert_texto_puro(capsys.readouterr().err)


def test_udl_dl_atalho_programa_ausente_resumo_texto(ambiente, capsys, monkeypatch):
    monkeypatch.setenv("ULTRA_DL_TIDAL_CMD", "/nao/existe/tdl")
    fila = FilaCompartilhada()
    fila.adicionar(T1)
    fila.adicionar(Q1)
    assert main(["dl", "--atalho", "@fila"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "⚠ Fila: 1 de 2 link(s) baixados, 1 falharam" in saida.out
    assert "[ LINKS QUE FALHARAM ]" in saida.out
    # Diagnóstico de instalação entra no resumo/motivo, sem aviso antes.
    assert saida.err == ""
    assert "pip install" in saida.out or "não está instalado" in saida.out
    falhos = fila.falhos()
    assert len(falhos) == 1 and falhos[0].erro


def test_udl_dl_direto_atalho_repassa_sem_json_do_udl(ambiente, capsys):
    # Sem @fila, --atalho é do programa irmão: o udl repassa fiel, não
    # acrescenta --atalho-json nem sessão externa, e não imprime nada
    # próprio no stdout (o resultado em texto é do irmão).
    assert main(["dl", Q_QUERY, "--atalho"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    feita = chamadas(ambiente)[0]
    assert "--atalho" in feita and "--atalho-json" not in feita
    assert feita[-2:] == ["", ""]  # sem ULTRA_DL_FILA_SESSAO/POSICAO


def test_udl_dl_direto_programa_ausente_stderr_texto_codigo_1(ambiente, capsys, monkeypatch):
    monkeypatch.setenv("ULTRA_DL_TIDAL_CMD", "/nao/existe/tdl")
    assert main(["dl", T1, "--atalho"]) == 1
    saida = capsys.readouterr()
    assert saida.out == ""
    assert_texto_puro(saida.err)
    assert saida.err.startswith("[!] ")


def test_udl_home_banner_texto_sem_cor_em_pipe(ambiente, capsys, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert main([]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert "udl" in saida.out
    assert main(["--version"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.out.startswith("udl (ultra-core ")


def test_udl_modulo_real_dl_atalho_fila_vazia(tmp_path):
    raiz = Path(__file__).resolve().parents[1]
    ambiente_real = {
        **os.environ,
        "PYTHONPATH": str(raiz),
        "ULTRA_DL_FILA_DIR": str(tmp_path / "fila"),
        "ULTRA_DL_CONFIG_DIR": str(tmp_path / "config"),
        "CONFIG_DIR": str(tmp_path / "irmaos"),
        "NO_COLOR": "1",
        "PYTHONIOENCODING": "utf-8",
        "ULTRA_DL_FILA_SEM_MIGRACAO": "1",
        "HOME": str(tmp_path / "casa"),
        "USERPROFILE": str(tmp_path / "casa"),
    }
    feito = subprocess.run(
        [sys.executable, "-m", "ultra_core", "dl", "--atalho", "@fila"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=ambiente_real,
        check=False,
    )
    assert feito.returncode == 0
    assert_texto_puro(feito.stdout, sem_url=True)
    assert feito.stdout.strip() == "✓ Fila vazia: nada para baixar"
    assert feito.stderr == ""


# --- resumo final e dedup da rodada --------------------------------------------


def test_resumo_texto_casos_texto_puro(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert resumo_texto(Resultado(), fila) == "✓ Fila vazia: nada para baixar"
    feito = Item(nome="", caminho="", link=Q_QUERY, programa="qobuz", estado="concluido")
    falho = Item(
        nome="", caminho="", link=T_QUERY, programa="tidal", estado="falhou", erro="saiu com código 3"
    )
    resultado = Resultado(links=2, concluidos=[feito], falharam=[falho], codigo=3)
    texto = resumo_texto(resultado, fila)
    assert_texto_puro(texto, sem_url=True)
    assert texto.splitlines()[0] == "⚠ Fila: 1 de 2 link(s) baixados, 1 falharam"
    assert "[ LINKS QUE FALHARAM ]" in texto
    cancelado = Resultado(links=2, concluidos=[feito], codigo=130, cancelado=True)
    texto = resumo_texto(cancelado, fila)
    assert_texto_puro(texto, sem_url=True)
    assert texto.splitlines()[0] == "⚠ Fila interrompida: 1 de 2 link(s) baixados"


def test_resumo_texto_item_legado_nao_vaza_query(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    falho = Item(nome="", caminho="", link=INVALIDO_QUERY, estado="falhou", erro="sem catálogo")
    texto = resumo_texto(Resultado(links=1, falharam=[falho], codigo=1), fila)
    assert_texto_puro(texto)


def test_udl_dl_atalho_dedup_so_resumo_sem_link_cru(ambiente, capsys):
    # Mesmo destino efetivo duas vezes na rodada (direto + fila): o
    # segundo conclui sem delegar e sem linha intermediária no Atalho.
    fila = FilaCompartilhada()
    fila.adicionar(Q_QUERY)
    assert main(["dl", "--atalho", Q_QUERY, "@fila"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.out.splitlines()[0] == "✓ Fila: 2 link(s) baixados"
    assert "já baixado nesta rodada" not in saida.out
    assert saida.err == ""


@pytest.mark.parametrize(
    "link",
    [
        "https://play.qobuz.com/track/abc123",
        "https://play.qobuz.com/album/abc123",
        "https://play.qobuz.com/playlist/abc123",
        "https://tidal.com/video/111/u",
    ],
)
def test_atalho_so_resumo_qualquer_tipo_com_barra_e_aviso(ambiente, capsys, link):
    fila = FilaCompartilhada()
    fila.adicionar(link, flags=["--barra", "--aviso"])
    assert main(["dl", "--atalho", "@fila"]) == 0
    saida = capsys.readouterr()
    assert saida.out.splitlines()[0] == "✓ Fila: 1 link(s) baixados"
    assert "%|" not in saida.out and "aviso do dono" not in saida.out
    assert saida.err == ""


def test_motivo_do_stderr_barra_nunca_vira_motivo():
    barra = "  0%|          | 0.00/30.0M [00:00<?, ?B/s]\r100%|████| 30.0M/30.0M [00:01<00:00, 30MB/s]"
    assert motivo_do_stderr(barra) == ""
    assert motivo_do_stderr("rede caiu\n" + barra) == "rede caiu"
    assert SEGREDO not in motivo_do_stderr(f"falhou https://exemplo.com/x?token={SEGREDO}")


def test_atalho_fatal_sem_resumo_texto_final_sem_traceback(ambiente, capsys, monkeypatch):
    fila = FilaCompartilhada()
    fila.adicionar(Q1)

    def explode(*_args, **_kwargs):
        raise RuntimeError(f"quebrou https://exemplo.com/x?token={SEGREDO}")

    monkeypatch.setattr(programas, "executar_capturado", explode)
    from ultra_core.orquestrador.config import ler_config

    assert baixar_fila(ler_config(), fila=fila, atalho=True) == 1
    saida = capsys.readouterr()
    # Exceção por item vira resumo total; fatal fora do item usa a
    # linha final do wrapper. Nos dois casos, sem traceback/segredo.
    assert saida.out.startswith("⚠ Fila: 0 de 1 link(s) baixados, 1 falharam")
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.err == ""


def test_atalho_simular_sem_comando_nem_query(ambiente, capsys):
    fila = FilaCompartilhada()
    fila.adicionar(Q_QUERY)
    from ultra_core.orquestrador.config import ler_config

    assert baixar_fila(ler_config(), fila=fila, atalho=True, simular=True) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "simulação" in saida.out and "qdl" not in saida.out
    assert saida.err == ""


def test_motivo_do_stderr_barra_com_descricao_nao_esconde_causa() -> None:
    stderr = "rede caiu\nBaixando: 100%|██████████| 30.0M/30.0M [00:01<00:00, 30MB/s]\n"
    assert motivo_do_stderr(stderr) == "rede caiu"


def test_reparo_longo_sobrevive_ao_motivo_gravado_e_ao_resumo(tmp_path) -> None:
    from ultra_core.fila import FilaCompartilhada
    from ultra_core.orquestrador.consumo import Resultado, resumo_texto
    from ultra_core.orquestrador.retry import resumo_retry_texto

    fila = FilaCompartilhada(tmp_path)
    fila.adicionar("https://tidal.com/album/123")
    item = fila.pendentes()[0]
    comando = '"/home/eu/venv com espaço/bin/python" -m pip install -U tidal-dl-ultra ultra-core'
    aviso = (
        "tidal-dl-ultra está instalado, mas falhou ao importar: "
        + "ImportError: cannot import name 'x' from 'ultra_core' "
        + "(/caminho/muito/longo/do/modulo.py) " * 12
        + "\nProvável dessincronia entre o programa e o ultra-core. Atualize os dois juntos:\n"
        + f"  {comando}\nDepois confira com: udl doctor"
    )
    fila.falhar(item, aviso)
    assert comando in item.erro
    resultado = Resultado(links=1, falharam=[item])
    assert comando in resumo_texto(resultado, fila)
    assert comando in resumo_retry_texto(resultado, fila)
