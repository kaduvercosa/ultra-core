"""Cache compartilhado em arquivo, com TTL e sem segredo.

Um arquivo JSON por entrada na pasta de cache nativa
(:func:`ultra_core.plataforma.pasta_cache_nativa`), gravado com
``atomic_writer``: qobuz e tidal leem o mesmo cache (capa, gênero,
metadado público) sem um corromper a leitura do outro no meio da
gravação. Chave que parece credencial é recusada -- cache é
descartável e compartilhado, segredo não mora aqui.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from ultra_core.auxiliares.arquivos import atomic_write_json, safe_remove
from ultra_core.plataforma import hash_chave, pasta_cache_nativa

__all__ = ["CacheCompartilhado"]

_SENSIVEL = re.compile(r"(token|password|senha|secret|cookie|auth|credential)", re.IGNORECASE)


class CacheCompartilhado:
    """Cache JSON por chave, com expiração e escrita atômica."""

    def __init__(self, pasta: str | None = None, *, app: str = "ultra-dl") -> None:
        self.pasta = pasta or pasta_cache_nativa(app)

    def _caminho(self, chave: str) -> str:
        if _SENSIVEL.search(chave):
            raise ValueError(f"chave de cache parece credencial e não entra no cache: {chave!r}")
        return os.path.join(self.pasta, f"{hash_chave(chave)}.json")

    def obter(self, chave: str, *, agora: float | None = None) -> Any | None:
        """Valor da ``chave`` ou ``None`` (ausente, expirado ou ilegível)."""
        caminho = self._caminho(chave)
        try:
            with open(caminho, encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
        except (OSError, ValueError):
            return None
        if not isinstance(dados, dict) or "valor" not in dados:
            return None
        expira = dados.get("expira")
        momento = time.time() if agora is None else agora
        if isinstance(expira, (int, float)) and momento >= expira:
            safe_remove(caminho)
            return None
        return dados["valor"]

    def gravar(
        self, chave: str, valor: Any, *, ttl_segundos: float = 3600, agora: float | None = None
    ) -> str:
        """Grava ``valor`` (JSON) com TTL; devolve o caminho do arquivo."""
        caminho = self._caminho(chave)
        momento = time.time() if agora is None else agora
        # Cache é regenerável: sem fsync (o rename atômico já impede
        # leitura parcial; perder a entrada numa queda só custa
        # buscar de novo). fsync fica para o que é contrato --
        # relatório, config, diário.
        atomic_write_json(
            caminho,
            {"chave": chave, "criado": momento, "expira": momento + ttl_segundos, "valor": valor},
            fsync=False,
        )
        return caminho

    def obter_lote(
        self, chaves: Any, *, agora: float | None = None
    ) -> dict[str, Any]:
        """``obter`` de várias chaves: ``{chave: valor}`` só das presentes."""
        resultado: dict[str, Any] = {}
        for chave in chaves:
            valor = self.obter(chave, agora=agora)
            if valor is not None:
                resultado[chave] = valor
        return resultado

    def gravar_lote(
        self,
        valores: Any,
        *,
        ttl_segundos: float = 3600,
        agora: float | None = None,
    ) -> int:
        """Grava um dict ``{chave: valor}`` de uma vez; devolve quantos."""
        total = 0
        for chave, valor in dict(valores).items():
            self.gravar(chave, valor, ttl_segundos=ttl_segundos, agora=agora)
            total += 1
        return total

    def apagar(self, chave: str) -> bool:
        return safe_remove(self._caminho(chave))

    def limpar_expirados(self, *, agora: float | None = None) -> int:
        """Remove entradas expiradas/ilegíveis; devolve quantas saíram."""
        momento = time.time() if agora is None else agora
        removidos = 0
        try:
            with os.scandir(self.pasta) as entradas:
                nomes = [e.name for e in entradas if e.is_file()]
        except OSError:
            return 0
        for nome in nomes:
            if not nome.endswith(".json"):
                continue
            caminho = os.path.join(self.pasta, nome)
            try:
                with open(caminho, encoding="utf-8") as arquivo:
                    dados = json.load(arquivo)
                expira = dados.get("expira") if isinstance(dados, dict) else None
                vencido = not isinstance(expira, (int, float)) or momento >= expira
            except (OSError, ValueError):
                vencido = True
            if vencido and safe_remove(caminho):
                removidos += 1
        return removidos
