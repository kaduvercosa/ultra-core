"""Arquivos auxiliares do download, compartilhados pelos dois programas.

O que acompanha o álbum além dos áudios, igual no Qobuz e no Tidal:
``<Álbum> - Tracklist.txt`` (``tracklist``), ``.report.json`` +
``report.html`` e ``collection_index.jsonl`` (``relatorio`` +
``report_viewer``), com escrita atômica (``arquivos``). Extraído do
qobuz-dl-ultra (``postprocess``/``report_viewer``/booklet do downloader);
ligar/desligar é pelas chaves comuns ``no_credits`` (tracklist) -- o
relatório é sempre gerado, como no qobuz.
"""

from ultra_core.auxiliares import arquivos, destinos, relatorio, report_viewer, tracklist
from ultra_core.auxiliares.relatorio import REPORT_FILENAME
from ultra_core.auxiliares.tracklist import (
    anexar_letras,
    caminho_tracklist,
    gerar_tracklist,
)

__all__ = [
    "REPORT_FILENAME",
    "anexar_letras",
    "arquivos",
    "caminho_tracklist",
    "destinos",
    "gerar_tracklist",
    "relatorio",
    "report_viewer",
    "tracklist",
]
