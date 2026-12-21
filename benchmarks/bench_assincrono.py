"""Benchmark reproduzível dos caminhos assíncronos do núcleo.

Uso (na raiz do repositório, com o pacote importável)::

    python benchmarks/bench_assincrono.py

Mede, com mediana de repetições: overhead do pool (lote vazio,
faixa única, álbum, lote grande trivial, fila apertada, I/O
simulado com sleep, fallback manual do Python 3.10), o custo de
registrar faixas no relatório (``update_track_status`` sequencial
e concorrente/coalescido sob o lock da pasta), o upsert do catálogo
SQLite um-a-um vs em lote (``upsert_albums``), a medição/quebra de
texto da UI, o ``_ratio`` do scan sem rapidfuzz, executores
 dedicados, dedup/cache da capa Apple e teto em streaming. Para comparar antes/depois de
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

from ultra_core import executores
from ultra_core import pool as pool_module
from ultra_core.apple import capa as capa_apple
from ultra_core.auxiliares.relatorio import init_report, update_track_status
from ultra_core.biblioteca.catalogo import LibraryDB
from ultra_core.biblioteca.scan import _ratio
from ultra_core.http_streaming import get_limitado
from ultra_core.pool import run_pool
from ultra_core.ui.texto import largura_celulas, quebrar_linha_ansi, quebrar_linhas, truncar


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


async def _cenario_relatorio_concorrente(n: int) -> int:
    with tempfile.TemporaryDirectory() as pasta:
        await init_report(
            pasta,
            tipo="playlist",
            titulo="Playlist",
            artista="Artista",
            item_id="pl1",
            faixas_previstas=[
                {"numero": i, "id": i, "titulo": f"Faixa {i}"} for i in range(1, n + 1)
            ],
        )
        await asyncio.gather(
            *[
                update_track_status(pasta, i, i, f"Faixa {i}", "concluido", artista="Artista")
                for i in range(1, n + 1)
            ]
        )
        return os.path.getsize(os.path.join(pasta, ".report.json"))


def _bench_relatorio() -> None:
    print("== relatório (update_track_status, lock da pasta) ==")
    for rotulo, cenario in (
        ("sequencial", _cenario_relatorio),
        ("concorrente (coalescido)", _cenario_relatorio_concorrente),
    ):
        for n in (12, 100, 500):
            tempos = []
            tamanho = 0
            for _ in range(3):
                inicio = time.perf_counter()
                tamanho = asyncio.run(cenario(n))
                tempos.append(time.perf_counter() - inicio)
            mediana = statistics.median(tempos) * 1000
            print(
                f"{n:4d} faixas {rotulo:26s} mediana {mediana:9.1f} ms"
                f"  ({mediana / n:.2f} ms/faixa)  .report.json {tamanho / 1024:.0f} KiB"
            )


def _bench_catalogo() -> None:
    print("== catálogo SQLite (upsert de álbuns) ==")
    albuns = [
        {
            "source_album_id": i,
            "title": f"Album {i}",
            "artist": f"Artista {i % 50}",
            "track_count": 12,
            "bit_depth": 24,
            "upc": f"123{i}",
        }
        for i in range(500)
    ]

    def um_a_um() -> None:
        with tempfile.TemporaryDirectory() as pasta:
            lib = LibraryDB(os.path.join(pasta, "library.db"))
            for album in albuns:
                lib.upsert_album(
                    "qobuz",
                    album["source_album_id"],
                    album["title"],
                    album["artist"],
                    track_count=album["track_count"],
                    bit_depth=album["bit_depth"],
                    upc=album["upc"],
                )

    def em_lote() -> None:
        with tempfile.TemporaryDirectory() as pasta:
            lib = LibraryDB(os.path.join(pasta, "library.db"))
            lib.upsert_albums("qobuz", albuns)

    for rotulo, fabrica in (("upsert_album x500", um_a_um), ("upsert_albums lote x500", em_lote)):
        tempos = []
        for _ in range(3):
            inicio = time.perf_counter()
            fabrica()
            tempos.append(time.perf_counter() - inicio)
        print(f"{rotulo:52s} mediana {statistics.median(tempos) * 1000:9.1f} ms")


def _bench_texto() -> None:
    print("== texto da UI (largura/quebra/truncar) ==")
    linha = " ".join(["palavra"] * 40)
    linha_ansi = "\x1b[38;5;196m" + linha + "\x1b[0m"
    inicio = time.perf_counter()
    for _ in range(2000):
        largura_celulas(linha)
        quebrar_linhas(linha, 40)
        truncar(linha, 40)
        quebrar_linha_ansi(linha_ansi, 40)
    print(f"texto x2000{'':42s} {(time.perf_counter() - inicio) * 1000:9.0f} ms")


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


def _bench_executores() -> None:
    print("== executores dedicados x to_thread padrão (função trivial) ==")

    async def sequencial(rodar) -> None:
        for _ in range(2000):
            await rodar(lambda: 1)

    async def paralelo(rodar) -> None:
        await asyncio.gather(*[rodar(lambda: 1) for _ in range(200)])

    _medir("to_thread sequencial x2000", lambda: sequencial(asyncio.to_thread))
    _medir(
        "rodar disco sequencial x2000",
        lambda: sequencial(lambda f: executores.rodar("disco", f)),
    )
    _medir("to_thread paralelo x200", lambda: paralelo(asyncio.to_thread))
    _medir(
        "rodar disco paralelo x200 (4 threads)",
        lambda: paralelo(lambda f: executores.rodar("disco", f)),
    )


class _RespostaBench:
    def __init__(self, dados=None):
        self._dados = dados or {}
        self.status_code = 200
        self.headers = {}
        self.content = b"{}"

    def json(self):
        return self._dados


class _AppleBench:
    """Sessão falsa: 5 ms por requisição, contando GET/HEAD."""

    def __init__(self) -> None:
        self.gets = 0
        self.heads = 0

    async def get(self, url, params=None, headers=None, timeout=None, **kw):
        self.gets += 1
        await asyncio.sleep(0.005)
        return _RespostaBench(
            {
                "results": [
                    {
                        "wrapperType": "track",
                        "kind": "song",
                        "artistName": "Artist X",
                        "collectionName": "Debut Album",
                        "trackName": "Love Me",
                        "artworkUrl100": "https://is1.mzstatic.com/a/100x100bb.jpg",
                        "collectionId": 111,
                        "trackId": 222,
                        "trackNumber": 1,
                        "discNumber": 1,
                        "trackTimeMillis": 180000,
                        "trackCount": 10,
                    }
                ]
            }
        )

    async def head(self, url, **kw):
        self.heads += 1
        await asyncio.sleep(0.005)
        return _RespostaBench()


_PEDIDO_BENCH = {
    "artist": "Artist X",
    "album": "Debut Album",
    "track_title": "Love Me",
    "release_kind": "full",
    "strict_edition": True,
    "duration": 180,
    "track_number": 1,
    "disc_number": 1,
    "album_track_count": 10,
}


def _bench_capa() -> None:
    print("== capa Apple: dedup/cache (sessão falsa, 5 ms/req) ==")

    async def sem_reuso() -> tuple:
        # Como era: cada faixa com a própria sessão/busca.
        sessoes = [_AppleBench() for _ in range(12)]
        await asyncio.gather(
            *[capa_apple.get_apple_hq_cover(session=s, **_PEDIDO_BENCH) for s in sessoes]
        )
        return sum(s.gets for s in sessoes), sum(s.heads for s in sessoes)

    async def com_dedup() -> tuple:
        capa_apple.limpar_cache_capa()
        sessao = _AppleBench()
        await asyncio.gather(
            *[capa_apple.get_apple_hq_cover(session=sessao, **_PEDIDO_BENCH) for _ in range(12)]
        )
        return sessao.gets, sessao.heads

    async def acerto_cache() -> None:
        sessao = _AppleBench()
        await capa_apple.get_apple_hq_cover(session=sessao, **_PEDIDO_BENCH)
        for _ in range(1000):
            await capa_apple.get_apple_hq_cover(session=sessao, **_PEDIDO_BENCH)

    for nome, fabrica in (("12 paralelos sem reuso", sem_reuso), ("12 paralelos com dedup", com_dedup)):
        tempos = []
        contagens = (0, 0)
        for _ in range(5):
            inicio = time.perf_counter()
            contagens = asyncio.run(fabrica())
            tempos.append(time.perf_counter() - inicio)
        print(
            f"{nome:52s} mediana {statistics.median(tempos) * 1000:9.2f} ms  "
            f"GET={contagens[0]} HEAD={contagens[1]}"
        )
    _medir("acerto de cache x1000", acerto_cache)


def _bench_streaming() -> None:
    print("== streaming com teto (corpo falso de 10 MiB, teto de 4 MiB) ==")

    class Resposta:
        status_code = 200

        def __init__(self) -> None:
            self.headers: dict = {}
            self.consumidos = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def aiter_bytes(self, tamanho):
            for _ in range(160):  # 160 x 64 KiB = 10 MiB
                self.consumidos += 65536
                yield b"x" * 65536

    class Cliente:
        def __init__(self, resposta):
            self.resposta = resposta

        def stream(self, metodo, url, **kw):
            return self.resposta

    async def cenario() -> int:
        resposta = Resposta()
        _status, corpo = await get_limitado(Cliente(resposta), "https://x/img", 4 * 1024 * 1024)
        assert corpo is None
        return resposta.consumidos

    consumidos = asyncio.run(cenario())
    print(
        f"{'bytes lidos até abortar':52s} {consumidos / (1024 * 1024):9.2f} MiB "
        f"de 10.00 MiB (o resto nunca é lido)"
    )


def main() -> None:
    print(f"Python {sys.version.split()[0]}")
    _bench_pool()
    _bench_relatorio()
    _bench_catalogo()
    _bench_texto()
    _bench_ratio()
    _bench_executores()
    _bench_capa()
    _bench_streaming()


if __name__ == "__main__":
    main()
