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

import functools
import re
import unicodedata
from typing import Any

# OSC (ex.: hiperlink OSC 8) termina em BEL ou ST (ESC \); o conteúdo
# não pode conter ESC, senão o [^\x07]* guloso engoliria o texto exibido
# entre a abertura e o fechamento do link ao medir/remover ANSI.
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")


def sem_ansi(texto: Any) -> str:
    """O texto sem sequências de escape (para medir/comparar)."""
    texto = str(texto)
    # Atalho: sem ESC não há sequência para remover -- o regex rodava
    # em toda medição, mesmo no texto puro que é o caso comum.
    if "\x1b" not in texto:
        return texto
    return _ANSI.sub("", texto)


@functools.lru_cache(maxsize=4096)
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
    texto = str(texto)
    # Atalho exato: ASCII sem ESC é 1 célula por caractere (nenhum é
    # combinante, emoji ou east-asian wide) -- o caminho comum das
    # caixas/árvores não precisa somar caractere a caractere.
    if "\x1b" not in texto and texto.isascii():
        return len(texto)
    return sum(_largura_caractere(c) for c in sem_ansi(texto))


# Apelidos: o nome interno do qobuz e um nome curto em inglês p/ adoção.
cell_width = largura_celulas


def truncar(texto: Any, limite: Any) -> str:
    """Corta por células, com ``...`` quando não cabe."""
    texto = str(texto)
    limite = max(0, int(limite))
    if largura_celulas(texto) <= limite:
        return texto
    alvo = limite if limite <= 3 else limite - 3
    if "\x1b" in texto:
        # Com ANSI, a largura do prefixo não é a soma dos caracteres
        # crus (a sequência só some quando completa): mantém a
        # medição do prefixo inteiro, como sempre foi.
        resultado = ""
        for char in texto:
            if largura_celulas(resultado + char) > alvo:
                break
            resultado += char
    else:
        # Sem ANSI a largura é aditiva: acumula numa passada só, em
        # vez de remediar o prefixo a cada caractere (O(n²)).
        partes: list[str] = []
        largura = 0
        for char in texto:
            largura_char = _largura_caractere(char)
            if largura + largura_char > alvo:
                break
            partes.append(char)
            largura += largura_char
        resultado = "".join(partes)
    return resultado if limite <= 3 else resultado + "..."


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
    # Larguras acompanhadas de forma incremental: remediar a linha
    # candidata inteira a cada palavra era O(n²) no tamanho do texto.
    # A soma é exata porque as palavras vêm de split() (sem ANSI
    # atravessando o espaço) e a largura é aditiva entre palavras.
    linhas: list[str] = []
    for paragrafo in texto.splitlines() or [""]:
        palavras = paragrafo.split()
        if not palavras:
            linhas.append("")
            continue
        atual = ""
        largura_atual = 0
        for palavra in palavras:
            largura_palavra = largura_celulas(palavra)
            if largura_palavra > limite:
                if atual:
                    linhas.append(atual)
                    atual = ""
                    largura_atual = 0
                pedaco = ""
                largura_pedaco = 0
                for char in palavra:
                    largura_char = _largura_caractere(char) if "\x1b" not in palavra else None
                    if pedaco and (
                        largura_pedaco + largura_char > limite
                        if largura_char is not None
                        else largura_celulas(pedaco + char) > limite
                    ):
                        linhas.append(pedaco)
                        pedaco = char
                        largura_pedaco = largura_celulas(char)
                    else:
                        pedaco += char
                        largura_pedaco += largura_char if largura_char is not None else largura_celulas(char)
                atual = pedaco
                # Com ANSI cortado no meio do token, a soma por
                # caractere não é a largura do pedaço: remede só ele.
                largura_atual = largura_celulas(pedaco) if "\x1b" in palavra else largura_pedaco
                continue
            if atual and largura_atual + 1 + largura_palavra > limite:
                linhas.append(atual)
                atual = palavra
                largura_atual = largura_palavra
            elif atual:
                atual = f"{atual} {palavra}"
                largura_atual += 1 + largura_palavra
            else:
                atual = palavra
                largura_atual = largura_palavra
        if atual:
            linhas.append(atual)
    return linhas or [""]


def quebrar_com_prefixo(texto: Any, largura: int, prefixo_primeira: str, prefixo_seguintes: str) -> list[str]:
    """Quebra em linhas de até ``largura`` células, com prefixos por linha."""
    linhas: list[str] = []
    prefixo = prefixo_primeira
    atual = ""
    largura_atual = 0
    # Espaço útil de cada prefixo medido uma vez (antes: a cada
    # palavra e a cada caractere de token longo), e larguras da
    # linha/palavra acompanhadas sem remediar a candidata inteira.
    espacos = {
        prefixo_primeira: max(1, int(largura) - largura_celulas(prefixo_primeira)),
        prefixo_seguintes: max(1, int(largura) - largura_celulas(prefixo_seguintes)),
    }

    for palavra in str(texto).split():
        largura_palavra = largura_celulas(palavra)
        # Com ANSI na palavra, a largura visível não é a soma dos
        # caracteres crus: pedaço e resto são remediados, como antes.
        tem_ansi = "\x1b" in palavra
        while largura_palavra > espacos[prefixo]:
            if atual:
                linhas.append(prefixo + atual)
                prefixo, atual, largura_atual = prefixo_seguintes, "", 0
                continue
            pedaco = ""
            largura_pedaco = 0
            for char in palavra:
                if pedaco and (
                    largura_celulas(pedaco + char) > espacos[prefixo]
                    if tem_ansi
                    else largura_pedaco + _largura_caractere(char) > espacos[prefixo]
                ):
                    break
                pedaco += char
                largura_pedaco += _largura_caractere(char)
            linhas.append(prefixo + pedaco)
            prefixo = prefixo_seguintes
            palavra = palavra[len(pedaco) :]
            largura_palavra = largura_celulas(palavra) if tem_ansi else largura_palavra - largura_pedaco
        separador = 1 if atual else 0
        if largura_atual + separador + largura_palavra <= espacos[prefixo]:
            atual = f"{atual} {palavra}" if atual else palavra
            largura_atual += separador + largura_palavra
        else:
            linhas.append(prefixo + atual)
            prefixo, atual, largura_atual = prefixo_seguintes, palavra, largura_palavra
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
    largura_atual = 0
    # A largura da candidata é a soma das partes (as sequências ANSI
    # dos programas não contêm espaço, então nenhuma atravessa a
    # divisão por " "): acompanhar incrementalmente evita remediar a
    # linha inteira a cada palavra. Se algum ESC não formar uma
    # sequência reconhecida (ex.: CSI com espaço), volta à medição
    # da candidata inteira, que é a referência exata.
    somavel = linha.count("\x1b") == len(_ANSI.findall(linha))
    for palavra in linha.split(" "):
        if not primeira and not palavra:
            atual += " "  # espaço duplo no meio da linha
            largura_atual += 1
            continue
        largura_palavra = largura_celulas(palavra)
        candidata = palavra if primeira else f"{atual} {palavra}"
        largura_candidata = (
            largura_palavra if primeira else largura_atual + 1 + largura_palavra
        )
        if not somavel:
            largura_candidata = largura_celulas(candidata)
        if largura_candidata <= limite:
            atual, primeira, largura_atual = candidata, False, largura_candidata
            continue
        if not primeira:
            linhas.append(atual.rstrip())
        atual, primeira = margem + palavra, False
        largura_atual = recuo + largura_palavra
    if atual.strip():
        linhas.append(atual)
    return linhas or [linha]


wrap_ansi_line = quebrar_linha_ansi
