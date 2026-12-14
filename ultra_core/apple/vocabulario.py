"""Vocabulário do serviço na busca de capa/links da Apple.

O núcleo não conhece Qobuz nem Tidal. Quem chama descreve o próprio
vocabulário (nome do serviço p/ as mensagens de recusa, variáveis de
ambiente do modo estrito e do diário de erros, pasta de config onde o
diário mora e como montar o título completo de uma faixa do serviço) e
o resto -- busca, prova de identidade, links -- é um só para os dois
programas, igual ao desenho de ``biblioteca.modelo``/``tags.modelo``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class VocabularioApple:
    """O específico de cada serviço dentro da capa Apple compartilhada.

    - ``nome_servico``: nome legível (``"Qobuz"``/``"Tidal"``), usado nas
      mensagens de recusa ("duração diferente (Qobuz 180s, Apple 200s)").
    - ``artigo``/``artigo_definido``/``preposicao``: concordância do nome
      nas frases ("da Qobuz"/"do Tidal", "a Qobuz"/"o Tidal",
      "na Qobuz"/"no Tidal").
    - ``env_modo``: variável que desliga a prova de identidade
      (``=normal``); cada programa mantém o nome histórico dele.
    - ``env_erros``: variável do diário de erros (``=off`` desliga,
      ``=/caminho.json`` troca o local).
    - ``pasta_config``: função que devolve a pasta de config do programa
      (onde o diário ``apple_cover_erros.json`` mora); ``None`` = diário
      desligado quando a variável não aponta um caminho.
    - ``titulo_faixa``: monta o título completo de uma faixa do serviço a
      partir do dict dela (título + versão, como a Apple junta); sem ela,
      vale ``item["title"]``.
    """

    nome_servico: str = "serviço"
    artigo: str = "do"
    artigo_definido: str = "o"
    preposicao: str = "no"
    env_modo: str = "ULTRA_APPLE_COVER_MATCH"
    env_erros: str = "ULTRA_APPLE_COVER_ERROS"
    pasta_config: Optional[Callable[[], Optional[str]]] = None
    titulo_faixa: Optional[Callable[[dict[str, Any]], str]] = None

    @property
    def do_servico(self) -> str:
        """``"da Qobuz"``/``"do Tidal"``."""
        return f"{self.artigo} {self.nome_servico}"

    @property
    def o_servico(self) -> str:
        """``"a Qobuz"``/``"o Tidal"``."""
        return f"{self.artigo_definido} {self.nome_servico}"

    @property
    def no_servico(self) -> str:
        """``"na Qobuz"``/``"no Tidal"``."""
        return f"{self.preposicao} {self.nome_servico}"


# Vocabulário neutro (sem programa): mensagens genéricas e diário desligado.
VOCABULARIO_PADRAO = VocabularioApple()


def vocabulario_de(vocabulario: Optional[VocabularioApple]) -> VocabularioApple:
    """O vocabulário pedido, ou o neutro quando ninguém descreveu o serviço."""
    return vocabulario if vocabulario is not None else VOCABULARIO_PADRAO
