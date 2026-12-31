"""Clones irmãos dos programas ultra: descoberta validada, último recurso.

No a-Shell os programas vivem como clones editáveis lado a lado
(``~/ultra-core``, ``~/qobuz-dl-ultra``, ``~/tidal-dl-ultra`` e
``~/deezer-dl-ultra``), muitas vezes sem executável no PATH e sem
módulo registrado neste interpretador. Sem esta descoberta, a fila
compartilhada enxergava os itens, mas o ``udl`` tratava o programa
dono como ausente e não conseguia baixar/delegar.

Ordem (quem vence continua vencendo): executável explícito
(config/ambiente), comando no PATH e módulo instalado resolvem
antes; só então o clone entra. Candidatos, nesta ordem:

1. irmão do clone do ultra-core (``<pai do ultra-core>/<programa>``),
   só quando a raiz de onde o ``ultra_core`` importa é mesmo um clone
   do ultra-core (``pyproject.toml`` com ``name = "ultra-core"`` e
   ``ultra_core/__init__.py``) -- instalado em ``site-packages`` não
   gera candidato irmão;
2. ``~/<programa>`` (a casa do usuário).

Nunca a pasta atual: clone plantado no cwd não executa. Candidato só
vale validado -- ``pyproject.toml`` com o nome do pacote na seção
``[project]`` e os marcadores do pacote (``__init__.py``,
``__main__.py`` e o módulo leve de fila) --, então pasta homônima
qualquer não vira programa. Quem chama roda o filho com
``PYTHONPATH`` = clone + raiz do ultra-core (nesta ordem, antes do
herdado): o pacote do programa vem do clone e o ``ultra_core`` é o
mesmo deste processo, sem depender de instalação editável registrada.

Módulo leve de propósito (só biblioteca padrão): a fila
compartilhada importa daqui para a rota de nome sem puxar o
orquestrador inteiro.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping

_PACOTE_ULTRA = "ultra-core"
# programa -> (pacote, módulo, módulo leve de fila)
_PROGRAMAS: dict[str, tuple[str, str, str]] = {
    "qobuz": ("qobuz-dl-ultra", "qobuz_dl", "qobuz_dl.auxiliares.fila"),
    "tidal": ("tidal-dl-ultra", "tidal_dl", "tidal_dl.auxiliares.fila"),
    "deezer": ("deezer-dl-ultra", "deezer_dl", "deezer_dl.fila"),
}
_SECAO = re.compile(r"^\s*\[([^\]]+)\]\s*(?:#.*)?$")
_NOME = re.compile(r"""^\s*name\s*=\s*["']([^"']+)["']""")


def _marcadores(modulo: str, modulo_fila: str) -> tuple[str, ...]:
    partes_fila = modulo_fila.split(".")
    return (
        os.path.join(modulo, "__init__.py"),
        os.path.join(modulo, "__main__.py"),
        os.path.join(*partes_fila) + ".py",
    )


def modulo_fila_clone(programa: str) -> str:
    """Módulo leve de fila do programa (contrato ``nome LINK``)."""
    return _PROGRAMAS[programa][2]


def raiz_ultra_core() -> str:
    """Raiz de onde o ``ultra_core`` importa (clone ou site-packages)."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def _normalizar(nome: str) -> str:
    return re.sub(r"[-_.]+", "-", nome).lower()


def _nome_projeto(caminho_pyproject: str) -> str:
    """``name`` da seção ``[project]`` do pyproject; "" se não houver.

    Leitura limitada e sem parser TOML (o Python 3.10 não tem
    ``tomllib``): só a seção ``[project]`` conta, então ``name`` de
    outra seção (autor, ferramenta) não valida clone nenhum.
    """
    try:
        with open(caminho_pyproject, encoding="utf-8", errors="replace") as arquivo:
            texto = arquivo.read(65536)
    except OSError:
        return ""
    na_secao = False
    for linha in texto.splitlines():
        secao = _SECAO.match(linha)
        if secao:
            na_secao = secao.group(1).strip() == "project"
            continue
        if na_secao:
            achado = _NOME.match(linha)
            if achado:
                return _normalizar(achado.group(1))
    return ""


def _validar(caminho: str, pacote: str, marcadores: tuple[str, ...]) -> str:
    """Caminho real do clone se ele for o pacote esperado; "" se não."""
    if not caminho:
        return ""
    real = os.path.realpath(os.path.expanduser(caminho))
    if not os.path.isdir(real):
        return ""
    if _nome_projeto(os.path.join(real, "pyproject.toml")) != _normalizar(pacote):
        return ""
    if not all(os.path.isfile(os.path.join(real, marcador)) for marcador in marcadores):
        return ""
    return real


def candidatos_clone(programa: str) -> list[str]:
    """Onde o clone do programa pode estar, em ordem (sem validar)."""
    pacote = _PROGRAMAS[programa][0]
    candidatos: list[str] = []
    raiz = raiz_ultra_core()
    if _validar(raiz, _PACOTE_ULTRA, (os.path.join("ultra_core", "__init__.py"),)):
        candidatos.append(os.path.join(os.path.dirname(raiz), pacote))
    casa = os.path.expanduser("~")
    if casa and casa != "~":
        candidatos.append(os.path.join(casa, pacote))
    unicos: list[str] = []
    for candidato in candidatos:
        real = os.path.realpath(candidato)
        if real not in unicos:
            unicos.append(real)
    return unicos


def clone_programa(programa: str) -> str:
    """Clone validado do programa (irmão ou casa); "" se nenhum."""
    pacote, modulo, modulo_fila = _PROGRAMAS[programa]
    for candidato in candidatos_clone(programa):
        valido = _validar(candidato, pacote, _marcadores(modulo, modulo_fila))
        if valido:
            return valido
    return ""


def candidatos_clone_deezer() -> list[str]:
    """Compatibilidade: candidatos do clone do deezer."""
    return candidatos_clone("deezer")


def clone_deezer() -> str:
    """Compatibilidade: clone validado do deezer-dl-ultra."""
    return clone_programa("deezer")


def ambiente_clone(clone: str, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Ambiente do filho da rota clone: ``PYTHONPATH`` clone+ultra.

    O herdado continua depois (sem duplicar clone/raiz): o pacote do
    programa resolve no clone e o ``ultra_core`` na mesma raiz deste
    processo, mesmo com ``PYTHONPATH`` herdado apontando para outra
    cópia. ``PYTHONSAFEPATH=1`` tira a pasta atual da frente do
    ``sys.path`` do filho (Python 3.11+): módulo plantado no cwd não
    substitui o clone validado que a sonda aprovou fora dele.
    """
    herdado = (os.environ if base is None else base).get("PYTHONPATH", "")
    partes = [clone, raiz_ultra_core()]
    for parte in herdado.split(os.pathsep):
        if parte and parte not in partes:
            partes.append(parte)
    return {"PYTHONPATH": os.pathsep.join(partes), "PYTHONSAFEPATH": "1"}


# Bootstrap do Python 3.10 (sem -P/PYTHONSAFEPATH): tira só a
# entrada implícita vazia (a pasta atual) do sys.path antes de
# rodar o módulo do clone -- as raízes explícitas do PYTHONPATH
# ficam, mesmo quando o cwd é a raiz do clone --, com o mesmo argv
# que o dono veria em ``python -m modulo ...``.
_BOOTSTRAP = (
    "import runpy,sys;"
    "sys.path=[p for p in sys.path if p!=''];"
    "sys.argv=sys.argv[1:];"
    "runpy.run_module(sys.argv[0],run_name='__main__',alter_sys=True)"
)


def comando_clone(modulo: str, versao: tuple[int, ...] | None = None) -> list[str]:
    """Argv base da rota clone sem a pasta atual no ``sys.path``.

    ``python -P -m modulo`` no 3.11+; no 3.10, bootstrap equivalente
    via ``-c``. Sem isso, pacote plantado no cwd executaria no lugar
    do clone validado (a sonda roda isolada e aprovaria o clone, a
    execução real rodaria o plantado).
    """
    atual = sys.version_info if versao is None else versao
    if tuple(atual[:2]) >= (3, 11):
        return [sys.executable, "-P", "-m", modulo]
    return [sys.executable, "-c", _BOOTSTRAP, modulo]
