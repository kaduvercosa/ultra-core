"""Desempenho dos outros modos (2026-12-23): complexidade, não timing.

Cada teste conta operações (normalizações, listdir, exists, parse de
JSON, resolve) para provar que o custo não volta a crescer com o
tamanho do lote -- sem depender de relógio, que é frágil no CI.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import struct
import threading
from pathlib import Path

import pytest

from ultra_core import musicbrainz
from ultra_core.apple import capa as apple_capa
from ultra_core.apple import memoria as apple_memoria
from ultra_core.auxiliares import relatorio as relatorio_mod
from ultra_core.auxiliares.tracklist import anexar_letras, gerar_tracklist
from ultra_core.biblioteca import dedup as dedup_mod
from ultra_core.biblioteca import scan as scan_mod
from ultra_core.biblioteca import sentinela
from ultra_core.biblioteca.catalogo import LibraryDB
from ultra_core.biblioteca.nomes import limpar_nome
from ultra_core.cache import CacheCompartilhado
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine, LyricsQuery
from ultra_core.orquestrador import fila as fila_mod
from ultra_core.plataforma import IndiceColisao, resolver_colisao
from ultra_core.tags import LetraEmbutida, SessaoArquivo, ler_arquivo, ler_tags


def test_limpar_nome_cacheado_e_aceita_nao_hashavel() -> None:
    from ultra_core.biblioteca import nomes

    nomes._limpar_nome_texto.cache_clear()
    assert limpar_nome("AC/DC: Ao Vivo") == "AC／DC： Ao Vivo"
    assert limpar_nome("AC/DC: Ao Vivo") == "AC／DC： Ao Vivo"
    info = nomes._limpar_nome_texto.cache_info()
    assert info.hits == 1 and info.misses == 1
    # Argumento de qualquer tipo continua aceito (conversão antes do cache).
    assert limpar_nome(None) == ""
    assert limpar_nome(123) == "123"


def test_indice_colisao_lote_sem_reler_pasta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "Álbum.flac").write_bytes(b"x")
    chamadas = 0
    listdir_real = os.listdir

    def listdir_contado(caminho):  # type: ignore[no-untyped-def]
        nonlocal chamadas
        chamadas += 1
        return listdir_real(caminho)

    monkeypatch.setattr(os, "listdir", listdir_contado)
    indice = IndiceColisao(pasta=tmp_path)
    resolvidos = [
        indice.resolver_e_registrar(str(tmp_path / nome))
        for nome in ("álbum.flac", "ÁLBUM.flac", "Novo.flac", "novo.FLAC")
    ]
    assert chamadas == 1  # uma leitura da pasta para o lote inteiro
    assert [Path(r).name for r in resolvidos] == [
        "álbum (2).flac",
        "ÁLBUM (3).flac",
        "Novo.flac",
        "novo (2).FLAC",
    ]
    # Sem registrar, resolver é puro: mesmo destino, mesmo resultado.
    assert indice.resolver(str(tmp_path / "Outro.flac")) == str(tmp_path / "Outro.flac")
    assert indice.resolver(str(tmp_path / "Outro.flac")) == str(tmp_path / "Outro.flac")


def test_resolver_colisao_aceita_gerador_de_existentes() -> None:
    # Antes o gerador era consumido duas vezes e a segunda passada
    # (nomes pelados) vinha vazia.
    assert resolver_colisao("a.flac", iter(["A.flac"])) == "a (2).flac"
    # No Windows o separador do candidato volta como barra invertida.
    com_pasta = resolver_colisao("pasta/a.flac", iter(["pasta/A.flac"]))
    assert com_pasta.replace("\\", "/") == "pasta/a (2).flac"


def test_anexar_letras_sem_exists_por_faixa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    album = {"titulo": "Disco", "artista": "Artista", "faixas": []}
    assert gerar_tracklist(str(tmp_path), album)
    for numero in range(1, 6):
        (tmp_path / f"{numero:02d}. Faixa.flac").write_bytes(b"x")
        (tmp_path / f"{numero:02d}. Faixa.lrc").write_text(
            f"[00:01.00] verso {numero}\n", encoding="utf-8"
        )

    exists_real = os.path.exists
    chamadas: list[str] = []

    def exists_contado(caminho):  # type: ignore[no-untyped-def]
        chamadas.append(str(caminho))
        return exists_real(caminho)

    monkeypatch.setattr(os.path, "exists", exists_contado)
    assert anexar_letras(str(tmp_path), "Disco") is True
    # Nenhum exists por faixa: o índice veio do próprio walk.
    assert not [c for c in chamadas if c.endswith((".lrc", ".txt"))]
    texto = (tmp_path / "Disco - Tracklist.txt").read_text(encoding="utf-8")
    assert "ALBUM LYRICS" in texto and "verso 5" in texto


def test_contar_faixas_em_comum_normaliza_uma_vez_por_titulo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pedidos = [f"Faixa {i}" for i in range(20)]
    candidatas = [f"Faixa {i} (Bonus Track)" for i in range(20)]
    contagem = {"comparavel": 0}
    real = apple_capa.extrair_titulo_comparavel

    def contado(texto: str) -> str:
        contagem["comparavel"] += 1
        return real(texto)

    # O resumo de cada título normaliza uma vez (números + título
    # comparável = 2 chamadas por título): O(N+M), nunca N*M.
    monkeypatch.setattr(apple_capa, "extrair_titulo_comparavel", contado)
    assert apple_capa.contar_faixas_em_comum(pedidos, candidatas, "Álbum", "Álbum") == 20
    assert contagem["comparavel"] <= 2 * (len(pedidos) + len(candidatas))


def test_diario_capa_cache_por_assinatura(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arquivo = tmp_path / "apple_cover_erros.json"
    monkeypatch.setenv(apple_memoria.ENV_ARQUIVO, str(arquivo))
    apple_memoria.limpar_cache_diario()
    entrada = {
        "chave": "pedido1",
        "candidato": "c1",
        "tipo": "capa",
        "motivo": "outra arte",
        "pedido": "Artista - Álbum",
        "achado": "Outro",
    }
    assert apple_memoria.anotar([entrada]) == 1

    leituras = {"n": 0}
    ler_real = apple_memoria._ler

    def ler_contado(caminho: str) -> dict:
        leituras["n"] += 1
        return ler_real(caminho)

    monkeypatch.setattr(apple_memoria, "_ler", ler_contado)
    # Consultas repetidas servem do cache (assinatura igual).
    assert set(apple_memoria.erros_do_pedido("pedido1")) == {"c1"}
    assert set(apple_memoria.erros_do_pedido("pedido1")) == {"c1"}
    assert leituras["n"] == 0
    # Mutar o devolvido não contamina o cache.
    apple_memoria.erros_do_pedido("pedido1")["c1"]["motivo"] = "adulterado"
    assert apple_memoria.erros_do_pedido("pedido1")["c1"]["motivo"] == "outra arte"

    # Edição externa muda a assinatura: relê do disco.
    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    dados["erros"]["pedido1"]["c2"] = dict(dados["erros"]["pedido1"]["c1"])
    arquivo.write_text(json.dumps(dados), encoding="utf-8")
    assert set(apple_memoria.erros_do_pedido("pedido1")) == {"c1", "c2"}
    assert leituras["n"] == 1
    apple_memoria.limpar_cache_diario()


def test_sentinela_descoberta_sem_resolve_por_pasta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for nome in ("Artista - Um", "Artista - Dois"):
        pasta = tmp_path / nome
        pasta.mkdir()
        (pasta / "01.flac").write_bytes(b"x")
        assert sentinela.write_sentinel(
            pasta, sentinela.build_payload("qobuz", nome, nome, "Artista", 1)
        )
    fora = tmp_path.parent / "fora-da-raiz-perf"
    fora.mkdir(exist_ok=True)
    try:
        (tmp_path / "atalho").symlink_to(fora, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink indisponível neste sistema")

    resolves = {"n": 0}
    resolve_real = Path.resolve

    def resolve_contado(self: Path, strict: bool = False) -> Path:
        resolves["n"] += 1
        return resolve_real(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", resolve_contado)
    registros, falhas, vistos = sentinela.discover_sentinels(tmp_path)
    assert len(registros) == 2
    assert vistos == 3  # 2 sentinelas + 1 symlink recusado
    assert any("fora da raiz" in f["error"] for f in falhas)
    # Só a raiz e o symlink resolvem; pasta comum nenhuma.
    assert resolves["n"] <= 2
    assert sentinela.count_audio_files(tmp_path / "Artista - Um") == 1


# ---------------------------------------------------------------------------
# Fatia 2: um parse por faixa, inventário único, lotes e dedup de rede
# ---------------------------------------------------------------------------



def _flac_minimo(caminho: Path) -> str:
    info = (
        struct.pack(">HH", 4096, 4096)
        + (0).to_bytes(3, "big")
        + (0).to_bytes(3, "big")
        + ((44100 << 44) | (1 << 41) | (15 << 36)).to_bytes(8, "big")
        + bytes(16)
    )
    caminho.write_bytes(b"fLaC" + bytes([0x80, 0, 0, 34]) + info)
    return str(caminho)


def test_sessao_um_parse_um_save_tags_letra_capa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arquivo = _flac_minimo(tmp_path / "faixa.flac")
    from mutagen.flac import FLAC

    aberturas = {"n": 0}
    saves = {"n": 0}
    init_real = FLAC.__init__
    save_real = FLAC.save

    def init_contado(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        aberturas["n"] += 1
        return init_real(self, *args, **kwargs)

    def save_contado(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        saves["n"] += 1
        return save_real(self, *args, **kwargs)

    monkeypatch.setattr(FLAC, "__init__", init_contado)
    monkeypatch.setattr(FLAC, "save", save_contado)

    sessao = SessaoArquivo(arquivo)
    leitura = sessao.leitura()
    assert leitura.qualidade is not None and leitura.qualidade.bits == 16
    assert leitura.taxa_amostragem_hz == 44100
    sessao.gravar(
        {"TITLE": "Faixa", "ARTIST": "Artista", "COMMENT": "Fonte: Qobuz"},
        letra=LetraEmbutida(
            texto="[00:01.00] verso", fonte="LrcRed", idioma="pt", bilingue=False
        ),
    )
    assert aberturas["n"] == 1  # um parse para ler e gravar
    assert saves["n"] == 1  # tags + letra num save só

    monkeypatch.setattr(FLAC, "__init__", init_real)
    monkeypatch.setattr(FLAC, "save", save_real)
    tags = ler_tags(arquivo)
    assert tags["TITLE"] == ["Faixa"]
    assert tags["LYRICS"] == ["[00:01.00] verso"]
    assert tags["LYRICS_SOURCE"] == ["LrcRed"]
    assert any("Letra: LrcRed" in linha for linha in tags["COMMENT"][0].splitlines())
    # Letra vazia nunca apaga a existente.
    SessaoArquivo(arquivo).gravar(letra=LetraEmbutida(texto="  "))
    assert ler_tags(arquivo)["LYRICS"] == ["[00:01.00] verso"]
    assert ler_arquivo(arquivo).tags["TITLE"] == ["Faixa"]


def test_inventario_scan_sem_rescan_e_janela(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "biblioteca"
    for indice in range(6):
        pasta = raiz / f"Artista - Álbum {indice}"
        pasta.mkdir(parents=True)
        _flac_minimo(pasta / "01. Faixa.flac")
    inventario, skipped = scan_mod.inventario_album_folders(raiz)
    assert skipped == [] and len(inventario) == 6
    assert all(len(item.audios) == 1 for item in inventario)

    # read_folder_metadata com áudios do inventário não re-escaneia.
    scandirs = {"n": 0}
    scandir_real = os.scandir

    def scandir_contado(caminho):  # type: ignore[no-untyped-def]
        scandirs["n"] += 1
        return scandir_real(caminho)

    monkeypatch.setattr(os, "scandir", scandir_contado)
    meta = scan_mod.read_folder_metadata(inventario[0].folder, audios=inventario[0].audios)
    assert meta is not None and meta.track_count == 1
    assert scandirs["n"] == 0
    monkeypatch.setattr(os, "scandir", scandir_real)

    # run_scan aplica na ordem, com leitura em janela limitada.
    lib = LibraryDB(str(tmp_path / "library.db"))
    relatorio = asyncio.run(scan_mod.run_scan(lib, raiz, source="qobuz", apply=False))
    assert relatorio["scanned"] == 6
    assert relatorio["status"] == "complete"


def test_dedup_e_catalogo_em_lote_uma_conexao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = str(tmp_path / "dedup.db")
    conexoes = {"n": 0}
    connect_real = sqlite3.connect

    def connect_contado(*args, **kwargs):  # type: ignore[no-untyped-def]
        conexoes["n"] += 1
        return connect_real(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect_contado)
    registros = [
        {"item_id": i, "media_type": "track", "quality": 27, "saved_path": str(tmp_path)}
        for i in range(50)
    ]
    assert dedup_mod.mark_downloaded_lote(db, registros) == 50
    depois_do_lote = conexoes["n"]
    assert depois_do_lote <= 3  # init + uma conexão do lote
    achados = dedup_mod.is_downloaded_lote(
        db, [{"item_id": i, "media_type": "track", "quality": 27} for i in range(50)]
    )
    assert achados == [str(tmp_path)] * 50
    assert conexoes["n"] - depois_do_lote <= 2

    lib = LibraryDB(str(tmp_path / "library.db"))
    ids = lib.upsert_albums(
        "qobuz",
        [
            {"source_album_id": i, "title": f"Álbum {i}", "artist": "Artista"}
            for i in range(20)
        ],
    )
    assert len(ids) == 20
    por_id = lib.get_albums_by_source_ids("qobuz", range(20))
    assert len(por_id) == 20 and por_id["3"]["title"] == "Álbum 3"


def test_cache_compartilhado_sem_fsync_e_em_lote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fsyncs = {"n": 0}
    fsync_real = os.fsync

    def fsync_contado(fd):  # type: ignore[no-untyped-def]
        fsyncs["n"] += 1
        return fsync_real(fd)

    monkeypatch.setattr(os, "fsync", fsync_contado)
    cache = CacheCompartilhado(str(tmp_path / "cache"))
    assert cache.gravar_lote({"a": 1, "b": {"x": 2}}) == 2
    assert fsyncs["n"] == 0  # cache regenerável não paga fsync
    assert cache.obter_lote(["a", "b", "c"]) == {"a": 1, "b": {"x": 2}}


def test_letras_dedup_por_isrc_e_em_voo() -> None:
    engine = LyricsEngine.__new__(LyricsEngine)
    from ultra_core.letras.provedores import OpcoesLetra

    engine.settings = OpcoesLetra()
    chamadas = {"n": 0}
    trava = threading.Lock()

    def consultar(provider_name, query, network_budget):  # type: ignore[no-untyped-def]
        with trava:
            chamadas["n"] += 1
        return LyricsCandidate("[00:01.00] verso", "Fonte", True)

    engine._consultar_fonte = consultar  # type: ignore[method-assign]
    query = LyricsQuery(
        artist="Artista", track="Faixa", album="Álbum", isrc="USXXX2000001", track_id="42"
    )
    resultados: list = []
    threads = [
        threading.Thread(
            target=lambda: resultados.append(
                engine._consultar_fonte_dedup("_provider_lrclib", query, None)
            )
        )
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert chamadas["n"] == 1  # em voo dividida + cache positivo
    assert all(r is not None and r.text.startswith("[00:01") for r in resultados)
    # Negativa não é cacheada: tenta de novo.
    engine._consultar_fonte = lambda *a: None  # type: ignore[method-assign]
    outra = LyricsQuery(artist="A", track="T", album="Álbum", isrc="USXXX2000002")
    assert engine._consultar_fonte_dedup("_provider_lrclib", outra, None) is None
    assert engine._consultar_fonte_dedup("_provider_lrclib", outra, None) is None


def test_musicbrainz_cache_persistente_opt_in(tmp_path: Path) -> None:
    cache = CacheCompartilhado(str(tmp_path / "cache"))
    cache.gravar("musicbrainz:isrc:USXXX2000099", ["rec", "rel", "art"], ttl_segundos=3600)
    musicbrainz._MB_CACHE.pop("USXXX2000099", None)

    class ClienteQueNaoDeveSerUsado:
        async def get(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            raise AssertionError("rede não devia ser tocada com cache persistente")

    resultado = asyncio.run(
        musicbrainz.lookup_by_isrc(
            "USXXX2000099", session=ClienteQueNaoDeveSerUsado(), cache=cache  # type: ignore[arg-type]
        )
    )
    assert resultado == ("rec", "rel", "art")
    musicbrainz._MB_CACHE.pop("USXXX2000099", None)
def test_indice_colisao_relativo_repetido_nao_sobrescreve(tmp_path: Path, monkeypatch) -> None:
    # Apontamento devin: destinos relativos repetidos num lote com
    # índice por pasta recebiam o mesmo " (2)" (candidato relativo
    # conferido contra ocupados absolutos).
    (tmp_path / "Faixa.flac").write_bytes(b"x")
    monkeypatch.chdir(tmp_path)
    indice = IndiceColisao(pasta=tmp_path)
    resolvidos = [indice.resolver_e_registrar("Faixa.flac") for _ in range(3)]
    assert resolvidos == ["Faixa (2).flac", "Faixa (3).flac", "Faixa (4).flac"]


def test_resolver_colisao_caminho_nfd_ve_arquivo_nfc(tmp_path: Path) -> None:
    # Apontamento devin: caminho em NFD listava a pasta NFD (errada
    # em sistema que distingue) e não via o arquivo no destino NFC.
    import unicodedata

    pasta = tmp_path / unicodedata.normalize("NFC", "Música")
    pasta.mkdir()
    (pasta / unicodedata.normalize("NFC", "Canção.flac")).write_bytes(b"x")
    destino_nfd = str(tmp_path / unicodedata.normalize("NFD", "Música/Canção.flac"))
    resolvido = resolver_colisao(destino_nfd)
    assert Path(resolvido).name == unicodedata.normalize("NFC", "Canção (2).flac")
    assert Path(resolvido).parent == pasta


def test_sentinela_entrada_inacessivel_nao_aborta(tmp_path: Path, monkeypatch) -> None:
    # Apontamento devin: DirEntry.is_dir() de link inacessível lança
    # PermissionError; a descoberta tem de seguir e processar o resto.
    pasta = tmp_path / "Artista - Um"
    pasta.mkdir()
    (pasta / "01.flac").write_bytes(b"x")
    assert sentinela.write_sentinel(
        pasta, sentinela.build_payload("qobuz", "Um", "Um", "Artista", 1)
    )

    class EntradaInacessivel:
        name = "link-privado"
        path = str(tmp_path / "link-privado")

        def is_symlink(self) -> bool:
            return True

        def is_dir(self, follow_symlinks: bool = True) -> bool:
            raise PermissionError("sem permissão de travessia")

    scandir_real = os.scandir

    class _ScandirFalso:
        def __init__(self, entradas):  # type: ignore[no-untyped-def]
            self._entradas = entradas

        def __enter__(self):  # type: ignore[no-untyped-def]
            return iter(self._entradas)

        def __exit__(self, *args):  # type: ignore[no-untyped-def]
            return False

    def scandir_com_inacessivel(caminho):  # type: ignore[no-untyped-def]
        with scandir_real(caminho) as iterador:
            entradas = list(iterador)
        if Path(caminho) == tmp_path:
            entradas.append(EntradaInacessivel())  # type: ignore[arg-type]
        return _ScandirFalso(entradas)

    monkeypatch.setattr(os, "scandir", scandir_com_inacessivel)
    registros, falhas, vistos = sentinela.discover_sentinels(tmp_path)
    assert len(registros) == 1
    assert vistos == 1
    assert falhas == []


def test_sentinela_juncao_windows_nao_atravessa(tmp_path: Path, monkeypatch) -> None:
    # Apontamento devin: junção do Windows não é symlink e a
    # varredura atravessava, reconciliando álbum de fora da raiz.
    # Aqui a junção é simulada (o CI Windows cria de verdade em
    # test_biblioteca_scan quando o sistema permite).
    fora = tmp_path.parent / "fora-juncao-perf"
    album_fora = fora / "Artista - Fora"
    album_fora.mkdir(parents=True, exist_ok=True)
    (album_fora / "01.flac").write_bytes(b"x")
    assert sentinela.write_sentinel(
        album_fora, sentinela.build_payload("qobuz", "Fora", "Fora", "Artista", 1)
    )
    raiz = tmp_path / "biblioteca"
    raiz.mkdir()
    try:
        (raiz / "juncao").symlink_to(fora, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("link indisponível neste sistema")
    # Simula junção: is_symlink falso, _eh_juncao verdadeiro.
    monkeypatch.setattr(
        sentinela, "_eh_juncao", lambda entry: entry.name == "juncao"
    )
    registros, falhas, vistos = sentinela.discover_sentinels(raiz)
    assert registros == []
    assert vistos == 1
    assert any("fora da raiz" in f["error"] for f in falhas)
    assert sentinela.count_audio_files(raiz) == 0
def test_eh_juncao_fallback_ignora_arquivo_de_nuvem(monkeypatch) -> None:
    # Apontamento devin: no fallback 3.10/3.11, atributo de reparse
    # sozinho confundia arquivo sincronizado do OneDrive (tag de
    # nuvem) com junção e a contagem ignorava a faixa.
    from types import SimpleNamespace

    class Entrada:
        path = "C:\\\\Musica\\\\01.flac"
        name = "01.flac"

        def __init__(self, tag: int) -> None:
            self._tag = tag

        def stat(self, follow_symlinks: bool = True):  # type: ignore[no-untyped-def]
            return SimpleNamespace(
                st_file_attributes=0x400, st_reparse_tag=self._tag
            )

    monkeypatch.setattr(os, "name", "nt")
    # Sem os.path.isjunction (fallback 3.10/3.11).
    monkeypatch.delattr(os.path, "isjunction", raising=False)
    assert sentinela._eh_juncao(Entrada(0xA0000003)) is True  # mount point
    assert sentinela._eh_juncao(Entrada(0x9000001A)) is False  # nuvem
def test_anexar_letras_caixa_distinta_nao_mistura(tmp_path: Path) -> None:
    # Apontamento devin: em disco sensível a caixa, Intro.lrc e
    # intro.lrc são letras distintas; o índice normalizado não pode
    # anexar a mesma nas duas faixas.
    album = {"titulo": "Disco", "artista": "Artista", "faixas": []}
    assert gerar_tracklist(str(tmp_path), album)
    (tmp_path / "Intro.flac").write_bytes(b"x")
    (tmp_path / "intro.flac").write_bytes(b"x")
    (tmp_path / "Intro.lrc").write_text("[00:01.00] maiúscula\n", encoding="utf-8")
    (tmp_path / "intro.lrc").write_text("[00:01.00] minúscula\n", encoding="utf-8")
    if len(list(tmp_path.glob("*.lrc"))) < 2:
        pytest.skip("sistema de arquivos insensível a caixa")
    assert anexar_letras(str(tmp_path), "Disco") is True
    texto = (tmp_path / "Disco - Tracklist.txt").read_text(encoding="utf-8")
    assert texto.count("maiúscula") == 1
    assert texto.count("minúscula") == 1


def test_dedup_lote_devin_ordem_e_tipos(tmp_path: Path) -> None:
    # Apontamentos devin: lote repetido preserva ordem de entrada;
    # is_downloaded_lote usa album por padrão e responde por pedido.
    db = str(tmp_path / "dedup.db")
    dedup_mod.mark_downloaded_lote(
        db,
        [
            {"item_id": 42, "media_type": "track", "quality": 27, "title": "Primeiro"},
            {
                "item_id": 42,
                "media_type": "track",
                "quality": 27,
                "title": "Intermediário",
                "artist": "Artista",
            },
            {"item_id": 42, "media_type": "track", "quality": 27, "title": "Final"},
            {"item_id": 42, "media_type": "album", "quality": 6, "saved_path": str(tmp_path)},
            {
                "item_id": 42,
                "media_type": "track",
                "quality": 27,
                "saved_path": str(tmp_path),
            },
        ],
    )
    registro = dedup_mod.get_record(db, 42, "track")
    assert registro is not None
    assert registro["title"] == "Final" and registro["artist"] == "Artista"
    # Sem media_type: album (como o um-a-um), não a faixa de maior
    # qualidade; pedidos repetidos/tipos distintos, respostas distintas.
    respostas = dedup_mod.is_downloaded_lote(
        db,
        [
            {"item_id": 42},
            {"item_id": 42, "media_type": "track", "quality": 27},
            {"item_id": 42, "media_type": "track", "quality": 99},
        ],
    )
    assert respostas == [str(tmp_path), str(tmp_path), None]


def test_sessao_mp3_so_letra_preserva_multivalor(tmp_path: Path) -> None:
    # Apontamento devin: só letra sem versão explícita não pode
    # regravar em v2.3 e achatar artistas separados em "Ana/Bia".
    from mutagen.id3 import ID3

    from ultra_core.tags import SessaoArquivo as _Sessao
    from ultra_core.tags import gravar_tags as _gravar

    arquivo = tmp_path / "faixa.mp3"
    ID3().save(str(arquivo))
    _gravar(str(arquivo), {"ARTIST": ["Ana", "Bia"], "TITLE": "Faixa"})
    _Sessao(str(arquivo)).gravar(letra="[00:01.00] verso")
    relido = ID3(str(arquivo))
    assert list(relido.getall("TPE1")[0].text) == ["Ana", "Bia"]
    assert relido.getall("USLT")


def test_scan_m4a_namespace_exato(tmp_path: Path) -> None:
    # Apontamento devin: freeform TIDALALBUMID de outro namespace
    # não vincula a pasta; vale só com.apple.iTunes.
    import struct as _struct

    from mutagen.mp4 import MP4, MP4FreeForm

    def _box(tipo: bytes, payload: bytes) -> bytes:
        return _struct.pack(">I", 8 + len(payload)) + tipo + payload

    arquivo = tmp_path / "faixa.m4a"
    arquivo.write_bytes(
        _box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42") + _box(b"moov", b"")
    )
    audio = MP4(str(arquivo))
    audio.add_tags()
    assert audio.tags is not None
    audio.tags["----:com.apple.iTunes:TIDALALBUMID"] = [MP4FreeForm(b"111")]
    audio.tags["----:outro.programa:TIDALALBUMID"] = [MP4FreeForm(b"222")]
    audio.save()
    tags = scan_mod._read_tags(arquivo, ("TIDALALBUMID",))
    assert tags["service_album_id"] == "111"


def test_letras_dedup_mesmo_isrc_duracao_diferente() -> None:
    # Apontamento devin: mesmo ISRC, duração diferente = outra
    # consulta (provedor rejeitaria a candidata cacheada).
    engine = LyricsEngine.__new__(LyricsEngine)
    from ultra_core.letras.provedores import OpcoesLetra

    engine.settings = OpcoesLetra()
    chamadas = {"n": 0}

    def consultar(provider_name, query, network_budget):  # type: ignore[no-untyped-def]
        chamadas["n"] += 1
        return LyricsCandidate("[00:01.00] verso", "Fonte", True)

    engine._consultar_fonte = consultar  # type: ignore[method-assign]
    base = {"artist": "A", "track": "T", "album": "Álbum", "isrc": "USXXX2000001"}
    engine._consultar_fonte_dedup(
        "_provider_lrclib", LyricsQuery(duration=240, **base), None
    )
    engine._consultar_fonte_dedup(
        "_provider_lrclib", LyricsQuery(duration=180, **base), None
    )
    assert chamadas["n"] == 2
    engine._consultar_fonte_dedup(
        "_provider_lrclib", LyricsQuery(duration=240, **base), None
    )
    assert chamadas["n"] == 2  # mesma consulta completa: cache

# ---------------------------------------------------------------------------
# Fatia 3: relatório append (diário) e fila udl em lote
# ---------------------------------------------------------------------------



def test_relatorio_diario_crash_parcial_e_reaplicacao(tmp_path: Path) -> None:
    pasta = str(tmp_path / "album")
    Path(pasta).mkdir()

    async def fluxo() -> None:
        await relatorio_mod.init_report(pasta, tipo="album", titulo="Debut", artista="A")
        await relatorio_mod.update_track_status(
            pasta, numero=1, item_id=1, titulo="Um", status="concluido", artista="A"
        )
        await relatorio_mod.update_track_status(
            pasta, numero=2, item_id=2, titulo="Dois", status="concluido", artista="A"
        )

    asyncio.run(fluxo())
    journal = Path(pasta, ".report.json.journal")
    assert len(journal.read_text(encoding="utf-8").splitlines()) == 2
    # Snapshot continua o da inicialização; leitura mescla o diário.
    assert json.loads(Path(pasta, ".report.json").read_text(encoding="utf-8"))["faixas"] == []
    dados = relatorio_mod.ler_relatorio(pasta)
    assert [f["id"] for f in dados["faixas"]] == ["1", "2"]
    # Retomada enxerga concluídas ainda não compactadas.
    assert asyncio.run(relatorio_mod.resumable_track_ids(pasta)) == {"1", "2"}

    # Queda no meio de um append: cauda parcial é ignorada na
    # leitura e truncada no próximo append, sem perder o resto.
    with open(journal, "ab") as arquivo:
        arquivo.write(b'{"sha":"x","pedidos":[{"numero":3')
    relatorio_mod._cache_invalidar(str(Path(pasta, ".report.json")))
    dados = relatorio_mod.ler_relatorio(pasta)
    assert [f["id"] for f in dados["faixas"]] == ["1", "2"]
    asyncio.run(
        relatorio_mod.update_track_status(
            pasta, numero=3, item_id=3, titulo="Três", status="concluido", artista="A"
        )
    )
    assert len(journal.read_text(encoding="utf-8").splitlines()) == 3
    dados = relatorio_mod.ler_relatorio(pasta)
    assert [f["id"] for f in dados["faixas"]] == ["1", "2", "3"]

    # Finalizar compacta no snapshot e apaga o diário; reaplicar o
    # diário sobre snapshot já compactado seria idempotente.
    asyncio.run(relatorio_mod.finalize_report(pasta, completo=True))
    assert not journal.exists()
    dados = json.loads(Path(pasta, ".report.json").read_text(encoding="utf-8"))
    assert [f["id"] for f in dados["faixas"]] == ["1", "2", "3"]
    assert dados["progresso"]["resumo"]["concluidas"] == 3


def test_fila_concluir_e_falhas_em_lote_uma_gravacao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    caminho = str(tmp_path / "fila.json")
    fila_mod.adicionar([f"https://exemplo/{i}" for i in range(50)], [], caminho)
    itens = fila_mod.ler(caminho)
    # Item de outra sessão durante o download sobrevive.
    fila_mod.adicionar(["https://exemplo/novo"], [], caminho)

    gravacoes = {"n": 0}
    gravar_real = fila_mod._gravar

    def gravar_contado(itens_gravar, caminho_gravar):  # type: ignore[no-untyped-def]
        gravacoes["n"] += 1
        return gravar_real(itens_gravar, caminho_gravar)

    monkeypatch.setattr(fila_mod, "_gravar", gravar_contado)
    totais = fila_mod.registrar_falhas(
        [(item, 7) for item in itens[:10]], caminho, quantidade=2
    )
    assert totais == [2] * 10
    assert gravacoes["n"] == 1  # lote inteiro numa gravação só
    fila_mod.concluir(itens[10:], caminho)
    assert gravacoes["n"] == 2
    restantes = fila_mod.ler(caminho)
    assert len(restantes) == 11  # 10 que falharam + o de outra sessão
    assert all(item.get("tentativas") == 2 for item in restantes[:10])
    assert all(item.get("ultimo_erro") == 7 for item in restantes[:10])
    assert restantes[-1]["referencia"] == "https://exemplo/novo"


def test_relatorio_compactacao_append_finalizacao_sem_perda(tmp_path: Path) -> None:
    # Apontamento devin: fragmento JSON velho da faixa pendente não
    # pode voltar na finalização depois de append no diário.
    pasta = str(tmp_path / "album")
    Path(pasta).mkdir()

    async def fluxo() -> None:
        await relatorio_mod.init_report(
            pasta,
            tipo="album",
            titulo="Debut",
            artista="A",
            faixas_previstas=[{"numero": 1, "id": 1, "titulo": "Um"}],
        )
        await relatorio_mod.update_track_status(
            pasta, numero=1, item_id=1, titulo="Um", status="concluido", artista="A"
        )
        await relatorio_mod.finalize_report(pasta, completo=True)

    asyncio.run(fluxo())
    dados = json.loads(Path(pasta, ".report.json").read_text(encoding="utf-8"))
    assert dados["faixas"][0]["download"]["situacao"] == "concluido"


def test_relatorio_diario_antigo_nao_regride_snapshot(tmp_path: Path) -> None:
    # Apontamento devin: queda entre trocar snapshot compactado e
    # apagar o diário não reaplica lote antigo por cima do novo.
    pasta = str(tmp_path / "album")
    Path(pasta).mkdir()

    async def fluxo() -> None:
        await relatorio_mod.init_report(pasta, tipo="album", titulo="Debut", artista="A")
        await relatorio_mod.update_track_status(
            pasta, numero=1, item_id=1, titulo="Um", status="concluido", artista="A"
        )

    asyncio.run(fluxo())
    journal = Path(pasta, ".report.json.journal")
    diario_antigo = journal.read_bytes()
    # Compacta com estado mais novo (falha) e simula o diário antigo
    # sobrevivendo à troca do snapshot.
    asyncio.run(
        relatorio_mod.update_track_status(
            pasta, numero=1, item_id=1, titulo="Um", status="falha", artista="A"
        )
    )
    asyncio.run(relatorio_mod.finalize_report(pasta, completo=False))
    journal.write_bytes(diario_antigo)
    relatorio_mod._cache_invalidar(str(Path(pasta, ".report.json")))
    dados = relatorio_mod.ler_relatorio(pasta)
    assert dados["faixas"][0]["download"]["situacao"] == "falha"


def test_relatorio_diario_ilegivel_propaga(tmp_path: Path, monkeypatch) -> None:
    # Apontamento devin: erro de leitura do diário não é ausência;
    # compactar apagaria progresso não lido.
    pasta = str(tmp_path / "album")
    Path(pasta).mkdir()
    asyncio.run(
        relatorio_mod.init_report(pasta, tipo="album", titulo="Debut", artista="A")
    )
    journal = Path(pasta, ".report.json.journal")
    journal.write_text("{}\n", encoding="utf-8")
    relatorio_mod._cache_invalidar(str(Path(pasta, ".report.json")))
    open_real = open

    def open_negado(caminho, *args, **kwargs):  # type: ignore[no-untyped-def]
        if str(caminho).endswith(".journal"):
            raise PermissionError("sem leitura do diário")
        return open_real(caminho, *args, **kwargs)

    monkeypatch.setattr("builtins.open", open_negado)
    with pytest.raises(PermissionError):
        relatorio_mod.ler_relatorio(pasta)
    assert journal.exists()


def test_relatorio_diario_sem_seq_sem_marcador_reaplica(tmp_path: Path) -> None:
    # Apontamento devin: diário antigo sem seq e snapshot sem
    # marcador não é "já incorporado" -- reaplica e compacta.
    import hashlib as _hashlib

    pasta = str(tmp_path / "album")
    Path(pasta).mkdir()
    asyncio.run(
        relatorio_mod.init_report(pasta, tipo="album", titulo="Debut", artista="A")
    )
    # Remove o marcador e grava linha legada (sem seq) concluindo a faixa.
    caminho = Path(pasta, ".report.json")
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados.pop("_diario_seq", None)
    caminho.write_text(json.dumps(dados), encoding="utf-8")
    pedido = {
        "numero": 1,
        "item_id": 1,
        "titulo": "Um",
        "status": "concluido",
        "artista": "A",
        "artista_album": None,
        "tipo_lancamento": None,
        "motivo": "",
        "isrc": "",
        "compositor": "",
        "checksum": None,
        "letras": None,
        "tipo_default": "album",
        "titulo_default": "Debut",
        "id_default": "",
        "_aplicado_em": "2026-12-23T00:00:00-03:00",
    }
    corpo = {"v": 1, "progresso_em": "2026-12-23T00:00:00-03:00", "pedidos": [pedido]}
    canonico = json.dumps(
        corpo, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    linha = {"sha": _hashlib.sha256(canonico).hexdigest(), **corpo}
    Path(pasta, ".report.json.journal").write_text(
        json.dumps(linha, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    relatorio_mod._cache_invalidar(str(caminho))
    dados = relatorio_mod.ler_relatorio(pasta)
    assert dados["faixas"][0]["download"]["situacao"] == "concluido"
    asyncio.run(relatorio_mod.finalize_report(pasta, completo=True))
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    assert dados["faixas"][0]["download"]["situacao"] == "concluido"
    assert not Path(pasta, ".report.json.journal").exists()
