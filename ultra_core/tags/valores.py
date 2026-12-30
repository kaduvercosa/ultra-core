"""Valores das tags: quebra multivalorada protegida e número/total.

Reusa a lógica do qobuz-dl-ultra (``_split_protegido``/``_valores_multi``)
de forma simplificada e neutra: sem API, sem settings -- os nomes
protegidos e os campos multivalorados vêm de ``OpcoesTags``.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from ultra_core.tags.modelo import NOMES_COM_VIRGULA_PADRAO, OpcoesTags

_PH_ABRE, _PH_FECHA = "\ue000", "\ue001"  # marcadores temporários (área privada Unicode)


def dividir_multi(texto: str, protegidos: Collection[str] = NOMES_COM_VIRGULA_PADRAO) -> list[str]:
    """Quebra ``"A, B"`` em ``["A", "B"]`` sem quebrar nomes protegidos.

    Cada nome protegido (sem diferenciar maiúsculas, só como palavra
    inteira) é trocado por um marcador antes de quebrar e restaurado
    depois, então "Tyler, The Creator, Outro" vira
    ``["Tyler, The Creator", "Outro"]``. Devolve as partes sem espaços nas
    pontas e sem vazios.
    """
    if not texto:
        return []
    restaurar: dict[str, str] = {}
    trabalho = texto
    for nome in sorted(protegidos, key=len, reverse=True):
        padrao = re.compile(r"(?<!\w)" + re.escape(nome) + r"(?!\w)", re.IGNORECASE)

        def _troca(m: re.Match[str]) -> str:
            marcador = f"{_PH_ABRE}{len(restaurar)}{_PH_FECHA}"
            restaurar[marcador] = m.group(0)
            return marcador

        trabalho = padrao.sub(_troca, trabalho)
    partes: list[str] = []
    for parte in trabalho.split(", "):
        parte = parte.strip()
        for marcador, original in restaurar.items():
            parte = parte.replace(marcador, original)
        if parte:
            partes.append(parte)
    return partes


def valores_para_campo(
    chave: str,
    valor: str | Sequence[str] | Any,
    opcoes: OpcoesTags | None = None,
) -> list[str]:
    """Lista de valores a gravar para ``chave`` (vazia = remover a chave).

    - Sequência (lista/tupla): gravada como está -- é a lista exata de quem
      chama, que sabe que um nome com vírgula é um valor só. Itens vazios
      são descartados.
    - Texto num campo de ``opcoes.multi_value_fields``: quebrado por
      ``dividir_multi`` (com os nomes protegidos das opções).
    - Outro texto: um valor só. Texto vazio/só espaços: lista vazia.
    - Números são convertidos com ``str()`` por conveniência (BPM, IDs).
    """
    opcoes = opcoes or OpcoesTags()
    if valor is None:
        return []
    if isinstance(valor, (list, tuple)):
        return [str(v).strip() for v in valor if str(v).strip()]
    texto = str(valor).strip()
    if not texto:
        return []
    if chave.strip().upper() in opcoes.multi_value_fields and ", " in texto:
        return dividir_multi(texto, opcoes.nomes_com_virgula)
    return [texto]


def normalizar_tags(
    tags: Mapping[str, str | Sequence[str]],
    opcoes: OpcoesTags | None = None,
) -> dict[str, list[str]]:
    """``{CHAVE: [valores]}`` a partir do dicionário de entrada.

    Chaves são normalizadas para maiúsculas (estilo Vorbis), exceto chaves
    de átomo MP4 (``©nam``, ``----:...``), que ficam como estão. Chaves com
    valor vazio ficam com lista vazia aqui; quem grava
    (``gravar_tags``/sessão) descarta vazios -- vazio nunca apaga,
    remover é só ``remover_chaves``.
    """
    opcoes = opcoes or OpcoesTags()
    resultado: dict[str, list[str]] = {}
    for chave, valor in tags.items():
        nome = str(chave).strip()
        if not nome:
            continue
        if not (nome.startswith(("©", "----:")) or (nome.islower() and len(nome) == 4)):
            nome = nome.upper()
        resultado[nome] = valores_para_campo(nome, valor, opcoes)
    return resultado


def numero_e_total(numero: Any, total: Any) -> str | None:
    """``"n/total"`` para TRCK/TPOS; só ``"n"`` sem total; None sem número."""
    if numero is None or str(numero).strip() in ("", "0"):
        return None
    if total is None or str(total).strip() in ("", "0"):
        return str(numero).strip()
    return f"{str(numero).strip()}/{str(total).strip()}"


def separar_numero_total(texto: Any) -> tuple[str | None, str | None]:
    """Inverso de ``numero_e_total``: ``"3/10"`` -> ``("3", "10")``."""
    partes = str(texto or "").strip().split("/", 1)
    numero = partes[0].strip() or None
    if numero == "0":
        numero = None
    total = partes[1].strip() if len(partes) > 1 else None
    if total == "0":
        total = None
    return numero, total
