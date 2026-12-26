"""Clone irmão do deezer-dl-ultra: descoberta validada, último recurso.

O deezer-dl-ultra ainda não está no PyPI: na prática ele vive como
clone (editável ou não) ao lado do clone do ultra-core
(``~/deezer-dl-ultra`` ao lado de ``~/ultra-core``), sem executável
no PATH e sem módulo instalado neste interpretador. Sem esta
descoberta, o ``udl`` tratava o Deezer como ausente -- fila/Atalho
caíam em ``.falhou`` com instrução de ``pip install`` impossível e o
nome do link ficava tipo+id -- mesmo com o clone presente e válido.

Ordem (quem vence continua vencendo): executável explícito
(config/ambiente), comando no PATH e módulo instalado resolvem
antes; só então o clone entra. Candidatos, nesta ordem:

1. irmão do clone do ultra-core (``<pai do ultra-core>/deezer-dl-ultra``),
   só quando a raiz de onde o ``ultra_core`` importa é mesmo um clone
   do ultra-core (``pyproject.toml`` com ``name = "ultra-core"`` e
   ``ultra_core/__init__.py``) -- instalado em ``site-packages`` não
   gera candidato irmão;
2. ``~/deezer-dl-ultra`` (a casa do usuário).

Nunca a pasta atual: clone plantado no cwd não executa. Candidato só
vale validado -- ``pyproject.toml`` com ``name = "deezer-dl-ultra"``
na seção ``[project]`` e os marcadores ``deezer_dl/__init__.py``,
``deezer_dl/__main__.py`` e ``deezer_dl/fila.py`` --, então pasta
homônima qualquer não vira programa. Quem chama roda o filho com
``PYTHONPATH`` = clone + raiz do ultra-core (nesta ordem, antes do
herdado): o ``deezer_dl`` vem do clone e o ``ultra_core`` é o mesmo
deste processo, sem depender de instalação editável registrada.

Módulo leve de propósito (só biblioteca padrão): a fila
compartilhada importa daqui para a rota de nome sem puxar o
orquestrador inteiro.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping

_PACOTE_DEEZER = "deezer-dl-ultra"
_PACOTE_ULTRA = "ultra-core"
_MARCADORES = (
    os.path.join("deezer_dl", "__init__.py"),
    os.path.join("deezer_dl", "__main__.py"),
    os.path.join("deezer_dl", "fila.py"),
)
_SECAO = re.compile(r"^\s*\[([^\]]+)\]\s*(?:#.*)?$")
_NOME = re.compile(r"""^\s*name\s*=\s*["']([^"']+)["']""")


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


def candidatos_clone_deezer() -> list[str]:
    """Onde o clone do deezer pode estar, em ordem (sem validar)."""
    candidatos: list[str] = []
    raiz = raiz_ultra_core()
    if _validar(raiz, _PACOTE_ULTRA, (os.path.join("ultra_core", "__init__.py"),)):
        candidatos.append(os.path.join(os.path.dirname(raiz), _PACOTE_DEEZER))
    casa = os.path.expanduser("~")
    if casa and casa != "~":
        candidatos.append(os.path.join(casa, _PACOTE_DEEZER))
    unicos: list[str] = []
    for candidato in candidatos:
        real = os.path.realpath(candidato)
        if real not in unicos:
            unicos.append(real)
    return unicos


def clone_deezer() -> str:
    """Clone validado do deezer-dl-ultra (irmão ou casa); "" se nenhum."""
    for candidato in candidatos_clone_deezer():
        valido = _validar(candidato, _PACOTE_DEEZER, _MARCADORES)
        if valido:
            return valido
    return ""


def ambiente_clone(clone: str, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Ambiente do filho da rota clone: ``PYTHONPATH`` clone+ultra.

    O herdado continua depois (sem duplicar clone/raiz): o
    ``deezer_dl`` resolve no clone e o ``ultra_core`` na mesma raiz
    deste processo, mesmo com ``PYTHONPATH`` herdado apontando para
    outra cópia. ``PYTHONSAFEPATH=1`` tira a pasta atual da frente do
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
    via ``-c``. Sem isso, ``deezer_dl`` plantado no cwd executaria no
    lugar do clone validado (a sonda roda isolada e aprovaria o
    clone, a execução real rodaria o plantado).
    """
    atual = sys.version_info if versao is None else versao
    if tuple(atual[:2]) >= (3, 11):
        return [sys.executable, "-P", "-m", modulo]
    return [sys.executable, "-c", _BOOTSTRAP, modulo]
