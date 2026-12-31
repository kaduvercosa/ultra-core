"""``python3 -m ultra_core``: mesmo orquestrador do comando ``udl``.

No a-Shell, antes de reinstalar o pacote editável, o entry point
``udl`` pode ainda não existir no PATH; executar o pacote como módulo
chega à mesma CLI sem depender do script gerado na instalação.

Modo Atalho: a partida liga aqui, ANTES de importar a CLI -- quando
o pacote (``ultra_core/__init__.py``) importa, ``sys.argv[0]`` ainda
é ``-m`` e a detecção da porta do udl não enxerga o ``__main__``;
sem isto o banner não ligava e o Long Command dava timeout em 0%.
"""

import os
import sys

if (
    "--atalho" in sys.argv
    or "--atalho-json" in sys.argv
    or os.environ.get("ULTRA_DL_ATALHO", "").strip() == "1"
):
    from ultra_core import _partida

    if _partida.comando_baixa(sys.argv[1:]):
        _partida.ligar()

from ultra_core.orquestrador.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
