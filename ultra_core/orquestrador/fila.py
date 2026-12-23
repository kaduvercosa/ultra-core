"""Fila unificada: links dos dois programas numa fila só, em JSON.

Item guarda ``tentativas``/``ultimo_erro`` quando o ``fila rodar
--tentativas N`` falha: a próxima rodada sabe que já tentou, e o
item nunca some por falha (só sai concluído ou removido à mão).
Gravação sempre atômica (``atomic_write_json``). Concluir e
registrar falhas de um lote inteiro é uma leitura + uma gravação só
(``concluir`` indexado por ID/conteúdo, ``registrar_falhas`` em
lote): rodar a fila não relê nem regrava o arquivo por item.
"""

from __future__ import annotations

import json
import os
import time
import uuid

from ultra_core.auxiliares.arquivos import atomic_write_json
from ultra_core.orquestrador.config import caminho_fila
from ultra_core.orquestrador.exceptions import ErroUso


def ler(caminho: str | None = None) -> list[dict[str, object]]:
    caminho = caminho or caminho_fila()
    if not os.path.isfile(caminho):
        return []
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            dados = json.load(arquivo)
    except (OSError, ValueError):
        return []
    if not isinstance(dados, list):
        return []
    return [item for item in dados if isinstance(item, dict) and item.get("referencia")]


def _gravar(itens: list[dict[str, object]], caminho: str) -> None:
    atomic_write_json(caminho, itens)


def adicionar(
    referencias: list[str],
    flags: list[str],
    caminho: str | None = None,
    *,
    em: str = "",
) -> int:
    caminho = caminho or caminho_fila()
    itens = ler(caminho)
    for referencia in referencias:
        item: dict[str, object] = {
            "id": uuid.uuid4().hex,
            "referencia": referencia,
            "flags": list(flags),
        }
        if em:
            item["em"] = em
        itens.append(item)
    _gravar(itens, caminho)
    return len(itens)


def remover(indice: int, caminho: str | None = None) -> dict[str, object]:
    caminho = caminho or caminho_fila()
    itens = ler(caminho)
    if not 1 <= indice <= len(itens):
        raise ErroUso(f"item {indice} não existe na fila (ela tem {len(itens)})")
    removido = itens.pop(indice - 1)
    _gravar(itens, caminho)
    return removido


def limpar(caminho: str | None = None) -> int:
    caminho = caminho or caminho_fila()
    total = len(ler(caminho))
    _gravar([], caminho)
    return total


def _chave_item(item: dict[str, object]) -> tuple[str, str]:
    """Identidade estável do item: ID, ou conteúdo canônico (legado)."""
    if item.get("id"):
        return ("id", str(item["id"]))
    return ("conteudo", json.dumps(item, ensure_ascii=False, sort_keys=True, default=str))


def concluir(concluidos: list[dict[str, object]], caminho: str | None = None) -> None:
    """Remove só os concluídos da fila atual.

    Item adicionado por outra sessão durante o download não está na
    leitura inicial e sobrevive: a remoção é por ID estável (ou pelo
    conteúdo exato, para itens antigos sem ID), nunca sobrescrevendo
    a fila inteira com a leitura velha. Indexado por chave: concluir
    N itens de uma fila de M é O(N+M), não N*M com ``remove`` em
    lista a cada acerto. Duplicatas de mesma chave saem uma a uma,
    na ordem, como antes.
    """
    if not concluidos:
        return
    caminho = caminho or caminho_fila()
    atuais = ler(caminho)
    pendentes: dict[tuple[str, str], int] = {}
    for candidato in concluidos:
        chave = _chave_item(candidato)
        pendentes[chave] = pendentes.get(chave, 0) + 1
    restantes: list[dict[str, object]] = []
    for item in atuais:
        chave = _chave_item(item)
        if pendentes.get(chave):
            pendentes[chave] -= 1
        else:
            restantes.append(item)
    if len(restantes) != len(atuais):
        _gravar(restantes, caminho)


def registrar_falhas(
    falhas: list[tuple[dict[str, object], int]],
    caminho: str | None = None,
    *,
    quantidade: int = 1,
) -> list[int]:
    """``registrar_falha`` em lote: uma leitura e uma gravação só.

    ``falhas`` é ``[(item, codigo), ...]``; devolve o total de
    tentativas de cada um, na ordem (0 quando o item não está mais
    na fila). Casa pelo ID estável (ou, nos itens antigos sem ID,
    pela referência, como sempre): item de outra sessão não é
    tocado e ``tentativas``/``ultimo_erro``/``ultima_tentativa``
    são preservados/atualizados igual ao um-a-um.
    """
    if not falhas:
        return []
    caminho = caminho or caminho_fila()
    atuais = ler(caminho)
    por_id: dict[str, dict[str, object]] = {}
    por_referencia: dict[object, dict[str, object]] = {}
    for item_atual in atuais:
        if item_atual.get("id"):
            por_id.setdefault(str(item_atual["id"]), item_atual)
        else:
            por_referencia.setdefault(item_atual.get("referencia"), item_atual)
    agora = int(time.time())
    totais: list[int] = []
    mudou = False
    for item, codigo in falhas:
        atual: dict[str, object] | None = (
            por_id.get(str(item["id"]))
            if item.get("id")
            else por_referencia.get(item.get("referencia"))
        )
        if atual is None:
            totais.append(0)
            continue
        anteriores = atual.get("tentativas")
        tentativas = (anteriores if isinstance(anteriores, int) else 0) + max(1, quantidade)
        atual["tentativas"] = tentativas
        atual["ultimo_erro"] = codigo
        atual["ultima_tentativa"] = agora
        totais.append(tentativas)
        mudou = True
    if mudou:
        _gravar(atuais, caminho)
    return totais


def registrar_falha(
    item: dict[str, object],
    codigo: int,
    caminho: str | None = None,
    *,
    quantidade: int = 1,
) -> int:
    """Marca a falha no item da fila atual; devolve o total de tentativas.

    Casa pelo ID estável (ou conteúdo exato nos itens antigos), igual
    ao :func:`concluir`: item de outra sessão não é tocado.
    """
    return registrar_falhas([(item, codigo)], caminho, quantidade=quantidade)[0]
