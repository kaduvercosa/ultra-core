"""Orquestrador ``udl``/``ultra-dl``: comando único dos programas ultra.

Exceção estreita e documentada à regra "o núcleo não conhece os
serviços": só este subpacote conhece os hosts e os nomes de comando
dos clientes Qobuz, Tidal e Deezer, e só para rotear. Ele não baixa, não lê
credencial, não fala com API nenhuma e não duplica lógica de
download -- quem baixa continua sendo o cliente Qobuz, Tidal ou Deezer instalado, chamado como subprocesso com repasse fiel
de comandos e flags.

É entry point opcional do pacote: ``import ultra_core`` não importa
este subpacote, e quem só usa a biblioteca não paga nada por ele. O
comando chega junto porque os dois programas já dependem do núcleo.
"""

from ultra_core.orquestrador.referencia import (
    PROGRAMAS,
    QOBUZ,
    TIDAL,
    DEEZER,
    Referencia,
    agrupar,
    eh_isrc,
    rotear,
)

__all__ = [
    "PROGRAMAS",
    "QOBUZ",
    "TIDAL",
    "DEEZER",
    "Referencia",
    "agrupar",
    "eh_isrc",
    "rotear",
]
