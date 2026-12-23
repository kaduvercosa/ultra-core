"""Reexport do registro do COMMENT (``ultra_core.comentario``).

O registro mora no topo do pacote, puro (só stdlib), para o motor de
letras e a UI importarem sem arrastar mutagen/tags; aqui ele ganha o
endereço esperado junto das tags. A API é a mesma, sem cópia.
"""

from ultra_core.comentario import *  # noqa: F403
from ultra_core.comentario import __all__ as __all__
