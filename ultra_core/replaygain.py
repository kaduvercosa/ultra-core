"""Análise local de ReplayGain com FFmpeg opcional.

O módulo é neutro em relação ao serviço e não instala nem exige FFmpeg.
Com ``ebur128`` (EBU R128), calcula o ganho de faixa relativo à referência
de -18 LUFS e converte o pico em dBFS para a escala linear da tag PEAK.
Sem FFmpeg, sem resumo válido ou diante de um arquivo ilegível, devolve
``None`` sem alterar o arquivo.

O executável vem da API compartilhada :mod:`ultra_core.ffmpeg`
(``ffmpeg_location`` pasta/arquivo, ambiente, ``$APPDIR/bin``, PATH
seguro sem cwd implícito, PATHEXT/batch no Windows, aviso do
``ffmpeg.wasm`` do a-Shell). O ``timeout`` é o orçamento **total**
das tentativas (estrita + tolerante + fallback de opção), nunca
``timeout`` por tentativa; erro determinístico (recurso ausente na
build) não repete, e o log retido tem teto de linhas/caracteres.
"""

from __future__ import annotations

import contextlib
import logging
import math
import re
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from os import PathLike
from pathlib import Path

from ultra_core.ffmpeg import (
    argv_ffmpeg,
    descobrir_ffmpeg,
    erro_deterministico_ffmpeg,
    resumir_log_ffmpeg,
)

logger = logging.getLogger(__name__)

# Pausa antes da tentativa tolerante (backoff único, limitado): o
# erro de decode não é transitório de rede, então a espera é curta --
# só não martela o mesmo arquivo instantaneamente.
_ESPERA_RECUPERACAO_MAX = 5.0
_dormir = time.sleep

__all__ = ["AnaliseReplayGain", "analisar_replaygain", "calcular_replaygain"]

_NUMERO = r"(-?\d+(?:\.\d+)?|-inf)"
_INTEGRADO = re.compile(rf"\bI:\s*{_NUMERO}\s*LUFS", re.IGNORECASE)
_PICO = re.compile(rf"\bPeak:\s*{_NUMERO}\s*dBFS", re.IGNORECASE)
_ERRO_FFMPEG = re.compile(
    r"\b(error|failed|invalid|no such|unknown|cannot|could not|broken|corrupt|damaged)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AnaliseReplayGain:
    """Valores de ReplayGain de uma faixa, calculados a partir do áudio."""

    ganho_db: float
    pico: float
    loudness_lufs: float
    pico_dbfs: float
    referencia_lufs: float
    medicao_tolerante: bool = False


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


def _notificar_erro(callback: Callable[[str], None] | None, motivo: str) -> None:
    """Entrega o diagnóstico opcional sem deixar o callback interromper a análise."""
    if callback is None:
        return
    with contextlib.suppress(Exception):
        callback(motivo)


def _motivo_sem_medidas(saida: str) -> str:
    """Explica qual parte do resumo ebur128 não pôde ser usada."""
    if "Summary:" not in saida:
        return "FFmpeg terminou sem o bloco Summary do ebur128"
    resumo = saida.rsplit("Summary:", 1)[-1]
    if not _INTEGRADO.search(resumo):
        return "o Summary do ebur128 não contém loudness integrada (I/LUFS)"
    if not _PICO.search(resumo):
        return "o Summary do ebur128 não contém true peak (Peak/dBFS)"
    return "o Summary contém medidas não finitas ou inválidas"


def _detalhe_saida(saida: str) -> str:
    """Retorna uma linha útil do erro do FFmpeg, limitada para exibição no terminal."""
    linhas = [linha.strip() for linha in saida.splitlines() if linha.strip()]
    for linha in reversed(linhas):
        if _ERRO_FFMPEG.search(linha):
            return linha[:180]
    return ""


def analisar_replaygain(
    caminho: str | PathLike[str],
    *,
    ffmpeg: str | PathLike[str] | None = None,
    ffmpeg_location: str | PathLike[str] | None = None,
    timeout: float = 300,
    referencia_lufs: float = -18.0,
    on_error: Callable[[str], None] | None = None,
    on_aviso: Callable[[str], None] | None = None,
    recuperar_erros: bool = False,
    espera_recuperacao: float = 0.5,
    env: Mapping[str, str] | None = None,
    windows: bool | None = None,
    casa: str | None = None,
) -> AnaliseReplayGain | None:
    """Analisa uma faixa com FFmpeg/EBU R128 sem modificar o arquivo.

    ``ffmpeg``/``ffmpeg_location`` (sinônimos; informe só um) são a
    pasta ou o arquivo do executável, estilo yt-dlp, com
    ``~``/``$VAR``/``%VAR%`` expandidos. Omitidos, a descoberta é a
    da API compartilhada (:func:`ultra_core.ffmpeg.descobrir_ffmpeg`):
    ``ULTRA_CORE_FFMPEG_LOCATION`` > ``$APPDIR/bin`` > PATH seguro
    (sem cwd implícito; PATHEXT/batch no Windows). Avisos da
    descoberta (ex.: ``ffmpeg.wasm`` do a-Shell com prioridade no
    shell, mas o Python usando o nativo) vão para ``on_aviso`` ou,
    sem ele, para o log. FFmpeg é opcional; ausência, timeout,
    falha de decodificação e arquivo sem medidas úteis devolvem
    ``None`` e ``on_error`` recebe o motivo conciso.

    ``timeout`` é o orçamento **total** de todas as tentativas
    juntas (nunca ``timeout`` por tentativa, que dobrava para
    ~600 s). ``recuperar_erros`` habilita uma única segunda
    tentativa tolerante (descarte de pacotes danificados), após
    ``espera_recuperacao`` segundos de backoff (limitado a 5 s e ao
    orçamento restante), marcada em ``medicao_tolerante``; erro
    determinístico (filtro/encoder/opção ausente na build,
    permissão, silêncio com medidas não finitas) não repete. O log
    por frame do ebur128 sai abaixo do nível padrão
    (``framelog=verbose``, com fallback para builds antigas sem a
    opção) e o log retido tem teto de linhas/caracteres.
    """
    if timeout <= 0:
        _notificar_erro(on_error, "o limite de tempo precisa ser maior que zero")
        return None
    if espera_recuperacao < 0:
        _notificar_erro(on_error, "a espera de recuperação não pode ser negativa")
        return None
    if ffmpeg and ffmpeg_location and str(ffmpeg) != str(ffmpeg_location):
        _notificar_erro(on_error, "informe só ffmpeg ou ffmpeg_location, não os dois")
        return None
    arquivo = Path(caminho)
    if not arquivo.is_file():
        _notificar_erro(on_error, "arquivo de áudio não existe ou não é um arquivo")
        return None
    descoberta = descobrir_ffmpeg(ffmpeg or ffmpeg_location, env=env, windows=windows, casa=casa)
    for aviso in descoberta.avisos:
        if on_aviso is not None:
            _notificar_erro(on_aviso, aviso)
        else:
            logger.warning("%s", aviso)
    if not descoberta.ffmpeg:
        _notificar_erro(on_error, descoberta.motivo or "FFmpeg não encontrado")
        return None
    executavel = descoberta.ffmpeg
    prazo = time.monotonic() + timeout

    def executar(tolerante: bool, *, framelog: bool = True) -> tuple[AnaliseReplayGain | None, str, bool]:
        """Executa uma passada; a última flag informa se vale tentar recuperar."""
        restante = prazo - time.monotonic()
        prefixo = "na tentativa tolerante, " if tolerante else ""
        if restante <= 0:
            return None, f"{prefixo}FFmpeg excedeu o limite total de {timeout:g} s", False
        argumentos: list[str] = []
        if tolerante:
            argumentos.extend(["-fflags", "+discardcorrupt", "-err_detect", "ignore_err"])
        filtro = "ebur128=peak=true:framelog=verbose" if framelog else "ebur128=peak=true"
        argumentos.extend(
            [
                "-nostdin",
                "-hide_banner",
                "-nostats",
                "-i",
                str(arquivo),
                "-filter_complex",
                filtro,
                "-f",
                "null",
                "-",
            ]
        )
        comando = argv_ffmpeg(executavel, argumentos, windows=windows, env=env)
        try:
            resultado = subprocess.run(
                comando,
                stdin=subprocess.DEVNULL,
                # Algumas builds do FFmpeg (incluindo a do a-Shell) escrevem
                # os logs do ebur128 em stdout em vez de stderr.
                capture_output=True,
                text=True,
                # Log do FFmpeg é UTF-8 (nome de arquivo com acento
                # incluso); sem encoding, o locale cp1252 corrompia.
                encoding="utf-8",
                errors="replace",
                timeout=restante,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return None, f"{prefixo}FFmpeg excedeu o limite total de {timeout:g} s", False
        except OSError as exc:
            return None, f"{prefixo}não foi possível executar o FFmpeg: {exc}", False
        except ValueError as exc:
            return None, f"{prefixo}parâmetros inválidos ao executar o FFmpeg: {exc}", False

        # Teto no log retido: o Summary fica no fim; log por frame de
        # faixa longa não pode crescer sem limite na memória/diagnóstico.
        saida = resumir_log_ffmpeg(
            f"{getattr(resultado, 'stderr', '') or ''}\n{getattr(resultado, 'stdout', '') or ''}"
        )
        if resultado.returncode != 0:
            if framelog and "framelog" in saida.lower() and erro_deterministico_ffmpeg(saida):
                # Build antiga sem a opção framelog: repete a MESMA
                # passada sem ela (fallback de recurso, dentro do
                # orçamento), não é retry de erro de decode.
                return executar(tolerante, framelog=False)
            detalhe = _detalhe_saida(saida)
            motivo = f"{prefixo}FFmpeg terminou com código {resultado.returncode}"
            if detalhe:
                motivo += f": {detalhe}"
            # Recurso ausente na build repete igual na tolerante.
            return None, motivo, not erro_deterministico_ffmpeg(saida)
        medidas = _medidas_do_resumo(saida)
        if medidas is None:
            return None, f"{prefixo}{_motivo_sem_medidas(saida)}", True
        analise = calcular_replaygain(*medidas, referencia_lufs=referencia_lufs)
        if analise is None:
            # Silêncio/medida não finita: tolerante mede o mesmo.
            return None, f"{prefixo}as medidas EBU R128 são não finitas ou inválidas", False
        if tolerante:
            analise = AnaliseReplayGain(
                ganho_db=analise.ganho_db,
                pico=analise.pico,
                loudness_lufs=analise.loudness_lufs,
                pico_dbfs=analise.pico_dbfs,
                referencia_lufs=analise.referencia_lufs,
                medicao_tolerante=True,
            )
        return analise, "", False

    analise, motivo, pode_recuperar = executar(tolerante=False)
    if analise is not None:
        return analise
    if recuperar_erros and pode_recuperar:
        restante = prazo - time.monotonic()
        espera = min(espera_recuperacao, _ESPERA_RECUPERACAO_MAX)
        if espera > 0 and restante > espera:
            _dormir(espera)
        recuperada, motivo_recuperacao, _ = executar(tolerante=True)
        if recuperada is not None:
            return recuperada
        _notificar_erro(
            on_error,
            f"modo estrito: {motivo}; modo tolerante: {motivo_recuperacao}",
        )
        return None
    _notificar_erro(on_error, motivo)
    return None
