"""Vocabulário de serviço da biblioteca: o que muda de um programa p/ outro.

O núcleo não conhece Qobuz nem Tidal. Quem chama descreve o próprio
vocabulário (valor de ``source`` gravado no catálogo/sentinela, chaves de
tag que guardam o ID do álbum e nome do arquivo do banco de dedup) e o
resto -- schema, migração, nomes, scan -- é um só para os dois programas.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VocabularioBiblioteca:
    """O específico de cada serviço dentro da biblioteca compartilhada.

    - ``source``: valor gravado em ``albums.source``/``sync_runs.source`` e
      no campo ``source`` da sentinela (ex.: ``"qobuz"``, ``"tidal"``).
    - ``chaves_id_album``: chaves de tag, em ordem de preferência, que
      guardam o ID do álbum no serviço (ex.: ``("QOBUZALBUMID",)`` ou
      ``("TIDALALBUMID",)``; o qobuz também lê a legada ``QDL_ALBUM_ID``).
      O scan só lê estas chaves: ID de outro serviço não casa com o
      catálogo deste.
    - ``nome_arquivo_dedup``: nome do banco de dedup dentro da pasta de
      downloads (``qobuz_dl.db``/``tidal_dl.db`` -- mantidos por programa,
      para não misturar os registros dos dois na mesma pasta).
    - ``qualidade_padrao_legado``: qualidade assumida ao migrar um banco
      de dedup v1 (só ``id``, sem coluna de qualidade); o qobuz usava 27.
    """

    source: str
    chaves_id_album: tuple[str, ...] = ()
    nome_arquivo_dedup: str = "downloads.db"
    qualidade_padrao_legado: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "source", str(self.source).strip().lower())
        object.__setattr__(
            self,
            "chaves_id_album",
            tuple(str(c).strip().upper() for c in self.chaves_id_album if str(c).strip()),
        )
