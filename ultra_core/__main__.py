"""``python3 -m ultra_core``: mesmo orquestrador do comando ``udl``.

No a-Shell, antes de reinstalar o pacote editável, o entry point
``udl`` pode ainda não existir no PATH; executar o pacote como módulo
chega à mesma CLI sem depender do script gerado na instalação.
"""

from ultra_core.orquestrador.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
