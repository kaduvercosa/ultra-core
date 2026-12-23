"""Desempenho dos outros modos (2026-12-23): complexidade, não timing.

Cada teste conta operações (normalizações, listdir, exists, parse de
JSON, resolve) para provar que o custo não volta a crescer com o
tamanho do lote -- sem depender de relógio, que é frágil no CI.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from ultra_core.apple import capa as apple_capa
from ultra_core.apple import memoria as apple_memoria
from ultra_core.auxiliares.tracklist import anexar_letras, gerar_tracklist
from ultra_core.biblioteca import sentinela
from ultra_core.biblioteca.nomes import limpar_nome
from ultra_core.plataforma import IndiceColisao, resolver_colisao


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
    assert resolver_colisao("pasta/a.flac", iter(["pasta/A.flac"])) == "pasta/a (2).flac"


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
