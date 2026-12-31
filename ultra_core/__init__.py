"""ultra-core: núcleo compartilhado dos clientes Qobuz, Tidal e Deezer."""

import os as _os
import sys as _sys

# Modo Atalho do iOS pela porta do udl: avisar o iOS já na partida,
# igual aos irmãos -- importar o orquestrador, ler a fila e sondar o
# programa dono levam segundos e o Long Command sem `progress` dá
# timeout em 0%. Só a porta do udl liga aqui (`udl`/`ultra-dl` ou
# `ULTRA_DL_ATALHO=1` explícito): em `python3 -m ultra_core` o
# `sys.argv[0]` ainda é `-m` quando o pacote importa, então quem
# liga é o `ultra_core/__main__.py`, antes de importar a CLI.
# Importar o núcleo como biblioteca de um irmão nunca emite banner
# por cima do dele.
_argv0 = _os.path.basename(_sys.argv[0]) if _sys.argv else ""
_porta_udl = _argv0 in ("udl", "ultra-dl", "udl.exe", "ultra-dl.exe") or (
    _os.environ.get("ULTRA_DL_ATALHO", "").strip() == "1"
)
if _porta_udl and (
    "--atalho" in _sys.argv
    or "--atalho-json" in _sys.argv
    or _os.environ.get("ULTRA_DL_ATALHO", "").strip() == "1"
):
    from . import _partida

    # Só comando que baixa liga: consulta/simulação com o ambiente
    # herdado não emite banner nem andamento falso (igual irmãos).
    if _partida.comando_baixa(_sys.argv[1:]):
        _partida.ligar()

__version__ = "0.10.9"
