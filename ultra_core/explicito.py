"""Marcador de explícito único: parsing, advisory iTunes e dedup do título.

É a regra compartilhada da fatia 🅴 (arquivo/TITLE/advisory): os três
programas recebem o estado de explícito em formatos diferentes --
booleano da API, texto de configuração/tag (``"false"``, ``"0"``,
``"sim"``...) e o advisory do iTunes (``1`` explícito, ``2`` limpo,
``0`` nenhum) -- e o título às vezes já chega com o marcador
(``"X 🅴"``, ``"X [E]"``, até repetido). Sem uma regra só, o template
``{explicit}`` duplicava (``"01. X 🅴 🅴"``), ``"false"`` em texto
virava 🅴 por ser string não vazia e o ``rtng`` do M4A transformava
``"0"`` em ``1``.

A forma canônica é uma só:

- explícito: exatamente um ``🅴`` no fim do título/nome de arquivo;
- limpo/nenhum: nenhum marcador no fim;
- advisory gravado igual em FLAC, MP3 e M4A, nas três chaves que os
  programas usam: ``EXPLICIT`` (``"1"``/``"0"``), ``ITUNESADVISORY``
  (``"1"``/``"2"``/``"0"``; no M4A, o átomo ``rtng`` com o mesmo
  número) e ``RATING`` (``"Explicit"``/``"Clean"``/
  ``"Not Explicit"``).

Só o marcador FINAL é dedup: ``🅴``/``[E]`` no meio do título é texto
do título e fica. Terminal, COMMENT, pasta e Atalho não passam por
aqui -- esta fatia é arquivo/TITLE/advisory.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

MARCADOR_EXPLICITO = "\U0001f174"

# Estados internos do parsing: "explicito" / "limpo" / "nenhum".
# ``None`` = sem informação (None/vazio) -- quem chama decide se isso
# é limpo (template/tag entregue) ou desconhecido (preservar o título).
_EXPLICITOS = frozenset(
    {
        "true",
        "1",
        "yes",
        "sim",
        "on",
        "explicit",
        "explicito",
        "explicita",
        "e",
        MARCADOR_EXPLICITO,
        "advisory",
        "parental advisory",
    }
)
_LIMPOS = frozenset({"clean", "limpo", "edited", "censored", "2"})
_NENHUM = frozenset(
    {
        "false",
        "0",
        "no",
        "nao",
        "off",
        "none",
        "unknown",
        "desconhecido",
        "not explicit",
        "nao explicito",
        "nao explicita",
        "n/a",
    }
)

# Marcadores finais repetidos: "X 🅴", "X🅴🅴", "X [E] 🅴", "X [ e ]".
_MARCADORES_FINAIS_RE = re.compile(
    r"(?:\s*(?:\U0001f174|\[\s*e\s*\]|［\s*ｅ\s*］))+\s*$",
    re.IGNORECASE,
)


def _sem_acentos(texto: str) -> str:
    return "".join(
        caractere
        for caractere in unicodedata.normalize("NFKD", texto)
        if not unicodedata.combining(caractere)
    )


def _estado_explicito(valor: Any) -> str | None:
    """``"explicito"``/``"limpo"``/``"nenhum"``/``None`` (sem informação).

    Aceita booleano, número (advisory iTunes: 1 explícito, 2 limpo,
    0 nenhum), texto (``true/1/yes/sim/on`` explícito;
    ``false/0/no/não/off`` nenhum; ``clean/limpo/2`` limpo) e
    sequência (o primeiro valor com informação manda -- advisory lido
    de tag chega como lista). Rótulo legado não vazio que não é
    nenhum dos conhecidos (``"(Explicit)"`` do tidal) continua
    explícito, como sempre foi; vazio/``None`` é sem informação.
    """
    if valor is None:
        return None
    if isinstance(valor, bool):
        return "explicito" if valor else "nenhum"
    if isinstance(valor, (int, float)):
        if valor == 1:
            return "explicito"
        if valor == 2:
            return "limpo"
        if valor == 0:
            return "nenhum"
        return "explicito" if valor > 0 else "nenhum"
    if isinstance(valor, (list, tuple, set, frozenset)):
        for item in valor:
            estado = _estado_explicito(item)
            if estado is not None:
                return estado
        return None
    if isinstance(valor, (bytes, bytearray)):
        valor = bytes(valor).decode("utf-8", "replace")
    texto = _sem_acentos(str(valor).strip().lower()).strip(" ()[]{}")
    if not texto:
        return None
    if texto in _EXPLICITOS:
        return "explicito"
    if texto in _LIMPOS:
        return "limpo"
    if texto in _NENHUM:
        return "nenhum"
    # Número em texto fora da tabela ("1.0" de tag antiga): mesma
    # leitura do número, sem cair no legado abaixo.
    try:
        return _estado_explicito(float(texto))
    except ValueError:
        pass
    return "explicito"


# As três chaves de advisory que os programas gravam juntas
# (``no_explicit_tag`` remove só elas, nunca o marcador do TITLE).
CHAVES_ADVISORY = ("EXPLICIT", "ITUNESADVISORY", "RATING")


def _estado_conhecido(valor: Any) -> str | None:
    """Estado só do vocabulário conhecido; rótulo estranho é ``None``.

    Diferente de :func:`_estado_explicito`, não trata texto
    desconhecido como explícito legado -- é o que protege um
    ``RATING`` de outro programa (nota ``"5"``, por exemplo) de ser
    reescrito como advisory.
    """
    if isinstance(valor, (list, tuple, set, frozenset)):
        for item in valor:
            estado = _estado_conhecido(item)
            if estado is not None:
                return estado
        return None
    if isinstance(valor, str):
        texto = _sem_acentos(valor.strip().lower()).strip(" ()[]{}")
        if texto in _EXPLICITOS:
            return "explicito"
        if texto in _LIMPOS:
            return "limpo"
        if texto in _NENHUM:
            return "nenhum"
        return None
    if isinstance(valor, (bytes, bytearray)):
        return _estado_conhecido(bytes(valor).decode("utf-8", "replace"))
    return _estado_explicito(valor)


def advisory_canonico(chave: str, valor: Any) -> str | None:
    """Valor canônico da chave de advisory, ou ``None`` p/ não mexer.

    ``EXPLICIT``: ``"1"`` explícito, ``"0"`` limpo/nenhum.
    ``ITUNESADVISORY``: ``"1"``/``"2"``/``"0"``. ``RATING``:
    ``"Explicit"``/``"Clean"``/``"Not Explicit"``. Valor fora do
    vocabulário conhecido de ``EXPLICIT``/``RATING`` devolve
    ``None`` (fica como entregue -- pode ser de outro programa);
    código numérico de ``ITUNESADVISORY`` fora de 0/1/2 também fica
    como está (``rtng=4`` de outro programa não vira ``1``);
    vazio/``None`` também (vazio nunca apaga nem inventa).
    """
    chave = str(chave).strip().upper()
    if chave == "ITUNESADVISORY":
        estado = _estado_conhecido(valor)
        if estado is not None:
            return str({"explicito": 1, "limpo": 2, "nenhum": 0}[estado])
        # Código numérico desconhecido preserva o número; rótulo
        # legado desconhecido segue explícito, como sempre foi.
        try:
            numero = float(str(valor).strip())
        except (TypeError, ValueError):
            advisory = advisory_itunes(valor)
            return None if advisory is None else str(advisory)
        return str(int(numero)) if numero.is_integer() else None
    estado = _estado_conhecido(valor)
    if estado is None:
        return None
    if chave == "EXPLICIT":
        return "1" if estado == "explicito" else "0"
    if chave == "RATING":
        return {"explicito": "Explicit", "limpo": "Clean", "nenhum": "Not Explicit"}[estado]
    return None


def eh_explicito(valor: Any) -> bool:
    """O valor diz explícito? ``false/0/no/não/off/vazio/None`` = limpo.

    É o parsing que substitui o ``bool(valor)``/``valor.strip()`` dos
    programas: ``"false"`` e ``"0"`` em texto NÃO viram 🅴, e o
    advisory iTunes ``2`` (clean) também não.
    """
    return _estado_explicito(valor) == "explicito"


def advisory_itunes(valor: Any) -> int | None:
    """Advisory canônico do iTunes: 1 explícito, 2 limpo, 0 nenhum.

    ``None``/vazio devolve ``None`` (sem advisory entregue -- vazio
    nunca apaga nem inventa). Limpo (``2``/``"clean"``) continua 2 e
    nenhum (``0``/``"false"``) continua 0: nunca viram 1.
    """
    estado = _estado_explicito(valor)
    if estado is None:
        return None
    return {"explicito": 1, "limpo": 2, "nenhum": 0}[estado]


def tem_marcador_explicito(titulo: Any) -> bool:
    """O título termina com marcador de explícito (``🅴`` ou ``[E]``)?"""
    return bool(_MARCADORES_FINAIS_RE.search(str(titulo or "")))


def titulo_sem_marcador_explicito(titulo: Any) -> str:
    """Título sem os marcadores finais repetidos (``🅴``/``[E]``).

    Só o fim: marcador no meio é texto do título. Título que é só
    marcador vira vazio -- quem chama decide o que fazer com ele.
    """
    return _MARCADORES_FINAIS_RE.sub("", str(titulo or "")).rstrip()


def titulo_com_marcador_explicito(titulo: Any, explicito: Any = None) -> str:
    """Título na forma canônica: um ``🅴`` final se explícito, nenhum se limpo.

    ``explicito`` passa pelo parsing de :func:`eh_explicito`
    (``"false"``/``"0"``/``2`` = limpo). Com ``explicito=None`` (sem
    informação), a presença do marcador no próprio título manda:
    repetidos colapsam num só e título sem marcador fica sem -- é o
    dedup de quem só tem o título (TITLE sem advisory, por exemplo).
    """
    texto = str(titulo or "")
    base = titulo_sem_marcador_explicito(texto)
    if explicito is None:
        explicito = tem_marcador_explicito(texto)
    if not eh_explicito(explicito):
        return base
    return f"{base} {MARCADOR_EXPLICITO}" if base else MARCADOR_EXPLICITO
