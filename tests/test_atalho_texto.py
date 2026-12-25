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
resumo vira texto final legível, nunca vazio nem traceback. E o
download direto ``udl dl --atalho LINK`` (sem @fila, --atalho
antes/entre/depois, misto Qobuz+Tidal inclusive) devolve UM resumo
total único em texto puro com ``Artista — Título`` em sucesso,
parcial, falha e já existia, sem consumir pendentes da fila:
sucesso não enfileira, falha registra ``.falhou`` p/ retry,
simulação não baixa nem consome e programa ausente vira bloco de
falha com instrução no resumo. Terminal sem ``--atalho`` mantém o
repasse rico agrupado por programa.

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
            # JSON nomeado opt-in (--nomeado/--ja-estava/--falha-total/
            # --zero-com-falha/--playlist-nomes/--varios-sem-raiz):
            # desenho do dono real, com Artista — Título e contagens.
            f"artista = 'Artista {'Qobuz' if nome == 'qdl' else 'Tidal'}'\n"
            "if '--atalho-json' in sys.argv:\n"
            "    if '--so-contagens' in sys.argv:\n"
            "        dados = {'novas': 12, 'prontas': 12, 'total': 13, 'itens': ["
            "{'artista': artista, 'titulo': 'Disco', 'tipo': 'Álbum', 'novas': 12, "
            f"'prontas': 12, 'total': 13}}], 'marcador': '{MARCADOR_FILHO}'}}\n"
            # Playlist código 0/total 20: álbum 9/10 + outro só com
            # total 10 (falta provada num álbum, soma parcial).
            "    elif '--playlist-falta-provada' in sys.argv:\n"
            "        dados = {'ok': True, 'tipo': 'Playlist', 'nome': 'Dona Playlist — Mix', "
            "'total': 20, 'itens': ["
            "{'artista': 'Artista Um', 'titulo': 'Disco Um', 'prontas': 9, 'total': 10}, "
            "{'artista': 'Artista Dois', 'titulo': 'Disco Dois', 'total': 10}], "
            f"'marcador': '{MARCADOR_FILHO}'}}\n"
            # Falha com item só novas 12/total 13, sem prontas nem
            # ja_estavam (limite inferior de prontas).
            "    elif '--novas-sem-prontas' in sys.argv:\n"
            "        dados = {'ok': False, 'falhas': 1, 'itens': ["
            "{'artista': artista, 'titulo': 'Disco', 'tipo': 'Álbum', 'novas': 12, "
            f"'total': 13}}], 'marcador': '{MARCADOR_FILHO}'}}\n"
            "    elif '--login-expirado' in sys.argv:\n"
            "        dados = {'ok': False, 'login_expirado': True, 'motivo': 'login expirado', "
            "'itens': [{'artista': artista, 'titulo': 'Disco', 'tipo': 'Álbum', "
            f"'motivo': 'login expirado'}}], 'marcador': '{MARCADOR_FILHO}'}}\n"
            "    elif '--playlist-nomes' in sys.argv or '--varios-sem-raiz' in sys.argv:\n"
            "        dados = {'ok': True, 'novas': 20, 'prontas': 20, 'total': 20, 'duracao_s': 90, "
            "'itens': [{'artista': 'Artista Um', 'titulo': 'Disco Um', 'novas': 10, 'prontas': 10, "
            "'total': 10}, {'artista': 'Artista Dois', 'titulo': 'Disco Dois', 'novas': 10, "
            f"'prontas': 10, 'total': 10}}], 'marcador': '{MARCADOR_FILHO}'}}\n"
            "        if '--playlist-nomes' in sys.argv:\n"
            "            dados['nome'] = 'Dona Playlist — Mix'; dados['tipo'] = 'Playlist'\n"
            "    elif '--nomeado' in sys.argv:\n"
            "        ja = '--ja-estava' in sys.argv\n"
            "        parcial = '--falhar' in sys.argv or '--zero-com-falha' in sys.argv\n"
            "        total_falha = '--falha-total' in sys.argv\n"
            "        item = {'artista': artista, 'titulo': 'Disco', 'tipo': 'Álbum', "
            "'novas': 0 if ja or total_falha else 12 if parcial else 13, "
            "'ja_estavam': 13 if ja else 0, "
            "'falhas': 13 if total_falha else 1 if parcial else 0, "
            "'prontas': 13 if ja else 0 if total_falha else 12 if parcial else 13, 'total': 13, "
            "'faltaram': [{'numero': 7, 'titulo': 'Hootie Frutti', 'motivo': 'timeout'}] "
            "if parcial else [], 'motivo': 'rede caiu' if total_falha else ''}\n"
            "        dados = {'ok': not (parcial or total_falha), 'albuns': 1, "
            "'novas': item['novas'], 'ja_estavam': item['ja_estavam'], 'falhas': item['falhas'], "
            "'prontas': item['prontas'], 'total': 13, 'duracao_s': 65, 'itens': [item], "
            f"'marcador': '{MARCADOR_FILHO}'}}\n"
            "    else:\n"
            "        dados = {'ok': '--falhar' not in sys.argv, 'albuns': 1, "
            "'novas': 2, 'falhas': 1 if '--falhar' in sys.argv else 0, "
            f"'marcador': '{MARCADOR_FILHO}'}}\n"
            "    print(json.dumps(dados))\n"
            "sys.exit(1 if '--falha-total' in sys.argv or '--login-expirado' in sys.argv "
            "or '--novas-sem-prontas' in sys.argv "
            "else 3 if '--falhar' in sys.argv else 0)\n",
        )
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    monkeypatch.setenv("DEEZER_DL_ULTRA_CONFIG_DIR", str(tmp_path / "config-deezer"))
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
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
    assert "mix do Tidal" in saida.out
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
    # próprio, nunca "saiu com código" nem falha total. Sem
    # prontas/ja_estavam/total, as 2 novas são limite inferior de
    # prontas -- "pelo menos 2", sem fração inventada 2/3.
    assert "[ TIDAL · ÁLBUM ]" in saida.out
    assert "pelo menos 2 prontas" in saida.out and "2/3" not in saida.out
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


def test_udl_dl_direto_atalho_resumo_unico_misto_sem_consumir_pendentes(ambiente, capsys):
    # Contrato novo: --atalho antes, entre ou depois dos links, misto
    # Qobuz+Tidal, devolve UM resumo total único com nome dos dois --
    # nunca um resumo por programa nem refs vazias. Pendente da fila
    # não é consumido e sucesso não enfileira nada.
    fila = FilaCompartilhada()
    fila.adicionar("https://tidal.com/album/222/u")
    for argumentos in (
        ["dl", "--atalho", Q_QUERY, T_QUERY, "--nomeado"],
        ["dl", Q_QUERY, "--atalho", T_QUERY, "--nomeado"],
        ["dl", Q_QUERY, T_QUERY, "--nomeado", "--atalho"],
        ["--atalho", Q_QUERY, T_QUERY, "--nomeado"],  # porta solta, sem dl
        [Q_QUERY, T_QUERY, "--nomeado", "--atalho"],  # link solto idem
    ):
        ambiente.write_text("", encoding="utf-8")
        assert main(argumentos) == 0, argumentos
        saida = capsys.readouterr()
        assert_texto_puro(saida.out, sem_url=True)
        assert saida.err == ""
        assert "banner do dono" not in saida.out and "resumo do link" not in saida.out
        linhas = saida.out.strip().splitlines()
        assert linhas[0] == "✓ Download: 2 link(s) baixados"
        assert saida.out.count("Download:") == 1  # um resumo só
        assert (
            "✓ [ QOBUZ · ÁLBUM ] Artista Qobuz — Disco · 13/13 prontas · 13 novas · 1 min 05 s" in saida.out
        )
        assert (
            "✓ [ TIDAL · ÁLBUM ] Artista Tidal — Disco · 13/13 prontas · 13 novas · 1 min 05 s" in saida.out
        )
        feitas = chamadas(ambiente)
        assert [c[0] for c in feitas] == ["qdl", "tdl"]  # ordem digitada, um por vez
        # JSON interno capturado + sessão externa com posição direta.
        assert all("--atalho" in c and "--atalho-json" in c for c in feitas)
        assert [c[-2:] for c in feitas] == [["1", "1/2"], ["1", "2/2"]]
        # Pendente intocado, nenhum item novo/falho criado pelo sucesso.
        assert [(i.link, i.estado) for i in fila.todos()] == [("https://tidal.com/album/222/u", "pendente")]


def test_udl_dl_direto_atalho_ja_existia_mostra_nome_e_contagem(ambiente, capsys):
    assert main(["dl", "--atalho", T1, "--nomeado", "--ja-estava"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.err == ""
    assert saida.out.splitlines()[0] == "✓ Download: 1 link(s) baixados"
    assert "Artista Tidal — Disco · 13/13 prontas · 13 já estavam" in saida.out
    assert FilaCompartilhada().todos() == []  # já existia não enfileira


def test_udl_dl_direto_atalho_parcial_registra_falho_e_preserva_pedido(ambiente, capsys):
    fila = FilaCompartilhada()
    fila.adicionar("https://tidal.com/album/222/u")  # pendente alheio
    assert main(["dl", "--atalho", T_QUERY, "--nomeado", "--falhar"]) == 3
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.err == ""
    assert saida.out.splitlines()[0] == "⚠ Parcial · 12/13 faixas"
    assert "[ TIDAL · ÁLBUM ]" in saida.out
    assert "⚠ Artista Tidal — Disco" in saida.out
    assert "12/13 prontas · 12 novas · 1 falha" in saida.out
    assert "falhou: 07 Hootie Frutti" in saida.out
    assert "motivo: tempo esgotado (rede)" in saida.out
    assert "rode `udl retry`" in saida.out
    pendentes = fila.pendentes()
    falhos = fila.falhos()
    assert [i.link for i in pendentes] == ["https://tidal.com/album/222/u"]  # não consumiu
    assert len(falhos) == 1 and falhos[0].link == T_QUERY
    # Pedido preservado p/ o retry repetir o mesmo download.
    assert falhos[0].flags == ["--nomeado", "--falhar"]
    assert "parcial: 12/13" in falhos[0].erro
    assert falhos[0].nome_aprendido == "Artista Tidal — Disco"


def test_udl_dl_direto_atalho_falha_total_e_zero_com_falha_registram(ambiente, capsys):
    fila = FilaCompartilhada()
    assert main(["dl", T1, "--atalho", "--nomeado", "--falha-total"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.err == ""
    assert saida.out.splitlines()[0] == "⚠ Download: 0 de 1 link(s) baixados, 1 falharam"
    assert "[ LINKS QUE FALHARAM ]" in saida.out
    assert "Artista Tidal — Disco (falha de rede)" in saida.out
    assert "0/13 prontas" in saida.out
    assert len(fila.falhos()) == 1
    # Dono saiu 0 mas o JSON diz que faltou: vale o conteúdo.
    fila.limpar()
    assert main(["dl", "--atalho", Q1, "--nomeado", "--zero-com-falha"]) == 1
    saida = capsys.readouterr()
    assert saida.out.splitlines()[0] == "⚠ Parcial · 12/13 faixas"
    assert "Artista Qobuz — Disco" in saida.out
    assert len(fila.falhos()) == 1


def test_udl_dl_direto_programa_ausente_bloco_de_falha_com_instrucao(ambiente, capsys, monkeypatch):
    # Ausente não é stderr solto no Atalho: bloco de falha no resumo
    # único, outro programa baixa, falho registrado p/ retry.
    monkeypatch.setenv("ULTRA_DL_TIDAL_CMD", "/nao/existe/tdl")
    fila = FilaCompartilhada()
    fila.guardar_nome("tidal:album:111", "Artista Tidal — Disco")
    fila.adicionar("https://tidal.com/album/222/u")
    assert main(["dl", "--atalho", T1, Q1, "--nomeado"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.err == ""
    assert saida.out.splitlines()[0] == "⚠ Download: 1 de 2 link(s) baixados, 1 falharam"
    assert "✓ [ QOBUZ · ÁLBUM ] Artista Qobuz — Disco" in saida.out
    assert "[ LINKS QUE FALHARAM ]" in saida.out
    assert "⚠ [ TIDAL · ÁLBUM ] Artista Tidal — Disco" in saida.out
    assert "pip install" in saida.out and "udl retry" in saida.out
    assert [i.link for i in fila.pendentes()] == ["https://tidal.com/album/222/u"]
    falhos = fila.falhos()
    assert len(falhos) == 1 and falhos[0].link == T1 and "pip install" in falhos[0].erro


def test_udl_dl_direto_atalho_simular_sem_baixar_nem_consumir(ambiente, capsys, monkeypatch):
    fila = FilaCompartilhada()
    fila.guardar_nome("qobuz:album:abc123", "Artista Qobuz — Disco")
    fila.guardar_nome("tidal:album:111", "Artista Tidal — Disco")
    fila.adicionar("https://tidal.com/album/222/u")
    for argumentos in (
        ["dl", "--simular", "--atalho", Q1, T1],
        ["dl", "--atalho", Q1, T1, "--simular"],
    ):
        assert main(argumentos) == 0, argumentos
        saida = capsys.readouterr()
        assert_texto_puro(saida.out, sem_url=True)
        assert saida.err == ""
        assert "Simulação: 2 link(s) (nada foi baixado)" in saida.out
        assert "Artista Qobuz — Disco (simulação)" in saida.out
        assert "Artista Tidal — Disco (simulação)" in saida.out
        assert "qdl" not in saida.out and "tdl" not in saida.out
    assert chamadas(ambiente) == []  # não executou dono nenhum
    assert [(i.link, i.estado) for i in fila.todos()] == [("https://tidal.com/album/222/u", "pendente")]
    # Ausente na simulação: instrução no bloco, código 0, nada gravado.
    monkeypatch.setenv("ULTRA_DL_TIDAL_CMD", "/nao/existe/tdl")
    assert main(["dl", "--atalho", "--simular", T1]) == 0
    saida = capsys.readouterr()
    assert "Artista Tidal — Disco (simulação)" in saida.out
    assert "pip install" in saida.out
    assert saida.err == ""
    assert fila.falhos() == []


def test_udl_dl_terminal_sem_atalho_preserva_repasse_agrupado(ambiente, capfd):
    # Sem --atalho: repasse rico agrupado por programa, stdout do
    # dono visível, sem sessão externa e sem registrar falha.
    fila = FilaCompartilhada()
    fila.adicionar("https://tidal.com/album/222/u")
    assert main(["dl", Q1, T1, "https://www.qobuz.com/br-pt/album/y/def456"]) == 0
    saida = capfd.readouterr()
    assert "banner do dono" in saida.out and "resumo do link" in saida.out
    feitas = chamadas(ambiente)
    assert [c[0] for c in feitas] == ["qdl", "tdl"]  # agrupado, não intercalado
    assert "def456" in " ".join(feitas[0])  # os dois Qobuz numa chamada só
    assert all("--atalho" not in c and "--atalho-json" not in c for c in feitas)
    assert all(c[-2:] == ["", ""] for c in feitas)
    assert main(["dl", Q1, "--falhar"]) == 3
    capfd.readouterr()
    assert fila.falhos() == []  # terminal direto não registra (dono cuida)
    assert [i.estado for i in fila.todos()] == ["pendente"]
    # Simular terminal: comandos agrupados, sem executar.
    ambiente.write_text("", encoding="utf-8")
    assert main(["dl", Q1, T1, "--simular"]) == 0
    saida = capfd.readouterr()
    assert "qdl" in saida.out and "tdl" in saida.out
    assert chamadas(ambiente) == []


def test_udl_dl_direto_atalho_json_interno_e_sozinho(ambiente, capsys):
    # Pai pede --atalho --atalho-json: resumo em texto + UMA linha
    # JSON agregada. Só --atalho-json: captura/suprime, sem JSON cru.
    assert main(["dl", "--atalho", "--atalho-json", Q1, T1, "--nomeado"]) == 0
    saida = capsys.readouterr()
    linhas = [linha for linha in saida.out.splitlines() if linha.strip()]
    assert linhas[0] == "✓ Download: 2 link(s) baixados"
    agregado = json.loads(linhas[-1])
    assert agregado["ok"] is True and agregado["links"] == 2 and agregado["novas"] == 26
    assert sum(1 for linha in linhas if linha.strip().startswith("{")) == 1
    assert MARCADOR_FILHO not in saida.out
    assert main(["dl", Q1, "--atalho-json", "--nomeado"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.out.strip() == "Download: 1 link(s) baixados, 0 falharam."
    assert FilaCompartilhada().todos() == []


def test_udl_dl_direto_atalho_invalido_help_e_ocupado_sem_mexer(ambiente, capsys):
    fila = FilaCompartilhada()
    fila.adicionar(Q1)
    # Inválido no lote: nada baixa, fila intacta, erro de uso no stderr.
    assert main(["dl", "--atalho", T1, INVALIDO_QUERY]) == 2
    saida = capsys.readouterr()
    assert saida.out == ""
    assert_texto_puro(saida.err)
    assert chamadas(ambiente) == []
    # Ajuda nunca baixa nem registra falha.
    assert main(["dl", "--atalho", T1, "--help"]) == 0
    saida = capsys.readouterr()
    assert "udl" in saida.out
    assert chamadas(ambiente) == []
    assert [(i.link, i.estado) for i in fila.todos()] == [(Q1, "pendente")]
    # Outro consumidor ativo: avisa que o direto NÃO entrou na fila.
    rodando = FilaCompartilhada()
    rodando.adquirir_ativo()
    try:
        assert main(["dl", "--atalho", T1, "--nomeado"]) == 0
        saida = capsys.readouterr()
        assert_texto_puro(saida.out, sem_url=True)
        assert "Outro download da fila já está rodando" in saida.out
        assert "não foi baixado nem entrou na fila" in saida.out
        assert chamadas(ambiente) == []
    finally:
        rodando.limpar_ativo()
    assert [(i.link, i.estado) for i in fila.todos()] == [(Q1, "pendente")]


def test_udl_dl_direto_atalho_duplicado_e_mesmo_link_na_fila(ambiente, capsys):
    fila = FilaCompartilhada()
    # Mesmo link duas vezes: baixa uma, resumo diz que repetiu.
    assert main(["dl", "--atalho", Q1, Q1, "--nomeado"]) == 0
    saida = capsys.readouterr()
    assert saida.out.splitlines()[0] == "✓ Download: 2 link(s) baixados"
    assert "já baixado nesta rodada" in saida.out
    assert len(chamadas(ambiente)) == 1
    assert fila.todos() == []
    # Mesmo PEDIDO (link+perfil+flags) já pendente + falha direta:
    # sem duplicata, continua pendente e o próximo passo é baixar a
    # fila (não o retry). Pedido distinto ganha .falhou próprio
    # (test_direto_incompleto_so_contagens_registra_falho_proprio).
    fila.adicionar(T1, flags=["--nomeado", "--falhar"])
    assert main(["dl", "--atalho", T1, "--nomeado", "--falhar"]) == 3
    saida = capsys.readouterr()
    assert saida.out.splitlines()[0] == "⚠ Parcial · 12/13 faixas"
    assert "continua pendente" in saida.out and "@fila" in saida.out
    assert [(i.link, i.estado) for i in fila.todos()] == [(T1, "pendente")]
    # Mesmo pedido já falho + falha direta: atualiza o mesmo .falhou.
    fila.limpar()
    fila.adicionar(T1, flags=["--nomeado", "--falhar"])
    item = fila.reivindicar()
    assert item is not None
    fila.falhar(item, "rede caiu", codigo=1)
    tentativas_antes = fila.falhos()[0].tentativas
    assert main(["dl", "--atalho", T1, "--nomeado", "--falhar"]) == 3
    capsys.readouterr()
    falhos = fila.falhos()
    assert len(falhos) == 1
    assert falhos[0].tentativas == tentativas_antes + 1
    assert "parcial: 12/13" in falhos[0].erro


@pytest.mark.parametrize(
    "link,etiqueta",
    [
        ("https://play.qobuz.com/track/abc123", "[ QOBUZ · FAIXA ]"),
        ("https://play.qobuz.com/album/abc123", "[ QOBUZ · ÁLBUM ]"),
        ("https://play.qobuz.com/playlist/abc123", "[ QOBUZ · PLAYLIST ]"),
        ("https://play.qobuz.com/artist/abc123", "[ QOBUZ · ARTISTA ]"),
        ("https://tidal.com/track/111/u", "[ TIDAL · FAIXA ]"),
        ("https://tidal.com/playlist/111/u", "[ TIDAL · PLAYLIST ]"),
        ("https://tidal.com/mix/uuid-111/u", "[ TIDAL · MIX ]"),
        ("https://tidal.com/browse/mix/uuid-111", "[ TIDAL · MIX ]"),
        ("https://tidal.com/video/111/u", "[ TIDAL · VÍDEO ]"),
    ],
)
def test_udl_dl_direto_atalho_qualquer_tipo_com_nome(ambiente, capsys, link, etiqueta):
    assert main(["dl", "--atalho", link, "--nomeado", "--barra", "--aviso"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.err == ""
    assert saida.out.splitlines()[0] == "✓ Download: 1 link(s) baixados"
    assert f"✓ {etiqueta} Artista" in saida.out
    assert "%|" not in saida.out and "aviso do dono" not in saida.out
    assert FilaCompartilhada().todos() == []


def test_udl_dl_direto_atalho_varios_nomes_playlist(ambiente, capsys):
    fila = FilaCompartilhada()
    assert main(["dl", "--atalho", "https://tidal.com/playlist/111/u", "--playlist-nomes"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert "[ TIDAL · PLAYLIST ] Dona Playlist — Mix · 20/20 prontas" in saida.out
    assert "    Artista Um — Disco Um" in saida.out
    assert "    Artista Dois — Disco Dois" in saida.out
    # Cache aprende o nome da playlist, não o do primeiro álbum.
    assert fila.nome_cache("https://tidal.com/playlist/111/u") == "Dona Playlist — Mix"
    # Sem nome na raiz: nome conhecido do link manda, itens seguem.
    fila.guardar_nome("tidal:playlist:222", "Minha Playlist — Mix")
    assert main(["dl", "--atalho", "https://tidal.com/playlist/222/u", "--varios-sem-raiz"]) == 0
    saida = capsys.readouterr()
    assert "[ TIDAL · PLAYLIST ] Minha Playlist — Mix" in saida.out
    assert "    Artista Um — Disco Um" in saida.out
    assert fila.nome_cache("https://tidal.com/playlist/222/u") == "Minha Playlist — Mix"


def test_udl_dl_direto_atalho_varios_nomes_mix(ambiente, capsys):
    # Paridade playlist no Atalho: mix delega ao tidal, resumo em
    # texto puro com etiqueta MIX, todos os nomes e cache do nome
    # próprio; sem nome na raiz, o conhecido manda (álbum de dentro
    # não vira nome do mix).
    fila = FilaCompartilhada()
    assert main(["dl", "--atalho", "https://tidal.com/browse/mix/111", "--playlist-nomes"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out, sem_url=True)
    assert saida.err == ""
    assert "[ TIDAL · MIX ] Dona Playlist — Mix · 20/20 prontas" in saida.out
    assert "    Artista Um — Disco Um" in saida.out
    assert "    Artista Dois — Disco Dois" in saida.out
    assert fila.nome_cache("https://tidal.com/mix/111") == "Dona Playlist — Mix"
    assert any("browse/mix/111" in arg for chamada in chamadas(ambiente) for arg in chamada)
    fila.guardar_nome("tidal:mix:222", "Meu Mix Diário")
    assert main(["dl", "--atalho", "https://tidal.com/mix/222", "--varios-sem-raiz"]) == 0
    saida = capsys.readouterr()
    assert "[ TIDAL · MIX ] Meu Mix Diário" in saida.out
    assert "    Artista Um — Disco Um" in saida.out
    assert fila.nome_cache("https://tidal.com/browse/mix/222") == "Meu Mix Diário"


def test_udl_dl_atalho_fila_depois_de_flag_e_lista_direta(ambiente, capsys, tmp_path):
    fila = FilaCompartilhada()
    fila.adicionar(T1)
    # @fila depois de flag continua token do consumidor: consome a
    # fila, token não vaza p/ o dono e o resumo é o da fila.
    assert main(["dl", Q1, "--nomeado", "@fila", "--atalho"]) == 0
    saida = capsys.readouterr()
    assert saida.out.splitlines()[0] == "✓ Fila: 2 link(s) baixados"
    assert all("@fila" not in c for c in chamadas(ambiente))
    assert fila.todos() == []
    # Lista @arquivo no direto: links da lista, pendente intocado.
    lista = tmp_path / "lista.txt"
    lista.write_text(f"{Q1}\n# comentário\n{T1}\n", encoding="utf-8")
    fila.adicionar("https://tidal.com/album/222/u")
    ambiente.write_text("", encoding="utf-8")
    assert main(["dl", "--atalho", f"@{lista}", "--nomeado"]) == 0
    saida = capsys.readouterr()
    assert saida.out.splitlines()[0] == "✓ Download: 2 link(s) baixados"
    assert [c[0] for c in chamadas(ambiente)] == ["qdl", "tdl"]
    assert [i.estado for i in fila.todos()] == ["pendente"]


def test_udl_dl_direto_atalho_perfil_viaja_e_falha_guarda(ambiente, capsys):
    assert main(["config", "set", "--perfil", "casa", "programa_padrao", "qobuz"]) == 0
    capsys.readouterr()
    assert main(["--perfil", "casa", "dl", "--atalho", T1, "--nomeado", "--falhar"]) == 3
    capsys.readouterr()
    feita = chamadas(ambiente)[0]
    assert feita[feita.index("--perfil") + 1] == "casa"
    falhos = FilaCompartilhada().falhos()
    assert len(falhos) == 1 and falhos[0].perfil == "casa"


def test_direto_modo_no_ambiente_e_andamento_download(ambiente, capsys, monkeypatch, tmp_path):
    # Contrato com o dono: MODO=direto + posição entre os diretos;
    # andamento diz Download (nunca Fila) e tela continua ≤ 32.
    from ultra_core.orquestrador.config import ler_config

    fila = FilaCompartilhada(str(tmp_path / "fila-direto"))
    fila.adicionar(T1)
    fila.guardar_nome("qobuz:album:abc123", "Artista Qobuz — Disco")
    capturado = {}

    def falso(comando, **kwargs):
        capturado["ambiente"] = kwargs.get("ambiente")
        capturado["andamento"] = json.loads(
            (tmp_path / "fila-direto" / "andamento.json").read_text(encoding="utf-8")
        )
        dados = {
            "ok": True,
            "novas": 13,
            "prontas": 13,
            "total": 13,
            "itens": [
                {"artista": "Artista Qobuz", "titulo": "Disco", "novas": 13, "prontas": 13, "total": 13}
            ],
        }
        return 0, json.dumps(dados), ""

    monkeypatch.setattr(programas, "executar_capturado", falso)
    iniciais = [
        Item(nome="", caminho="", link=Q1, programa="qobuz"),
        Item(nome="", caminho="", link="https://play.qobuz.com/album/def456", programa="qobuz"),
    ]
    assert baixar_fila(ler_config(), fila=fila, iniciais=iniciais, somente_iniciais=True, atalho=True) == 0
    saida = capsys.readouterr()
    assert saida.out.splitlines()[0] == "✓ Download: 2 link(s) baixados"
    assert capturado["ambiente"]["ULTRA_DL_FILA_MODO"] == "direto"
    assert capturado["ambiente"]["ULTRA_DL_FILA_SESSAO"] == "1"
    assert capturado["andamento"]["modo"] == "direto"
    assert capturado["andamento"]["titulo"].startswith("Download 2/2 · ")
    assert len(capturado["andamento"]["titulo"]) <= 32
    assert [i.link for i in fila.pendentes()] == [T1]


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
    assert "já baixado nesta rodada" in saida.out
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


def test_direto_incompleto_so_contagens_registra_falho_proprio(ambiente, capsys):
    # Devin PR #65 (1+2): saída 0 só com contagens 12/13 declara
    # parcial e registra .falhou; pendente do mesmo link com outro
    # perfil (incompatível) não impede nem absorve o registro.
    fila = FilaCompartilhada()
    fila.adicionar(T1, perfil="casa")
    assert main(["dl", "--atalho", T1, "--so-contagens"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert saida.out.splitlines()[0] == "⚠ Parcial · 12/13 faixas"
    assert "Artista Tidal — Disco" in saida.out
    assert "rode `udl retry`" in saida.out
    assert [(i.perfil, i.estado) for i in fila.todos()] == [
        ("casa", "pendente"),
        ("", "falhou"),
    ]
    assert "parcial: 12/13" in fila.falhos()[0].erro


def test_direto_playlist_falta_provada_num_album_registra_falho(ambiente, capsys):
    # Devin PR #65 rodada 3 (1): playlist código 0/total 20, álbum
    # 9/10 + outro só com total 10 -- falta certa registrável no
    # baixar (não sucesso, não removida), parcial sem fração falsa.
    fila = FilaCompartilhada()
    assert main(["dl", "--atalho", "https://tidal.com/playlist/111/u", "--playlist-falta-provada"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert saida.out.splitlines()[0] == "⚠ Parcial · pelo menos 9 faixas prontas"
    assert "Dona Playlist — Mix" in saida.out
    assert "pelo menos 9 prontas" in saida.out and "9/20" not in saida.out
    assert "[ LINKS QUE FALHARAM ]" not in saida.out
    falhos = fila.falhos()
    assert len(falhos) == 1
    assert "pelo menos 9" in falhos[0].erro and "falta pelo menos 1 faixa" in falhos[0].erro
    parcial = falhos[0].dados.get("parcial") or {}
    assert parcial.get("falhas") == 1 and parcial.get("contagem_completa") is False


def test_direto_parcial_so_novas_nao_vira_falha_total(ambiente, capsys):
    # Devin PR #65 rodada 3 (2): falha + item novas 12/total 13
    # sem prontas/ja_estavam é parcial (pelo menos 12 prontas),
    # não falha total ao lado de 12 novas.
    fila = FilaCompartilhada()
    assert main(["dl", "--atalho", T1, "--novas-sem-prontas"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert saida.out.splitlines()[0] == "⚠ Parcial · pelo menos 12 faixas prontas"
    assert "pelo menos 12 prontas · 12 novas · 1 falha" in saida.out
    assert "[ LINKS QUE FALHARAM ]" not in saida.out
    falhos = fila.falhos()
    assert len(falhos) == 1 and "pelo menos 12" in falhos[0].erro


def test_direto_login_expirado_instrucao_antes_do_retry(ambiente, capsys):
    # Devin PR #65 (5): resumo traz o comando de login guardado,
    # antes da recomendação de retry, sem duplicar.
    assert main(["dl", "--atalho", T1, "--login-expirado"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert saida.out.count("udl login --em tidal") == 1
    assert saida.out.index("udl login") < saida.out.index("Para baixar só o que faltou")
    falhos = FilaCompartilhada().falhos()
    assert len(falhos) == 1 and "udl login --em tidal" in falhos[0].erro


def test_direto_login_expirado_com_perfil_comando_do_perfil(ambiente, capsys):
    # Devin PR #65 rodada 2 (3): login expira em download com
    # executável próprio do perfil; o resumo/.falhou recomendava
    # login sem perfil (executável padrão) e o retry voltava ao do
    # perfil. O comando guardado é o do perfil efetivo.
    assert main(["config", "set", "--perfil", "casa", "accent_color", "1;2;3"]) == 0
    capsys.readouterr()
    assert main(["--perfil", "casa", "dl", "--atalho", T1, "--login-expirado"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert saida.out.count("udl --perfil casa login --em tidal") == 1
    assert "rode `udl login" not in saida.out
    assert saida.out.index("login --em") < saida.out.index("Para baixar só o que faltou")
    falhos = FilaCompartilhada().falhos()
    assert len(falhos) == 1 and falhos[0].perfil == "casa"
    assert "udl --perfil casa login --em tidal" in falhos[0].erro
    feita = chamadas(ambiente)[0]
    assert feita[feita.index("--perfil") + 1] == "casa"
