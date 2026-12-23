"""Compatibilidade: a fila do udl é a fila única compartilhada.

A implementação mora em ``ultra_core.fila`` (dono canônico, usado
pelos três programas). Este módulo preserva a API antiga do
orquestrador -- ``ler``/``adicionar``/``remover``/``limpar``/
``concluir``/``registrar_falha(s)`` com itens em dict -- sobre a fila
compartilhada, para quem já importava daqui não quebrar.

Com ``caminho`` explícito apontando para um arquivo ``.json``, vale o
formato antigo do ``fila.json`` (leitura/gravação atômica da lista
inteira), como antes: é o caminho de migração e dos testes de
desempenho do lote. Sem caminho (ou com uma pasta), é a fila
compartilhada de verdade.
"""

from __future__ import annotations

import json
import os
import time
import uuid

from ultra_core.auxiliares.arquivos import atomic_write_json
from ultra_core.fila import FilaCompartilhada, Item
from ultra_core.orquestrador.config import caminho_fila
from ultra_core.orquestrador.exceptions import ErroUso
from ultra_core.orquestrador.referencia import rotear


def _eh_legado(caminho: str | None) -> bool:
    return caminho is not None and caminho.endswith(".json")


def _fila(caminho: str | None) -> FilaCompartilhada:
    if caminho is not None and not _eh_legado(caminho):
        return FilaCompartilhada(caminho)
    return FilaCompartilhada()


# ----------------------------------------------------------------------------
# Formato antigo (fila.json), preservado para caminho explícito
# ----------------------------------------------------------------------------
def _ler_legado(caminho: str) -> list[dict[str, object]]:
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


def _chave_item(item: dict[str, object]) -> tuple[str, str]:
    """Identidade estável do item: ID, ou conteúdo canônico (legado)."""
    if item.get("id"):
        return ("id", str(item["id"]))
    return ("conteudo", json.dumps(item, ensure_ascii=False, sort_keys=True, default=str))


def _concluir_legado(concluidos: list[dict[str, object]], caminho: str) -> None:
    if not concluidos:
        return
    atuais = _ler_legado(caminho)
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


def _registrar_falhas_legado(
    falhas: list[tuple[dict[str, object], int]],
    caminho: str,
    *,
    quantidade: int = 1,
) -> list[int]:
    if not falhas:
        return []
    atuais = _ler_legado(caminho)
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
            por_id.get(str(item["id"])) if item.get("id") else por_referencia.get(item.get("referencia"))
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


# ----------------------------------------------------------------------------
# API antiga sobre a fila compartilhada
# ----------------------------------------------------------------------------
def ler(caminho: str | None = None) -> list[dict[str, object]]:
    """Itens da fila (pendentes e falhos, ordem global) como dicts."""
    if _eh_legado(caminho):
        assert caminho is not None
        return _ler_legado(caminho)
    fila = _fila(caminho)
    return [item.para_dict() for item in fila.todos() if item.estado != "andamento"]


def adicionar(
    referencias: list[str],
    flags: list[str],
    caminho: str | None = None,
    *,
    em: str = "",
    perfil: str = "",
) -> int:
    """Adiciona referências e devolve o total da fila.

    Referência sem host inequívoco (ISRC/ID) usa ``em``; link com
    host roteia sozinho. Link já na fila não duplica.
    """
    if _eh_legado(caminho):
        assert caminho is not None
        itens = _ler_legado(caminho)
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
    fila = _fila(caminho)
    for referencia in referencias:
        programa = em
        if not programa:
            try:
                programa = rotear(referencia).programa
            except Exception:
                programa = ""
        extra: dict[str, object] = {"em": em} if em else {}
        fila.adicionar(referencia, programa=programa, perfil=perfil, flags=flags, dados_extra=extra)
    return len([item for item in fila.todos_sem_migrar() if item.estado != "andamento"])


def remover(indice: int, caminho: str | None = None) -> dict[str, object]:
    if _eh_legado(caminho):
        assert caminho is not None
        itens = _ler_legado(caminho)
        if not 1 <= indice <= len(itens):
            raise ErroUso(f"item {indice} não existe na fila (ela tem {len(itens)})")
        removido = itens.pop(indice - 1)
        _gravar(itens, caminho)
        return removido
    fila = _fila(caminho)
    todos = [item for item in fila.todos() if item.estado != "andamento"]
    if not 1 <= indice <= len(todos):
        raise ErroUso(f"item {indice} não existe na fila (ela tem {len(todos)})")
    item = todos[indice - 1]
    removido = item.para_dict()
    fila.concluir(item)  # remove o arquivo do item
    return removido


def limpar(caminho: str | None = None) -> int:
    if _eh_legado(caminho):
        assert caminho is not None
        total = len(_ler_legado(caminho))
        _gravar([], caminho)
        return total
    return _fila(caminho).limpar()


def concluir(concluidos: list[dict[str, object]], caminho: str | None = None) -> None:
    """Remove só os concluídos; adição concorrente sobrevive."""
    if not concluidos:
        return
    if _eh_legado(caminho):
        assert caminho is not None
        _concluir_legado(concluidos, caminho)
        return
    fila = _fila(caminho)
    ids = {str(item["id"]) for item in concluidos if item.get("id")}
    referencias = {
        str(item.get("referencia") or item.get("link"))
        for item in concluidos
        if not item.get("id") and (item.get("referencia") or item.get("link"))
    }
    for item in fila.todos_sem_migrar():
        if item.id in ids or item.link in referencias:
            fila.concluir(item)


def registrar_falhas(
    falhas: list[tuple[dict[str, object], int]],
    caminho: str | None = None,
    *,
    quantidade: int = 1,
) -> list[int]:
    """Marca as falhas em lote; devolve o total de tentativas de cada."""
    if not falhas:
        return []
    if _eh_legado(caminho):
        assert caminho is not None
        return _registrar_falhas_legado(falhas, caminho, quantidade=quantidade)
    fila = _fila(caminho)
    atuais = fila.todos_sem_migrar()
    por_id = {item.id: item for item in atuais}
    por_link: dict[str, Item] = {}
    for item in atuais:
        por_link.setdefault(item.link, item)
    totais: list[int] = []
    for dados, codigo in falhas:
        atual = (
            por_id.get(str(dados["id"]))
            if dados.get("id")
            else por_link.get(str(dados.get("referencia") or dados.get("link") or ""))
        )
        if atual is None:
            totais.append(0)
            continue
        totais.append(fila.falhar(atual, codigo=codigo, quantidade=quantidade))
    return totais


def registrar_falha(
    item: dict[str, object],
    codigo: int,
    caminho: str | None = None,
    *,
    quantidade: int = 1,
) -> int:
    """Marca a falha no item; devolve o total de tentativas."""
    return registrar_falhas([(item, codigo)], caminho, quantidade=quantidade)[0]


__all__ = [
    "adicionar",
    "caminho_fila",
    "concluir",
    "ler",
    "limpar",
    "registrar_falha",
    "registrar_falhas",
    "remover",
]
