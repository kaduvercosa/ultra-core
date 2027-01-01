"""Orquestrador udl: roteamento, repasse fiel, fila, doctor e config.

Programas irmãos são scripts falsos que ecoam os argumentos: nenhum
teste toca rede nem baixa nada.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys

import pytest

from ultra_core.orquestrador import agrupar, eh_isrc, rotear
from ultra_core.orquestrador.cli import main
from ultra_core.orquestrador.config import gravar, ler_config, perfis_disponiveis
from ultra_core.orquestrador.exceptions import ErroRoteamento


def _programa_falso(bin_dir, nome, corpo):
    """Irmão falso executável em qualquer sistema.

    POSIX: script com shebang. Windows não executa shebang nem nome
    sem extensão: vira ``nome.bat`` chamando o Python atual no
    ``nome.py`` ao lado (era a causa das falhas Windows do CI).
    """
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
    """Config isolada + qdl/tdl falsos no PATH que gravam a chamada."""
    config_dir = tmp_path / "config"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    registro = tmp_path / "chamadas.jsonl"
    for nome in ("qdl", "tdl", "dzdl"):
        _programa_falso(
            bin_dir,
            nome,
            "import json, os, sys\n"
            "sys.exit(0) if '--version' in sys.argv else None\n"
            "sys.exit(0) if sys.argv[1:3] == ['fila', 'nome'] else None\n"
            "with open(os.environ['UDL_REGISTRO'], 'a', encoding='utf-8') as f:\n"
            f"    f.write(json.dumps(['{nome}', *sys.argv[1:]]) + '\\n')\n"
            "print('falso', sys.argv[1:])\n"
            "sys.exit(3 if '--falhar' in sys.argv else 0)\n",
        )
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config_dir))
    # Fila compartilhada isolada: migração não enxerga filas reais.
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    monkeypatch.setenv("DEEZER_DL_ULTRA_CONFIG_DIR", str(tmp_path / "config-deezer"))
    for variavel in (
        "ULTRA_DL_FILA_DIR",
        "QOBUZ_DL_FILA_DIR",
        "TIDAL_DL_FILA_DIR",
        "DEEZER_DL_FILA_DIR",
    ):
        monkeypatch.delenv(variavel, raising=False)
    monkeypatch.setenv("UDL_REGISTRO", str(registro))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("NO_COLOR", "1")
    return registro


def chamadas(registro):
    if not registro.exists():
        return []
    return [json.loads(linha) for linha in registro.read_text(encoding="utf-8").splitlines()]


# --- roteamento -------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "programa"),
    [
        ("https://www.qobuz.com/br-pt/album/x/abc123", "qobuz"),
        ("https://play.qobuz.com/track/123", "qobuz"),
        ("open.qobuz.com/album/abc", "qobuz"),
        ("qobuz.com/artist/1", "qobuz"),
        ("https://tidal.com/album/417186058/u", "tidal"),
        ("https://listen.tidal.com/playlist/uuid", "tidal"),
        ("tidal.com/browse/track/9", "tidal"),
        ("https://tidal.com/mix/uuid-333", "tidal"),
        ("https://tidal.com/browse/mix/uuid-333", "tidal"),
        ("tidal.com/browse/mix/uuid-333", "tidal"),
        ("https://www.deezer.com/track/3135556", "deezer"),
        ("https://www.deezer.com/album/123", "deezer"),
        ("deezer.com/playlist/908622995", "deezer"),
    ],
)
def test_url_roteia_pelo_host(url, programa):
    ref = rotear(url)
    assert ref.programa == programa
    assert ref.tipo == "url"
    assert ref.valor.startswith("https://")


def test_deezer_e_reconhecido_e_delegado(ambiente, capsys):
    ref = rotear("https://www.deezer.com/track/3135556")
    assert ref.programa == "deezer"
    assert main(["https://www.deezer.com/track/3135556"]) == 0
    assert chamadas(ambiente) == [["dzdl", "dl", "https://www.deezer.com/track/3135556"]]
    assert main(["rotear", "deezer:3135556"]) == 0
    assert "deezer-dl-ultra" in capsys.readouterr().out


def test_prefixo_explicito_tira_o_prefixo():
    assert rotear("qobuz:abc123").valor == "abc123"
    assert rotear("tidal:417186058").programa == "tidal"
    assert rotear("deezer:3135556").programa == "deezer"


def test_isrc_so_com_escolha():
    assert eh_isrc("BR-XXX-26-00001")
    with pytest.raises(ErroRoteamento, match="três catálogos"):
        rotear("BRXXX2600001")
    assert rotear("BR-XXX-26-00001", em="tidal").valor == "BRXXX2600001"
    assert rotear("isrc:brxxx2600001", isrc_padrao="qobuz").programa == "qobuz"


def test_id_pelado_e_url_estranha_nao_chutam():
    with pytest.raises(ErroRoteamento, match="ID pelado"):
        rotear("417186058")
    assert rotear("417186058", id_padrao="tidal").programa == "tidal"
    with pytest.raises(ErroRoteamento, match="não é do Qobuz, Tidal nem Deezer"):
        rotear("https://open.spotify.com/track/x")
    with pytest.raises(ErroRoteamento, match="--em pediu"):
        rotear("https://tidal.com/album/1", em="qobuz")


def test_agrupar_preserva_ordem():
    refs = [
        rotear("https://tidal.com/album/1"),
        rotear("https://qobuz.com/album/a"),
        rotear("https://tidal.com/album/2"),
    ]
    grupos = agrupar(refs)
    assert [g[0] for g in grupos] == ["tidal", "qobuz"]
    assert len(grupos[0][1]) == 2


# --- CLI com programas falsos ----------------------------------------


def test_dl_implicito_e_repasse_fiel(ambiente):
    assert main(["https://tidal.com/album/1/u", "--multi-tags"]) == 0
    assert chamadas(ambiente) == [["tdl", "dl", "https://tidal.com/album/1/u", "--multi-tags"]]


def test_mix_tidal_terminal_delega_ao_tidal_e_fila_mostra_mix(ambiente, capsys):
    # Terminal: /mix/ e /browse/mix/ delegam ao tidal-dl-ultra com a
    # URL fiel (quem baixa é o dono); rotear/fila nomeiam MIX.
    assert main(["https://tidal.com/mix/uuid-333"]) == 0
    assert main(["dl", "https://tidal.com/browse/mix/uuid-444", "--multi-tags"]) == 0
    assert chamadas(ambiente) == [
        ["tdl", "dl", "https://tidal.com/mix/uuid-333"],
        ["tdl", "dl", "https://tidal.com/browse/mix/uuid-444", "--multi-tags"],
    ]
    capsys.readouterr()
    assert main(["rotear", "https://tidal.com/browse/mix/uuid-333"]) == 0
    saida = capsys.readouterr().out
    assert "tidal-dl-ultra" in saida and "browse/mix/uuid-333" in saida
    assert main(["fila", "adicionar", "https://tidal.com/browse/mix/uuid-333"]) == 0
    assert "[ TIDAL · MIX ] uuid-333" in capsys.readouterr().out
    assert main(["fila", "listar"]) == 0
    assert "[ TIDAL · MIX ] uuid-333" in capsys.readouterr().out
    assert main(["fila", "nome", "https://tidal.com/mix/uuid-333"]) == 0
    assert "[ TIDAL · MIX ] uuid-333" in capsys.readouterr().out
    # Link do app não é prefixo tidal:<id>: normaliza p/ HTTPS e o
    # dono recebe a URL, nunca "//mix/<id>".
    referencia = rotear("tidal://mix/uuid-555")
    assert (referencia.programa, referencia.tipo, referencia.valor) == (
        "tidal",
        "url",
        "https://tidal.com/mix/uuid-555",
    )
    assert rotear("tidal://browse/mix/uuid-555").valor == "https://tidal.com/browse/mix/uuid-555"
    with pytest.raises(ErroRoteamento, match="--em pediu"):
        rotear("tidal://mix/uuid-555", em="qobuz")
    assert main(["tidal://mix/uuid-555"]) == 0
    assert chamadas(ambiente)[-1] == ["tdl", "dl", "https://tidal.com/mix/uuid-555"]


def test_lote_misto_agrupa_e_agrega_erro(ambiente):
    codigo = main(
        [
            "dl",
            "https://qobuz.com/album/a",
            "https://tidal.com/album/1",
            "https://qobuz.com/album/b",
            "--falhar",
        ]
    )
    assert codigo == 3
    feitas = chamadas(ambiente)
    assert feitas[0][0] == "qdl" and len(feitas[0]) == 5  # dl + 2 urls + flag
    assert feitas[1][0] == "tdl"


def test_simular_nao_executa(ambiente, capsys):
    assert main(["dl", "https://qobuz.com/album/a", "--simular"]) == 0
    assert chamadas(ambiente) == []
    assert "dl https://qobuz.com/album/a" in capsys.readouterr().out


def test_repasse_direto_e_compartilhado(ambiente, capsys):
    assert main(["qobuz", "config", "show"]) == 0
    assert main(["tags", "pasta", "--em", "tidal"]) == 0
    assert main(["sync-playlist", "https://tidal.com/playlist/x"]) == 0
    assert main(["tags", "pasta"]) == 2  # sem --em não chuta
    assert [c[0] for c in chamadas(ambiente)] == ["qdl", "tdl", "tdl"]


def test_busca_nos_dois_e_comparar(ambiente, capsys):
    # Sem TTY (teste) não pergunta: busca nos dois. O termo vai ao
    # tidal; ao qobuz NÃO vai posicional (search dele é interativo e
    # rejeitava com "Argumentos não reconhecidos").
    assert main(["search", "the", "weeknd"]) == 0
    assert main(["comparar", "artista", "--em", "qobuz"]) == 0
    feitas = chamadas(ambiente)
    assert [c[0] for c in feitas] == ["qdl", "tdl", "dzdl", "qdl"]
    assert "weeknd" not in feitas[0]
    assert feitas[1][-2:] == ["the", "weeknd"]
    assert "Comparando" in capsys.readouterr().out


def test_busca_sem_plataforma_pergunta_no_painel(ambiente, capsys, monkeypatch):
    import sys

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    respostas = iter(["2"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(respostas))
    assert main(["search", "the", "weeknd"]) == 0
    saida = capsys.readouterr().out
    assert "Buscar onde?" in saida and "1" in saida and "Qobuz" in saida
    assert "Tidal" in saida and "Deezer" in saida and "Todos" in saida
    feitas = chamadas(ambiente)
    assert [c[0] for c in feitas] == ["tdl"]
    assert feitas[0][-2:] == ["the", "weeknd"]
    # --em continua sem perguntar.
    assert main(["search", "the", "weeknd", "--em", "qobuz"]) == 0
    assert chamadas(ambiente)[-1][0] == "qdl"


def test_lista_arquivo(ambiente, tmp_path):
    lista = tmp_path / "lista.txt"
    lista.write_text(
        "# comentário\nhttps://qobuz.com/album/a\n\nhttps://tidal.com/album/1\n",
        encoding="utf-8",
    )
    assert main(["dl", f"@{lista}"]) == 0
    assert [c[0] for c in chamadas(ambiente)] == ["qdl", "tdl"]


def test_home_doctor_rotear_completion(ambiente, capsys):
    assert main([]) == 0
    saida = capsys.readouterr().out
    assert "udl <url>" in saida and "qobuz-dl-ultra" in saida
    assert main(["doctor"]) == 0
    assert "DOCTOR" in capsys.readouterr().out
    assert main(["rotear", "https://tidal.com/album/1"]) == 0
    assert "tidal-dl-ultra" in capsys.readouterr().out
    for shell in ("bash", "zsh", "fish", "powershell"):
        assert main(["completion", shell]) == 0
        assert "udl" in capsys.readouterr().out
    assert main(["completion", "cmd"]) == 2
    assert main(["--version"]) == 0


@pytest.mark.parametrize("largura", [40, 72, 80])
def test_home_logo_uso_inicio_rapido_e_comandos(largura):
    # A home do udl é a tela inicial da família: logo em bloco
    # ULTRA/CORE, versão logo abaixo, Uso, início rápido, comandos,
    # flags e dicas -- legível e dentro da largura também no estreito.
    from ultra_core import __version__
    from ultra_core.orquestrador.config import Config
    from ultra_core.orquestrador.home import home_texto
    from ultra_core.ui import TerminalUI
    from ultra_core.ui.texto import largura_celulas

    terminal = TerminalUI(cor=False, unicode=True, largura=largura)
    texto = home_texto(
        Config(perfil="casa"),
        [
            ("qobuz-dl-ultra", "instalado"),
            ("tidal-dl-ultra", "não instalado (udl doctor mostra como baixar)"),
            ("deezer-dl-ultra", "instalado"),
        ],
        largura=largura,
        terminal=terminal,
    )
    assert "\x1b[" not in texto  # sem cor: nenhum ANSI
    linhas = texto.splitlines()
    assert all(largura_celulas(linha) <= largura - 1 for linha in linhas)
    # Logo em bloco nas 10 primeiras linhas, versão logo abaixo dele.
    assert all("█" in linha for linha in linhas[:10])
    assert linhas[10].strip() == f"ultra-core v{__version__}"
    if largura >= 72:
        assert "Uso: udl [FLAGS] COMANDO [ARGUMENTOS]..." in texto
    else:
        assert "Uso: udl <comando>" in texto
    for trecho in (
        "Início rápido",
        "udl dl <url>",
        "baixa no programa certo pelo link",
        "udl doctor",
        "udl rotear <url>",
        "udl search <termo>",
        "Comandos",
        "uso udl dl <url> [url...]",
        "uso udl fila <ação> [args]",
        "Flags globais",
        "--em qobuz|tidal|deezer|ambos",
        "--simular",
        "-h, --help",
        "Dicas",
        "qobuz-dl-ultra: instalado",
        "tidal-dl-ultra: não instalado",
        "perfil ativo nesta chamada",
        "python3 -m ultra_core",
    ):
        assert trecho in texto or trecho in " ".join(texto.replace("│", " ").split()), trecho


def test_home_so_logo_comandos_e_rotulos_em_accent_versao_cinza():
    import re

    from ultra_core import __version__
    from ultra_core.orquestrador.config import Config
    from ultra_core.orquestrador.home import home_texto
    from ultra_core.ui import TerminalUI

    terminal = TerminalUI(accent="255;100;100", cor=True, unicode=True, largura=80)
    texto = home_texto(
        Config(),
        [("tidal-dl-ultra", "não instalado (udl doctor mostra como baixar)")],
        largura=80,
        terminal=terminal,
    )
    trechos = re.findall(r"\033\[([0-9;]*)m([^\033]*)", texto)
    accent = [trecho for codigo, trecho in trechos if codigo == "38;2;255;100;100"]
    # Logo, Uso:, comandos e rótulo curto antes de ":" em accent...
    for esperado in ("█", "Uso:", "udl", "udl dl <url>", "udl doctor", "--atalho"):
        assert any(esperado in trecho for trecho in accent), esperado
    # ...explicações, bordas e títulos na cor padrão...
    for proibido in (
        "baixa direto pelo link do serviço",
        "diagnóstico dos programas e do udl",
        "Início rápido",
        "Comandos",
        "não instalado",
        "╭",
        "│",
    ):
        assert all(proibido not in trecho for trecho in accent), proibido
    # ...e a versão em cinza, nunca em accent.
    cinza = [trecho for codigo, trecho in trechos if codigo == "38;5;245"]
    assert any(f"ultra-core v{__version__}" in trecho for trecho in cinza)
    assert all(f"ultra-core v{__version__}" not in trecho for trecho in accent)


def test_home_sem_args_e_help_iguais_sem_ansi(ambiente, capsys, monkeypatch):
    # NO_COLOR (fixture) + saída sem TTY (capsys): a mesma home nos
    # dois caminhos, sem ANSI e com código 0 -- roteamento intacto.
    monkeypatch.setenv("COLUMNS", "80")
    assert main([]) == 0
    sem_args = capsys.readouterr().out
    assert main(["--help"]) == 0
    ajuda = capsys.readouterr().out
    assert sem_args == ajuda
    assert "\x1b[" not in sem_args
    assert "█" in sem_args and "Uso: udl" in sem_args


def test_home_logo_degrada_no_muito_estreito_e_sem_unicode():
    from ultra_core.orquestrador.config import Config
    from ultra_core.orquestrador.home import home_texto, logo_texto
    from ultra_core.ui import TerminalUI
    from ultra_core.ui.texto import largura_celulas

    assert logo_texto(23).strip() == "ULTRA-CORE"
    assert "#" in logo_texto(39, unicode_ligado=False)
    assert "█" not in logo_texto(39, unicode_ligado=False)
    terminal = TerminalUI(cor=False, unicode=False, largura=40)
    texto = home_texto(Config(), largura=40, terminal=terminal)
    assert "#" in texto and "█" not in texto
    assert all(largura_celulas(linha) <= 39 for linha in texto.splitlines())


def test_ajuda_em_comando_proprio_nao_executa_acao(ambiente, capsys, monkeypatch):
    # Regressão (devin-ai): a home anuncia -h/--help; pedir ajuda em
    # comando próprio abre a home e nunca executa a ação -- em
    # especial, `fila limpar --help` não apaga a fila.
    monkeypatch.setenv("COLUMNS", "80")
    assert main(["fila", "adicionar", "https://tidal.com/album/1"]) == 0
    capsys.readouterr()
    for args in (
        ["fila", "limpar", "--help"],
        ["fila", "-h"],
        ["doctor", "--help"],
        ["config", "--help"],
        ["rotear", "--help"],
        ["update", "--help"],
    ):
        assert main(args) == 0, args
        saida = capsys.readouterr().out
        assert "Uso: udl" in saida and "mostra esta home (ajuda geral)" in saida, args
    assert main(["fila", "listar"]) == 0
    assert "[ TIDAL · ÁLBUM ] 1" in capsys.readouterr().out  # fila intacta, sem link cru
    # Argumento inesperado também não apaga: erro de uso, fila intacta.
    assert main(["fila", "limpar", "agora"]) == 2
    assert main(["fila", "listar", "extra"]) == 2
    assert main(["fila", "rodar", "extra"]) == 2
    capsys.readouterr()
    assert main(["fila", "listar"]) == 0
    assert "[ TIDAL · ÁLBUM ] 1" in capsys.readouterr().out
    # No repasse, --help continua sendo do programa irmão.
    assert main(["tidal", "--help"]) == 0
    assert chamadas(ambiente)[-1] == ["tdl", "--help"]
    # Como valor/dado, --help não é pedido de ajuda: grava e lê.
    assert main(["config", "set", "--help"]) == 0
    assert "Uso: udl" in capsys.readouterr().out
    assert main(["config", "set", "flags_tidal", "--help"]) == 0
    capsys.readouterr()
    assert main(["config", "get", "flags_tidal"]) == 0
    assert capsys.readouterr().out.strip() == "--help"
    assert main(["fila", "adicionar", "https://qobuz.com/album/a", "--help"]) == 0
    capsys.readouterr()
    assert main(["fila", "listar"]) == 0
    assert "--help" in capsys.readouterr().out
    # Opção do orquestrador antes da referência não esconde a ajuda.
    for args in (
        ["fila", "adicionar", "--em", "tidal", "--help"],
        ["fila", "adicionar", "--em=tidal", "-h"],
        ["fila", "adicionar", "--simular", "--help"],
    ):
        assert main(args) == 0, args
        assert "Uso: udl" in capsys.readouterr().out, args


def test_config_e_perfis(ambiente, capsys):
    assert main(["config", "set", "isrc_padrao", "tidal"]) == 0
    assert main(["config", "get", "isrc_padrao"]) == 0
    assert capsys.readouterr().out.strip().endswith("tidal")
    assert main(["config", "set", "isrc_padrao", "spotify"]) == 2
    assert main(["config", "set", "--perfil", "casa", "programa_padrao", "qobuz"]) == 0
    assert perfis_disponiveis() == ["casa"]
    assert ler_config("casa")["programa_padrao"] == "qobuz"
    assert ler_config("casa")["isrc_padrao"] == "tidal"  # herda do geral
    assert main(["--perfil", "casa", "tags", "pasta"]) == 0
    assert chamadas(ambiente)[-1][0] == "qdl"
    gravar("flags_tidal", "--multi-tags")
    assert main(["https://tidal.com/album/1"]) == 0
    assert chamadas(ambiente)[-1][-1] == "--multi-tags"


def test_fila_unificada(ambiente, capsys):
    assert main(["fila", "adicionar", "https://qobuz.com/album/a", "https://tidal.com/album/1"]) == 0
    assert main(["fila", "listar"]) == 0
    saida = capsys.readouterr().out
    assert "qobuz:" in saida and "tidal:" in saida
    assert main(["fila", "adicionar", "https://exemplo.com/x"]) == 2
    assert main(["fila", "remover", "1"]) == 0
    assert main(["fila", "rodar"]) == 0
    assert [c[0] for c in chamadas(ambiente)] == ["tdl"]
    assert main(["fila", "listar"]) == 0
    assert "vazia" in capsys.readouterr().out


def test_programa_ausente_erro_claro(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setitem(sys.modules, "qobuz_dl", None)
    # find_spec com None em sys.modules levanta; simula ausência total:
    import ultra_core.orquestrador.programas as programas

    monkeypatch.setattr(programas.importlib.util, "find_spec", lambda nome: None)
    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: "ios")
    assert main(["https://qobuz.com/album/a"]) == 1
    erro = capsys.readouterr().err
    assert "qobuz-dl-ultra não está instalado" in erro
    assert "iOS/a-Shell" in erro
    assert "pip install -U qobuz-dl-ultra" in erro


@pytest.mark.parametrize(
    ("env", "sistema", "casa", "esperado"),
    [
        ({}, "ios", "/var/mobile", "ios"),
        ({}, "darwin", "/private/var/mobile/Containers/Data/Application/ABC", "ios"),
        ({"TERMUX_VERSION": "0.118"}, "linux", "/data/data/com.termux/files/home", "termux"),
        ({"PREFIX": "/data/data/com.termux/files/usr"}, "linux", "/home/x", "termux"),
        ({}, "android", "/home/x", "termux"),
        ({}, "win32", "C:\\Users\\x", "windows"),
        ({}, "darwin", "/Users/x", "macos"),
        ({}, "linux", "/home/x", "linux"),
        ({}, "freebsd14", "/home/x", "outro"),
    ],
)
def test_detectar_dispositivo_simulado(env, sistema, casa, esperado):
    from ultra_core.orquestrador.programas import detectar_dispositivo

    assert detectar_dispositivo(env, sistema, casa) == esperado


@pytest.mark.parametrize(
    ("dispositivo", "trechos"),
    [
        ("ios", ["iOS/a-Shell", "pip install -U tidal-dl-ultra"]),
        ("termux", ["Android/Termux", "pkg install python", "pip install -U tidal-dl-ultra"]),
        ("windows", ["Windows", "py -m pip install -U tidal-dl-ultra"]),
        ("macos", ["macOS", "python3 -m pip install -U tidal-dl-ultra"]),
        ("linux", ["Linux", "python3 -m pip install --user -U tidal-dl-ultra", "pipx install"]),
        ("outro", ["python -m pip install -U tidal-dl-ultra"]),
    ],
)
def test_aviso_ausente_por_dispositivo(dispositivo, trechos):
    from ultra_core.orquestrador.programas import aviso_ausente, comandos_instalacao

    # em_venv=False: o comando por dispositivo é o de fora de ambiente
    # virtual; sem fixar, a suíte rodando num venv via o comando do venv.
    aviso = aviso_ausente("tidal", dispositivo, em_venv=False)
    assert "tidal-dl-ultra não está instalado" in aviso
    for trecho in trechos:
        assert trecho in aviso
    comandos = comandos_instalacao("tidal", dispositivo, em_venv=False)
    assert comandos[-1].endswith("tidal-dl-ultra")


def test_doctor_avisa_ausente_sem_bloquear_o_outro(ambiente, monkeypatch, capsys):
    import ultra_core.orquestrador.cli as cli
    import ultra_core.orquestrador.programas as programas

    resolver_real = programas.resolver_detalhado
    monkeypatch.setattr(
        programas,
        "resolver_detalhado",
        lambda programa, config: None if programa == "tidal" else resolver_real(programa, config),
    )
    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: "windows")
    monkeypatch.setattr(programas, "_em_venv", lambda: False)
    assert cli.main(["doctor"]) == 0
    saida = capsys.readouterr().out
    assert "Windows" in saida
    assert "tidal-dl-ultra" in saida and "não instalado" in saida
    assert "py -m pip install -U tidal-dl-ultra" in saida


def test_rotear_e_simular_avisam_ausente(ambiente, monkeypatch, capsys):
    import ultra_core.orquestrador.programas as programas

    monkeypatch.setattr(programas, "resolver_detalhado", lambda programa, config: None)
    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: "termux")
    assert main(["rotear", "https://tidal.com/album/1"]) == 0
    saida = capsys.readouterr().out
    assert "não instalado" in saida and "pkg install python" in saida
    assert main(["dl", "https://qobuz.com/album/a", "--simular"]) == 0
    capturado = capsys.readouterr()
    assert "qdl dl https://qobuz.com/album/a" in capturado.out
    assert "pip install -U qobuz-dl-ultra" in capturado.err
    assert chamadas(ambiente) == []


def test_ausente_nao_bloqueia_o_outro_no_lote(ambiente, monkeypatch, capsys):
    import ultra_core.orquestrador.programas as programas

    resolver_real = programas.resolver_detalhado
    monkeypatch.setattr(
        programas,
        "resolver_detalhado",
        lambda programa, config: None if programa == "qobuz" else resolver_real(programa, config),
    )
    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: "macos")
    monkeypatch.setattr(programas, "_em_venv", lambda: False)
    codigo = main(["dl", "https://qobuz.com/album/a", "https://tidal.com/album/1"])
    assert codigo == 1
    assert [c[0] for c in chamadas(ambiente)] == ["tdl"]
    erro = capsys.readouterr().err
    assert "python3 -m pip install -U qobuz-dl-ultra" in erro


def test_update_offline_degrada(ambiente, monkeypatch, capsys):
    import ultra_core.orquestrador.cli as cli

    def sem_rede(pacote):
        raise OSError("sem rede")

    monkeypatch.setattr(cli, "_versao_pypi", sem_rede)
    assert main(["update", "--check"]) == 0
    assert "não consegui verificar" in capsys.readouterr().out


def test_fila_guarda_em_do_isrc_e_simular_nao_executa(ambiente, capsys):
    assert main(["fila", "adicionar", "BRXXX2600001", "--em", "tidal"]) == 0
    assert main(["fila", "listar"]) == 0
    assert "tidal:" in capsys.readouterr().out
    assert main(["fila", "rodar", "--simular"]) == 0
    assert chamadas(ambiente) == []
    assert main(["fila", "rodar"]) == 0
    assert chamadas(ambiente) == [["tdl", "dl", "BRXXX2600001"]]


def test_fila_concluir_preserva_adicao_concorrente(ambiente):
    from ultra_core.orquestrador import fila as fila_mod

    fila_mod.adicionar(["https://qobuz.com/album/a"], [])
    itens = fila_mod.ler()
    # Outra sessão adiciona durante o download:
    fila_mod.adicionar(["https://tidal.com/album/1"], [])
    fila_mod.concluir(itens)
    restantes = fila_mod.ler()
    assert [i["referencia"] for i in restantes] == ["https://tidal.com/album/1"]


def test_ctrl_c_para_o_lote_e_ausente_nao_bloqueia(ambiente, monkeypatch):
    import ultra_core.orquestrador.cli as cli
    from ultra_core.orquestrador import programas

    codigos = iter([130, 0])

    def ctrl_c(*_a, **_k):
        # Sinal chegou no próprio udl: executar() marca o cancelamento.
        programas._CANCELADO_POR_SINAL = True
        return next(codigos)

    monkeypatch.setattr(cli, "_rodar", ctrl_c)
    assert main(["dl", "https://qobuz.com/album/a", "https://tidal.com/album/1"]) == 130
    # Filho morto sozinho por SIGTERM entrega 143 sem marca de
    # cancelamento: é falha dele, o lote segue para o próximo.
    codigos = iter([143, 0])

    def filho_morto(*_a, **_k):
        programas._CANCELADO_POR_SINAL = False
        return next(codigos)

    monkeypatch.setattr(cli, "_rodar", filho_morto)
    assert main(["dl", "https://qobuz.com/album/a", "https://tidal.com/album/1"]) == 143

    def ausente_qobuz(config, programa, args, *, simular=False):
        if programa == "qobuz":
            from ultra_core.orquestrador.exceptions import ProgramaAusente

            raise ProgramaAusente("sem qobuz")
        return 0

    monkeypatch.setattr(cli, "_rodar", ausente_qobuz)
    assert main(["dl", "https://qobuz.com/album/a", "https://tidal.com/album/1"]) == 1


def test_linux_em_venv_instala_no_mesmo_ambiente():
    from ultra_core.orquestrador.programas import aviso_ausente, comandos_instalacao

    comandos = comandos_instalacao("tidal", "linux", em_venv=True, interpretador="/home/x/.venv/bin/python")
    assert comandos == ["/home/x/.venv/bin/python -m pip install -U tidal-dl-ultra"]
    aviso = aviso_ausente("tidal", "linux", em_venv=True, interpretador="/home/x/.venv/bin/python")
    assert "--user" not in aviso and "pipx" not in aviso
    fora = comandos_instalacao("tidal", "linux", em_venv=False)
    assert fora == ["python3 -m pip install --user -U tidal-dl-ultra"]


def test_executavel_configurado_antigo_nao_manda_reinstalar(ambiente, capsys):
    gravar("executavel_tidal", "/antigo/bin/tdl")
    assert main(["rotear", "https://tidal.com/album/1"]) == 0
    saida = capsys.readouterr().out
    assert "executável configurado não encontrado" in saida
    assert "/antigo/bin/tdl" in saida
    assert main(["doctor"]) == 0
    saida = capsys.readouterr().out
    assert "/antigo/bin/tdl" in saida and "Corrija o caminho" in saida


def test_aspa_sem_par_na_fila_nao_quebra_nem_duplica(ambiente, capsys):
    gravar("executavel_tidal", "/home/ana/Joana's Music/tdl")
    assert main(["fila", "adicionar", "https://tidal.com/album/1"]) == 0
    capturado = capsys.readouterr()
    assert "executável configurado" in capturado.err
    assert main(["fila", "listar"]) == 0
    saida = capsys.readouterr().out
    assert saida.count("[ TIDAL · ÁLBUM ] 1") == 1  # um item só, rótulo sem link cru


def test_windows_em_venv_comando_por_shell():
    from ultra_core.orquestrador.programas import comandos_instalacao

    comandos = comandos_instalacao(
        "tidal",
        "windows",
        em_venv=True,
        interpretador="C:\\Users\\Ana Silva\\projeto\\.venv\\Scripts\\python.exe",
    )
    assert comandos == [
        'CMD: "C:\\Users\\Ana Silva\\projeto\\.venv\\Scripts\\python.exe" -m pip install -U tidal-dl-ultra',
        'PowerShell: & "C:\\Users\\Ana Silva\\projeto\\.venv\\Scripts\\python.exe"'
        " -m pip install -U tidal-dl-ultra",
    ]


def test_correcao_mira_origem_do_caminho(ambiente, monkeypatch, capsys):
    gravar("executavel_tidal", "/antigo/bin/tdl", perfil="casa")
    assert main(["--perfil", "casa", "rotear", "https://tidal.com/album/1"]) == 0
    saida = capsys.readouterr().out
    assert 'udl config set --perfil casa executavel_tidal ""' in saida

    monkeypatch.setenv("ULTRA_DL_QOBUZ_CMD", "/antigo/bin/qdl")
    assert main(["rotear", "https://qobuz.com/album/a"]) == 0
    saida = capsys.readouterr().out
    assert "ULTRA_DL_QOBUZ_CMD" in saida
    assert "config set executavel_qobuz" not in saida.split("Corrija ou remova")[1].split("\n")[0]


def test_comando_longo_sai_sem_quebra_no_rotear(ambiente, monkeypatch, capsys):
    import ultra_core.orquestrador.programas as programas

    monkeypatch.setattr(programas, "resolver_detalhado", lambda programa, config: None)
    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: "linux")
    monkeypatch.setattr(programas, "_em_venv", lambda: True)
    longo = "/home/ana/projetos/musica/ambiente-virtual-longo/.venv/bin/python"
    monkeypatch.setattr(programas.sys, "executable", longo)
    assert main(["rotear", "https://tidal.com/album/1"]) == 0
    saida = capsys.readouterr().out
    assert f"  {longo} -m pip install -U tidal-dl-ultra" in saida.splitlines()


def test_perfil_com_espacos_no_comando_de_limpeza(ambiente, capsys):
    gravar("executavel_tidal", "/antigo/bin/tdl", perfil="sala de música")
    assert main(["--perfil", "sala de música", "rotear", "https://tidal.com/album/1"]) == 0
    saida = capsys.readouterr().out
    assert (
        "udl config set --perfil 'sala de música' executavel_tidal \"\"" in saida
        or 'udl config set --perfil "sala de música" executavel_tidal ""' in saida
    )


def test_python_m_ultra_core_igual_ao_udl(ambiente):
    rotear = subprocess.run(
        [sys.executable, "-m", "ultra_core", "rotear", "https://tidal.com/album/1"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert rotear.returncode == 0
    assert "tidal" in rotear.stdout.lower()

    versao = subprocess.run(
        [sys.executable, "-m", "ultra_core", "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert versao.returncode == 0
    assert versao.stdout.startswith("udl (ultra-core ")

    erro = subprocess.run(
        [sys.executable, "-m", "ultra_core", "--perfil"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert erro.returncode == 2


def test_main_do_pacote_propaga_codigo_de_saida(monkeypatch):
    import runpy

    import ultra_core.orquestrador.cli as cli

    monkeypatch.setattr(cli, "main", lambda argv=None: 7)
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_module("ultra_core", run_name="__main__")
    assert excinfo.value.code == 7


# --- compatibilidade e programa quebrado ------------------------------


def test_optional_reexportado_para_shims():
    # Shims do qobuz/tidal importam Optional destes módulos; remover
    # a reexportação quebra os dois programas (foto do a-Shell).
    from ultra_core.apple.capa import Optional as optional_capa
    from ultra_core.apple.links import Optional as optional_links
    from ultra_core.auxiliares.report_viewer import Optional as optional_report

    assert optional_capa is optional_links is optional_report


def test_falha_importacao_so_mostra_linha_do_erro(monkeypatch):
    from ultra_core.orquestrador import programas

    programas._IMPORT_OK.clear()
    monkeypatch.setattr(programas.importlib.util, "find_spec", lambda nome: object())

    class Processo:
        # A sonda espera em laço (heartbeat do Atalho): Popen+communicate.
        returncode = 1

        def communicate(self, timeout=None):
            return (
                "",
                "Traceback (most recent call last):\n"
                '  File "x", line 1, in <module>\n'
                "ImportError: cannot import name 'Optional' from 'ultra_core.apple.links'\n",
            )

    monkeypatch.setattr(programas.subprocess, "Popen", lambda *a, **k: Processo())
    detalhe = programas.falha_importacao("tidal")
    assert detalhe.startswith("ImportError: cannot import name 'Optional'")
    assert "Traceback" not in detalhe


def test_programa_quebrado_nao_bloqueia_o_outro(ambiente, monkeypatch, capsys):
    from ultra_core.orquestrador import programas

    monkeypatch.setattr(
        programas,
        "falha_importacao",
        lambda programa, comando=None, ambiente=None: (
            "ImportError: cannot import name 'Optional'" if programa == "tidal" else ""
        ),
    )
    codigo = main(["dl", "https://tidal.com/album/1", "https://qobuz.com/album/a"])
    assert codigo == 1
    assert chamadas(ambiente) == [["qdl", "dl", "https://qobuz.com/album/a"]]
    erro = capsys.readouterr().err
    assert "tidal-dl-ultra está instalado, mas falhou ao importar" in erro
    assert "tidal-dl-ultra ultra-core" in erro
    assert "Traceback" not in erro


def _script(caminho, corpo):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    nome = caminho.name
    if nome.lower().endswith(".bat"):
        nome = nome[:-4]
    return _programa_falso(caminho.parent, nome, corpo)


def test_reparo_mira_python_do_venv_nao_ativado(tmp_path, monkeypatch):
    # Regressão (devin-ai PR #27): o irmão mora num venv não ativado e o
    # udl roda fora dele; o reparo tem de atualizar o Python daquele
    # venv, nunca o do orquestrador (senão "conserta" o ambiente errado
    # e o programa continua quebrado).
    from ultra_core.orquestrador import programas
    from ultra_core.orquestrador.exceptions import ProgramaQuebrado

    venv = tmp_path / ".venv"
    pasta_bin = "Scripts" if sys.platform == "win32" else "bin"
    (venv / pasta_bin).mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
    python_venv = venv / pasta_bin / ("python.exe" if sys.platform == "win32" else "python")
    python_venv.write_text("", encoding="utf-8")
    tdl = _script(
        venv / pasta_bin / "tdl",
        "import sys\nprint(\"ImportError: cannot import name 'Optional'\", file=sys.stderr)\nsys.exit(1)\n",
    )
    programas._IMPORT_OK.clear()
    monkeypatch.setattr(programas, "_em_venv", lambda: False)
    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: "linux")
    with pytest.raises(ProgramaQuebrado) as excinfo:
        programas.executar([str(tdl), "dl"], "tidal", base=[str(tdl)])
    aviso = str(excinfo.value)
    assert f"{python_venv} -m pip install -U tidal-dl-ultra ultra-core" in aviso
    assert "--user" not in aviso
    # Lançador relativo ao venv: o reparo sai com o caminho absoluto do
    # Python dele, copiável de qualquer pasta.
    monkeypatch.chdir(tmp_path)
    aviso_relativo = programas._aviso_quebrado("tidal", "ImportError: x", [f".venv/{pasta_bin}/{tdl.name}"])
    assert f"{python_venv} -m pip install -U tidal-dl-ultra ultra-core" in aviso_relativo
    # Forma ``python -m modulo``: manda no interpretador nomeado, mesmo
    # sendo outro ambiente que o do orquestrador.
    python_modulo = tmp_path / "ambiente" / pasta_bin / python_venv.name
    aviso_modulo = programas._aviso_quebrado(
        "tidal", "ImportError: x", [str(python_modulo), "-m", "tidal_dl"]
    )
    assert f"{python_modulo} -m pip install -U tidal-dl-ultra ultra-core" in aviso_modulo
    if sys.platform == "win32":
        return  # shebang não existe no Windows; o sinal é o Scripts/
    # Cópia/link fora do bin: o shebang aponta o Python do venv.
    copia = tmp_path / "tdl-copia"
    copia.write_text(f"#!{python_venv}\n", encoding="utf-8")
    copia.chmod(copia.stat().st_mode | stat.S_IEXEC)
    aviso_shebang = programas._aviso_quebrado("tidal", "ImportError: x", [str(copia)])
    assert f"{python_venv} -m pip install -U tidal-dl-ultra ultra-core" in aviso_shebang


@pytest.mark.parametrize(
    ("dispositivo", "editavel"),
    [
        ("windows", "py -m pip install -e . --no-deps"),
        ("macos", "python3 -m pip install -e . --no-deps"),
        ("linux", "python3 -m pip install -e . --no-deps"),
        ("outro", "python -m pip install -e . --no-deps"),
        # a-Shell/Termux têm pip próprio: pelado é o comando do aparelho.
        ("ios", "pip install -e . --no-deps"),
        ("termux", "pip install -e . --no-deps"),
    ],
)
def test_aviso_quebrado_editavel_com_interpretador(monkeypatch, dispositivo, editavel):
    # Sem saber o Python do irmão, a dica editável espelha o comando de
    # instalação do dispositivo: pip pelado fora do a-Shell/Termux pode
    # ser de outro Python e repararia o ambiente errado.
    from ultra_core.orquestrador import programas

    monkeypatch.setattr(programas, "_python_do_comando", lambda comando: "")
    monkeypatch.setattr(programas, "_em_venv", lambda: False)
    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: dispositivo)
    aviso = programas._aviso_quebrado("tidal", "ImportError: x", ["tdl"])
    assert f"git pull nos dois clones e {editavel} em cada um." in aviso


def test_aviso_quebrado_editavel_em_venv_usa_interpretador_atual(monkeypatch):
    from ultra_core.orquestrador import programas

    monkeypatch.setattr(programas, "_python_do_comando", lambda comando: "")
    monkeypatch.setattr(programas, "_em_venv", lambda: True)
    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: "linux")
    aviso = programas._aviso_quebrado("tidal", "ImportError: x", ["tdl"])
    # shlex.quote: no Windows o caminho com \ sai entre aspas simples.
    import shlex

    assert f"{shlex.quote(sys.executable)} -m pip install -e . --no-deps em cada um." in aviso


def test_aviso_quebrado_editavel_windows_venv_com_espacos(monkeypatch):
    # Caminho citado no PowerShell exige o operador de chamada &; a
    # dica editável traz a forma de cada shell (devin-ai PR #36).
    from ultra_core.orquestrador import programas

    interpretador = r"C:\Users\Ana Silva\projeto\.venv\Scripts\python.exe"
    monkeypatch.setattr(programas, "_python_do_comando", lambda comando: "")
    monkeypatch.setattr(programas, "_em_venv", lambda: True)
    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: "windows")
    monkeypatch.setattr(programas.sys, "executable", interpretador)
    aviso = programas._aviso_quebrado("tidal", "ImportError: x", ["tdl"])
    assert f'CMD: "{interpretador}" -m pip install -e . --no-deps' in aviso
    assert f'PowerShell: & "{interpretador}" -m pip install -e . --no-deps' in aviso


def test_find_spec_que_levanta_vira_nao_instalado(tmp_path, monkeypatch):
    # Módulo com __spec__ None em sys.modules faz find_spec levantar
    # ValueError: resolver/falha_importacao tratam como ausente, sem
    # traceback; o cliente HTTP só desliga o HTTP/2.
    from ultra_core.orquestrador import programas
    from ultra_core.orquestrador.config import Config

    def levanta(nome):
        raise ValueError(f"{nome}.__spec__ is None")

    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(programas.importlib.util, "find_spec", levanta)
    assert programas.resolver("tidal", Config(valores={})) is None
    assert programas.falha_importacao("tidal") == ""

    import importlib.util

    from ultra_core.http_cliente import make_async_client

    monkeypatch.setattr(importlib.util, "find_spec", levanta)
    cliente = make_async_client(trust_env=False)
    assert cliente is not None
    import asyncio

    asyncio.run(cliente.aclose())


@pytest.mark.skipif(sys.platform == "win32", reason="sinal POSIX vira -N no wait")
def test_codigo_saida_filho_morto_por_sinal_nao_e_negativo():
    # wait POSIX devolve -sinal; o orquestrador entrega 128+sinal,
    # nunca negativo (SystemExit(-15) viraria 241 no shell).
    from ultra_core.orquestrador import programas

    mata = "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
    assert programas.executar([sys.executable, "-c", mata]) == 143
    # Sinal só no filho não é cancelamento do orquestrador.
    assert programas.cancelado_por_sinal() is False
    codigo, _saida, _erro = programas.executar_capturado([sys.executable, "-c", mata])
    assert codigo == 143


def test_sonda_lancador_relativo_dependente_da_pasta(tmp_path, monkeypatch):
    # Regressão (devin-ai PR #27): lançador relativo funcional que só
    # funciona na pasta atual (lê arquivo dela) não pode ser barrado
    # pela sonda isolada em pasta temporária; quebrado de verdade na
    # pasta atual continua barrado, com o erro real.
    from ultra_core.orquestrador import programas

    (tmp_path / "marcador.txt").write_text("ok\n", encoding="utf-8")
    contador = tmp_path / "sondas.txt"
    lancador = _script(
        tmp_path / "lancador",
        "import os, sys\n"
        f"open({str(contador)!r}, 'a', encoding='utf-8').write('sonda\\n')\n"
        "if not os.path.exists('marcador.txt'):\n"
        "    print('ModuleNotFoundError: marcador da pasta atual', file=sys.stderr)\n"
        "    sys.exit(1)\n"
        "print('tdl 1.0')\n",
    )
    quebrado = _script(
        tmp_path / "quebrado",
        "import sys\nprint(\"ImportError: cannot import name 'Optional'\", file=sys.stderr)\nsys.exit(1)\n",
    )
    programas._IMPORT_OK.clear()
    monkeypatch.chdir(tmp_path)
    assert programas.falha_importacao("tidal", [f"./{lancador.name}"]) == ""
    # Sonda isolada + confirmação na pasta atual; a confirmação fica
    # em cache, então repetir não sonda de novo.
    assert programas.falha_importacao("tidal", [f"./{lancador.name}"]) == ""
    assert len(contador.read_text(encoding="utf-8").splitlines()) == 2
    detalhe = programas.falha_importacao("tidal", [f"./{quebrado.name}"])
    assert detalhe.startswith("ImportError: cannot import name 'Optional'")
    # ``python3 -m modulo`` com o módulo só no clone da pasta atual:
    # a sonda isolada não o acha, a confirmação na pasta acha.
    pacote = tmp_path / "tidal_dl"
    pacote.mkdir()
    (pacote / "__init__.py").write_text("", encoding="utf-8")
    (pacote / "__main__.py").write_text("print('tdl 1.0')\n", encoding="utf-8")
    assert programas.falha_importacao("tidal", [os.path.basename(sys.executable), "-m", "tidal_dl"]) == ""


def test_sonda_cache_por_caminho_e_mtime_sem_perder_dessincronia(tmp_path, monkeypatch):
    # Cache da sonda por caminho canônico + mtime: grafias do mesmo
    # lançador reaproveitam (e o doctor não roda --version duas vezes),
    # mas arquivo trocado/atualizado (mtime novo) sonda de novo -- a
    # proteção contra dessincronia não some com o cache.
    from ultra_core.orquestrador import programas

    contador = tmp_path / "sondas.txt"
    sonda = _script(
        tmp_path / "sonda",
        f"open({str(contador)!r}, 'a', encoding='utf-8').write('sonda\\n')\nprint('tdl 1.0')\n",
    )
    programas._IMPORT_OK.clear()
    monkeypatch.chdir(tmp_path)
    assert programas.falha_importacao("tidal", [str(sonda)]) == ""
    assert programas.falha_importacao("tidal", [f"./{sonda.name}"]) == ""
    assert programas.versao([str(sonda)]) == "tdl 1.0"
    assert len(contador.read_text(encoding="utf-8").splitlines()) == 1
    # Atualização que dessincroniza o irmão: mtime novo revalida.
    _script(
        sonda,
        f"open({str(contador)!r}, 'a', encoding='utf-8').write('sonda\\n')\n"
        "import sys\n"
        "print(\"ImportError: cannot import name 'Optional'\", file=sys.stderr)\n"
        "sys.exit(1)\n",
    )
    stat_sonda = sonda.stat()
    os.utime(sonda, ns=(stat_sonda.st_atime_ns, stat_sonda.st_mtime_ns + 1_000_000_000))
    detalhe = programas.falha_importacao("tidal", [str(sonda)])
    assert detalhe.startswith("ImportError: cannot import name 'Optional'")
    assert len(contador.read_text(encoding="utf-8").splitlines()) == 2


def test_sonda_cache_invalida_quando_ambiente_do_venv_muda(tmp_path):
    # Dessincronia clássica: pip atualiza só o ultra-core dentro do
    # venv e o lançador nem é tocado. O mtime do site-packages entra
    # na chave do cache, então a sonda roda de novo.
    from ultra_core.orquestrador import programas

    contador = tmp_path / "sondas.txt"
    venv = tmp_path / ".venv"
    if sys.platform == "win32":
        site_packages = venv / "Lib" / "site-packages"
        pasta_bin = "Scripts"
    else:
        site_packages = venv / "lib" / "python3.12" / "site-packages"
        pasta_bin = "bin"
    site_packages.mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
    (venv / pasta_bin).mkdir(parents=True, exist_ok=True)
    nome_python = "python.exe" if sys.platform == "win32" else "python"
    (venv / pasta_bin / nome_python).write_text("", encoding="utf-8")
    tdl = _script(
        venv / pasta_bin / "tdl",
        f"open({str(contador)!r}, 'a', encoding='utf-8').write('sonda\\n')\nprint('tdl 1.0')\n",
    )
    programas._IMPORT_OK.clear()
    assert programas.falha_importacao("tidal", [str(tdl)]) == ""
    assert programas.falha_importacao("tidal", [str(tdl)]) == ""
    assert len(contador.read_text(encoding="utf-8").splitlines()) == 1
    stat_site = site_packages.stat()
    os.utime(site_packages, ns=(stat_site.st_atime_ns, stat_site.st_mtime_ns + 1_000_000_000))
    assert programas.falha_importacao("tidal", [str(tdl)]) == ""
    assert len(contador.read_text(encoding="utf-8").splitlines()) == 2


def test_busca_ajuda_repasse_sem_termo(ambiente):
    assert main(["search", "--em", "tidal", "--help"]) == 0
    assert main(["search", "artista", "--em", "qobuz", "--help"]) == 0
    feitas = chamadas(ambiente)
    assert feitas[0][0] == "tdl" and "--help" in feitas[0]
    assert feitas[1][0] == "qdl" and "--help" in feitas[1]


def test_login_com_perfil_global_repassa_perfil_ao_dono(ambiente, capsys):
    # Devin PR #65 rodada 2 (3): `udl --perfil casa login --em tidal`
    # é o comando recomendado/guardado; além do executável de casa,
    # a sessão tem que ser a do perfil casa no programa dono.
    assert main(["config", "set", "--perfil", "casa", "accent_color", "1;2;3"]) == 0
    capsys.readouterr()
    assert main(["--perfil", "casa", "login", "--em", "tidal"]) == 0
    capsys.readouterr()
    feita = chamadas(ambiente)[-1]
    assert feita[0] == "tdl" and feita[1] == "login"
    assert feita[feita.index("--perfil") + 1] == "casa"
    # Perfil explícito do dono vence: não duplica nem sobrescreve.
    assert main(["--perfil", "casa", "login", "--em", "tidal", "--perfil", "viagem"]) == 0
    capsys.readouterr()
    feita = chamadas(ambiente)[-1]
    assert feita.count("--perfil") == 1
    assert feita[feita.index("--perfil") + 1] == "viagem"
    # Sem perfil global, nada muda.
    assert main(["login", "--em", "tidal"]) == 0
    capsys.readouterr()
    assert "--perfil" not in chamadas(ambiente)[-1]


def test_tags_ajuda_sem_destino_abre_home_sem_erro(ambiente, capsys):
    # `udl tags --help` sem --em/programa_padrao era erro 2; pedir
    # ajuda nunca é erro: abre a home (que lista o modo), sem
    # delegar nada. Com destino, a ajuda é do dono e vai fiel.
    for argv in (["tags", "--help"], ["tags", "-h"], ["tags", "--help", "--atalho"]):
        assert main(argv) == 0
        assert "tags" in capsys.readouterr().out
    assert chamadas(ambiente) == []
    assert main(["tags", "--help", "--em", "tidal"]) == 0
    assert chamadas(ambiente)[-1] == ["tdl", "tags", "--help"]
    # Sem ajuda e sem destino continua erro de uso (não chuta dono).
    assert main(["tags", "pasta"]) == 2
    assert len(chamadas(ambiente)) == 1


def test_tags_perfil_global_repassa_ao_dono(ambiente, capsys):
    # O --perfil global escolhia executável/flags do udl, mas o
    # dono rodava no perfil padrão dele: sessão/config erradas.
    assert main(["config", "set", "--perfil", "casa", "programa_padrao", "tidal"]) == 0
    capsys.readouterr()
    assert main(["--perfil", "casa", "tags", "pasta"]) == 0
    assert chamadas(ambiente)[-1] == ["tdl", "tags", "pasta", "--perfil", "casa"]
    # Forma com igual e Deezer (perfil global dele, antes do modo).
    assert main(["--perfil=casa", "tags", "pasta", "--em", "deezer"]) == 0
    assert chamadas(ambiente)[-1] == ["dzdl", "--perfil", "casa", "tags", "pasta"]
    # Explícito digitado vence, sem duplicar.
    assert main(["--perfil", "casa", "tags", "pasta", "--em", "tidal", "--perfil", "viagem"]) == 0
    feita = chamadas(ambiente)[-1]
    assert feita.count("--perfil") == 1 and feita[feita.index("--perfil") + 1] == "viagem"
    # Depois do `--` é posicional do dono: o repassado entra antes.
    assert main(["--perfil", "casa", "tags", "--em", "tidal", "--", "-pasta"]) == 0
    assert chamadas(ambiente)[-1] == ["tdl", "tags", "--perfil", "casa", "--", "-pasta"]
    # Sem nome é erro de uso nas duas formas, sem delegar.
    total = len(chamadas(ambiente))
    assert main(["--perfil"]) == 2
    assert main(["--perfil=", "tags", "pasta"]) == 2
    assert len(chamadas(ambiente)) == total


def test_tags_atalho_recusa_limpa_sem_delegar_nem_perguntar(ambiente, capsys):
    # Tags não baixa e pode perguntar (tags/capas/ambos): no Atalho
    # o canal abria sem banner da partida, as telas se perdiam e a
    # pergunta pendurava. Recusa limpa antes de delegar, com o
    # caminho do terminal; simulação da recusa também recusa.
    for argv in (
        ["tags", "pasta", "--em", "tidal", "--atalho"],
        ["tags", "pasta", "--em", "tidal", "--atalho-json"],
        ["tags", "pasta", "--atalho"],
        ["login", "--em", "tidal", "--atalho"],
    ):
        assert main(argv) == 2, argv
        erro = capsys.readouterr().err
        assert "não roda no Atalho" in erro and "terminal" in erro
    assert chamadas(ambiente) == []
    # Simulação é prévia no terminal: mostra o comando, sem executar.
    assert main(["tags", "pasta", "--em", "tidal", "--atalho", "--simular"]) == 0
    assert "tdl tags pasta --atalho" in capsys.readouterr().out
    assert chamadas(ambiente) == []
    # Compartilhado que baixa continua valendo no Atalho.
    assert main(["sync-playlist", "https://tidal.com/playlist/x", "--atalho"]) == 0
    assert chamadas(ambiente)[-1] == ["tdl", "sync-playlist", "https://tidal.com/playlist/x", "--atalho"]


def test_tags_destino_e_flags_validados(ambiente, capsys):
    # --em sem valor/vazio/inválido e programa_padrao inválido são
    # erro nomeado, sem delegar flag solta nem chutar dono.
    for argv in (
        ["tags", "pasta", "--em"],
        ["tags", "pasta", "--em="],
        ["tags", "pasta", "--em", "invalido"],
        ["tags", "pasta", "--em", "--"],
    ):
        assert main(argv) == 2, argv
        assert "--em" in capsys.readouterr().err
    # Gravado à mão no config (o `config set` já valida): o erro
    # nomeia a chave em vez de virar "sem destino" genérico.
    caminho = ler_config().caminho
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as arquivo:
        arquivo.write("[geral]\nprograma_padrao = spotify\n")
    assert main(["tags", "pasta"]) == 2
    assert "programa_padrao inválido" in capsys.readouterr().err
    # Link não é pasta: recusa nomeada em vez de repassar a URL
    # como posicional do tags (com ou sem --em).
    with open(caminho, "w", encoding="utf-8") as arquivo:
        arquivo.write("[geral]\n")
    for argv in (
        ["tags", "https://tidal.com/album/1"],
        ["tags", "https://tidal.com/album/1", "--em", "tidal"],
    ):
        assert main(argv) == 2, argv
        assert "pasta já baixada" in capsys.readouterr().err
    assert chamadas(ambiente) == []


def test_repasse_tags_atalho_sem_canal_e_dl_com_canal(ambiente, monkeypatch):
    # Direto (`udl tidal tags ... --atalho`): sem canal de
    # progresso (banner nunca abriu p/ modo que não baixa) e
    # repasse fiel p/ o dono recusar/responder. Download direto
    # continua com canal do pai.
    import contextlib

    from ultra_core.orquestrador import cli as cli_mod

    canais = []

    @contextlib.contextmanager
    def arquivo_falso(programa, *, ativo=True):
        canais.append((programa, ativo))
        yield {}

    monkeypatch.setattr(cli_mod.programas, "arquivo_progresso", arquivo_falso)
    assert main(["tidal", "tags", "pasta", "--atalho"]) == 0
    assert chamadas(ambiente)[-1] == ["tdl", "tags", "pasta", "--atalho"]
    assert canais == []
    assert main(["tidal", "dl", "https://tidal.com/album/1", "--atalho"]) == 0
    assert canais == [("tidal", True)]


def test_partida_tags_nao_abre_banner_e_perfil_igual():
    from ultra_core import _partida

    assert not _partida.comando_baixa(["tags", "pasta", "--em", "tidal", "--atalho"])
    assert not _partida.comando_baixa(["tidal", "tags", "pasta", "--atalho"])
    assert not _partida.repasse_baixa(["tags", "pasta", "--atalho"], "tidal")
    assert _partida.repasse_baixa(["dl", "https://tidal.com/album/1", "--atalho"], "tidal")
    assert _partida.comando_baixa(["--perfil=casa", "dl", "https://tidal.com/album/1", "--atalho"])
    assert not _partida.comando_baixa(["--perfil=", "dl", "https://tidal.com/album/1", "--atalho"])


def test_devin119_separador_flags_salvas_e_atalho_salvo(ambiente, capsys):
    # Link após `--` continua definindo o dono da playlist.
    assert main(["sync-playlist", "--", "https://tidal.com/playlist/x"]) == 0
    assert chamadas(ambiente)[-1] == ["tdl", "sync-playlist", "--", "https://tidal.com/playlist/x"]
    # URL de tags após `--` também é recusada, mesmo com --em.
    assert main(["tags", "--em", "tidal", "--", "https://tidal.com/album/1"]) == 2
    assert "pasta já baixada" in capsys.readouterr().err
    # Flags salvas são opções: entram antes do `--`, não posicionais.
    assert main(["config", "set", "--perfil", "casa", "programa_padrao", "tidal"]) == 0
    assert main(["config", "set", "flags_tidal", "--perfil viagem"]) == 0
    capsys.readouterr()
    assert main(["--perfil", "casa", "tags", "--em", "tidal", "--", "-pasta"]) == 0
    assert chamadas(ambiente)[-1] == ["tdl", "tags", "--perfil", "viagem", "--", "-pasta"]
    # --atalho salvo nas flags não contorna a recusa de tags.
    assert main(["config", "set", "flags_tidal", "--atalho"]) == 0
    capsys.readouterr()
    total = len(chamadas(ambiente))
    assert main(["tags", "pasta", "--em", "tidal"]) == 2
    assert "não roda no Atalho" in capsys.readouterr().err
    assert len(chamadas(ambiente)) == total
    # Com --atalho salvo, simular continua mostrando a prévia.
    assert main(["tags", "--em", "tidal", "--simular", "pasta"]) == 0
    assert "tdl tags pasta --atalho" in capsys.readouterr().out
    assert len(chamadas(ambiente)) == total
