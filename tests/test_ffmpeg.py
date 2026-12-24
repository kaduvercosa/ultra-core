"""API compartilhada de FFmpeg: descoberta, sonda/cache, wasm, log.

Offline: executáveis são arquivos falsos em tmp_path e a sonda usa
executor injetado; simulação Windows roda no Linux via
``windows=True`` (mesma convenção de ultra_core.plataforma). Um smoke
com o ffmpeg real só roda quando ele existe na máquina do teste.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from types import SimpleNamespace

import pytest

from ultra_core.configuracao import ler_config, ler_valores
from ultra_core.ffmpeg import (
    ENV_FFMPEG_LOCATION,
    argv_ffmpeg,
    descobrir_ffmpeg,
    erro_deterministico_ffmpeg,
    limpar_cache_sonda,
    resumir_log_ffmpeg,
    sondar_ffmpeg,
)

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _cache_limpo():
    limpar_cache_sonda()
    yield
    limpar_cache_sonda()


def executavel(pasta, nome="ffmpeg"):
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / nome
    caminho.write_text("#!/bin/sh\n", encoding="utf-8")
    caminho.chmod(caminho.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return caminho


def env_limpo(tmp_path, **extra):
    env = {"PATH": "", "HOME": str(tmp_path)}
    env.update(extra)
    return env


# ---------------------------------------------------------------------------
# Descoberta: explícito, ambiente, APPDIR, PATH seguro
# ---------------------------------------------------------------------------


def test_explicito_pasta_e_arquivo_com_expansao(tmp_path):
    binario = executavel(tmp_path / "ferramentas")
    executavel(tmp_path / "ferramentas", "ffprobe")
    env = env_limpo(tmp_path, MINHA_PASTA=str(tmp_path / "ferramentas"))

    por_pasta = descobrir_ffmpeg("$MINHA_PASTA", env=env, windows=False, casa=str(tmp_path))
    assert por_pasta.ffmpeg == str(binario)
    assert por_pasta.ffprobe == str(tmp_path / "ferramentas" / "ffprobe")
    assert por_pasta.origem == "explicito"
    assert por_pasta.motivo == ""

    por_arquivo = descobrir_ffmpeg("~/ferramentas/ffmpeg", env=env, windows=False, casa=str(tmp_path))
    assert por_arquivo.ffmpeg == str(binario)

    por_percent = descobrir_ffmpeg("%MINHA_PASTA%/ffmpeg", env=env, windows=False, casa=str(tmp_path))
    assert por_percent.ffmpeg == str(binario)


def test_explicito_invalido_nao_cai_para_o_path(tmp_path):
    executavel(tmp_path / "no-path")
    env = env_limpo(tmp_path, PATH=str(tmp_path / "no-path"))

    resultado = descobrir_ffmpeg(str(tmp_path / "nao-existe"), env=env, windows=False, casa=str(tmp_path))
    assert resultado.ffmpeg is None
    assert "não existe" in resultado.motivo

    pasta_vazia = tmp_path / "vazia"
    pasta_vazia.mkdir()
    resultado = descobrir_ffmpeg(str(pasta_vazia), env=env, windows=False, casa=str(tmp_path))
    assert resultado.ffmpeg is None
    assert "não há ffmpeg executável" in resultado.motivo


def test_ambiente_e_appdir_antes_do_path(tmp_path):
    do_ambiente = executavel(tmp_path / "ambiente")
    executavel(tmp_path / "app" / "bin")
    executavel(tmp_path / "no-path")
    env = env_limpo(
        tmp_path,
        PATH=str(tmp_path / "no-path"),
        APPDIR=str(tmp_path / "app"),
        **{ENV_FFMPEG_LOCATION: str(tmp_path / "ambiente")},
    )
    resultado = descobrir_ffmpeg(env=env, windows=False, casa=str(tmp_path))
    assert resultado.ffmpeg == str(do_ambiente)
    assert resultado.origem == "ambiente"

    del env[ENV_FFMPEG_LOCATION]
    resultado = descobrir_ffmpeg(env=env, windows=False, casa=str(tmp_path))
    assert resultado.ffmpeg == str(tmp_path / "app" / "bin" / "ffmpeg")
    assert resultado.origem == "appdir"

    env[ENV_FFMPEG_LOCATION] = str(tmp_path / "sumiu")
    resultado = descobrir_ffmpeg(env=env, windows=False, casa=str(tmp_path))
    assert resultado.ffmpeg is None
    assert ENV_FFMPEG_LOCATION in resultado.motivo


def test_path_seguro_sem_cwd_implicito(tmp_path, monkeypatch):
    executavel(tmp_path)  # ffmpeg plantado na pasta atual
    monkeypatch.chdir(tmp_path)
    sep = os.pathsep
    for path in ("", ".", f".{sep}/pasta-que-nao-existe", f"{sep}/pasta-que-nao-existe"):
        env = env_limpo(tmp_path, PATH=path)
        resultado = descobrir_ffmpeg(env=env, windows=False, casa=str(tmp_path))
        assert resultado.ffmpeg is None, path
        assert "não encontrado" in resultado.motivo

    executavel(tmp_path / "bin")
    env = env_limpo(tmp_path, PATH=f".{os.pathsep}{tmp_path / 'bin'}")
    resultado = descobrir_ffmpeg(env=env, windows=False, casa=str(tmp_path))
    assert resultado.ffmpeg == str(tmp_path / "bin" / "ffmpeg")
    assert resultado.origem == "path"
    assert any("ffprobe não encontrado" in aviso for aviso in resultado.avisos)


def test_ffprobe_no_path_quando_nao_esta_ao_lado(tmp_path):
    executavel(tmp_path / "so-ffmpeg")
    executavel(tmp_path / "so-probe", "ffprobe")
    env = env_limpo(tmp_path, PATH=str(tmp_path / "so-probe"))
    resultado = descobrir_ffmpeg(str(tmp_path / "so-ffmpeg"), env=env, windows=False, casa=str(tmp_path))
    assert resultado.ffprobe == str(tmp_path / "so-probe" / "ffprobe")
    assert resultado.avisos == ()


def test_arquivo_sem_permissao_de_execucao_motivo_claro(tmp_path):
    if os.name == "nt":
        pytest.skip("permissão de execução é conceito POSIX")
    caminho = tmp_path / "ffmpeg"
    caminho.write_text("x", encoding="utf-8")
    caminho.chmod(0o644)
    resultado = descobrir_ffmpeg(str(caminho), env=env_limpo(tmp_path), windows=False, casa=str(tmp_path))
    assert resultado.ffmpeg is None
    assert "permissão de execução" in resultado.motivo


# ---------------------------------------------------------------------------
# Windows: PATHEXT, batch, cwd implícito
# ---------------------------------------------------------------------------


def test_windows_pathext_e_batch(tmp_path):
    pasta = tmp_path / "bin"
    executavel(pasta, "ffmpeg.bat")
    executavel(pasta, "ffmpeg.exe")
    env = env_limpo(tmp_path, PATH=str(pasta), PATHEXT=".BAT;.EXE;.CMD")
    resultado = descobrir_ffmpeg(env=env, windows=True, casa=str(tmp_path))
    # PATHEXT manda na ordem: .BAT antes de .EXE.
    assert resultado.ffmpeg == str(pasta / "ffmpeg.bat")

    env["PATHEXT"] = ".EXE;.BAT"
    resultado = descobrir_ffmpeg(env=env, windows=True, casa=str(tmp_path))
    assert resultado.ffmpeg == str(pasta / "ffmpeg.exe")

    # Explícito sem extensão casa via PATHEXT; .txt é recusado.
    resultado = descobrir_ffmpeg(str(pasta / "ffmpeg"), env=env, windows=True, casa=str(tmp_path))
    assert resultado.ffmpeg == str(pasta / "ffmpeg.exe")
    (pasta / "ffmpeg.txt").write_text("x", encoding="utf-8")
    resultado = descobrir_ffmpeg(str(pasta / "ffmpeg.txt"), env=env, windows=True, casa=str(tmp_path))
    assert resultado.ffmpeg is None
    assert "PATHEXT" in resultado.motivo


def test_windows_sem_cwd_implicito(tmp_path, monkeypatch):
    executavel(tmp_path, "ffmpeg.exe")
    monkeypatch.chdir(tmp_path)
    for path in ("", ".", ".;C:\\pasta-que-nao-existe"):
        env = env_limpo(tmp_path, PATH=path, PATHEXT=".EXE;.BAT;.CMD")
        resultado = descobrir_ffmpeg(env=env, windows=True, casa=str(tmp_path))
        assert resultado.ffmpeg is None, path


def test_argv_batch_via_cmd_e_exe_em_lista():
    comando = argv_ffmpeg(
        r"C:\Program Files\ffmpeg.bat", ["-version"], windows=True, env={"COMSPEC": "cmd.exe"}
    )
    assert comando == 'cmd.exe /d /s /c ""C:\\Program Files\\ffmpeg.bat" -version"'
    assert argv_ffmpeg(r"C:\bin\ffmpeg.exe", ["-version"], windows=True) == [
        r"C:\bin\ffmpeg.exe",
        "-version",
    ]
    assert argv_ffmpeg("/usr/bin/ffmpeg", ["-version"], windows=False) == [
        "/usr/bin/ffmpeg",
        "-version",
    ]


# ---------------------------------------------------------------------------
# wasm do a-Shell
# ---------------------------------------------------------------------------


def _wasm(tmp_path):
    return executavel(tmp_path / "Documents" / "bin", "ffmpeg.wasm")


def test_wasm_com_nativo_avisa_prioridade(tmp_path):
    wasm = _wasm(tmp_path)
    nativo = executavel(tmp_path / "bin")
    env = env_limpo(tmp_path, PATH=str(tmp_path / "bin"))
    resultado = descobrir_ffmpeg(env=env, windows=False, casa=str(tmp_path))
    assert resultado.ffmpeg == str(nativo)
    assert resultado.wasm == str(wasm)
    assert any("prioridade no shell" in aviso and str(nativo) in aviso for aviso in resultado.avisos)


def test_so_wasm_motivo_claro(tmp_path):
    wasm = _wasm(tmp_path)
    resultado = descobrir_ffmpeg(env=env_limpo(tmp_path), windows=False, casa=str(tmp_path))
    assert resultado.ffmpeg is None
    assert resultado.wasm == str(wasm)
    assert "invisível para o Python" in resultado.motivo

    # Explícito apontando para o .wasm (arquivo ou pasta só com ele).
    resultado = descobrir_ffmpeg(str(wasm), env=env_limpo(tmp_path), windows=False, casa=str(tmp_path))
    assert resultado.ffmpeg is None
    assert "WebAssembly" in resultado.motivo
    resultado = descobrir_ffmpeg(str(wasm.parent), env=env_limpo(tmp_path), windows=False, casa=str(tmp_path))
    assert resultado.ffmpeg is None
    assert "WebAssembly" in resultado.motivo


# ---------------------------------------------------------------------------
# Sonda: parse, cache, falhas
# ---------------------------------------------------------------------------

_VERSAO = "ffmpeg version 6.1.1-3ubuntu5 Copyright (c) 2000-2024 the FFmpeg developers\n"
_ENCODERS = """Encoders:
 V..... = Video
 A..... = Audio
 ------
 V....D libx264              libx264 H.264 (codec h264)
 A....D flac                 FLAC (codec flac)
 A....D libmp3lame           libmp3lame MP3 (codec mp3)
"""
_FILTROS = """Filters:
  T. = Timeline support
  .. ebur128           A->N       EBU R128 scanner.
  .. loudnorm          A->A       EBU R128 loudness normalization
"""


def _executor_fake(chamadas, *, falhar=()):
    def executar(comando, timeout):
        chamadas.append((comando, timeout))
        assert timeout > 0
        texto = " ".join(comando) if isinstance(comando, list) else comando
        for trecho in falhar:
            if trecho in texto:
                return SimpleNamespace(returncode=1, stdout="", stderr=f"erro em {trecho}")
        if "-encoders" in texto:
            saida = _ENCODERS
        elif "-filters" in texto:
            saida = _FILTROS
        elif "ffprobe" in texto:
            saida = "ffprobe version n7.1 Copyright\n"
        else:
            saida = _VERSAO
        return SimpleNamespace(returncode=0, stdout=saida, stderr="")

    return executar


def test_sonda_parseia_versao_encoders_filtros_e_cacheia(tmp_path):
    executavel(tmp_path / "bin")
    executavel(tmp_path / "bin", "ffprobe")
    env = env_limpo(tmp_path, PATH=str(tmp_path / "bin"))
    chamadas = []
    executor = _executor_fake(chamadas)

    sonda = sondar_ffmpeg(env=env, windows=False, casa=str(tmp_path), executor=executor)
    assert sonda.motivo == ""
    assert sonda.versao == "6.1.1-3ubuntu5"
    assert sonda.versao_tupla == (6, 1, 1)
    assert sonda.versao_ffprobe == "n7.1"
    assert sonda.tem_filtro("ebur128")
    assert sonda.tem_encoder("flac")
    assert sonda.tem_encoder("libmp3lame")
    assert not sonda.tem_encoder("libopus")
    total = len(chamadas)
    assert total == 4  # version + encoders + filters + ffprobe version

    de_novo = sondar_ffmpeg(env=env, windows=False, casa=str(tmp_path), executor=executor)
    assert de_novo is sonda
    assert len(chamadas) == total  # cache: nenhum comando novo

    # Arquivo trocado (tamanho muda) invalida a chave do cache.
    with open(tmp_path / "bin" / "ffmpeg", "a", encoding="utf-8") as arquivo:
        arquivo.write("# outra build\n")
    sondar_ffmpeg(env=env, windows=False, casa=str(tmp_path), executor=executor)
    assert len(chamadas) > total


def test_sonda_falhas_viram_motivo_e_aviso(tmp_path):
    executavel(tmp_path / "bin")
    env = env_limpo(tmp_path, PATH=str(tmp_path / "bin"))

    chamadas = []
    sonda = sondar_ffmpeg(
        env=env, windows=False, casa=str(tmp_path), executor=_executor_fake(chamadas, falhar=("-version",))
    )
    assert "código 1" in sonda.motivo
    assert len(chamadas) == 1  # sem versão, não sonda o resto

    limpar_cache_sonda()
    sonda = sondar_ffmpeg(
        env=env,
        windows=False,
        casa=str(tmp_path),
        executor=_executor_fake([], falhar=("-encoders",)),
    )
    assert sonda.motivo == ""
    assert sonda.encoders == frozenset()
    assert sonda.tem_filtro("ebur128")
    assert any("-encoders" in aviso for aviso in sonda.avisos)

    def timeout_executor(comando, timeout):
        raise subprocess.TimeoutExpired("ffmpeg", timeout)

    limpar_cache_sonda()
    sonda = sondar_ffmpeg(env=env, windows=False, casa=str(tmp_path), executor=timeout_executor, timeout=3)
    assert "excedeu o limite de 3 s" in sonda.motivo

    sonda = sondar_ffmpeg(env=env_limpo(tmp_path), windows=False, casa=str(tmp_path))
    assert sonda.caminho is None
    assert "não encontrado" in sonda.motivo


def test_sonda_versao_git_sem_tupla(tmp_path):
    executavel(tmp_path / "bin")
    env = env_limpo(tmp_path, PATH=str(tmp_path / "bin"))

    def executor(comando, timeout):
        return SimpleNamespace(
            returncode=0, stdout="ffmpeg version git-2024-01-01-abc Copyright\n", stderr=""
        )

    sonda = sondar_ffmpeg(env=env, windows=False, casa=str(tmp_path), executor=executor)
    assert sonda.versao == "git-2024-01-01-abc"
    assert sonda.versao_tupla == ()


def test_sonda_ffmpeg_real_quando_existe(tmp_path):
    real = shutil.which("ffmpeg")
    if not real:
        pytest.skip("ffmpeg real ausente nesta máquina")
    sonda = sondar_ffmpeg(real, env=env_limpo(tmp_path, PATH=os.environ.get("PATH", "")))
    assert sonda.motivo == ""
    assert sonda.versao
    assert sonda.filtros  # build real lista filtros


# ---------------------------------------------------------------------------
# Log com teto e erro determinístico
# ---------------------------------------------------------------------------


def test_resumir_log_teto_de_linhas_e_caracteres():
    saida = "\n".join(f"frame {i}" for i in range(1000))
    resumo = resumir_log_ffmpeg(saida, max_linhas=10, max_caracteres=10_000)
    linhas = resumo.splitlines()
    assert linhas[0] == "… (990 linhas de log omitidas)"
    assert linhas[-1] == "frame 999"
    assert len(linhas) == 11

    resumo = resumir_log_ffmpeg("x" * 5000, max_linhas=10, max_caracteres=100)
    assert len(resumo) <= 130
    assert "log truncado" in resumo
    assert resumir_log_ffmpeg(None) == ""
    assert resumir_log_ffmpeg(b"curto") == "curto"
    assert resumir_log_ffmpeg("a\nb") == "a\nb"


@pytest.mark.parametrize(
    "texto",
    [
        "No such filter: 'ebur128'",
        "Unknown encoder 'libmp3lame'",
        "Option framelog not found.",
        "Error setting option framelog to value quiet.",
        "Decoder (codec flac) not found for input stream",
        "Permission denied",
    ],
)
def test_erro_deterministico(texto):
    assert erro_deterministico_ffmpeg(texto)


@pytest.mark.parametrize(
    "texto",
    ["Invalid data found when processing input", "broken stream", "", None],
)
def test_erro_nao_deterministico(texto):
    assert not erro_deterministico_ffmpeg(texto)


def test_config_ffmpeg_location_padrao_vazio(tmp_path):
    caminho = tmp_path / "config.ini"
    caminho.write_text("[qobuz]\nffmpeg_location = ~/ferramentas\n", encoding="utf-8")
    valores = ler_valores(ler_config(str(caminho)), "qobuz")
    assert valores["ffmpeg_location"] == "~/ferramentas"

    caminho.write_text("[tidal]\n", encoding="utf-8")
    valores = ler_valores(ler_config(str(caminho)), "tidal")
    assert valores["ffmpeg_location"] == ""


def test_sonda_filtros_formato_ffmpeg_44_tres_flags(tmp_path):
    # FFmpeg 4.4 lista -filters com 3 flags (TSC); builds atuais, 2.
    executavel(tmp_path / "bin")
    env = env_limpo(tmp_path, PATH=str(tmp_path / "bin"))
    filtros_44 = """Filters:
  T.. = Timeline support
  .S. = Slice threading
  ..C = Command support
  TSC ebur128           A->N       EBU R128 scanner.
  ... loudnorm          A->A       EBU R128 loudness normalization
"""

    def executor(comando, timeout):
        texto = " ".join(comando)
        saida = filtros_44 if "-filters" in texto else _VERSAO
        if "-encoders" in texto:
            saida = _ENCODERS
        return SimpleNamespace(returncode=0, stdout=saida, stderr="")

    sonda = sondar_ffmpeg(env=env, windows=False, casa=str(tmp_path), executor=executor)
    assert sonda.tem_filtro("ebur128")
    assert sonda.tem_filtro("loudnorm")


def test_nome_pelado_local_volta_absoluto_com_ffprobe(tmp_path, monkeypatch):
    executavel(tmp_path)
    executavel(tmp_path, "ffprobe")
    monkeypatch.chdir(tmp_path)
    resultado = descobrir_ffmpeg("ffmpeg", env=env_limpo(tmp_path), windows=False, casa=str(tmp_path))
    # Não é nome p/ reler no PATH: é o arquivo local validado.
    assert resultado.ffmpeg == str(tmp_path / "ffmpeg")
    assert resultado.ffprobe == str(tmp_path / "ffprobe")


def test_sonda_com_falha_nao_congela_no_cache(tmp_path):
    executavel(tmp_path / "bin")
    env = env_limpo(tmp_path, PATH=str(tmp_path / "bin"))
    chamadas = []

    def executor_lento(comando, timeout):
        chamadas.append(comando)
        raise subprocess.TimeoutExpired("ffmpeg", timeout)

    sonda = sondar_ffmpeg(env=env, windows=False, casa=str(tmp_path), executor=executor_lento, timeout=1)
    assert "excedeu o limite" in sonda.motivo

    # Mesmo executável, prazo maior: sonda de novo em vez de repetir a falha.
    sonda = sondar_ffmpeg(
        env=env,
        windows=False,
        casa=str(tmp_path),
        executor=_executor_fake([]),
        timeout=10,
    )
    assert sonda.motivo == ""
    assert sonda.tem_filtro("ebur128")


def test_executar_ffmpeg_timeout_encerra_arvore(tmp_path):
    import sys
    import time

    from ultra_core.ffmpeg import executar_ffmpeg

    filho = tmp_path / "filho.py"
    filho.write_text(
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    inicio = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        executar_ffmpeg([sys.executable, str(filho)], timeout=0.5)
    # Sem encerrar a árvore, a captura esperaria o neto de 30 s.
    assert time.monotonic() - inicio < 10


def test_encerrar_arvore_windows_usa_taskkill_absoluto(monkeypatch):
    from ultra_core import ffmpeg as modulo

    chamadas = []

    def run_falso(comando, **kwargs):
        chamadas.append(comando)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(modulo.subprocess, "run", run_falso)
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    modulo._encerrar_arvore(SimpleNamespace(pid=1234), windows=True)
    # Caminho absoluto do sistema: nunca "taskkill" pelo PATH/cwd.
    assert chamadas[0][0].endswith("System32" + os.sep + "taskkill.exe") or chamadas[0][0].endswith(
        r"System32\taskkill.exe"
    )
    assert chamadas[0][1:] == ["/PID", "1234", "/T", "/F"]
    assert modulo._caminho_taskkill({"SystemRoot": r"D:\Win"}).endswith("taskkill.exe")


def test_encerrar_arvore_windows_fallback_pelo_handle(monkeypatch):
    from ultra_core import ffmpeg as modulo

    mortos = []
    processo = SimpleNamespace(pid=1234, kill=lambda: mortos.append(True))

    # taskkill bloqueado (rc != 0) e taskkill que nem inicia (OSError):
    # nos dois casos mata pelo handle, sem propagar erro de limpeza.
    monkeypatch.setattr(modulo.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1))
    modulo._encerrar_arvore(processo, windows=True)
    assert mortos == [True]

    def run_quebrado(*a, **k):
        raise OSError("bloqueado por política")

    monkeypatch.setattr(modulo.subprocess, "run", run_quebrado)
    modulo._encerrar_arvore(processo, windows=True)
    assert mortos == [True, True]


def test_executar_ffmpeg_ctrl_c_encerra_filho(tmp_path):
    import os as _os
    import signal
    import sys
    import threading
    import time

    from ultra_core.ffmpeg import executar_ffmpeg

    if _os.name == "nt":
        pytest.skip("SIGINT de terminal é o caminho POSIX")
    pid_arquivo = tmp_path / "filho.pid"
    filho = tmp_path / "filho.py"
    filho.write_text(
        f"import os, time\nopen({str(pid_arquivo)!r}, 'w').write(str(os.getpid()))\ntime.sleep(30)\n",
        encoding="utf-8",
    )
    threading.Timer(1.0, lambda: _os.kill(_os.getpid(), signal.SIGINT)).start()
    inicio = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        executar_ffmpeg([sys.executable, str(filho)], timeout=30)
    assert time.monotonic() - inicio < 10
    pid_filho = int(pid_arquivo.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        _os.kill(pid_filho, 0)
