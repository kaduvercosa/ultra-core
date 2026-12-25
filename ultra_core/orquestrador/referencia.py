"""Reconhecer Qobuz, Tidal e Deezer a partir de URL, ID prefixado ou ISRC.

Regra de ouro: só roteia sozinho o que é inequívoco.

- URL com host do Qobuz, Tidal ou Deezer (com ou sem esquema, subdomínios
  ``play``/``open``/``www``/``listen``/``link`` e sufixo ``/u`` do
  Tidal), link curto do Deezer (``link.deezer.com``,
  ``deezer.page.link``, ``dzr.page.link``) e link do app do Tidal/
  Deezer (``tidal://mix/<id>``, ``deezer://track/<id>`` e demais
  tipos), normalizado para a URL HTTPS equivalente ao delegar.
- Prefixo explícito ``qobuz:<id>``, ``tidal:<id>``, ``deezer:<id>`` (o prefixo sai e o
  ID pelado é repassado ao programa).
- ISRC (12 caracteres: 2 letras de país, 3 alfanuméricos de
  registrante, 2 dígitos de ano, 5 dígitos): existe nos três
  catálogos, então só roteia com ``isrc_padrao`` configurado ou
  ``--em``; sem isso é erro claro pedindo a escolha, nunca chute.
- ID pelado (número ou alfanumérico): os três podem usar IDs parecidos,
  então também exige ``--em`` ou ``id_padrao`` configurado.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

from ultra_core.orquestrador.exceptions import ErroRoteamento

QOBUZ = "qobuz"
TIDAL = "tidal"
DEEZER = "deezer"
PROGRAMAS = (QOBUZ, TIDAL, DEEZER)

_HOSTS = {
    "qobuz.com": QOBUZ,
    "tidal.com": TIDAL,
    "deezer.com": DEEZER,
    "link.deezer.com": DEEZER,
    "deezer.page.link": DEEZER,
    "dzr.page.link": DEEZER,
}

# ISRC: CCXXXYYNNNNN (ISO 3901), hífens opcionais entre os blocos.
_ISRC = re.compile(r"^[A-Za-z]{2}-?[A-Za-z0-9]{3}-?\d{2}-?\d{5}$")
_PREFIXO = re.compile(r"^(qobuz|tidal|deezer|isrc):(.+)$", re.IGNORECASE)
# Link do app do Tidal: ``tidal://mix/<id>`` (e demais tipos) é URL,
# não o prefixo ``tidal:<id>`` -- sem distinguir, o dono recebia
# ``//mix/<id>``. Normaliza p/ a URL HTTPS equivalente ao delegar.
_APP_TIDAL = re.compile(
    r"^tidal://((?:browse/)?(?:album/\d+/)?(?:album|track|playlist|mix|artist|video)/[0-9A-Za-z-]+.*)$",
    re.IGNORECASE,
)
# Idem Deezer: ``deezer://track/<id>`` é URL do app, não o prefixo
# ``deezer:<id>`` -- sem distinguir, o dono recebia ``//track/<id>``.
_APP_DEEZER = re.compile(
    r"^deezer://((?:[a-z]{2}/)?(?:album|track|playlist|artist)/\d+.*)$",
    re.IGNORECASE,
)
# ID pelado plausível: sem espaço, sem barra, curto.
_ID_PELADO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,63}$")


@dataclass(frozen=True)
class Referencia:
    """Referência já roteada: programa, valor a repassar e o tipo."""

    programa: str
    valor: str
    tipo: str  # "url" | "id" | "isrc"
    original: str


def _programa_do_host(host: str) -> str | None:
    host = host.lower().rstrip(".")
    for dominio, programa in _HOSTS.items():
        if host == dominio or host.endswith("." + dominio):
            return programa
    return None


def _parece_url(texto: str) -> bool:
    if "://" in texto:
        return True
    # Sem esquema: qobuz.com/album/... ou play.qobuz.com/...
    primeiro = texto.split("/", 1)[0]
    return "." in primeiro and _programa_do_host(primeiro.split(":")[0]) is not None


def _curto(texto: str) -> str:
    """Referência p/ mensagem de erro: sem query/fragmento (token)."""
    limpo = texto.split("?", 1)[0].split("#", 1)[0]
    return limpo if len(limpo) <= 120 else limpo[:119] + "…"


def eh_isrc(texto: str) -> bool:
    return bool(_ISRC.match(texto.strip()))


def normalizar_isrc(texto: str) -> str:
    return texto.replace("-", "").upper()


def rotear(
    texto: str,
    *,
    em: str = "",
    isrc_padrao: str = "",
    id_padrao: str = "",
) -> Referencia:
    """Decide o programa de uma referência ou levanta ``ErroRoteamento``."""
    bruto = (texto or "").strip()
    if not bruto:
        raise ErroRoteamento("referência vazia: informe uma URL do Qobuz, Tidal ou Deezer")
    forcado = em.strip().lower()
    if forcado and forcado not in PROGRAMAS:
        raise ErroRoteamento(f"--em inválido: {em!r} (use qobuz, tidal ou deezer)")

    app_tidal = _APP_TIDAL.match(bruto)
    if app_tidal:
        if forcado and forcado != TIDAL:
            raise ErroRoteamento(
                f"a URL é do {TIDAL}, mas --em pediu {forcado}: remova o --em ou corrija a URL"
            )
        return Referencia(TIDAL, f"https://tidal.com/{app_tidal.group(1)}", "url", bruto)

    app_deezer = _APP_DEEZER.match(bruto)
    if app_deezer:
        if forcado and forcado != DEEZER:
            raise ErroRoteamento(
                f"a URL é do {DEEZER}, mas --em pediu {forcado}: remova o --em ou corrija a URL"
            )
        return Referencia(DEEZER, f"https://www.deezer.com/{app_deezer.group(1)}", "url", bruto)

    prefixo = _PREFIXO.match(bruto)
    if prefixo:
        nome, resto = prefixo.group(1).lower(), prefixo.group(2).strip()
        if nome == "isrc":
            if not eh_isrc(resto):
                raise ErroRoteamento(f"ISRC inválido: {_curto(resto)!r}")
            programa = forcado or isrc_padrao.strip().lower()
            if programa not in PROGRAMAS:
                raise ErroRoteamento(
                    f"ISRC {normalizar_isrc(resto)} pode existir nos três catálogos: "
                    "escolha com --em qobuz, --em tidal ou --em deezer "
                    "(ou grave isrc_padrao no config)"
                )
            return Referencia(programa, normalizar_isrc(resto), "isrc", bruto)
        return Referencia(nome, resto, "id", bruto)

    if _parece_url(bruto):
        url = bruto if "://" in bruto else "https://" + bruto
        partes = urlparse(url)
        do_host = _programa_do_host(partes.hostname or "")
        if do_host is None:
            raise ErroRoteamento(
                f"URL não é do Qobuz, Tidal nem Deezer: {_curto(bruto)!r} "
                "(o orquestrador só roteia esses três)"
            )
        if forcado and forcado != do_host:
            raise ErroRoteamento(
                f"a URL é do {do_host}, mas --em pediu {forcado}: remova o --em ou corrija a URL"
            )
        return Referencia(do_host, url, "url", bruto)

    if eh_isrc(bruto):
        programa = forcado or isrc_padrao.strip().lower()
        if programa not in PROGRAMAS:
            raise ErroRoteamento(
                f"ISRC {normalizar_isrc(bruto)} pode existir nos três catálogos: "
                "escolha com --em qobuz, --em tidal ou --em deezer "
                "(ou grave isrc_padrao no config)"
            )
        return Referencia(programa, normalizar_isrc(bruto), "isrc", bruto)

    if _ID_PELADO.match(bruto):
        programa = forcado or id_padrao.strip().lower()
        if programa not in PROGRAMAS:
            raise ErroRoteamento(
                f"ID pelado {_curto(bruto)!r} pode ser dos três programas: "
                "use qobuz:<id>, tidal:<id>, deezer:<id> ou --em qobuz|tidal|deezer "
                "(ou grave id_padrao no config)"
            )
        return Referencia(programa, bruto, "id", bruto)

    raise ErroRoteamento(
        f"não reconheci a referência {_curto(bruto)!r}: "
        "use uma URL do Qobuz/Tidal/Deezer, qobuz:<id>, tidal:<id>, deezer:<id> ou um ISRC"
    )


def agrupar(referencias: list[Referencia]) -> list[tuple[str, list[str]]]:
    """Agrupa por programa preservando a ordem da primeira aparição.

    Dentro do grupo a ordem original fica; grupos saem na ordem em que
    o primeiro item de cada programa apareceu, para o lote misto
    rodar previsível (tudo do primeiro programa, depois o outro).
    """
    ordem: list[str] = []
    grupos: dict[str, list[str]] = {}
    for ref in referencias:
        if ref.programa not in grupos:
            grupos[ref.programa] = []
            ordem.append(ref.programa)
        grupos[ref.programa].append(ref.valor)
    return [(programa, grupos[programa]) for programa in ordem]
