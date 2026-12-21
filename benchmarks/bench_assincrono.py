"""Benchmark reproduzível dos caminhos assíncronos do núcleo.

Uso (na raiz do repositório, com o pacote importável)::

    python benchmarks/bench_assincrono.py

Mede, com mediana de repetições: overhead do pool (lote vazio,
faixa única, álbum, lote grande trivial, fila apertada, I/O
simulado com sleep, fallback manual do Python 3.10), o custo de
registrar faixas no relatório (``update_track_status`` sob o lock
da pasta, que reescreve o ``.report.json`` a cada faixa) e o
``_ratio`` do scan sem rapidfuzz. Para comparar antes/depois de
uma mudança, rode o mesmo script nas duas árvores e confronte as
medianas -- os números absolutos variam com a máquina, a razão
entre cenários é o que importa.

Limites honestos: worker trivial/sleep mede overhead do núcleo,
não download real (rede/disco dominam, segundos por faixa); o
relatório usa disco temporário local (fsync incluído); nada aqui
mede a-Shell/iPhone, onde CPU e flash são mais lentos e os ganhos
relativos de overhead tendem a ser maiores, não menores.
"""

from __future__ import annotations

import asyncio
import os
import statistics
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ultra_core import pool as pool_module
from ultra_core.auxiliares.relatorio import init_report, update_track_status
from ultra_core.biblioteca.scan import _ratio
from ultra_core.pool import run_pool


async def _trivial(indice: int, item: int) -> int:
    return item * 2


async def _sleep_1ms(indice: int, item: int) -> int:
    await asyncio.sleep(0.001)
    return item


async def _muitas_chamadas(n: int, vezes: int) -> None:
    for _ in range(vezes):
        await run_pool(range(n), _trivial, workers=8)


def _medir(nome: str, fabrica, repeticoes: int = 7) -> None:
    tempos = []
    for _ in range(repeticoes):
        inicio = time.perf_counter()
        asyncio.run(fabrica())
        tempos.append(time.perf_counter() - inicio)
    mediana = statistics.median(tempos) * 1000
    print(f"{nome:52s} mediana {mediana:9.2f} ms  min {min(tempos) * 1000:9.2f} ms")


def _bench_pool() -> None:
    print("== pool (ultra_core.pool.run_pool) ==")
    _medir("vazio workers=8 x200 chamadas", lambda: _muitas_chamadas(0, 200))
    _medir("1 item workers=8 x200 chamadas", lambda: _muitas_chamadas(1, 200))
    _medir("12 itens (álbum) workers=8 x200", lambda: _muitas_chamadas(12, 200))
    _medir("10000 triviais workers=8", lambda: run_pool(range(10000), _trivial, workers=8))
    _medir("10000 triviais workers=1", lambda: run_pool(range(10000), _trivial, workers=1))
    _medir(
        "10000 triviais queue_size=1",
        lambda: run_pool(range(10000), _trivial, workers=8, queue_size=1),
    )
    _medir(
        "10000 triviais gerador workers=8",
        lambda: run_pool((i for i in range(10000)), _trivial, workers=8),
    )
    _medir("2000 sleep1ms workers=8 (I/O simulado)", lambda: run_pool(range(2000), _sleep_1ms, workers=8), 5)
    _medir(
        "2000 sleep1ms workers=32 (I/O simulado)",
        lambda: run_pool(range(2000), _sleep_1ms, workers=32),
        5,
    )
    original = pool_module._TaskGroup
    pool_module._TaskGroup = None
    try:
        _medir(
            "10000 triviais workers=8 fallback manual (3.10)",
            lambda: run_pool(range(10000), _trivial, workers=8),
        )
    finally:
        pool_module._TaskGroup = original


async def _cenario_relatorio(n: int) -> int:
    with tempfile.TemporaryDirectory() as pasta:
        await init_report(
            pasta,
            tipo="album",
            titulo="Álbum",
            artista="Artista",
            item_id="alb1",
            faixas_previstas=[
                {"numero": i, "id": i, "titulo": f"Faixa {i}"} for i in range(1, n + 1)
            ],
        )
        for i in range(1, n + 1):
            await update_track_status(pasta, i, i, f"Faixa {i}", "concluido", artista="Artista")
        return os.path.getsize(os.path.join(pasta, ".report.json"))


def _bench_relatorio() -> None:
    print("== relatório (update_track_status por faixa, lock da pasta) ==")
    for n in (12, 100, 500):
        tempos = []
        tamanho = 0
        for _ in range(3):
            inicio = time.perf_counter()
            tamanho = asyncio.run(_cenario_relatorio(n))
            tempos.append(time.perf_counter() - inicio)
        mediana = statistics.median(tempos) * 1000
        print(
            f"{n:4d} faixas sequencial{'':28s} mediana {mediana:9.1f} ms"
            f"  ({mediana / n:.2f} ms/faixa)  .report.json {tamanho / 1024:.0f} KiB"
        )


def _bench_ratio() -> None:
    print("== scan _ratio (fuzzy; sem rapidfuzz é o cenário a-Shell) ==")
    try:
        import rapidfuzz  # noqa: F401

        print("rapidfuzz instalado neste ambiente")
    except ImportError:
        print("rapidfuzz ausente neste ambiente (difflib)")
    inicio = time.perf_counter()
    for _ in range(20000):
        _ratio("album titulo qualquer", "album titulo qualquer!")
    print(f"_ratio x20000{'':38s} {(time.perf_counter() - inicio) * 1000:9.0f} ms")


def main() -> None:
    print(f"Python {sys.version.split()[0]}")
    _bench_pool()
    _bench_relatorio()
    _bench_ratio()


if __name__ == "__main__":
    main()
