"""Fila unificada: links dos dois programas numa fila só, em JSON.

Item guarda ``tentativas``/``ultimo_erro`` quando o ``fila rodar
--tentativas N`` falha: a próxima rodada sabe que já tentou, e o
item nunca some por falha (só sai concluído ou removido à mão).
Gravação sempre atômica (``atomic_write_json``).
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


def concluir(concluidos: list[dict[str, object]], caminho: str | None = None) -> None:
    """Remove só os concluídos da fila atual.

    Item adicionado por outra sessão durante o download não está na
    leitura inicial e sobrevive: a remoção é por ID estável (ou pelo
    conteúdo exato, para itens antigos sem ID), nunca sobrescrevendo
    a fila inteira com a leitura velha.
    """
    caminho = caminho or caminho_fila()
    atuais = ler(caminho)
    pendentes = list(concluidos)
    restantes: list[dict[str, object]] = []
    for item in atuais:
        achado = None
        for candidato in pendentes:
            if item.get("id") and item.get("id") == candidato.get("id"):
                achado = candidato
                break
            if not item.get("id") and item == candidato:
                achado = candidato
                break
        if achado is None:
            restantes.append(item)
        else:
            pendentes.remove(achado)
    _gravar(restantes, caminho)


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
    caminho = caminho or caminho_fila()
    atuais = ler(caminho)
    tentativas = 0
    for atual in atuais:
        mesmo = (
            atual.get("id") and atual.get("id") == item.get("id")
        ) or (not atual.get("id") and atual.get("referencia") == item.get("referencia"))
        if mesmo:
            anteriores = atual.get("tentativas")
            tentativas = (anteriores if isinstance(anteriores, int) else 0) + max(1, quantidade)
            atual["tentativas"] = tentativas
            atual["ultimo_erro"] = codigo
            atual["ultima_tentativa"] = int(time.time())
            break
    if tentativas:
        _gravar(atuais, caminho)
    return tentativas
