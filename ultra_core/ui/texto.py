"""Medição e quebra de texto por células de terminal (ANSI-aware).

É a base que faz emoji/CJK não desalinharem caixas nem árvores: tudo é
medido em células (emoji e CJK valem 2, combinantes valem 0, sequências
ANSI valem 0), nunca em caracteres -- o ``textwrap`` da stdlib conta
caracteres e deixava a linha passar da tela (divergência do tidal na
auditoria, seção 3.3).

Sem prompt_toolkit: o ``get_cwidth`` dele fazia isto no qobuz, mas o
núcleo não precisa da dependência para medir largura -- ``unicodedata``
+ as faixas de emoji abaixo cobrem os glifos que os programas usam.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

# OSC (ex.: hiperlink OSC 8) termina em BEL ou ST (ESC \); o conteúdo
# não pode conter ESC, senão o [^\x07]* guloso engoliria o texto exibido
# entre a abertura e o fechamento do link ao medir/remover ANSI.
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")


def sem_ansi(texto: Any) -> str:
    """O texto sem sequências de escape (para medir/comparar)."""
    return _ANSI.sub("", str(texto))


def _largura_caractere(char: str) -> int:
    if unicodedata.combining(char) or char in "\u200d\ufe0f":
        return 0
    codigo = ord(char)
    # Faixas de emoji/pictogramas que o east_asian_width marca como
    # neutras mas os terminais desenham com 2 células.
    if (
        0x1F300 <= codigo <= 0x1FAFF  # emoticons, pictogramas, símbolos
        or 0x2600 <= codigo <= 0x27BF  # símbolos diversos e dingbats (✔ ✖ ♪)
        or codigo in (0x2B50, 0x2B55)
    ):
        return 2
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def largura_celulas(texto: Any) -> int:
    """Largura visível em células, ignorando ANSI."""
    return sum(_largura_caractere(c) for c in sem_ansi(texto))


# Apelidos: o nome interno do qobuz e um nome curto em inglês p/ adoção.
cell_width = largura_celulas


def truncar(texto: Any, limite: Any) -> str:
    """Corta por células, com ``...`` quando não cabe."""
    texto = str(texto)
    limite = max(0, int(limite))
    if largura_celulas(texto) <= limite:
        return texto
    if limite <= 3:
        resultado = ""
        for char in texto:
            if largura_celulas(resultado + char) > limite:
                break
            resultado += char
        return resultado
    alvo = limite - 3
    resultado = ""
    for char in texto:
        if largura_celulas(resultado + char) > alvo:
            break
        resultado += char
    return resultado + "..."


truncate = truncar


def preencher(texto: Any, colunas: Any) -> str:
    """Completa com espaços à direita até ``colunas`` células."""
    texto = str(texto)
    return texto + " " * max(0, int(colunas) - largura_celulas(texto))


pad_cells = preencher


def centralizar(texto: Any, colunas: Any) -> str:
    """Centraliza em ``colunas`` células (mesma regra do ``str.center``)."""
    texto = truncar(texto, colunas)
    sobra = max(0, int(colunas) - largura_celulas(texto))
    esquerda = sobra // 2 + (sobra & int(colunas) & 1)
    return " " * esquerda + texto + " " * (sobra - esquerda)


center_cells = centralizar


def alinhar(texto: Any, largura: int) -> str:
    """Exatamente ``largura`` células: corta com ``...`` ou completa.

    É o ``_align_text`` das colunas da TUI do qobuz.
    """
    texto = "" if texto is None else str(texto)
    atual = largura_celulas(texto)
    if atual > largura:
        return truncar(texto, largura)
    return texto + " " * (largura - atual)


def quebrar_linhas(texto: Any, limite: Any) -> list[str]:
    """Quebra por células mantendo palavras; token longo é partido.

    Piso de 12 colunas (como no qobuz): abaixo disso a quebra vira picadinho
    e é melhor deixar a linha passar um pouco.
    """
    texto = str(texto)
    limite = max(int(limite), 12)
    if not texto:
        return [""]
    linhas: list[str] = []
    for paragrafo in texto.splitlines() or [""]:
        palavras = paragrafo.split()
        if not palavras:
            linhas.append("")
            continue
        atual = ""
        for palavra in palavras:
            if largura_celulas(palavra) > limite:
                if atual:
                    linhas.append(atual)
                    atual = ""
                pedaco = ""
                for char in palavra:
                    if pedaco and largura_celulas(pedaco + char) > limite:
                        linhas.append(pedaco)
                        pedaco = char
                    else:
                        pedaco += char
                atual = pedaco
                continue
            candidata = f"{atual} {palavra}" if atual else palavra
            if atual and largura_celulas(candidata) > limite:
                linhas.append(atual)
                atual = palavra
            else:
                atual = candidata
        if atual:
            linhas.append(atual)
    return linhas or [""]


def quebrar_com_prefixo(texto: Any, largura: int, prefixo_primeira: str, prefixo_seguintes: str) -> list[str]:
    """Quebra em linhas de até ``largura`` células, com prefixos por linha."""
    linhas: list[str] = []
    prefixo = prefixo_primeira
    atual = ""

    def espaco() -> int:
        return max(1, int(largura) - largura_celulas(prefixo))

    for palavra in str(texto).split():
        while largura_celulas(palavra) > espaco():
            if atual:
                linhas.append(prefixo + atual)
                prefixo, atual = prefixo_seguintes, ""
                continue
            pedaco = ""
            for char in palavra:
                if pedaco and largura_celulas(pedaco + char) > espaco():
                    break
                pedaco += char
            linhas.append(prefixo + pedaco)
            prefixo = prefixo_seguintes
            palavra = palavra[len(pedaco) :]
        candidata = f"{atual} {palavra}" if atual else palavra
        if largura_celulas(candidata) <= espaco():
            atual = candidata
        else:
            linhas.append(prefixo + atual)
            prefixo, atual = prefixo_seguintes, palavra
    if atual:
        linhas.append(prefixo + atual)
    return linhas


def _recuo_continuacao(visivel: str) -> int:
    """Recuo das linhas seguintes: o da linha + o do marcador (``•``/``[x]``)."""
    recuo = len(visivel) - len(visivel.lstrip(" "))
    resto = visivel[recuo:]
    if resto[:1] in ("•", "-") and resto[1:2] == " ":
        return recuo + 2
    if resto[:1] == "[" and resto[2:3] == "]" and resto[3:4] == " ":
        return recuo + 4
    return recuo


def quebrar_linha_ansi(linha: Any, colunas: int) -> list[str]:
    """Quebra uma linha COM cores para caber em ``colunas`` células.

    Quebra entre palavras e mantém o recuo nas seguintes. Palavra maior que
    a linha (um caminho) NÃO é partida: vai inteira para uma linha só dela,
    para continuar copiável. Linha que já cabe volta intacta.
    """
    linha = str(linha)
    limite = max(10, int(colunas) - 1)
    if largura_celulas(linha) <= limite:
        return [linha]
    recuo = min(_recuo_continuacao(sem_ansi(linha)), limite // 2)
    margem = " " * recuo
    linhas: list[str] = []
    atual, primeira = "", True
    for palavra in linha.split(" "):
        if not primeira and not palavra:
            atual += " "  # espaço duplo no meio da linha
            continue
        candidata = palavra if primeira else f"{atual} {palavra}"
        if largura_celulas(candidata) <= limite:
            atual, primeira = candidata, False
            continue
        if not primeira:
            linhas.append(atual.rstrip())
        atual, primeira = margem + palavra, False
    if atual.strip():
        linhas.append(atual)
    return linhas or [linha]


wrap_ansi_line = quebrar_linha_ansi
