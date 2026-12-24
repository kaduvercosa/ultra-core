"""Cálculo local de ReplayGain; testes offline sem invocar FFmpeg."""

import os
import stat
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


def _ffmpeg_falso(tmp_path):
    """Executável falso real em disco (a descoberta valida o arquivo)."""
    nome = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    caminho = tmp_path / nome
    caminho.write_text("fake", encoding="utf-8")
    caminho.chmod(caminho.stat().st_mode | stat.S_IXUSR)
    return str(caminho)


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
def test_analisar_replaygain_captura_resumo_de_ambos_os_canais(tmp_path, monkeypatch, stdout, stderr):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    chamadas = []

    def executar(comando, **kwargs):
        chamadas.append((comando, kwargs))
        return SimpleNamespace(returncode=0, stdout=stdout, stderr=stderr)

    monkeypatch.setattr("ultra_core.replaygain.subprocess.run", executar)
    resultado = analisar_replaygain(arquivo, ffmpeg=_ffmpeg_falso(tmp_path))

    assert resultado is not None
    assert resultado.ganho_db == -4.0
    assert resultado.pico == pytest.approx(10 ** (-1 / 20))
    comando, kwargs = chamadas[0]
    assert comando[0] == _ffmpeg_falso(tmp_path)
    assert "ebur128=peak=true:framelog=verbose" in comando
    # capture_output captura stdout e stderr separados; o resumo é lido dos dois.
    assert kwargs["capture_output"] is True
    assert kwargs["timeout"] == pytest.approx(300, abs=1)
    assert arquivo.read_bytes() == b"audio de teste"


def test_sem_ffmpeg_arquivo_ausente_ou_erro_de_decode_degrada_para_none(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    motivos = []
    assert analisar_replaygain(arquivo, env={"PATH": ""}, casa=str(tmp_path), on_error=motivos.append) is None
    assert "não encontrado" in motivos[0]
    assert analisar_replaygain(tmp_path / "ausente.flac", ffmpeg=_ffmpeg_falso(tmp_path)) is None

    monkeypatch.setattr(
        "ultra_core.replaygain.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stderr="erro"),
    )
    assert analisar_replaygain(arquivo, ffmpeg=_ffmpeg_falso(tmp_path)) is None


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
        ffmpeg=_ffmpeg_falso(tmp_path),
        on_error=motivos.append,
    )

    assert resultado is None
    assert motivos == ["o Summary do ebur128 não contém true peak (Peak/dBFS)"]


def test_recuperacao_tolerante_tenta_uma_vez_e_marca_resultado(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    chamadas = []
    respostas = iter(
        [
            SimpleNamespace(returncode=1, stdout="", stderr="invalid channel mode: 12"),
            SimpleNamespace(returncode=0, stdout=_RESUMO, stderr=""),
        ]
    )

    def executar(comando, **_kwargs):
        chamadas.append(comando)
        return next(respostas)

    monkeypatch.setattr("ultra_core.replaygain.subprocess.run", executar)
    resultado = analisar_replaygain(
        arquivo,
        ffmpeg=_ffmpeg_falso(tmp_path),
        recuperar_erros=True,
        espera_recuperacao=0,
    )

    assert resultado is not None
    assert resultado.medicao_tolerante is True
    assert len(chamadas) == 2
    assert "-err_detect" not in chamadas[0]
    assert chamadas[1][chamadas[1].index("-fflags") + 1] == "+discardcorrupt"
    assert chamadas[1][chamadas[1].index("-err_detect") + 1] == "ignore_err"


def test_recuperacao_tolerante_mantem_falha_com_motivos_das_duas_tentativas(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    motivos = []
    respostas = iter(
        [
            SimpleNamespace(returncode=1, stdout="", stderr="invalid channel mode: 12"),
            SimpleNamespace(returncode=1, stdout="", stderr="broken stream"),
        ]
    )
    monkeypatch.setattr(
        "ultra_core.replaygain.subprocess.run",
        lambda *_args, **_kwargs: next(respostas),
    )

    resultado = analisar_replaygain(
        arquivo,
        ffmpeg=_ffmpeg_falso(tmp_path),
        on_error=motivos.append,
        recuperar_erros=True,
        espera_recuperacao=0,
    )

    assert resultado is None
    assert len(motivos) == 1
    assert "invalid channel mode: 12" in motivos[0]
    assert "broken stream" in motivos[0]


def test_callback_informa_timeout(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    motivos = []

    def timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("ffmpeg", 12)

    monkeypatch.setattr("ultra_core.replaygain.subprocess.run", timeout)
    assert (
        analisar_replaygain(arquivo, ffmpeg=_ffmpeg_falso(tmp_path), timeout=12, on_error=motivos.append)
        is None
    )
    assert motivos == ["FFmpeg excedeu o limite total de 12 s"]


def test_timeout_e_capturado(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")

    def timeout(*_args, **_kwargs):
        raise __import__("subprocess").TimeoutExpired("ffmpeg", 1)

    monkeypatch.setattr("ultra_core.replaygain.subprocess.run", timeout)
    assert analisar_replaygain(arquivo, ffmpeg=_ffmpeg_falso(tmp_path)) is None


def test_erro_deterministico_nao_repete_na_tolerante(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    chamadas = []

    def executar(comando, **_kwargs):
        chamadas.append(comando)
        return SimpleNamespace(returncode=1, stdout="", stderr="No such filter: 'ebur128'")

    monkeypatch.setattr("ultra_core.replaygain.subprocess.run", executar)
    motivos = []
    resultado = analisar_replaygain(
        arquivo,
        ffmpeg=_ffmpeg_falso(tmp_path),
        recuperar_erros=True,
        espera_recuperacao=0,
        on_error=motivos.append,
    )
    assert resultado is None
    assert len(chamadas) == 1
    assert "No such filter" in motivos[0]


def test_silencio_nao_repete_na_tolerante(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    chamadas = []
    silencio = "Summary:\n    I: -inf LUFS\n    Peak: -inf dBFS\n"

    def executar(comando, **_kwargs):
        chamadas.append(comando)
        return SimpleNamespace(returncode=0, stdout=silencio, stderr="")

    monkeypatch.setattr("ultra_core.replaygain.subprocess.run", executar)
    resultado = analisar_replaygain(
        arquivo, ffmpeg=_ffmpeg_falso(tmp_path), recuperar_erros=True, espera_recuperacao=0
    )
    assert resultado is None
    assert len(chamadas) == 1


def test_timeout_e_orcamento_total_das_tentativas(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    relogio = [1000.0]
    dormidas = []
    timeouts = []

    def executar(comando, **kwargs):
        timeouts.append(kwargs["timeout"])
        relogio[0] += 8  # primeira passada consome 8 s do orçamento
        return SimpleNamespace(returncode=1, stdout="", stderr="invalid channel mode: 12")

    monkeypatch.setattr("ultra_core.replaygain.subprocess.run", executar)
    monkeypatch.setattr(
        "ultra_core.replaygain.time",
        SimpleNamespace(monotonic=lambda: relogio[0]),
    )

    def dormir(segundos):
        dormidas.append(segundos)
        relogio[0] += segundos

    monkeypatch.setattr("ultra_core.replaygain._dormir", dormir)
    resultado = analisar_replaygain(
        arquivo,
        ffmpeg=_ffmpeg_falso(tmp_path),
        timeout=10,
        recuperar_erros=True,
        espera_recuperacao=0.5,
    )
    assert resultado is None
    assert dormidas == [0.5]  # backoff antes da tolerante
    assert timeouts[0] == pytest.approx(10)
    # Segunda tentativa só recebe o restante: total nunca passa de 10 s
    # (antes eram até 2x o timeout, ~600 s no padrão).
    assert timeouts[1] == pytest.approx(1.5)


def test_fallback_framelog_build_antiga(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    chamadas = []
    respostas = iter(
        [
            SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="Error setting option framelog to value verbose.",
            ),
            SimpleNamespace(returncode=0, stdout=_RESUMO, stderr=""),
        ]
    )

    def executar(comando, **_kwargs):
        chamadas.append(comando)
        return next(respostas)

    monkeypatch.setattr("ultra_core.replaygain.subprocess.run", executar)
    resultado = analisar_replaygain(arquivo, ffmpeg=_ffmpeg_falso(tmp_path))
    assert resultado is not None
    assert len(chamadas) == 2
    assert "ebur128=peak=true:framelog=verbose" in chamadas[0]
    assert "ebur128=peak=true" in chamadas[1]
    filtro = chamadas[1][chamadas[1].index("-filter_complex") + 1]
    assert filtro == "ebur128=peak=true"


def test_log_por_frame_enorme_com_resumo_no_fim(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    log = "\n".join(f"[Parsed_ebur128_0] t: {i} I: -14 LUFS" for i in range(5000))
    monkeypatch.setattr(
        "ultra_core.replaygain.subprocess.run",
        lambda *_a, **_k: SimpleNamespace(returncode=0, stdout="", stderr=log + _RESUMO),
    )
    resultado = analisar_replaygain(arquivo, ffmpeg=_ffmpeg_falso(tmp_path))
    assert resultado is not None
    assert resultado.ganho_db == -4.0


def test_ffmpeg_location_pasta_e_aviso_wasm(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    pasta_bin = tmp_path / "bin"
    pasta_bin.mkdir()
    nome = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    nativo = pasta_bin / nome
    nativo.write_text("fake", encoding="utf-8")
    nativo.chmod(nativo.stat().st_mode | stat.S_IXUSR)
    wasm_pasta = tmp_path / "Documents" / "bin"
    wasm_pasta.mkdir(parents=True)
    (wasm_pasta / "ffmpeg.wasm").write_bytes(b"\x00asm")
    monkeypatch.setattr(
        "ultra_core.replaygain.subprocess.run",
        lambda *_a, **_k: SimpleNamespace(returncode=0, stdout=_RESUMO, stderr=""),
    )
    avisos = []
    resultado = analisar_replaygain(
        arquivo,
        ffmpeg_location=str(pasta_bin),
        env={"PATH": ""},
        casa=str(tmp_path),
        on_aviso=avisos.append,
    )
    assert resultado is not None
    assert any("ffmpeg.wasm" in aviso and str(nativo) in aviso for aviso in avisos)


def test_so_wasm_motivo_claro_e_dois_parametros_recusados(tmp_path, monkeypatch):
    arquivo = tmp_path / "faixa.flac"
    arquivo.write_bytes(b"audio de teste")
    wasm_pasta = tmp_path / "Documents" / "bin"
    wasm_pasta.mkdir(parents=True)
    (wasm_pasta / "ffmpeg.wasm").write_bytes(b"\x00asm")
    motivos = []
    resultado = analisar_replaygain(arquivo, env={"PATH": ""}, casa=str(tmp_path), on_error=motivos.append)
    assert resultado is None
    assert "invisível para o Python" in motivos[0]

    motivos.clear()
    resultado = analisar_replaygain(
        arquivo,
        ffmpeg="/a/ffmpeg",
        ffmpeg_location="/b",
        on_error=motivos.append,
    )
    assert resultado is None
    assert "só ffmpeg ou ffmpeg_location" in motivos[0]
