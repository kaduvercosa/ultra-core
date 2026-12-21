"""GET com teto de tamanho, abortando em streaming antes do corpo inteiro.

Quem baixa JSON da Apple ou a imagem da prova de identidade só aceita
respostas até um limite. Com ``client.get`` o corpo inteiro já chegou
(e já ocupou memória) quando o tamanho é conferido -- um servidor
bugado ou hostil podia mandar centenas de MB para uma imagem de
300px. Aqui a resposta é lida em pedaços e a leitura para (fechando
a resposta) assim que o teto é passado; o ``Content-Length``, quando
vem e já passa do teto, aborta antes de ler o primeiro byte.

Cliente sem ``stream`` (sessão injetada antiga, fake de teste só com
``get``/``head``) continua funcionando pelo caminho de antes: ``get``
e conferência do tamanho depois -- sem a economia de rede, mas sem
quebrar a interface que os programas já injetam.

Só biblioteca padrão: nada de importar httpx aqui (quem chama já tem
o cliente; este módulo só conversa com a interface dele).
"""

from __future__ import annotations

import inspect
import json
from typing import Any

_PEDACO = 64 * 1024


def _content_length(resposta: Any) -> int | None:
    """``Content-Length`` da resposta, se vier e for um número válido."""
    headers = getattr(resposta, "headers", None) or {}
    try:
        valor = headers.get("content-length") or headers.get("Content-Length")
    except AttributeError:
        return None
    if valor is None:
        return None
    try:
        tamanho = int(valor)
    except (TypeError, ValueError):
        return None
    return tamanho if tamanho >= 0 else None


async def get_limitado(
    client: Any,
    url: str,
    limite: int,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    timeout: float = 8,
    follow_redirects: bool | None = None,
) -> tuple[int, bytes | None]:
    """``(status, corpo)``; corpo ``None`` quando passa de ``limite`` bytes.

    Exceções de rede sobem como subiriam no ``client.get`` -- quem
    chama decide se viram "sem resposta" ou erro registrado.
    """
    kwargs: dict[str, Any] = {"headers": headers, "timeout": timeout}
    if params is not None:
        kwargs["params"] = params
    if follow_redirects is not None:
        kwargs["follow_redirects"] = follow_redirects

    stream = getattr(client, "stream", None)
    if callable(stream):
        contexto = stream("GET", url, **kwargs)
        if inspect.isawaitable(contexto):
            contexto = await contexto
        async with contexto as resposta:
            status = getattr(resposta, "status_code", 0)
            if status != 200:
                return status, None
            declarado = _content_length(resposta)
            if declarado is not None and declarado > limite:
                # Nem começa a ler: sair do contexto fecha a resposta.
                return status, None
            aiter_bytes = getattr(resposta, "aiter_bytes", None)
            if not callable(aiter_bytes):
                conteudo = getattr(resposta, "content", b"") or b""
                return status, conteudo if len(conteudo) <= limite else None
            partes: list[bytes] = []
            total = 0
            async for pedaco in aiter_bytes(_PEDACO):
                if not pedaco:
                    continue
                total += len(pedaco)
                if total > limite:
                    # Aborta aqui: o resto do corpo nunca é lido.
                    return status, None
                partes.append(pedaco)
            return status, b"".join(partes)

    resposta = await client.get(url, **kwargs)
    status = getattr(resposta, "status_code", 0)
    if status != 200:
        return status, None
    declarado = _content_length(resposta)
    if declarado is not None and declarado > limite:
        return status, None
    conteudo = getattr(resposta, "content", b"") or b""
    return status, conteudo if len(conteudo) <= limite else None


async def get_json_limitado(
    client: Any,
    url: str,
    limite: int,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    timeout: float = 8,
    follow_redirects: bool | None = None,
) -> tuple[int, Any, bool]:
    """``(status, dados, estourou)``: JSON com o mesmo teto em streaming.

    Sem ``stream`` no cliente, vale a interface histórica da resposta
    injetada (``status_code``/``headers``/``content``/``json()``): o
    tamanho declarado/presente é conferido antes e os dados vêm do
    ``json()`` -- fake de teste que separa ``content`` de ``json()``
    continua funcionando como antes.
    """
    if callable(getattr(client, "stream", None)):
        status, corpo = await get_limitado(
            client,
            url,
            limite,
            params=params,
            headers=headers,
            timeout=timeout,
            follow_redirects=follow_redirects,
        )
        if status != 200:
            return status, None, False
        if corpo is None:
            return status, None, True
        return status, json.loads(corpo), False

    kwargs: dict[str, Any] = {"headers": headers, "timeout": timeout}
    if params is not None:
        kwargs["params"] = params
    if follow_redirects is not None:
        kwargs["follow_redirects"] = follow_redirects
    resposta = await client.get(url, **kwargs)
    status = getattr(resposta, "status_code", 0)
    if status != 200:
        return status, None, False
    declarado = _content_length(resposta)
    conteudo = getattr(resposta, "content", b"") or b""
    if (declarado is not None and declarado > limite) or len(conteudo) > limite:
        return status, None, True
    return status, resposta.json(), False
