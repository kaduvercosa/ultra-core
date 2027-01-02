"""Painéis de tela inicial, ajuda e doctor (renderizadores puros).

Extraídos do ``home_screen.py`` do qobuz-dl-ultra -- painéis arredondados
até 110 colunas, tabela de comandos em tela larga e cartões empilhados em
tela estreita -- com tudo que era do programa virando parâmetro: nome do
programa, logo/versão, comandos (uso/exemplo), flags, início rápido,
dicas e os grupos de opções da ajuda. O núcleo desenha; quem chama
fornece os dados (ex.: lidos do parser real de cada programa).

Todas as funções devolvem texto (``str``) e aceitam um
:class:`~ultra_core.ui.terminal.TerminalUI` para herdar accent/cor/
unicode/largura; sem ele, usam um terminal neutro sem cor na largura
pedida. Nada aqui escreve no stdout: quem chama emite (``emit_always``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ultra_core.ui.apresentacao import colorir_rotulo
from ultra_core.ui.cor import CINZA, ESMAECIDO, NEGRITO, RESET
from ultra_core.ui.renderer import Bloco, juntar_blocos
from ultra_core.ui.terminal import BOX_RULE, TerminalUI
from ultra_core.ui.texto import largura_celulas, preencher, quebrar_linhas, truncar

LARGURA_MAX = 110
LARGURA_MIN = 24
LARGURA_TABELA = 96


@dataclass(frozen=True)
class ComandoInfo:
    """Um comando para a tela inicial: nome, aliases, o que faz, uso, exemplo.

    ``uso``/``exemplo`` vão SEM o nome do programa (ele é prefixado na
    tela); vazios caem para o próprio nome / somem.
    """

    nome: str
    descricao: str = ""
    aliases: str = ""
    uso: str = ""
    exemplo: str = ""

    @classmethod
    def de(cls, item: Any) -> ComandoInfo:
        """Aceita ``ComandoInfo``, dict ou tupla (nome, aliases, desc[, uso[, exemplo]])."""
        if isinstance(item, ComandoInfo):
            return item
        if isinstance(item, dict):
            return cls(
                nome=str(item.get("nome", "")),
                descricao=str(item.get("desc", item.get("descricao", "")) or ""),
                aliases=str(item.get("aliases", "") or ""),
                uso=str(item.get("uso", "") or ""),
                exemplo=str(item.get("exemplo", "") or ""),
            )
        partes = tuple(item) + (None,) * (5 - len(tuple(item)))
        return cls(
            nome=str(partes[0]),
            aliases=str(partes[1] or ""),
            descricao=str(partes[2] or ""),
            uso=str(partes[3] or ""),
            exemplo=str(partes[4] or ""),
        )


def _terminal(terminal: TerminalUI | None, largura: int | None) -> tuple[TerminalUI, int, int, str]:
    """Resolve (terminal, largura total, largura da caixa, margem)."""
    term = terminal if terminal is not None else TerminalUI(cor=False)
    total = largura if largura is not None else term.raw_width(fallback=(100, 24))
    total = max(LARGURA_MIN, int(total))
    # Terminal - 1, como nas caixas do desenho único: a caixa nunca
    # encosta na última coluna (quebra feia no a-Shell estreito).
    caixa = min(total - 1, LARGURA_MAX)
    margem = " " * ((total - caixa) // 2)
    return term, total, caixa, margem


class _Estilo:
    """Atalhos de cor dos painéis: accent, mudo (cinza), negrito."""

    def __init__(self, term: TerminalUI) -> None:
        self.term = term
        self.reset = term.c(RESET)

    def _envolver(self, codigo: str, texto: str) -> str:
        return f"{codigo}{texto}{self.reset}" if codigo else texto

    def dest(self, texto: str) -> str:
        return self._envolver(self.term.accent.escape, texto)

    def mudo(self, texto: str) -> str:
        return self._envolver(self.term.c(ESMAECIDO), texto)

    def cinza(self, texto: str) -> str:
        # Cinza fixo (não o DIM, que muda com o tema): é a cor da
        # versão logo abaixo do logo na home dos programas.
        return self._envolver(self.term.c(CINZA), texto)

    def neg(self, texto: str) -> str:
        return self._envolver(self.term.c(NEGRITO), texto)

    def rotulo(self, texto: str, resto: Any = None) -> str:
        """Rótulo curto antes do primeiro ``:`` em accent, resto como dado.

        Regra do Eduardo: só o rótulo curto (com os dois-pontos) é
        colorido e o texto depois fica na cor padrão. A heurística é a
        única do núcleo (:func:`ultra_core.ui.apresentacao.colorir_rotulo`):
        frase longa, fragmento de explicação (``a 4; padrão:``,
        ``socks5 exige:``), parêntese aberto e URL não são rótulo.
        ``resto`` estiliza o trecho depois do ``:`` (ex.: mudo no
        doctor); sem ele, o resto sai cru (cor padrão do terminal).
        """
        return colorir_rotulo(texto, self.term, resto=resto)

    def rotulos(self, linhas: list[str], resto: Any = None) -> list[str]:
        return [self.rotulo(linha, resto) for linha in linhas]


def _com_separadores(blocos: list[list[Any]]) -> list[Any]:
    saida: list[Any] = []
    for i, bloco in enumerate(blocos):
        if i:
            saida.append(BOX_RULE)
        saida += bloco
    return saida


def _painel(
    term: TerminalUI, titulo: str, linhas: list[Any], largura: int, neutro: bool = False
) -> list[str]:
    """Caixa de painel.

    Doctor: bordas cinza, título accent (como sempre). Home/ajuda
    (``neutro=True``): bordas e título na cor padrão do terminal -- lá só
    os comandos levam accent, a explicação fica na cor padrão.
    """
    return term.caixa(titulo, linhas, cor_borda=CINZA, largura_exata=largura, neutro=neutro)


def _juntar(paineis: list[list[str]], margem: str) -> str:
    # Respiro entre painéis é o do renderer (um branco), não regra local.
    texto = juntar_blocos(*(Bloco.painel(painel) for painel in paineis))
    return "\n".join(margem + linha if linha else linha for linha in texto.split("\n"))


def _painel_comandos_largo(
    term: TerminalUI,
    programa: str,
    cmds: list[ComandoInfo],
    largura: int,
    st: _Estilo,
    titulo: str = "Comandos",
) -> list[str]:
    interno = largura - 4
    w_cmd = max(largura_celulas(c.nome) for c in [*cmds, ComandoInfo("COMANDO")]) + 1
    w_desc = max(30, (interno - w_cmd) * 40 // 100)
    w_dir = interno - w_cmd - w_desc - 4
    cab = preencher("COMANDO", w_cmd) + "  " + preencher("O QUE FAZ", w_desc) + "  " + "COMO USAR"
    blocos: list[list[Any]] = []
    for cmd in cmds:
        esq = quebrar_linhas(cmd.descricao, w_desc) if cmd.descricao else [""]
        n_desc = len(esq)
        if cmd.aliases:
            esq += quebrar_linhas(f"(alias: {cmd.aliases})", w_desc)
        uso = cmd.uso or cmd.nome
        direita = [st.dest(x) for x in quebrar_linhas(f"{programa} {uso}", w_dir)]
        if cmd.exemplo:
            for i, x in enumerate(quebrar_linhas(f"{programa} {cmd.exemplo}", w_dir - 4)):
                direita.append((st.dest("ex:") + " " if i == 0 else "    ") + st.dest(x))
        bloco: list[Any] = []
        for i in range(max(len(esq), len(direita))):
            col1 = st.dest(preencher(cmd.nome, w_cmd)) if i == 0 else " " * w_cmd
            texto_esq = esq[i] if i < len(esq) else ""
            pad = " " * max(0, w_desc - largura_celulas(texto_esq))
            if i >= n_desc and texto_esq:
                texto_esq = st.dest(texto_esq)  # alias também é comando
            elif texto_esq:
                texto_esq = st.rotulo(texto_esq)
            col3 = direita[i] if i < len(direita) else ""
            bloco.append(f"{col1}  {texto_esq}{pad}  {col3}")
        blocos.append(bloco)
    return _painel(term, titulo, [cab, BOX_RULE, *_com_separadores(blocos)], largura, neutro=True)


def _painel_comandos_estreito(
    term: TerminalUI,
    programa: str,
    cmds: list[ComandoInfo],
    largura: int,
    st: _Estilo,
    titulo: str = "Comandos",
) -> list[str]:
    interno = largura - 4
    recuo = 2 if interno >= 30 else 1
    pre = 4
    blocos: list[list[Any]] = []
    for cmd in cmds:
        bloco: list[Any] = [st.dest(truncar(cmd.nome, interno))]
        if cmd.aliases:
            alias = f"({cmd.aliases})"
            if largura_celulas(cmd.nome) + 2 + len(alias) <= interno:
                bloco[0] += "  " + st.dest(alias)
            else:
                bloco += [st.dest(linha) for linha in quebrar_linhas(alias, interno)]
        if cmd.descricao:
            bloco += [
                " " * recuo + st.rotulo(linha) for linha in quebrar_linhas(cmd.descricao, interno - recuo)
            ]
        uso = cmd.uso or cmd.nome
        for i, linha in enumerate(quebrar_linhas(f"{programa} {uso}", interno - recuo - pre)):
            marca = preencher("uso", pre) if i == 0 else " " * pre
            bloco.append(" " * recuo + marca + st.dest(linha))
        if cmd.exemplo:
            for i, linha in enumerate(quebrar_linhas(f"{programa} {cmd.exemplo}", interno - recuo - pre)):
                marca = preencher("ex", pre) if i == 0 else " " * pre
                bloco.append(" " * recuo + marca + st.dest(linha))
        blocos.append(bloco)
    return _painel(term, titulo, _com_separadores(blocos), largura, neutro=True)


def _painel_passos(
    term: TerminalUI,
    titulo: str,
    passos: list[tuple[str, str, str]],
    largura: int,
    st: _Estilo,
) -> list[str]:
    """Painel de passos numerados (início rápido): (número, comando, nota)."""
    interno = largura - 4
    blocos: list[list[Any]] = []
    for numero, comando, nota in passos:
        bloco: list[Any] = []
        for i, linha in enumerate(quebrar_linhas(comando, interno - 3)):
            bloco.append((numero + "  " if i == 0 else "   ") + st.dest(linha))
        if nota:
            bloco += ["   " + st.rotulo(linha) for linha in quebrar_linhas(nota, interno - 3)]
        blocos.append(bloco)
    return _painel(term, titulo, _com_separadores(blocos), largura, neutro=True)


def _painel_flags(
    term: TerminalUI,
    flags: list[tuple[str, str]],
    largura: int,
    st: _Estilo,
    titulo: str = "Flags globais",
    separadores: bool = False,
) -> list[str]:
    interno = largura - 4
    w_op = max((largura_celulas(f) for f, _ in flags), default=0) + 2
    if w_op <= interno // 2:
        blocos: list[list[Any]] = []
        for flag, desc in flags:
            bloco: list[Any] = []
            for i, parte in enumerate(quebrar_linhas(desc, interno - w_op)):
                esq = st.dest(preencher(flag, w_op)) if i == 0 else " " * w_op
                bloco.append(esq + st.rotulo(parte))
            blocos.append(bloco)
        linhas = _com_separadores(blocos) if separadores else [linha for bloco in blocos for linha in bloco]
        return _painel(term, titulo, linhas, largura, neutro=True)
    blocos = []
    for flag, desc in flags:
        bloco = [st.dest(linha) for linha in quebrar_linhas(flag, interno)]
        bloco += ["  " + st.rotulo(linha) for linha in quebrar_linhas(desc, interno - 2)]
        blocos.append(bloco)
    return _painel(term, titulo, _com_separadores(blocos), largura, neutro=True)


def _painel_dicas(term: TerminalUI, dicas: list[tuple[str, str]], largura: int, st: _Estilo) -> list[str]:
    interno = largura - 4
    blocos: list[list[Any]] = []
    for comando, nota in dicas:
        bloco: list[Any] = [st.dest(linha) for linha in quebrar_linhas(comando, interno)]
        if nota:
            bloco += ["  " + st.rotulo(linha) for linha in quebrar_linhas(nota, interno - 2)]
        blocos.append(bloco)
    return _painel(term, "Dicas", _com_separadores(blocos), largura, neutro=True)


def render_aviso_update(
    atual: str,
    nova: str,
    *,
    comando: str = "",
    largura: int | None = None,
    terminal: TerminalUI | None = None,
) -> str:
    """Linha centralizada avisando versão nova (discreta, sem caixa)."""
    term, total, _caixa, _margem = _terminal(terminal, largura)
    st = _Estilo(term)
    marca = st.dest(term._glifo("▲", "^"))
    versoes = f"{st.mudo('v' + atual)} {term._glifo('→', '->')} {st.neg(st.dest('v' + nova))}"
    candidatas = [
        f"{marca} Atualização disponível: {versoes}"
        + (f"  {st.mudo('·')}  {st.mudo(comando)}" if comando else ""),
        f"{marca} {st.neg(st.dest('v' + nova))} disponível"
        + (f"  {st.mudo('·')}  {st.mudo(comando)}" if comando else ""),
        f"{marca} {st.neg(st.dest('v' + nova))} disponível",
    ]
    linha = next((c for c in candidatas if largura_celulas(c) <= total), candidatas[-1])
    margem = " " * max((total - largura_celulas(linha)) // 2, 0)
    return margem + linha


def render_home(
    programa: str,
    comandos: Any,
    *,
    versao: str = "",
    texto_versao: str = "",
    logo: str = "",
    flags: Any = (),
    descricao_ajuda: str = "mostra a ajuda geral (ou de um comando)",
    inicio_rapido: Any = (),
    dicas: Any = (),
    comandos_extras: Any = (),
    grupos_flags: Any = (),
    flags_separadores: bool = False,
    largura: int | None = None,
    terminal: TerminalUI | None = None,
) -> str:
    """Tela inicial: logo/versão (se dados), uso, início rápido, comandos,
    flags e dicas -- nos painéis arredondados de até 110 colunas.

    ``comandos`` aceita :class:`ComandoInfo`, dicts ou tuplas; ``flags`` e
    ``dicas`` são pares ``(texto, descrição)``; ``inicio_rapido`` são
    triplas ``(número, comando, nota)``. ``comandos_extras`` e
    ``grupos_flags`` são ``(título, itens)`` p/ ajuda completa sem
    esconder modo/subcomando/flag (painéis próprios, mesmo desenho);
    ``flags_separadores`` separa cada flag com regra também no largo.
    A flag ``-h, --help`` é
    acrescentada ao painel de flags, como no qobuz; quem não tem
    ajuda por comando troca o texto com ``descricao_ajuda`` para não
    anunciar o que não existe.

    Cor: só os comandos (nome/aliases, uso/exemplo, flags, dicas), o
    logo e os rótulos curtos antes de ``:`` (``Uso:``, ``Escolha:``...)
    levam accent; bordas, títulos e o texto depois do ``:`` ficam na
    cor padrão do terminal. A versão, logo abaixo do logo, vai em
    cinza: ``versao`` sai como ``<programa> <versao>`` e
    ``texto_versao`` (quando dado) é a linha pronta, para quem chama
    com outro nome no logo (ex.: logo ``ULTRA-CORE``, uso ``udl``).
    """
    term, _total, caixa, margem = _terminal(terminal, largura)
    st = _Estilo(term)
    cmds = [ComandoInfo.de(c) for c in comandos]

    cabecalho: list[str] = []
    if logo:
        cabecalho += [st.dest(linha) for linha in logo.splitlines()]
    if texto_versao or versao:
        cabecalho.append(st.cinza(texto_versao or f"{programa} {versao}"))
    uso = f"{st.dest('Uso:')} {st.dest(programa)} [FLAGS] COMANDO [ARGUMENTOS]..."
    if largura_celulas(uso) > caixa - 1:
        uso = f"{st.dest('Uso:')} {st.dest(programa)} <comando>"
    cabecalho.append(" " + uso)

    paineis: list[list[str]] = [cabecalho]
    passos = [tuple(p) for p in inicio_rapido]
    if passos:
        paineis.append(_painel_passos(term, "Início rápido", passos, caixa, st))

    def painel_comandos(titulo: str, lista: list[ComandoInfo]) -> list[str]:
        if caixa >= LARGURA_TABELA:
            return _painel_comandos_largo(term, programa, lista, caixa, st, titulo)
        return _painel_comandos_estreito(term, programa, lista, caixa, st, titulo)

    if cmds:
        paineis.append(painel_comandos("Comandos", cmds))
    for titulo, itens in comandos_extras:
        lista = [ComandoInfo.de(c) for c in itens]
        if lista:
            paineis.append(painel_comandos(str(titulo), lista))
    todas_flags = [(str(f), str(d)) for f, d in flags]
    todas_flags.append(("-h, --help", descricao_ajuda))
    paineis.append(_painel_flags(term, todas_flags, caixa, st, separadores=flags_separadores))
    for titulo, itens in grupos_flags:
        lista_flags = [(str(f), str(d)) for f, d in itens]
        if lista_flags:
            paineis.append(
                _painel_flags(term, lista_flags, caixa, st, titulo=str(titulo), separadores=flags_separadores)
            )
    lista_dicas = [(str(c), str(d)) for c, d in dicas]
    if lista_dicas:
        paineis.append(_painel_dicas(term, lista_dicas, caixa, st))
    return _juntar(paineis, margem)


# Nomes de nível do doctor: aceita PASS/WARN/FAIL (qobuz) e ok/aviso/FALHA.
_MARCAS_DOCTOR = {
    "PASS": ("ok", "verde"),
    "OK": ("ok", "verde"),
    "WARN": ("aviso", "amarelo"),
    "AVISO": ("aviso", "amarelo"),
    "FAIL": ("FALHA", "vermelho"),
    "FALHA": ("FALHA", "vermelho"),
}


def render_doctor(
    titulo: str,
    itens: Any,
    *,
    acoes: Any = (),
    resumo: str = "",
    largura: int | None = None,
    terminal: TerminalUI | None = None,
) -> str:
    """Painéis do doctor: ``ok``/``aviso``/``FALHA`` + próximos passos.

    ``itens``: ``(nível, nome, detalhe)`` com nível ``PASS``/``WARN``/
    ``FAIL`` (ou ``ok``/``aviso``/``FALHA``). ``acoes``: ``(nome, o que
    fazer)`` viram o painel "Próximos passos". ``resumo`` fecha num painel
    próprio. Quem chama calcula níveis/ações/resumo e o código de saída.
    """
    from ultra_core.ui.cor import AMARELO, VERDE, VERMELHO

    term, _total, caixa, margem = _terminal(terminal, largura)
    st = _Estilo(term)
    interno = caixa - 4
    cores = {"verde": VERDE, "amarelo": AMARELO, "vermelho": VERMELHO}
    pre = 7

    linhas_itens: list[Any] = []
    for nivel, nome, detalhe in itens:
        marca_txt, cor_nome = _MARCAS_DOCTOR.get(str(nivel).upper(), (str(nivel), "amarelo"))
        cor = term.c(cores[cor_nome])
        marca = (
            f"{cor}{preencher(marca_txt, pre - 1)}{term.c(RESET)} "
            if cor
            else (preencher(marca_txt, pre - 1) + " ")
        )
        nome, detalhe = str(nome), str(detalhe or "")
        if detalhe and largura_celulas(nome) + 2 + largura_celulas(detalhe) <= interno - pre:
            linhas_itens.append(marca + st.rotulo(nome, st.neg) + "  " + st.rotulo(detalhe, st.mudo))
            continue
        for i, linha in enumerate(quebrar_linhas(nome, interno - pre)):
            linhas_itens.append((marca if i == 0 else " " * pre) + st.rotulo(linha, st.neg))
        if detalhe:
            linhas_itens += [
                " " * pre + st.rotulo(linha, st.mudo) for linha in quebrar_linhas(detalhe, interno - pre)
            ]
    paineis = [_painel(term, titulo, linhas_itens, caixa)]

    lista_acoes = [(str(n), str(f)) for n, f in acoes]
    if lista_acoes:
        blocos: list[list[Any]] = []
        for nome, fazer in lista_acoes:
            bloco: list[Any] = [st.dest(linha) for linha in quebrar_linhas(nome, interno)]
            bloco += ["  " + st.rotulo(linha) for linha in quebrar_linhas(fazer, interno - 2)]
            blocos.append(bloco)
        paineis.append(_painel(term, "Próximos passos", _com_separadores(blocos), caixa))
    if resumo:
        paineis.append(_painel(term, "Resumo", st.rotulos(quebrar_linhas(resumo, interno)), caixa))
    return _juntar(paineis, margem)


# Apelido no nome que o doctor do qobuz já usa.
render_checks = render_doctor


def render_ajuda_comando(
    programa: str,
    uso: str,
    descricao: str,
    grupos: Any,
    *,
    exemplo: str = "",
    largura: int | None = None,
    terminal: TerminalUI | None = None,
) -> str:
    """Ajuda de UM comando (``<programa> <comando> -h``) nos mesmos painéis.

    ``uso`` é a linha completa; ``exemplo`` vai sem o nome do programa;
    ``grupos`` são ``(título, [(rótulo, descrição), ...])`` na ordem em
    que devem sair -- agrupar as opções é decisão de quem chama (a tabela
    de grupos de download do qobuz continua no programa, pois nomeia as
    flags dele).
    """
    term, _total, caixa, margem = _terminal(terminal, largura)
    st = _Estilo(term)
    interno = caixa - 4

    corpo = st.rotulos(quebrar_linhas(descricao, interno)) if descricao else []
    corpo_uso: list[Any] = [
        (preencher("uso", 4) if i == 0 else " " * 4) + st.dest(linha)
        for i, linha in enumerate(quebrar_linhas(uso, interno - 4))
    ]
    if exemplo:
        corpo_uso += [
            (preencher("ex", 4) if i == 0 else " " * 4) + st.dest(linha)
            for i, linha in enumerate(quebrar_linhas(f"{programa} {exemplo}", interno - 4))
        ]
    linhas_uso = corpo + ([BOX_RULE] if corpo and corpo_uso else []) + corpo_uso
    paineis: list[list[str]] = [_painel(term, "Uso", linhas_uso, caixa, neutro=True)]
    for titulo, itens in grupos:
        lista = [(str(r), str(d)) for r, d in itens]
        if lista:
            paineis.append(_painel_flags(term, lista, caixa, st, str(titulo), separadores=True))
    return _juntar(paineis, margem)
