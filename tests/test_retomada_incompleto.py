"""Retomada do mesmo álbum após falha: pasta [INCOMPLETE] reconhecida.

Baixar de novo não duplica nem rebaixa áudio já entregue: completa
letra/capa/tags, renomeia removendo o marcador uma vez só, retry só
refaz falha/parcial e force sobrescreve no mesmo lugar.
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
from pathlib import Path

from ultra_core.biblioteca.nomes import (
    CompletudeAlbum,
    estado_marcador_pasta,
    finalizar_pasta_album,
    marcar_pasta_incompleta,
    nome_sem_marcador_estado,
    pasta_existente_estado,
    renomear_pasta_sem_marcador,
    variantes_pasta_estado,
)
from ultra_core.pipeline import GanchosPipeline, ItemPlano, executar_pipeline, selecionar_retry


def test_marcador_reconhecido_em_variantes():
    assert estado_marcador_pasta("[INCOMPLETE] Álbum") == "incomplete"
    assert estado_marcador_pasta("[incomplete]Álbum") == "incomplete"
    assert estado_marcador_pasta("[IN PROGRESS] Álbum") == "in_progress"
    assert estado_marcador_pasta("Álbum [INCOMPLETE]") == "ok"
    assert nome_sem_marcador_estado("[INCOMPLETE] Álbum [FLAC 24-96]") == "Álbum [FLAC 24-96]"
    assert nome_sem_marcador_estado("Álbum") == "Álbum"


def test_pasta_incompleta_existente_e_a_do_album(tmp_path):
    incompleta = tmp_path / "[INCOMPLETE] Artista - Álbum (2026) [FLAC 24-96]"
    incompleta.mkdir()
    achada = pasta_existente_estado(str(tmp_path), "Artista - Álbum (2026) [FLAC 24-96]")
    assert achada == str(incompleta)
    variantes = variantes_pasta_estado(str(tmp_path), "[INCOMPLETE] Álbum")
    assert variantes[0].endswith(os.sep + "Álbum")
    assert len(variantes) == 3


def test_renomear_remove_incomplete_uma_vez_sem_duplicar(tmp_path):
    incompleta = tmp_path / "[INCOMPLETE] Álbum"
    incompleta.mkdir()
    (incompleta / "01. Faixa.flac").write_bytes(b"audio")
    final = renomear_pasta_sem_marcador(str(incompleta))
    assert final == str(tmp_path / "Álbum")
    assert (tmp_path / "Álbum" / "01. Faixa.flac").read_bytes() == b"audio"
    # Segunda vez (retry/organizar por faixa): nada muda, nada duplica.
    assert renomear_pasta_sem_marcador(final) == final
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Álbum"]


def test_renomear_nao_mescla_nem_apaga_destino_com_conteudo(tmp_path):
    incompleta = tmp_path / "[INCOMPLETE] Álbum"
    incompleta.mkdir()
    (incompleta / "01. Faixa.flac").write_bytes(b"novo")
    destino = tmp_path / "Álbum"
    destino.mkdir()
    (destino / "01. Faixa.flac").write_bytes(b"antigo")
    assert renomear_pasta_sem_marcador(str(incompleta)) == str(incompleta)
    assert (destino / "01. Faixa.flac").read_bytes() == b"antigo"
    assert (incompleta / "01. Faixa.flac").read_bytes() == b"novo"


def _album_incompleto(tmp_path):
    pasta = tmp_path / "[INCOMPLETE] Artista - Álbum (2026) [FLAC 24-96]"
    pasta.mkdir()
    for numero in (1, 2):
        (pasta / f"0{numero}. Faixa {numero}.flac").write_bytes(f"audio{numero}".encode())
    return pasta


def _ganchos(pasta, chamadas, *, falhar_tags=False):
    async def baixar(item):
        chamadas.append(f"baixar{item.indice}")
        # Force sobrescreve a MESMA faixa, nunca cria cópia ao lado.
        alvo = pasta / f"0{item.indice}. Faixa {item.indice}.flac"
        alvo.write_bytes(f"audio{item.indice}-force".encode())

    async def pre_capa(item):
        chamadas.append(f"pre_capa{item.indice}")
        return b"capa"

    async def pre_letra(item):
        chamadas.append(f"pre_letra{item.indice}")
        return {"provedor": "Musixmatch", "sincronizada": True}

    async def entregar_capa(item, capa):
        chamadas.append(f"capa{item.indice}")
        (pasta / "cover.jpg").write_bytes(capa)

    async def entregar_letra(item, letra):
        chamadas.append(f"letra{item.indice}")
        (pasta / f"0{item.indice}. Faixa {item.indice}.lrc").write_text("[00:01.00]linha\n", encoding="utf-8")

    async def tags(item):
        chamadas.append(f"tags{item.indice}")
        if falhar_tags:
            raise RuntimeError("tags somente leitura")

    organizados = 0

    async def organizar(item):
        nonlocal organizados
        chamadas.append(f"organizar{item.indice}")
        organizados += 1
        if organizados == 2:  # renomear é do álbum, após a última faixa
            renomear_pasta_sem_marcador(str(pasta))

    return GanchosPipeline(
        pre_capa=pre_capa,
        pre_letra=pre_letra,
        baixar=baixar,
        entregar_capa=entregar_capa,
        entregar_letra=entregar_letra,
        tags=tags,
        organizar=organizar,
    )


def test_baixar_mesmo_album_incompleto_completa_sem_rebaixar_audio(tmp_path):
    pasta = _album_incompleto(tmp_path)
    assert pasta_existente_estado(str(tmp_path), pasta.name) == str(pasta)
    chamadas: list[str] = []
    itens = [ItemPlano(i, existente="incompleto", grupo_capa="album-1", dados=str(pasta)) for i in (1, 2)]
    resultados = asyncio.run(executar_pipeline(itens, _ganchos(pasta, chamadas), workers=2))
    assert [r.estado for r in resultados] == ["pronta", "pronta"]
    # Áudio existente não baixa de novo; capa é uma busca do álbum.
    assert not any(c.startswith("baixar") for c in chamadas)
    assert chamadas.count("pre_capa1") + chamadas.count("pre_capa2") == 1
    final = tmp_path / "Artista - Álbum (2026) [FLAC 24-96]"
    assert not pasta.exists() and final.is_dir()
    assert (final / "01. Faixa 1.flac").read_bytes() == b"audio1"
    assert (final / "02. Faixa 2.flac").read_bytes() == b"audio2"
    assert (final / "cover.jpg").read_bytes() == b"capa"
    assert (final / "01. Faixa 1.lrc").exists() and (final / "02. Faixa 2.lrc").exists()
    assert selecionar_retry(resultados) == []

    # Rodar de novo já completo: pula tudo, sem duplicar nada.
    chamadas.clear()
    itens = [ItemPlano(i, existente="completo", grupo_capa="album-1") for i in (1, 2)]
    resultados = asyncio.run(executar_pipeline(itens, _ganchos(final, chamadas), workers=2))
    assert [r.estado for r in resultados] == ["ja_existia", "ja_existia"]
    assert chamadas == []
    assert sorted(p.name for p in tmp_path.iterdir()) == [final.name]


def test_retry_so_parcial_e_force_sem_duplicar(tmp_path):
    pasta = _album_incompleto(tmp_path)
    chamadas: list[str] = []
    itens = [ItemPlano(i, existente="incompleto", grupo_capa="album-1") for i in (1, 2)]
    resultados = asyncio.run(executar_pipeline(itens, _ganchos(pasta, chamadas, falhar_tags=True), workers=2))
    assert [r.estado for r in resultados] == ["parcial", "parcial"]
    assert selecionar_retry(resultados) == [1, 2]
    assert not any(c.startswith("baixar") for c in chamadas)

    # Force: rebaixa por cima da mesma faixa/pasta, sem cópia nova.
    # O destino é resolvido de novo (a pasta já perdeu o marcador).
    pasta = Path(pasta_existente_estado(str(tmp_path), pasta.name))
    chamadas.clear()
    itens = [ItemPlano(i, existente="incompleto", forcar=True, grupo_capa="album-1") for i in (1, 2)]
    resultados = asyncio.run(executar_pipeline(itens, _ganchos(pasta, chamadas), workers=2))
    assert [r.estado for r in resultados] == ["pronta", "pronta"]
    assert sorted(c for c in chamadas if c.startswith("baixar")) == ["baixar1", "baixar2"]
    final = tmp_path / "Artista - Álbum (2026) [FLAC 24-96]"
    assert sorted(p.name for p in tmp_path.iterdir()) == [final.name]
    assert sorted(p.name for p in final.glob("*.flac")) == [
        "01. Faixa 1.flac",
        "02. Faixa 2.flac",
    ]
    assert (final / "01. Faixa 1.flac").read_bytes() == b"audio1-force"


def test_pasta_existente_prefere_incompleta_e_reconhece_variante(tmp_path):
    # Limpa + incompleta ao mesmo tempo: a incompleta é a retomada,
    # senão o áudio já entregue fica órfão e o download duplica/pula.
    (tmp_path / "Álbum [FLAC 24-96]").mkdir()
    incompleta = tmp_path / "[INCOMPLETE] Álbum [FLAC 24-96]"
    incompleta.mkdir()
    assert pasta_existente_estado(str(tmp_path), "Álbum [FLAC 24-96]") == str(incompleta)

    # Variante caixa/espaço do marcador em disco é o mesmo álbum.
    outro = tmp_path / "outro"
    outro.mkdir()
    variante = outro / "[incomplete]Álbum [FLAC 24-96]"
    variante.mkdir()
    assert pasta_existente_estado(str(outro), "Álbum [FLAC 24-96]") == str(variante)
    # Sem variante nenhuma, None (não inventa pasta).
    assert pasta_existente_estado(str(outro), "Outro Álbum") is None


def test_marcador_so_sai_com_auditoria_completa_letras_tags_capa_booklet(tmp_path):
    # Reforço do Eduardo: tirou o INCOMPLETE sendo que nem deveria.
    # Cada parte não provada (False ou não conferida) mantém o
    # marcador e o desfecho é parcial, nunca sucesso limpo.
    completa = CompletudeAlbum(letras=True, tags=True, capa=True, booklet=True)
    assert completa.completo and completa.faltando == ()
    for campo in ("letras", "tags", "capa", "booklet"):
        for valor in (False, None):
            auditoria = dataclasses.replace(completa, **{campo: valor})
            assert not auditoria.completo and auditoria.faltando == (campo,)
            pasta = tmp_path / campo / str(valor) / "[INCOMPLETE] Álbum"
            pasta.mkdir(parents=True)
            final, completo = finalizar_pasta_album(str(pasta), auditoria)
            assert not completo and final == str(pasta) and pasta.is_dir()

    # Sem auditoria nenhuma (None/dict parcial) também não promove.
    pasta = tmp_path / "sem-auditoria" / "[INCOMPLETE] Álbum"
    pasta.mkdir(parents=True)
    assert finalizar_pasta_album(str(pasta), None) == (str(pasta), False)
    assert finalizar_pasta_album(str(pasta), {"letras": True, "tags": True}) == (str(pasta), False)

    # Auditoria completa promove uma vez só.
    final, completo = finalizar_pasta_album(str(pasta), completa)
    assert completo and final == str(pasta.parent / "Álbum")
    assert finalizar_pasta_album(final, completa) == (final, True)


def test_incompleto_restaura_marcador_em_pasta_limpa_e_em_curso(tmp_path):
    # Marcador tirado antes da hora: finalizar incompleto restaura.
    limpa = tmp_path / "Álbum"
    limpa.mkdir()
    (limpa / "01. Faixa.flac").write_bytes(b"audio")
    final, completo = finalizar_pasta_album(
        str(limpa), CompletudeAlbum(letras=True, tags=True, capa=True, booklet=False)
    )
    assert not completo
    assert final == str(tmp_path / "[INCOMPLETE] Álbum")
    assert (tmp_path / "[INCOMPLETE] Álbum" / "01. Faixa.flac").read_bytes() == b"audio"
    # Restaurar de novo não duplica marcador.
    assert marcar_pasta_incompleta(final) == final

    # Rodada que terminou incompleta: IN PROGRESS vira INCOMPLETE.
    em_curso = tmp_path / "outro" / "[IN PROGRESS] Álbum"
    em_curso.mkdir(parents=True)
    final, completo = finalizar_pasta_album(str(em_curso), CompletudeAlbum(tags=True))
    assert not completo and final == str(em_curso.parent / "[INCOMPLETE] Álbum")

    # Colisão com destino com conteúdo: não mescla/apaga, mantém
    # marcada e parcial mesmo com auditoria completa.
    base = tmp_path / "colisao"
    incompleta = base / "[INCOMPLETE] Álbum"
    incompleta.mkdir(parents=True)
    (incompleta / "01. Faixa.flac").write_bytes(b"novo")
    destino = base / "Álbum"
    destino.mkdir()
    (destino / "01. Faixa.flac").write_bytes(b"antigo")
    completa = CompletudeAlbum(letras=True, tags=True, capa=True, booklet=True)
    assert finalizar_pasta_album(str(incompleta), completa) == (str(incompleta), False)
    assert (destino / "01. Faixa.flac").read_bytes() == b"antigo"
