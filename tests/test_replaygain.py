"""Cálculo local de ReplayGain; testes offline sem invocar FFmpeg."""

import subprocess
from types import SimpleNamespace

import pytest

from ultra_core.replaygain import (
    AnaliseReplayGain,
    _medidas_do_resumo,
    analisar_replaygain,
    calcular_replaygain,
)

pytestmark = pytest.mark.unit

_RESUMO = """
Input Integrated:    -18.1 LUFS
Summary:
  Integrated loudness:
    I:         -14.0 LUFS
    Threshold: -24.0 LUFS
    LRA:         5.0 LU
  True peak:
    Peak:       -1.0 dBFS
"""


def test_calcula_ganho_e_converte_pico_para_linear():
    resultado = calcular_replaygain(-14.0, -1.0)

    assert resultado == AnaliseReplayGain(
        ganho_db=-4.0,
        pico=pytest.approx(10 ** (-1 / 20)),
        loudness_lufs=-14.0,
        pico_dbfs=-1.0,
        referencia_lufs=-18.0,
    )


@pytest.mark.parametrize(
    ("loudness", "pico", "referencia"),
    [
        (float("-inf"), -1.0, -18.0),
        (-14.0, float("nan"), -18.0),
        (-14.0, -1.0, float("inf")),
        (True, -1.0, -18.0),
        ("inválido", -1.0, -18.0),
    ],
)
def test_ignora_medidas_invalidas(loudness, pico, referencia):
    assert calcular_replaygain(loudness, pico, referencia_lufs=referencia) is None


def test_extrai_medidas_somente_do_resumo_final():
    assert _medidas_do_resumo(_RESUMO) == (-14.0, -1.0)
    assert _medidas_do_resumo("sem resumo") is None
    assert _medidas_do_resumo("Summary:\nI: -14 LUFS") is None


@pytest.mark.parametrize(
    ("stdout", "stderr"),
    [
        (_RESUMO, ""),
        ("", _RESUMO),
    ],
)
def test_analisar_replaygain_captura_resumo_de_ambos_os_canais(
    tmp_path, monkeypatch, stdout, stderr
):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    chamadas = []

    def executar(comando, **kwargs):
        chamadas.append((comando, kwargs))
        return SimpleNamespace(returncode=0, stdout=stdout, stderr=stderr)

    monkeypatch.setattr("ultra_core.replaygain.subprocess.run", executar)
    resultado = analisar_replaygain(arquivo, ffmpeg="/usr/bin/ffmpeg")

    assert resultado is not None
    assert resultado.ganho_db == -4.0
    assert resultado.pico == pytest.approx(10 ** (-1 / 20))
    comando, kwargs = chamadas[0]
    assert comando[0] == "/usr/bin/ffmpeg"
    assert "ebur128=peak=true" in comando
    assert kwargs["stdout"] == subprocess.PIPE
    assert kwargs["timeout"] == 300
    assert arquivo.read_bytes() == b"audio de teste"


def test_sem_ffmpeg_arquivo_ausente_ou_erro_de_decode_degrada_para_none(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    monkeypatch.setattr("ultra_core.replaygain.shutil.which", lambda _: None)
    assert analisar_replaygain(arquivo) is None
    assert analisar_replaygain(tmp_path / "ausente.flac", ffmpeg="/usr/bin/ffmpeg") is None

    monkeypatch.setattr(
        "ultra_core.replaygain.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stderr="erro"),
    )
    assert analisar_replaygain(arquivo, ffmpeg="/usr/bin/ffmpeg") is None


def test_callback_informa_saida_sem_medidas(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    motivos = []
    saida = "Summary:\n  Integrated loudness:\n    I: -14.0 LUFS\n"
    monkeypatch.setattr(
        "ultra_core.replaygain.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=saida, stderr=""),
    )

    resultado = analisar_replaygain(
        arquivo,
        ffmpeg="/usr/bin/ffmpeg",
        on_error=motivos.append,
    )

    assert resultado is None
    assert motivos == ["o Summary do ebur128 não contém true peak (Peak/dBFS)"]


def test_callback_informa_timeout(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    motivos = []

    def timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("ffmpeg", 12)

    monkeypatch.setattr("ultra_core.replaygain.subprocess.run", timeout)
    assert analisar_replaygain(arquivo, ffmpeg="/usr/bin/ffmpeg", timeout=12, on_error=motivos.append) is None
    assert motivos == ["FFmpeg excedeu o limite de 12 s"]


def test_timeout_e_capturado(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")

    def timeout(*_args, **_kwargs):
        raise __import__("subprocess").TimeoutExpired("ffmpeg", 1)

    monkeypatch.setattr("ultra_core.replaygain.subprocess.run", timeout)
    assert analisar_replaygain(arquivo, ffmpeg="/usr/bin/ffmpeg") is None
