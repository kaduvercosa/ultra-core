"""Primitivas de apresentação compartilhadas: UM desenho para todos os modos.

A auditoria visual (retroativos, manutenção, entrada e download) mostrou
dois desenhos convivendo: caixa-título vazia de 48 colunas + pares soltos
num programa, painéis fechados de 72 no outro, blocos por faixa com e sem
respiro/cor. Este módulo é a fonte única do desenho que os dois programas
devem usar em TODOS os modos (tags/lyrics retroativos, duplicates,
cleanup, organize, scan, library, stats, inspect, sync, config...):

- **largura única**: teto de :data:`LARGURA_APRESENTACAO` (72) colunas
  para painel e para bloco aberto; em terminal mais estreito vale
  ``largura do terminal - 1`` (a coluna a menos evita a quebra na última
  coluna), com o piso das caixas do núcleo. Nada de 48 num modo, 72
  noutro e 110 noutro dentro da apresentação de uma operação (home/ajuda
  continuam nos painéis próprios de :mod:`ultra_core.ui.paineis`).
- **painel com conteúdo**: título na borda e o corpo DENTRO da caixa;
  painel sem corpo não é desenhado (nada de caixa-título vazia).
- **pares ``rótulo: valor``**: rótulo (com os dois-pontos) em
  ``accent_color``, valor e explicação na cor padrão do terminal --
  a regra do Eduardo. Rótulos do mesmo grupo alinham numa coluna só
  (teto de 30 células, para o valor não ir parar longe); valor longo
  quebra com a continuação alinhada sob o valor.
- **legenda de cores**: a palavra da cor colorida (verde = alteração
  aplicada, amarelo = atenção, cinza = nada a alterar, vermelho =
  erro) e a explicação na cor padrão.
- **bloco por item**: cabeçalho com status (``[+]`` verde alterado,
  ``[-]`` cinza inalterado, ``[!]`` amarelo atenção / vermelho erro),
  detalhes ``rótulo: valor`` com o rótulo em accent e diff por campo
  (``~ CAMPO:`` verde, ``- velho`` amarelo, ``+ novo`` verde).
- **resumo explicado**: ``• rótulo: número  explicação`` (rótulo em
  accent, número no tom semântico quando dado, explicação na cor
  padrão), linha de conclusão ``[+]`` verde e comando sugerido em
  accent com a explicação na cor padrão.
- **respiros padronizados**: nenhum bloco nasce com linha em branco
  inicial nem final; :func:`juntar_blocos` põe exatamente UMA linha em
  branco entre blocos. Quem emite vários blocos de uma vez usa
  :meth:`Apresentacao.emitir` com todos eles.
- **cor desligada é cor desligada**: tudo passa pelo
  :class:`~ultra_core.ui.terminal.TerminalUI` (``NO_COLOR``/sem TTY/
  ``--no-color`` => nenhum ANSI), e a medição é por células
  (:mod:`ultra_core.ui.texto`), então emoji/CJK não desalinham a caixa.
  Mesmo assim, título de painel vai SEM emoji: os dois programas
  divergiam nisso e o glifo muda de largura entre terminais.

Uso típico num modo retroativo::

    from ultra_core.ui import Apresentacao, BlocoItem, DiffCampo, LinhaResumo

    ap = Apresentacao(ui)  # ui: TerminalUI já configurado do programa
    ap.emitir(
        ap.painel("TAGS RETROATIVAS", pares=[("Pasta", pasta),
                                             ("Arquivos", total),
                                             ("Modo", "simulação (--dry-run)")]),
        ap.legenda_cores(),
        ap.bloco_item(BlocoItem(
            "02 - Segunda.flac", status="alterado", indice=(2, 5),
            detalhes=[("Capa", "não pesquisada")],
            diffs=[DiffCampo("ARTIST", antigos="A, B", novos=["A", "B"])],
        )),
        ap.resumo("Resumo da simulação", [
            LinhaResumo("Arquivos analisados", 5, "faixas encontradas na pasta"),
            LinhaResumo("Seriam atualizados", 1, "tags e/ou capa", tom="verde"),
            LinhaResumo("Erros", 0, "falhas ao gravar", tom="cinza"),
        ], conclusao="Simulação concluída -- nenhum arquivo foi alterado.",
           comando="meu-dl tags --offline", rotulo_comando="Para aplicar de verdade"),
    )

Todas as funções de desenho devolvem ``list[str]`` (linhas prontas, sem
escrever nada): dá para testar por snapshot, compor com
:func:`juntar_blocos` e só então emitir. Tuplas simples são aceitas onde
há dataclass (``("Pasta", valor)``, ``("ARTIST", velho, novo)``...), para
a adoção nos programas não virar cerimônia.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from ultra_core.ui.cor import AMARELO, CINZA, NEGRITO, RESET, VERDE, VERMELHO
from ultra_core.ui.terminal import BOX_RULE, TerminalUI
from ultra_core.ui.texto import largura_celulas, preencher, quebrar_com_prefixo, quebrar_linhas

# Teto único da apresentação de uma operação (painel e bloco aberto).
# 72 é a largura que os painéis de manutenção/inspect/config já usavam;
# a caixa-título de 48 e os pares soltos a 34 colunas somem.
LARGURA_APRESENTACAO = 72
# Teto da coluna de rótulos de um grupo: acima disso o rótulo ganha a
# linha inteira e o valor desce recuado (não empurra o grupo todo).
ROTULO_MAX = 30

# Status do bloco por item -> (marcador, cor). Os nomes em inglês são
# apelidos aceitos na entrada; a saída é sempre a mesma.
_STATUS: dict[str, tuple[str, str]] = {
    "alterado": ("+", VERDE),
    "ok": ("+", VERDE),
    "inalterado": ("-", CINZA),
    "skip": ("-", CINZA),
    "atencao": ("!", AMARELO),
    "atenção": ("!", AMARELO),
    "warn": ("!", AMARELO),
    "erro": ("!", VERMELHO),
    "error": ("!", VERMELHO),
    "info": ("i", ""),  # cor vazia = accent (resolvido na hora)
}

# Tons semânticos aceitos em Par/LinhaResumo -> código ANSI ("" = padrão,
# "accent" = accent_color do programa).
_TONS: dict[str, str] = {
    "": "",
    "padrao": "",
    "padrão": "",
    "accent": "accent",
    "verde": VERDE,
    "alterado": VERDE,
    "ok": VERDE,
    "amarelo": AMARELO,
    "atencao": AMARELO,
    "atenção": AMARELO,
    "warn": AMARELO,
    "cinza": CINZA,
    "inalterado": CINZA,
    "skip": CINZA,
    "vermelho": VERMELHO,
    "erro": VERMELHO,
    "error": VERMELHO,
}

# Legenda padrão: (palavra, explicação). Quem chama pode trocar as
# explicações (ex.: lyrics: "letra inserida ou alterada") mantendo as cores.
LEGENDA_PADRAO: tuple[tuple[str, str], ...] = (
    ("verde", "alteração aplicada"),
    ("amarelo", "atenção: algo ficou pendente"),
    ("cinza", "nada a alterar"),
    ("vermelho", "erro"),
)


@dataclass(frozen=True)
class Par:
    """Um par ``rótulo: valor`` (cabeçalho, painel, detalhe).

    ``explicacao`` vai depois do valor, na cor padrão. ``tom`` colore o
    VALOR (ex.: número do resumo); ``tom_rotulo`` colore o rótulo no
    lugar do accent (ex.: ``SIMULAÇÃO`` em amarelo). Tons aceitos:
    ``verde``/``amarelo``/``cinza``/``vermelho``/``accent``/``padrao``
    (e os apelidos ``alterado``/``atencao``/``inalterado``/``erro``).
    """

    rotulo: str
    valor: Any = ""
    explicacao: str = ""
    tom: str = ""
    tom_rotulo: str = ""


@dataclass(frozen=True)
class LinhaResumo(Par):
    """Uma linha do resumo explicado: rótulo, número/valor e explicação."""


@dataclass(frozen=True)
class DiffCampo:
    """Diff de um campo: ``~ CAMPO:`` / ``- velho`` / ``+ novo``.

    ``antigos``/``novos`` aceitam um valor só ou vários (multi-valor:
    um ``-``/``+`` por valor). Lado vazio sai como ``(vazio)`` para a
    remoção/adição ficar explícita.
    """

    campo: str
    antigos: Any = ()
    novos: Any = ()

    def __post_init__(self) -> None:
        for nome in ("antigos", "novos"):
            valor = getattr(self, nome)
            if valor is None:
                valor = ()
            elif isinstance(valor, (str, bytes)) or not isinstance(valor, Iterable):
                valor = (valor,)
            else:
                valor = tuple(valor)
            object.__setattr__(self, nome, valor)


@dataclass(frozen=True)
class BlocoItem:
    """Bloco de um item (faixa/arquivo/grupo) com status e detalhes.

    ``status``: ``alterado`` (``[+]`` verde), ``inalterado`` (``[-]``
    cinza), ``atencao`` (``[!]`` amarelo) ou ``erro`` (``[!]`` vermelho).
    ``indice`` aceita ``(2, 5)`` (vira ``[2/5]``) ou texto pronto.
    ``detalhes`` são pares ``(rótulo, valor)``, textos livres ou
    :class:`DiffCampo` (para o diff sair na posição certa); ``diffs``
    são os diffs que vão depois de todos os detalhes.
    """

    titulo: str
    status: str = "inalterado"
    detalhes: Sequence[Any] = ()
    diffs: Sequence[Any] = ()
    indice: Any = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "detalhes", tuple(self.detalhes or ()))
        object.__setattr__(self, "diffs", tuple(self.diffs or ()))


# ---------------------------------------------------------------------------
# Heurística do ":": só rótulo curto no início leva accent
# ---------------------------------------------------------------------------
# Fragmento de explicação NÃO é rótulo: "a 4; padrão:", "socks5 exige:",
# "queda de rede):", "Tidal inválido...):" -- todos têm dígito, ponto e
# vírgula, parêntese ou reticências antes do ":". Rótulo de verdade é
# curto (até 4 palavras / 32 células), feito de letras (hífen e " / "
# valem: "Multi-tags", "Sem letra / com falha") e começa a linha
# (recuo/marcador à parte). Campo de tag em caixa alta com dígito
# ("TPE1") também é rótulo.
_RE_ROTULO = re.compile(
    r"^[^\W\d_](?:[^\W\d_]|['’-])*(?: (?:[^\W\d_](?:[^\W\d_]|['’-])*|/))*$",
    re.UNICODE,
)
_RE_CAMPO = re.compile(r"^[A-Z][A-Z0-9_ -]*$")


def parece_rotulo(candidato: str) -> bool:
    """O texto antes de um ``:`` parece um rótulo curto (e não explicação)?

    É a heurística única dos dois programas para texto livre (home,
    ajuda, doctor, detalhes em texto): frase longa, fragmento com
    dígito/pontuação (``a 4; padrão``, ``socks5 exige``), parêntese
    aberto, URL e caminho não são rótulo e ficam na cor padrão.
    """
    rot = str(candidato).strip()
    if not rot or len([p for p in rot.split() if p != "/"]) > 4 or largura_celulas(rot) > 32:
        return False
    if "://" in rot or rot.endswith("/") or "--" in rot:
        return False
    if any(c in rot for c in ";,.()[]{}<>|=\\"):
        return False
    if _RE_CAMPO.fullmatch(rot):
        return True
    return bool(_RE_ROTULO.fullmatch(rot))


def colorir_rotulo(
    texto: str,
    terminal: TerminalUI | None = None,
    *,
    resto: Callable[[str], str] | None = None,
) -> str:
    """Colori em accent só o rótulo curto antes do primeiro ``:``.

    O resto da linha fica na cor padrão (ou no estilo de ``resto``, ex.:
    mudo no doctor). Linha que já tem ANSI, sem ``:`` ou cujo trecho
    antes do ``:`` não parece rótulo (:func:`parece_rotulo`) volta
    intacta -- fragmento de explicação nunca é colorido.
    """
    term = terminal if terminal is not None else TerminalUI()
    texto = str(texto)
    if "\x1b[" in texto or not term.cor_ligada:
        return resto(texto) if (resto and "\x1b[" not in texto) else texto
    cabeca, sep, cauda = texto.partition(":")
    if not sep or (cauda and not cauda[0].isspace()):
        return resto(texto) if resto else texto
    recuo = cabeca[: len(cabeca) - len(cabeca.lstrip())]
    miolo = cabeca.strip()
    # Marcador de lista antes do rótulo ("• Pasta: ...") fica fora da cor.
    marcador = ""
    if miolo[:1] in ("•", "-") and miolo[1:2] == " ":
        marcador, miolo = miolo[:2], miolo[2:].strip()
    if not parece_rotulo(miolo):
        return resto(texto) if resto else texto
    cauda_txt = resto(cauda) if resto else cauda
    return f"{recuo}{marcador}{term.accent.escape}{miolo}:{term.c(RESET)}{cauda_txt}"


def juntar_blocos(*blocos: Any) -> str:
    """Junta blocos com exatamente UMA linha em branco entre eles.

    Aceita ``list[str]``, texto com ``\\n``, ``None`` e bloco vazio
    (ignorados). O resultado nunca começa nem termina com linha em
    branco -- o respiro inicial variável entre modos acaba aqui.
    """
    partes: list[str] = []
    for bloco in blocos:
        if bloco is None:
            continue
        if isinstance(bloco, (list, tuple)):
            texto = "\n".join(str(linha) for linha in bloco)
        else:
            texto = str(bloco)
        texto = texto.strip("\n")
        if texto.strip():
            partes.append(texto)
    return "\n\n".join(partes)


class Apresentacao:
    """O desenho único, ligado ao terminal (accent/cor/largura) do programa.

    ``largura`` explícita só ENCOLHE o teto de 72 (teste/tela estreita);
    sem ela vale ``min(72, terminal - 1)``. Todos os métodos de desenho
    devolvem ``list[str]`` sem escrever; :meth:`emitir` escreve os
    blocos juntos, com um respiro entre eles e nenhum no início.
    """

    def __init__(
        self, terminal: TerminalUI | None = None, *, largura: int | None = None
    ) -> None:
        self.terminal = terminal if terminal is not None else TerminalUI()
        self._largura = largura

    @property
    def largura(self) -> int:
        """Largura total única (painel e bloco aberto), teto de 72."""
        if self._largura is not None:
            return max(20, min(LARGURA_APRESENTACAO, int(self._largura)))
        return self.terminal.largura_caixa(LARGURA_APRESENTACAO)

    # -- cor -----------------------------------------------------------------
    def _pintar(self, codigo: str, texto: str) -> str:
        codigo = self.terminal.c(codigo)
        return f"{codigo}{texto}{self.terminal.c(RESET)}" if codigo else texto

    def _accent(self, texto: str) -> str:
        return self._pintar(self.terminal.accent.escape, texto)

    def _codigo_tom(self, tom: str) -> str:
        codigo = _TONS.get(str(tom or "").strip().lower(), "")
        return self.terminal.accent.escape if codigo == "accent" else codigo

    def _glifo(self, bonito: str, ascii_: str) -> str:
        return bonito if self.terminal.unicode_ligado else ascii_

    # -- normalização de entrada ----------------------------------------------
    @staticmethod
    def _par(item: Any) -> Par:
        if isinstance(item, Par):
            return item
        if isinstance(item, dict):
            return Par(
                rotulo=str(item.get("rotulo", "")),
                valor=item.get("valor", ""),
                explicacao=str(item.get("explicacao", "") or ""),
                tom=str(item.get("tom", "") or ""),
                tom_rotulo=str(item.get("tom_rotulo", "") or ""),
            )
        partes = tuple(item)
        rotulo = str(partes[0]) if partes else ""
        valor = partes[1] if len(partes) > 1 else ""
        explicacao = str(partes[2]) if len(partes) > 2 and partes[2] else ""
        tom = str(partes[3]) if len(partes) > 3 and partes[3] else ""
        return Par(rotulo=rotulo, valor=valor, explicacao=explicacao, tom=tom)

    @staticmethod
    def _diff(item: Any) -> DiffCampo:
        if isinstance(item, DiffCampo):
            return item
        if isinstance(item, dict):
            return DiffCampo(
                campo=str(item.get("campo", "")),
                antigos=item.get("antigos", item.get("antigo", ())),
                novos=item.get("novos", item.get("novo", ())),
            )
        partes = tuple(item)
        return DiffCampo(
            campo=str(partes[0]) if partes else "",
            antigos=partes[1] if len(partes) > 1 else (),
            novos=partes[2] if len(partes) > 2 else (),
        )

    # -- pares rótulo: valor ----------------------------------------------------
    def _largura_rotulo(self, pares: Sequence[Par], largura_linha: int, prefixo: str) -> int:
        teto = min(ROTULO_MAX, max(8, largura_linha - len(prefixo) - 14))
        # Rótulo acima do teto sai da conta: ele ganha linha própria e
        # não empurra os valores do grupo inteiro para a direita.
        candidatos = [
            largura
            for largura in (largura_celulas(p.rotulo.rstrip(":")) for p in pares)
            if largura <= teto
        ]
        return max(candidatos, default=teto)

    def _linhas_par(
        self, par: Par, largura_linha: int, prefixo: str, largura_rotulo: int
    ) -> list[str]:
        rotulo = str(par.rotulo).rstrip(":")
        valor = "" if par.valor is None else str(par.valor)
        explicacao = str(par.explicacao or "")
        texto = valor
        if explicacao:
            texto = f"{valor}  {explicacao}" if valor else explicacao
        cor_rotulo = self._codigo_tom(par.tom_rotulo) or self.terminal.accent.escape
        if largura_celulas(rotulo) > largura_rotulo:
            # Rótulo longo demais para a coluna: linha própria e o valor
            # desce recuado, sem empurrar o grupo inteiro para a direita.
            cabeca = self._pintar(cor_rotulo, f"{rotulo}:")
            if not texto:
                return [prefixo + cabeca]
            recuo = " " * (len(prefixo) + 3)
            linhas = [prefixo + cabeca]
            segmentos = quebrar_com_prefixo(texto, largura_linha, recuo, recuo)
            if segmentos:
                segmentos[0] = recuo + self._colorir_segmento(
                    segmentos[0][len(recuo) :], valor, par.tom
                )
            linhas += segmentos
            return linhas
        rotulo_txt = preencher(rotulo, largura_rotulo) + ":"
        # Recuo do valor só com espaços: o bullet do prefixo não se repete
        # nas linhas de continuação.
        prefixo_valor = " " * (len(prefixo) + largura_rotulo + 2)
        if not texto:
            return [prefixo + self._pintar(cor_rotulo, rotulo_txt)]
        segmentos = quebrar_com_prefixo(
            texto, largura_linha, prefixo_valor, prefixo_valor
        )
        # A primeira linha troca o recuo pelo rótulo colorido (mesma largura).
        primeira = self._colorir_segmento(
            segmentos[0][len(prefixo_valor) :], valor, par.tom
        )
        linhas = [prefixo + self._pintar(cor_rotulo, rotulo_txt) + " " + primeira]
        linhas += segmentos[1:]
        return linhas

    def _colorir_segmento(self, segmento: str, valor: str, tom: str) -> str:
        """Colore o valor no início do segmento puro, sem tocar na explicação.

        Trabalha no texto ainda sem ANSI: procurar o valor na linha já
        montada acharia o dígito dentro do código do accent (``255;128;0``
        contém ``1`` e ``0``). Se o valor quebrou de linha, o segmento
        inteiro é o primeiro pedaço dele e leva a cor toda.
        """
        codigo = self._codigo_tom(tom)
        if not codigo or not valor or not segmento:
            return segmento
        if segmento.startswith(valor):
            return self._pintar(codigo, valor) + segmento[len(valor) :]
        return self._pintar(codigo, segmento)

    def pares(self, pares: Iterable[Any], *, recuo: int = 1) -> list[str]:
        """Pares abertos com bullet: `` • Rótulo: valor  explicação``.

        É o formato do cabeçalho/resumo fora de caixa; dentro de painel
        use :meth:`painel` com ``pares=`` (mesmo alinhamento, sem bullet).
        """
        lista = [self._par(p) for p in pares]
        if not lista:
            return []
        prefixo = " " * recuo + self._glifo("•", "-") + " "
        largura_rotulo = self._largura_rotulo(lista, self.largura, prefixo)
        linhas: list[str] = []
        for par in lista:
            linhas += self._linhas_par(par, self.largura, prefixo, largura_rotulo)
        return linhas

    # -- painel com conteúdo -----------------------------------------------------
    def painel(
        self,
        titulo: str,
        pares: Iterable[Any] = (),
        linhas: Iterable[Any] = (),
    ) -> list[str]:
        """Painel fechado de 72 (teto) com título na borda e corpo dentro.

        ``pares`` viram ``RÓTULO: valor`` alinhados (rótulo em accent,
        valor na cor padrão); ``linhas`` são textos livres (quebrados na
        largura interna, rótulo curto antes de ``:`` em accent) e
        ``None`` vira divisória. Sem corpo, devolve ``[]``: caixa-título
        vazia não existe neste desenho. Título sem emoji, por favor --
        é o que mantém a caixa alinhada em qualquer terminal.
        """
        lista_pares = [self._par(p) for p in pares]
        lista_linhas = list(linhas)
        if not lista_pares and not any(l is not None and str(l).strip() for l in lista_linhas):
            return []
        interno = self.largura - 4
        internas: list[Any] = []
        if lista_pares:
            largura_rotulo = self._largura_rotulo(lista_pares, interno, "")
            for par in lista_pares:
                internas += self._linhas_par(par, interno, "", largura_rotulo)
        for linha in lista_linhas:
            if linha is None:
                internas.append(BOX_RULE)
            elif isinstance(linha, (Par, tuple, dict)):
                par = self._par(linha)
                largura_rotulo = self._largura_rotulo([par], interno, "")
                internas += self._linhas_par(par, interno, "", largura_rotulo)
            else:
                for parte in quebrar_linhas(str(linha), interno):
                    internas.append(colorir_rotulo(parte, self.terminal))
        return self.terminal.caixa(
            str(titulo), internas, largura_exata=self.largura
        )

    # -- legenda de cores ---------------------------------------------------------
    def legenda_cores(
        self,
        itens: Iterable[Any] | None = None,
        *,
        titulo: str = "Legenda das cores",
    ) -> list[str]:
        """Legenda das cores semânticas, palavra colorida + explicação padrão.

        Sem ``itens``, a legenda padrão (verde/amarelo/cinza/vermelho).
        ``itens`` aceita ``(palavra, explicação)`` -- a cor sai da palavra
        -- ou ``(palavra, explicação, tom)`` para palavra fora do padrão.
        """
        if itens is None:
            itens = LEGENDA_PADRAO
        normalizados: list[tuple[str, str, str]] = []
        for item in itens:
            partes = tuple(item)
            palavra = str(partes[0])
            explicacao = str(partes[1]) if len(partes) > 1 else ""
            tom = str(partes[2]) if len(partes) > 2 and partes[2] else palavra
            normalizados.append((palavra, explicacao, tom))
        if not normalizados:
            return []
        bullet = self._glifo("•", "-")
        largura_palavra = max(largura_celulas(p) for p, _, _ in normalizados) + 2
        linhas = [" " + self._accent(f"{titulo}:")]
        for palavra, explicacao, tom in normalizados:
            codigo = self._codigo_tom(tom)
            marca = self._pintar(codigo, f"{bullet} {palavra}")
            prefixo = "   " + " " * (2 + largura_palavra)
            if not explicacao:
                linhas.append(f"   {marca}")
                continue
            segmentos = quebrar_com_prefixo(
                explicacao, self.largura, prefixo, prefixo
            )
            primeira = segmentos[0][len(prefixo) :]
            folga = " " * (largura_palavra - largura_celulas(palavra))
            linhas.append(f"   {marca}{folga}{primeira}")
            linhas += segmentos[1:]
        return linhas

    # -- bloco por item -------------------------------------------------------------
    def _linhas_diff(self, diff: DiffCampo) -> list[str]:
        linhas = ["      " + self._pintar(VERDE, f"~ {diff.campo}:")]
        for sinal, cor, valores in (
            ("-", AMARELO, diff.antigos),
            ("+", VERDE, diff.novos),
        ):
            exibidos = list(valores) if valores else [""]
            for valor in exibidos:
                texto = str(valor) if str(valor) else "(vazio)"
                prefixo = f"          {sinal} "
                recuo = " " * len(prefixo)
                for segmento in quebrar_com_prefixo(
                    texto, self.largura, prefixo, recuo
                ):
                    linhas.append(self._pintar(cor, segmento))
        return linhas

    def bloco_item(
        self,
        item: Any,
        *,
        status: str | None = None,
        detalhes: Iterable[Any] | None = None,
        diffs: Iterable[Any] | None = None,
        indice: Any = None,
    ) -> list[str]:
        """Bloco de um item: cabeçalho com status, detalhes e diffs.

        Aceita um :class:`BlocoItem` ou o título solto com os campos por
        palavra-chave. O cabeçalho inteiro leva a cor do status; nos
        detalhes só o rótulo antes de ``:`` leva accent (valor na cor
        padrão), inclusive no item inalterado -- nada de detalhe sem cor
        nem de faixa alterada sem ``[+]``.
        """
        if isinstance(item, BlocoItem):
            bloco = item
            if status is not None or detalhes is not None or diffs is not None or indice is not None:
                bloco = BlocoItem(
                    titulo=bloco.titulo,
                    status=status if status is not None else bloco.status,
                    detalhes=tuple(detalhes) if detalhes is not None else bloco.detalhes,
                    diffs=tuple(diffs) if diffs is not None else bloco.diffs,
                    indice=indice if indice is not None else bloco.indice,
                )
        else:
            bloco = BlocoItem(
                titulo=str(item),
                status=status or "inalterado",
                detalhes=tuple(detalhes or ()),
                diffs=tuple(diffs or ()),
                indice=indice if indice is not None else "",
            )
        marcador, cor = _STATUS.get(str(bloco.status).strip().lower(), _STATUS["info"])
        if not cor:
            cor = self.terminal.accent.escape
        indice_txt = ""
        if isinstance(bloco.indice, (tuple, list)) and len(bloco.indice) == 2:
            indice_txt = f"[{bloco.indice[0]}/{bloco.indice[1]}] "
        elif bloco.indice:
            indice_txt = f"{bloco.indice} "
        prefixo = f"[{marcador}] "
        cabecalho = f"{indice_txt}{bloco.titulo}".strip()
        linhas = [
            self._pintar(cor, segmento)
            for segmento in quebrar_com_prefixo(
                cabecalho, self.largura, prefixo, " " * len(prefixo)
            )
        ]
        # Detalhes em pares alinham entre si; texto livre e diff saem na
        # posição em que foram dados.
        pares_detalhe = [
            self._par(d)
            for d in bloco.detalhes
            if isinstance(d, (Par, tuple, dict)) and not isinstance(d, DiffCampo)
        ]
        largura_rotulo = self._largura_rotulo(pares_detalhe, self.largura, "   ")
        for detalhe in bloco.detalhes:
            if isinstance(detalhe, DiffCampo):
                linhas += self._linhas_diff(detalhe)
            elif isinstance(detalhe, (Par, tuple, dict)):
                linhas += self._linhas_par(
                    self._par(detalhe), self.largura, "   ", largura_rotulo
                )
            else:
                for segmento in quebrar_com_prefixo(
                    str(detalhe), self.largura, "   ", "   "
                ):
                    linhas.append(colorir_rotulo(segmento, self.terminal))
        for diff in bloco.diffs:
            linhas += self._linhas_diff(self._diff(diff))
        return linhas

    def blocos_itens(self, itens: Iterable[Any]) -> list[str]:
        """Vários blocos de item com UM respiro entre eles (sem colar)."""
        blocos = [self.bloco_item(item) for item in itens]
        texto = juntar_blocos(*blocos)
        return texto.split("\n") if texto else []

    # -- resumo, conclusão e comando sugerido ---------------------------------------
    def conclusao(self, texto: str, *, status: str = "alterado") -> list[str]:
        """Linha de conclusão: ``[+] texto`` verde (ou o status dado)."""
        marcador, cor = _STATUS.get(str(status).strip().lower(), _STATUS["alterado"])
        if not cor:
            cor = self.terminal.accent.escape
        prefixo = f"[{marcador}] "
        return [
            self._pintar(cor, segmento)
            for segmento in quebrar_com_prefixo(
                str(texto), self.largura, prefixo, " " * len(prefixo)
            )
        ]

    def comando_sugerido(
        self,
        comando: str,
        *,
        rotulo: str = "Para aplicar",
        sufixo: str = "",
    ) -> list[str]:
        """``[i] Rótulo: comando`` -- rótulo e comando em accent, resto padrão.

        É a linha final dos modos (``Para aplicar de verdade: meu-dl tags
        --offline``, ``Para desfazer: meu-dl tags --undo <id>``): o
        comando nunca sai sem cor e a explicação nunca sai colorida.
        """
        rotulo = str(rotulo).rstrip(":")
        cabeca = f"[i] {rotulo}: "
        disponivel = self.largura - largura_celulas(cabeca)
        linhas: list[str] = []
        if disponivel >= 20 and largura_celulas(cabeca) <= 34:
            segmentos = quebrar_com_prefixo(
                str(comando), self.largura, " " * len(cabeca), "    "
            )
            primeira = segmentos[0][len(cabeca) :]
            linhas.append(
                self._accent(cabeca.rstrip()) + " " + self._accent(primeira)
            )
            linhas += [self._accent(s) for s in segmentos[1:]]
        else:
            linhas.append(self._accent(cabeca.rstrip()))
            linhas += [
                self._accent(s)
                for s in quebrar_com_prefixo(str(comando), self.largura, "    ", "    ")
            ]
        if sufixo:
            # Sufixo na cor padrão, colado se couber, senão recuado abaixo.
            if largura_celulas(linhas[-1]) + 1 + largura_celulas(sufixo) <= self.largura:
                linhas[-1] = f"{linhas[-1]} {sufixo}"
            else:
                linhas += quebrar_com_prefixo(sufixo, self.largura, "    ", "    ")
        return linhas

    def resumo(
        self,
        titulo: str,
        linhas: Iterable[Any],
        *,
        conclusao: str = "",
        status_conclusao: str = "alterado",
        comando: str = "",
        rotulo_comando: str = "Para aplicar",
        sufixo_comando: str = "",
    ) -> list[str]:
        """Resumo explicado, com conclusão antes e comando sugerido depois.

        ``linhas`` são :class:`LinhaResumo`/tuplas ``(rótulo, valor,
        explicação[, tom])``. A ordem é a do desenho único: ``[+]``
        conclusão, respiro, ``Título:`` em accent + pares com bullet,
        respiro, ``[i]`` comando sugerido. Sem conclusão/comando, sai só
        o resumo; sem linhas, sai só o que houver (nada de título órfão).
        """
        lista = [self._par(linha) for linha in linhas]
        blocos: list[list[str]] = []
        if conclusao:
            blocos.append(self.conclusao(conclusao, status=status_conclusao))
        if lista:
            bloco = [" " + self._accent(f"{str(titulo).rstrip(':')}:")]
            bloco += self.pares(lista)
            blocos.append(bloco)
        if comando:
            blocos.append(
                self.comando_sugerido(
                    comando, rotulo=rotulo_comando, sufixo=sufixo_comando
                )
            )
        texto = juntar_blocos(*blocos)
        return texto.split("\n") if texto else []

    # -- texto e lista ---------------------------------------------------------------
    def texto(self, texto: str, *, recuo: int = 0) -> list[str]:
        """Parágrafo na cor padrão, quebrado na largura única.

        Rótulo curto no início (``Atenção: ...``) leva accent pela
        heurística; o resto do parágrafo fica na cor padrão.
        """
        prefixo = " " * recuo
        return [
            colorir_rotulo(segmento, self.terminal)
            for segmento in quebrar_com_prefixo(
                str(texto), self.largura, prefixo, prefixo
            )
        ]

    def lista(
        self,
        itens: Iterable[Any],
        *,
        recuo: int = 2,
        marcador: str | None = None,
        tom: str = "",
    ) -> list[str]:
        """Lista simples com bullet, quebra alinhada sob o texto do item."""
        bullet = marcador if marcador is not None else self._glifo("•", "-")
        prefixo = " " * recuo + bullet + " "
        recuo_cont = " " * len(prefixo)
        codigo = self._codigo_tom(tom)
        linhas: list[str] = []
        for item in itens:
            for segmento in quebrar_com_prefixo(
                str(item), self.largura, prefixo, recuo_cont
            ):
                linhas.append(self._pintar(codigo, segmento) if codigo else segmento)
        return linhas

    def titulo_secao(self, titulo: str) -> list[str]:
        """Título de seção aberta: accent + negrito, sem régua solta.

        Para agrupar blocos abertos (ex.: ``CAPAS`` depois do resumo);
        quando o conteúdo é pares, prefira :meth:`painel` ou
        :meth:`resumo`, que já trazem o título no desenho.
        """
        return [" " + self._pintar(
            self.terminal.accent.escape + self.terminal.c(NEGRITO),
            str(titulo).rstrip(":") + ":",
        )]

    # -- emissão ----------------------------------------------------------------------
    def juntar(self, *blocos: Any) -> str:
        """Atalho de :func:`juntar_blocos` (um respiro entre blocos)."""
        return juntar_blocos(*blocos)

    def emitir(self, *blocos: Any, sempre: bool = False) -> None:
        """Escreve os blocos de uma vez: um respiro entre eles, nenhum antes.

        Respeita o ``--quiet`` do terminal (``sempre=True`` ignora, para
        erro/aviso). Bloco vazio não escreve nem deixa linha em branco.
        """
        texto = juntar_blocos(*blocos)
        if not texto:
            return
        if sempre:
            self.terminal.emit_always(texto)
        else:
            self.terminal.emit(texto)
