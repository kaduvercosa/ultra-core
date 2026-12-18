"""Análise local de ReplayGain com FFmpeg opcional.

O módulo é neutro em relação ao serviço e não instala nem exige FFmpeg.
Com ``ebur128`` (EBU R128), calcula o ganho de faixa relativo à referência
de -18 LUFS e converte o pico em dBFS para a escala linear da tag PEAK.
Sem FFmpeg, sem resumo válido ou diante de um arquivo ilegível, devolve
``None`` sem alterar o arquivo.
"""

from __future__ import annotations

import math
import re
import shutil
import subprocess
from dataclasses import dataclass
from os import PathLike
from pathlib import Path

__all__ = ["AnaliseReplayGain", "analisar_replaygain", "calcular_replaygain"]

_NUMERO = r"(-?\d+(?:\.\d+)?|-inf)"
_INTEGRADO = re.compile(rf"\bI:\s*{_NUMERO}\s*LUFS", re.IGNORECASE)
_PICO = re.compile(rf"\bPeak:\s*{_NUMERO}\s*dBFS", re.IGNORECASE)


@dataclass(frozen=True)
class AnaliseReplayGain:
    """Valores de ReplayGain de uma faixa, calculados a partir do áudio."""

    ganho_db: float
    pico: float
    loudness_lufs: float
    pico_dbfs: float
    referencia_lufs: float


def calcular_replaygain(
    loudness_lufs: float,
    pico_dbfs: float,
    *,
    referencia_lufs: float = -18.0,
) -> AnaliseReplayGain | None:
    """Converte loudness e pico medidos em tags de faixa.

    O ganho é ``referencia_lufs - loudness_lufs``. O pico de dBFS é
    convertido para amplitude linear, como espera ``REPLAYGAIN_TRACK_PEAK``.
    Valores não finitos (incluindo silêncio, ``-inf``) não produzem tags.
    """
    if any(isinstance(valor, bool) for valor in (loudness_lufs, pico_dbfs, referencia_lufs)):
        return None
    try:
        loudness = float(loudness_lufs)
        pico_db = float(pico_dbfs)
        referencia = float(referencia_lufs)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(valor) for valor in (loudness, pico_db, referencia)):
        return None
    try:
        pico_linear = 10 ** (pico_db / 20)
    except OverflowError:
        return None
    if not math.isfinite(pico_linear) or pico_linear <= 0:
        return None
    return AnaliseReplayGain(
        ganho_db=referencia - loudness,
        pico=pico_linear,
        loudness_lufs=loudness,
        pico_dbfs=pico_db,
        referencia_lufs=referencia,
    )


def _medidas_do_resumo(saida: str) -> tuple[float, float] | None:
    """Extrai loudness integrado e pico do bloco final do ebur128."""
    resumo = saida.rsplit("Summary:", 1)[-1] if "Summary:" in saida else ""
    integrado = _INTEGRADO.search(resumo)
    pico = _PICO.search(resumo)
    if not integrado or not pico:
        return None
    try:
        return float(integrado.group(1)), float(pico.group(1))
    except ValueError:
        return None


def analisar_replaygain(
    caminho: str | PathLike[str],
    *,
    ffmpeg: str | PathLike[str] | None = None,
    timeout: float = 300,
    referencia_lufs: float = -18.0,
) -> AnaliseReplayGain | None:
    """Analisa uma faixa com FFmpeg/EBU R128 sem modificar o arquivo.

    ``ffmpeg`` permite injetar o caminho encontrado pelo aplicativo. Se
    omitido, procura o executável no ``PATH``. FFmpeg é opcional; ausência,
    timeout, falha de decodificação e arquivo sem medidas úteis devolvem
    ``None``.
    """
    if timeout <= 0:
        return None
    arquivo = Path(caminho)
    if not arquivo.is_file():
        return None
    executavel = str(ffmpeg) if ffmpeg else shutil.which("ffmpeg")
    if not executavel:
        return None
    try:
        resultado = subprocess.run(
            [
                executavel,
                "-nostdin",
                "-hide_banner",
                "-nostats",
                "-i",
                str(arquivo),
                "-filter_complex",
                "ebur128=peak=true",
                "-f",
                "null",
                "-",
            ],
            stdin=subprocess.DEVNULL,
            # Algumas builds do FFmpeg (incluindo a do a-Shell) escrevem os
            # logs do ebur128 em stdout em vez de stderr.
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    if resultado.returncode != 0:
        return None
    saida = f"{resultado.stderr or ''}\n{resultado.stdout or ''}"
    medidas = _medidas_do_resumo(saida)
    if medidas is None:
        return None
    return calcular_replaygain(*medidas, referencia_lufs=referencia_lufs)
