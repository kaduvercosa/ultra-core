"""Atalho delegado sem timeout: banner é do pai, telas sobem por arquivo.

Regressão da foto de 2026-12-31 (`python3 -m ultra_core dl --atalho
LINK` do Deezer em 0% "0 of 1", timeout, nenhum passo), depois das
correções do clone irmão (#113) e da partida do deezer direto (#87):

1. o ultra-core não tinha partida -- importar o orquestrador, varrer a
   lixeira, ler a fila e sondar o dono (`--version` importa o dono
   inteiro) rodavam sem nenhum `progress`;
2. o `progress` do filho delegado não chega ao banner: no a-Shell cada
   comando roda numa thread do mesmo processo e o ios_system só
   registra a primeira (a do pai); a do filho se perde, igual ao
   emissor em thread separada que o deezer corrigiu no direto.

Correção: partida do pai na importação pela porta do udl, arquivo de
progresso (`ULTRA_DL_FILA_PROGRESSO`) p/ o dono escrever as telas, pai
reemitindo na thread principal enquanto captura a saída (sem engolir
nem atrasar), heartbeat de 2 s sem tela nova, sonda sem herdar o
ambiente do banner e `--done` só do consumidor no fim da rodada.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from ultra_core import _partida
from ultra_core.fila import ENV_PROGRESSO, FilaCompartilhada, Item
from ultra_core.orquestrador import programas
from ultra_core.orquestrador.config import Config
from ultra_core.orquestrador.consumo import baixar_fila


@pytest.fixture(autouse=True)
def _partida_limpa(monkeypatch):
    monkeypatch.delenv(ENV_PROGRESSO, raising=False)
    _partida.reiniciar()
    yield
    _partida.reiniciar()


def _ligar(comandos: list[str]) -> None:
    assert _partida.ligar(executar=lambda c: comandos.append(c) or 0)


def test_partida_do_pai_avisa_ja_no_primeiro_progress():
    comandos: list[str] = []
    _ligar(comandos)
    assert comandos[0].startswith("progress --title 'Ultra · carregando · ")
    assert comandos[1] == "progress 1/5"
    _partida.fase("delegando")
    assert comandos[-1] == "progress 4/5"
    titulos = [c.split("'", 2)[1] for c in comandos if "--title" in c]
    assert all(len(t) <= 32 for t in titulos)


def test_import_pela_porta_do_udl_liga_e_como_biblioteca_nao(tmp_path):
    # iOS simulado, processo novo: `python3 -m ultra_core dl --atalho`
    # manda o primeiro progress na importação; importar o núcleo como
    # biblioteca de um irmão (argv0 do irmão) não emite por cima dele.
    for argv0, esperado in (("/x/ultra_core/__main__.py", True), ("/x/dzdl", False)):
        registro = tmp_path / ("udl.txt" if esperado else "irmao.txt")
        codigo = (
            "import os, sys\n"
            "sys.platform = 'ios'\n"
            "def _sistema(c):\n"
            f"    open({str(registro)!r}, 'a', encoding='utf-8').write(c + chr(10))\n"
            "    return 0\n"
            "os.system = _sistema\n"
            f"sys.argv = [{argv0!r}, 'dl', '--atalho', 'LINK']\n"
            "import ultra_core\n"
        )
        resultado = subprocess.run(
            [sys.executable, "-c", codigo], capture_output=True, text=True, timeout=60, check=False
        )
        assert resultado.returncode == 0, resultado.stderr
        linhas = registro.read_text(encoding="utf-8").splitlines() if registro.exists() else []
        assert bool(linhas) is esperado, (argv0, linhas)
        if esperado:
            assert "Ultra · carregando" in linhas[0]


def test_encaminhar_telas_do_dono_com_piso_e_sem_done():
    comandos: list[str] = []
    _ligar(comandos)
    _partida.fase("delegando")  # anel do pai já em 4/5
    # Partida do dono começa em 1/7: piso corrige, nunca recua.
    assert _partida.encaminhar("progress --title 'Deezer · carregando · 0 s'")
    assert _partida.encaminhar("progress 1/7")
    assert comandos[-1] == "progress 5/11"
    assert _partida.encaminhar("progress --title '[01/02] Nome - Download'")
    assert _partida.encaminhar("progress 1007/2011")
    assert comandos[-1] == "progress 1007/2011"
    # --done do dono é ignorado: quem fecha é o consumidor.
    assert not _partida.encaminhar("progress --done")
    assert "progress --done" not in comandos
    # Lixo não vira banner nem derruba a rodada.
    assert not _partida.encaminhar("rm -rf /")
    assert not _partida.encaminhar("progress --title")
    _partida.fechar()
    assert comandos[-1] == "progress --done"
    assert not _partida.ligado()


def test_heartbeat_renova_ultima_tela_sem_tela_nova(monkeypatch):
    comandos: list[str] = []
    agora = [1000.0]
    monkeypatch.setattr(_partida, "_relogio", lambda: agora[0])
    monkeypatch.setattr(_partida, "T0", 1000.0)
    _ligar(comandos)
    _partida.encaminhar("progress --title '[01/02] Nome - Letra'")
    total = len(comandos)
    agora[0] += 1.0
    _partida.renovar()  # ainda não deu 2 s: nada
    assert len(comandos) == total
    agora[0] += 1.5
    _partida.renovar()  # heartbeat repete a última tela + anel
    assert comandos[-2] == "progress --title '[01/02] Nome - Letra'"
    assert comandos[-1].startswith("progress ")


def test_partida_delegada_escreve_no_arquivo_do_pai(tmp_path, monkeypatch):
    arquivo = tmp_path / "progresso.log"
    monkeypatch.setenv(ENV_PROGRESSO, str(arquivo))
    # Sem iOS e sem injetar: arquivo herdado liga em modo delegado.
    assert _partida.ligar()
    assert _partida.ligado() and not _partida.dono_banner()
    _partida.fechar()  # delegado não manda --done
    linhas = arquivo.read_text(encoding="utf-8").splitlines()
    assert linhas[0].startswith("progress --title 'Ultra · carregando")
    assert "progress --done" not in linhas


def _script(tmp_path: Path, nome: str, corpo: str) -> Path:
    if sys.platform == "win32":
        caminho = tmp_path / f"{nome}.py"
        caminho.write_text(corpo, encoding="utf-8")
        lancador = tmp_path / f"{nome}.bat"
        lancador.write_text(
            f'@echo off\r\n"{sys.executable}" "%~dp0{nome}.py" %*\r\nexit /b %ERRORLEVEL%\r\n',
            encoding="utf-8",
            newline="",
        )
        return lancador
    caminho = tmp_path / nome
    caminho.write_text("#!/usr/bin/env python3\n" + corpo, encoding="utf-8")
    caminho.chmod(caminho.stat().st_mode | stat.S_IEXEC)
    return caminho


def test_captura_encaminha_telas_sem_engolir_resumo(tmp_path):
    comandos: list[str] = []
    _ligar(comandos)
    filho = _script(
        tmp_path,
        "dono",
        "import json, os, sys, time\n"
        "if '--version' in sys.argv:\n"
        "    print('dono 1.0'); sys.exit(0)\n"
        "caminho = os.environ['ULTRA_DL_FILA_PROGRESSO']\n"
        "assert os.environ.get('DEEZER_DL_ATALHO') == '1'\n"
        "with open(caminho, 'a', encoding='utf-8') as f:\n"
        "    f.write(\"progress --title '[01/01] Nome - Download'\\n\"); f.flush()\n"
        "    time.sleep(0.4)\n"
        "    f.write('progress 507/1011\\n'); f.flush()\n"
        "    f.write(\"progress --title '[01/01] Nome - Pronta ✓'\\n\"); f.flush()\n"
        "    f.write('progress 1011/1011\\nprogress --done\\n'); f.flush()\n"
        "print(json.dumps({'ok': True, 'prontas': 1, 'total': 1}))\n",
    )
    with programas.arquivo_progresso("deezer") as progresso:
        codigo, saida, _erro = programas.executar_capturado(
            [str(filho), "dl", "LINK", "--atalho", "--atalho-json"],
            timeout=30,
            programa="deezer",
            base=[str(filho)],
            ambiente=progresso,
        )
    assert codigo == 0
    assert json.loads(saida.strip())["prontas"] == 1  # JSON intacto
    telas = [c for c in comandos if "Nome -" in c]
    assert telas == [
        "progress --title '[01/01] Nome - Download'",
        "progress --title '[01/01] Nome - Pronta ✓'",
    ]
    assert "progress 1011/1011" in comandos
    assert "progress --done" not in comandos  # fecha o consumidor


def test_sonda_nao_herda_ambiente_do_banner(tmp_path):
    comandos: list[str] = []
    _ligar(comandos)
    registro = tmp_path / "sonda.json"
    filho = _script(
        tmp_path,
        "dono",
        "import json, os, sys\n"
        f"open({str(registro)!r}, 'w', encoding='utf-8').write(json.dumps({{"
        "'progresso': os.environ.get('ULTRA_DL_FILA_PROGRESSO', ''),"
        "'atalho': os.environ.get('DEEZER_DL_ATALHO', '')}))\n"
        "print('dono 1.0')\n",
    )
    with programas.arquivo_progresso("deezer") as progresso:
        assert programas.falha_importacao("deezer", [str(filho)], progresso) == ""
    visto = json.loads(registro.read_text(encoding="utf-8"))
    assert visto == {"progresso": "", "atalho": ""}


def test_direto_deezer_resumo_puro_e_banner_do_pai(tmp_path, monkeypatch, capsys):
    # Rota exata do relato: direto do Atalho, dono deezer falso que
    # escreve as telas no arquivo; pai reemite e fecha, resumo é só
    # texto puro com o nome.
    comandos: list[str] = []
    _ligar(comandos)
    monkeypatch.setenv("ULTRA_DL_FILA_DIR", str(tmp_path / "fila"))
    filho = _script(
        tmp_path,
        "dzdl",
        "import json, os, sys\n"
        "if '--version' in sys.argv:\n"
        "    print('deezer-dl-ultra 0.1.0'); sys.exit(0)\n"
        "caminho = os.environ['ULTRA_DL_FILA_PROGRESSO']\n"
        "with open(caminho, 'a', encoding='utf-8') as f:\n"
        "    f.write(\"progress --title 'Deezer · carregando · 0 s'\\nprogress 1/7\\n\")\n"
        "    f.write(\"progress --title '[01/01] Nome - Download'\\nprogress 507/1011\\n\")\n"
        "    f.write(\"progress --title '[01/01] Nome - Pronta ✓'\\nprogress 1011/1011\\n\")\n"
        "print('banner do dono (suprimido)')\n"
        "print(json.dumps({'ok': True, 'novas': 1, 'prontas': 1, 'total': 1,"
        " 'anel': {'feito': 1011, 'total': 1011},"
        " 'itens': [{'artista': 'Artista', 'titulo': 'Nome', 'tipo': 'Faixa',"
        " 'novas': 1, 'prontas': 1, 'total': 1}]}))\n",
    )
    config = Config()
    config.valores["executavel_deezer"] = str(filho)
    item = Item(
        nome="",
        caminho="",
        link="https://www.deezer.com/track/123",
        programa="deezer",
    )
    codigo = baixar_fila(
        config,
        fila=FilaCompartilhada(),
        iniciais=[item],
        somente_iniciais=True,
        atalho=True,
    )
    assert codigo == 0
    saida = capsys.readouterr().out
    assert "Artista — Nome" in saida
    assert "banner do dono" not in saida
    assert "{" not in saida  # JSON interno não vaza
    telas = [c for c in comandos if "--title" in c]
    assert any("Deezer · carregando" in c for c in telas)
    assert any("Nome - Download" in c for c in telas)
    assert any("Nome - Pronta" in c for c in telas)
    assert comandos[-1] == "progress --done"
    # Anel nunca recua no que o pai mandou ao banner.
    feitos = [
        int(c.split()[1].split("/")[0]) for c in comandos if c.startswith("progress ") and "/" in c.split()[1]
    ]
    assert feitos == sorted(feitos)
    assert os.environ.get(ENV_PROGRESSO) is None
