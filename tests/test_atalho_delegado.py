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
    # iOS simulado como o a-Shell `darwin` real (HOME no container;
    # `sys.platform='ios'` quebra no Python 3.13+ fora do iOS --
    # `platform.ios_ver` tenta carregar libobjc ao importar `uuid`),
    # processo novo: a porta `udl`/`ultra-dl` manda o
    # primeiro progress já na importação do pacote; importar o núcleo
    # como biblioteca de um irmão (argv0 do irmão) não emite por cima
    # dele. (`python3 -m ultra_core` é o teste seguinte: na importação
    # do pacote o argv[0] ainda é `-m`.)
    for argv0, esperado in (("/x/udl", True), ("/x/ultra-dl", True), ("/x/dzdl", False)):
        registro = tmp_path / ("udl.txt" if esperado else "irmao.txt")
        casa = str(tmp_path / "Containers" / "Data" / "Application" / "ABC-123")
        codigo = (
            "import os, sys\n"
            "import platform, urllib.request, uuid\n"
            "sys.platform = 'darwin'\n"
            f"os.environ['HOME'] = {casa!r}\n"
            f"os.environ['USERPROFILE'] = {casa!r}\n"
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


def test_entrada_m_real_liga_partida_antes_da_cli(tmp_path):
    # Entrada real `python3 -m ultra_core ... --atalho` (argv[0] é
    # `-m` na importação do pacote -- devin PR #114): quem liga é o
    # __main__, antes de importar a CLI. iOS simulado como o
    # a-Shell `darwin` (HOME no container; `sys.platform='ios'`
    # quebra no Python 3.13+ fora do iOS ao importar `uuid`) por
    # sitecustomize; `retry` sem falhas encerra sem baixar, mas a
    # partida já avisou. Ajuda/simulação/consulta não ligam.
    registro = tmp_path / "progress.txt"
    sitio = tmp_path / "sitio"
    sitio.mkdir()
    (sitio / "sitecustomize.py").write_text(
        "import os, sys\n"
        # Pré-importa o que lê a plataforma ao importar (urllib
        # darwin pediria _scproxy, só do macOS; uuid/platform idem).
        "import platform, urllib.request, uuid\n"
        "sys.platform = 'darwin'\n"
        "def _sistema(c):\n"
        f"    open({str(registro)!r}, 'a', encoding='utf-8').write(c + chr(10))\n"
        "    return 0\n"
        "os.system = _sistema\n",
        encoding="utf-8",
    )
    casa = str(tmp_path / "Containers" / "Data" / "Application" / "ABC-123")
    ambiente = {
        **os.environ,
        "PYTHONPATH": str(sitio),
        "HOME": casa,
        "USERPROFILE": casa,
        "ULTRA_DL_FILA_DIR": str(tmp_path / "fila"),
    }
    ambiente.pop(ENV_PROGRESSO, None)
    ambiente.pop("ULTRA_DL_ATALHO", None)
    resultado = subprocess.run(
        [sys.executable, "-m", "ultra_core", "retry", "--atalho"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=ambiente,
    )
    assert resultado.returncode == 0, resultado.stderr
    linhas = registro.read_text(encoding="utf-8").splitlines()
    assert "Ultra · carregando" in linhas[0]
    assert linhas[1].startswith("progress 1/5")
    # Sem --atalho, a mesma entrada não emite banner nenhum.
    registro.unlink()
    resultado = subprocess.run(
        [sys.executable, "-m", "ultra_core", "retry"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=ambiente,
    )
    assert resultado.returncode == 0, resultado.stderr
    assert not registro.exists()


def test_partida_darwin_do_ashell_liga_e_macos_comum_nao(monkeypatch):
    # a-Shell com sys.platform=darwin e HOME no container do app é
    # iOS p/ o detector -- a partida usa o mesmo critério leve
    # (devin PR #114), sem importar plataforma. macOS comum não liga.
    from ultra_core.plataforma import detectar_dispositivo

    comandos: list[str] = []
    monkeypatch.setattr(_partida, "_executar_padrao", lambda c: comandos.append(c) or 0)
    casa_ios = "/var/mobile/Containers/Data/Application/ABC-123"
    assert detectar_dispositivo({}, "darwin", casa_ios) == "ios"
    assert _partida.ligar(plataforma="darwin", casa=casa_ios)
    assert comandos and "Ultra · carregando" in comandos[0]
    _partida.reiniciar()
    comandos.clear()
    assert detectar_dispositivo({}, "darwin", "/Users/eduardo") == "macos"
    assert not _partida.ligar(plataforma="darwin", casa="/Users/eduardo")
    assert comandos == []


def test_fase_entre_links_preserva_fracao_do_dono(monkeypatch):
    # Transição entre links (devin PR #114): dono já em 900/1000, a
    # fase `delegando` do pai reaplicava a fração da partida (4/5)
    # sobre o piso e o anel saltava p/ 901/902, avançando a cada
    # heartbeat. Agora a fase troca só o título e preserva 900/1000
    # até a tela do próximo dono chegar.
    comandos: list[str] = []
    agora = [1000.0]
    monkeypatch.setattr(_partida, "_relogio", lambda: agora[0])
    monkeypatch.setattr(_partida, "T0", 1000.0)
    _ligar(comandos)
    _partida.fase("delegando")  # antes do dono: fração da partida
    assert comandos[-1] == "progress 4/5"
    assert _partida.encaminhar("progress --title '[01/01] Nome - Pronta ✓'")
    assert _partida.encaminhar("progress 900/1000")
    assert comandos[-1] == "progress 900/1000"
    _partida.fase("delegando")  # entre links: sem salto do anel
    assert "delegando" in comandos[-1]  # só o título; fração preservada
    assert _partida.ultimo_anel() == (900, 1000)
    for _ in range(3):  # heartbeat não avança o anel
        agora[0] += 2.5
        _partida.renovar()
        assert comandos[-1] == "progress 900/1000"
    assert not any("901/" in c or "902/" in c for c in comandos)
    # Tela do próximo dono volta a mandar no título e no anel.
    assert _partida.encaminhar("progress --title '[01/01] Outra - Download'")
    agora[0] += 2.5
    _partida.renovar()
    assert comandos[-2] == "progress --title '[01/01] Outra - Download'"
    assert comandos[-1] == "progress 900/1000"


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


def test_comando_baixa_udl_opcoes_e_simulacao():
    # Só comando que baixa liga a partida do pai: consulta,
    # ajuda e simulação com ambiente herdado não emitem banner.
    assert _partida.comando_baixa(["dl", "--atalho", "LINK"])
    assert _partida.comando_baixa(["--perfil", "casa", "dl", "LINK"])
    assert _partida.comando_baixa(["--atalho", "https://www.deezer.com/track/1"])
    assert _partida.comando_baixa(["--atalho", "@fila"])
    assert _partida.comando_baixa(["fila", "baixar", "--atalho"])
    assert _partida.comando_baixa(["deezer", "--ui", "compact", "dl", "LINK"])
    assert not _partida.comando_baixa(["fila", "listar", "--atalho"])
    assert not _partida.comando_baixa(["retry", "--simular", "--atalho"])
    assert not _partida.comando_baixa(["dl", "--atalho", "--help"])
    assert not _partida.comando_baixa(["doctor", "--atalho"])
    # `--` conforme o parser manual: o separador sai e o resto
    # volta a ser flag/posicional (`--atalho -- LINK`,
    # `fila retry -- 1 --atalho` baixam; dry/ajuda depois do
    # `--` no dl vetam; no repasse são termo do dono).
    link = "https://www.deezer.com/track/1"
    assert _partida.comando_baixa(["--atalho", "--", link])
    assert _partida.comando_baixa([link, "--", "--atalho"])
    assert _partida.comando_baixa(["dl", "--atalho", "--", link])
    assert _partida.comando_baixa(["fila", "retry", "--", "1", "--atalho"])
    assert _partida.comando_baixa(["fila", "retry", "1", "--", "--atalho"])
    assert _partida.comando_baixa(["fila", "baixar", "--", "--atalho"])
    assert _partida.comando_baixa(["retry", "--", "1", "--atalho"])
    assert not _partida.comando_baixa(["fila", "--", "retry", "--atalho"])
    assert not _partida.comando_baixa(["dl", link, "--", "--dry-run", "--atalho"])
    assert not _partida.comando_baixa(["dl", link, "--", "--help", "--atalho"])
    assert _partida.comando_baixa(["deezer", "search", "--atalho", "--", "--dry-run", "termo"])
    # Repasse: referência pelada/`--` antes do subcomando é erro do
    # dono; `fila baixar` do dono baixa; -vv global do dono vale.
    assert not _partida.comando_baixa(["deezer", link, "--atalho"])
    assert not _partida.comando_baixa(["deezer", "--", "dl", link, "--atalho"])
    assert not _partida.comando_baixa(["deezer", "--atalho", "dl", link])
    assert _partida.comando_baixa(["deezer", "fila", "baixar", "--atalho"])
    assert _partida.comando_baixa(["deezer", "-vv", "dl", link, "--atalho"])
    assert not _partida.comando_baixa(["-vv", "dl", link, "--atalho"])
    assert not _partida.comando_baixa(["--atalho"])
    # Forma sem dl: toda referência válida do roteador liga --
    # host sem esquema (www/open/play), app link, prefixo, @fila.
    for ref in (
        "tidal.com/browse/track/9",
        "www.tidal.com/track/9",
        "open.tidal.com/track/9",
        "listen.tidal.com/track/9",
        "play.qobuz.com/track/1",
        "open.qobuz.com/track/1",
        "qobuz.com/track/1",
        "www.deezer.com/track/3135556",
        "open.deezer.com/track/3135556",
        "link.deezer.com/abc",
        "deezer.page.link/abc",
        "dzr.page.link/abc",
        "deezer://track/3135556",
        "tidal://track/9",
        "qobuz:123",
        "tidal:9",
        "deezer:3135556",
        "@fila",
        "@lista.txt",
    ):
        assert _partida.comando_baixa([ref, "--atalho"]), ref
        assert _partida.comando_baixa(["--atalho", ref]), ref
    # ISRC/ID pelado só com dono definido (--em na porta do Atalho).
    assert _partida.comando_baixa(["--atalho", "--em", "tidal", "GBUM72300123"])
    assert _partida.comando_baixa(["--atalho", "123456", "--em", "deezer"])
    assert _partida.comando_baixa(["--atalho", "isrc:GBUM72300123", "--em", "qobuz"])
    # Consulta/simulação/ajuda e referência recusada não ligam.
    assert not _partida.comando_baixa(["adicionar", "tidal.com/track/9"])
    assert not _partida.comando_baixa(["fila", "adicionar", "tidal.com/track/9"])
    assert not _partida.comando_baixa(["rotear", "tidal.com/track/9"])
    assert not _partida.comando_baixa(["--atalho", "https://example.com/track/1"])
    assert not _partida.comando_baixa(["example.com/track/1", "--atalho"])
    assert not _partida.comando_baixa(["dl", "LINK", "--dry-run", "--atalho"])
    assert not _partida.comando_baixa(["fila", "--atalho", "baixar"])  # ação é 1º token
    assert _partida.comando_baixa(["fila", "baixar", "--atalho", "--tentativas", "2"])
    assert _partida.comando_baixa(["fila", "retry", "1", "--atalho"])
    assert not _partida.comando_baixa(["fila", "retry", "--em", "tidal"])
    # Verbose repetido do dono no repasse; combinado com reset não.
    assert _partida.comando_baixa(["deezer", "-vv", "dl", "LINK", "--atalho"])
    assert not _partida.comando_baixa(["deezer", "-vr", "dl", "LINK"])
    assert not _partida.comando_baixa(["-vv", "dl", "LINK"])  # udl não tem -v global


def test_comando_baixa_isrc_id_com_padrao_do_config(tmp_path, monkeypatch):
    # ISRC/ID pelado na porta do Atalho vale com isrc_padrao/
    # id_padrao gravados (leitura leve, sem importar a CLI); sem
    # padrão o roteador recusa e o banner não abre.
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("ULTRA_DL_PERFIL", raising=False)
    assert not _partida.comando_baixa(["--atalho", "GBUM72300123"])
    assert not _partida.comando_baixa(["--atalho", "123456"])
    (tmp_path / "config.ini").write_text(
        "[geral]\nisrc_padrao = tidal\nid_padrao = deezer\n", encoding="utf-8"
    )
    assert _partida.comando_baixa(["--atalho", "GBUM72300123"])
    assert _partida.comando_baixa(["--atalho", "123456"])
    assert _partida.comando_baixa(["--atalho", "isrc:GBUM72300123"])


def test_arquivo_progresso_traz_sem_done_do_pai():
    # Pai dono do banner fecha só no fim da rodada (canal + SEM_DONE).
    with programas.arquivo_progresso("deezer") as ambiente:
        assert ambiente[ENV_PROGRESSO]
        assert ambiente["ULTRA_DL_FILA_SEM_DONE"] == "1"
        assert ambiente["DEEZER_DL_ATALHO"] == "1"


def test_fila_baixar_valores_sinalizados_iguais_a_cli():
    # CLI manual: --tentativas usa int() e --espera float(), com
    # sinal (+2/-2, +.5/-1, 1_0, 1e3); forma com = e sem valor é
    # erro de uso e não abre banner.
    for argv in (
        ["fila", "baixar", "--tentativas", "+2", "--atalho"],
        ["fila", "baixar", "--tentativas", "-2", "--atalho"],
        ["fila", "baixar", "--tentativas", "1_0", "--atalho"],
        ["fila", "baixar", "--espera", "+.5", "--atalho"],
        ["fila", "baixar", "--espera", "-1", "--atalho"],
        ["fila", "baixar", "--espera", "1e3", "--atalho"],
    ):
        assert _partida.comando_baixa(argv), argv
    for argv in (
        ["fila", "baixar", "--tentativas=2", "--atalho"],
        ["fila", "baixar", "--espera=1", "--atalho"],
        ["fila", "baixar", "--tentativas"],
        ["fila", "baixar", "--tentativas", "--atalho"],
        ["fila", "retry", "+1", "--atalho"],  # retry é isdigit na CLI
    ):
        assert not _partida.comando_baixa(argv), argv
    # Repasse: abreviação longa única só nos donos com allow_abbrev.
    assert _partida.comando_baixa(["qobuz", "--per", "casa", "dl", "LINK", "--atalho"])
    assert not _partida.comando_baixa(["deezer", "--per", "casa", "dl", "LINK", "--atalho"])
    assert _partida.comando_baixa(["qobuz", "fila", "--max", "2", "baixar", "--atalho"])
    assert _partida.comando_baixa(["tidal", "fila", "--limit-r", "1M", "baixar", "--atalho"])
    assert not _partida.comando_baixa(["qobuz", "fila", "--limit-r", "1M", "baixar", "--atalho"])
    assert not _partida.comando_baixa(["deezer", "fila", "--atalho", "baixar"])
    assert _partida.comando_baixa(["deezer", "fila", "baixar", "--directory", "Musica", "--atalho"])
    assert not _partida.comando_baixa(["qobuz", "dl", "--atalho", "--dry", "LINK"])


def test_comando_baixa_repasse_ajuda_versao_global_sem_banner():
    # `udl deezer --help dl --atalho LINK`: o dono só mostra a
    # ajuda; a partida do pai não pode abrir banner p/ isso.
    # Idem --version e abreviações --he/--vers (qobuz/tidal,
    # allow_abbrev; no deezer são erro de uso, também sem banner).
    for argv in (
        ["deezer", "--help", "dl", "--atalho", "LINK"],
        ["deezer", "--version", "dl", "--atalho", "LINK"],
        ["qobuz", "--he", "dl", "--atalho", "LINK"],
        ["tidal", "--vers", "dl", "--atalho", "LINK"],
        ["deezer", "--he", "dl", "--atalho", "LINK"],
        ["qobuz", "-h", "dl", "LINK", "--atalho"],
        ["qobuz", "--help", "fila", "baixar", "--atalho"],
        ["deezer", "--ui", "--help", "dl", "LINK", "--atalho"],
    ):
        assert not _partida.comando_baixa(argv), argv
    # Sem quebrar o resto: --help depois do dl segue vetado, termo
    # depois do -- é dado e valor com = não é pedido de ajuda.
    assert not _partida.comando_baixa(["deezer", "dl", "--help", "--atalho"])
    assert _partida.comando_baixa(["deezer", "search", "--atalho", "--", "--help", "termo"])
    assert _partida.comando_baixa(["deezer", "--ui=--help", "dl", "LINK", "--atalho"])
    assert _partida.comando_baixa(["deezer", "--ui", "compact", "dl", "LINK", "--atalho"])


def test_partida_aberta_fecha_exatamente_uma_vez(monkeypatch):
    # parar() transfere a barra, não apaga o banner aberto: erro/
    # dry-run tardio/exceção fecha no fechar() final, uma vez só.
    comandos: list[str] = []
    _ligar(comandos)
    _partida.parar()
    assert _partida.aberto()
    _partida.fechar()
    _partida.fechar()
    assert comandos.count("progress --done") == 1
    # Emissor confirmou (mandou o --done ou o pai fecha): sem repetir.
    comandos.clear()
    _ligar(comandos)
    _partida.confirmar_fechado()
    _partida.fechar()
    assert "progress --done" not in comandos
