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
  accent com a explicação na cor padrão. Em tela estreita, par cuja
  coluna de valor espremeria a explicação empilha: rótulo na linha e
  valor/explicação recuados abaixo.
- **resumo de download** (:meth:`Apresentacao.resumo_download`): o
  painel final do download (``RESUMO DO ÁLBUM`` etc.) neste mesmo
  desenho -- subtítulo, pares ``rótulo: valor`` alinhados, itens
  resumidos (primeiros 5 + ``… e mais N faixas``; falhas e puladas
  sempre todas), qualidade e diagnóstico com rótulo em accent
  (empilhados no estreito, na mesma linha no largo), respiro entre
  seções e nada de texto livre cinza. É o que
  ``TerminalUI.summary_downloads``/``summary`` desenham.
- **painel de links** (:meth:`Apresentacao.painel_links`): título
  ``LINKS``, rótulo legível em accent e, abaixo dele, a URL dentro do
  retângulo, na largura única do painel (nunca alargado para caber).
  Com clique (cor/TTY), a URL quebra só VISUALMENTE em segmentos que
  cabem na largura interna e cada segmento fecha/reabre o OSC 8
  (terminador ST) com a URI INTEIRA e o mesmo ``id`` -- um link
  só, sem vazar da borda; tocar qualquer
  trecho abre o endereço completo, e concatenar os trechos devolve a
  URL exata, sem espaço nem borda dentro dela. Sem clique
  (``NO_COLOR``/sem TTY/``--no-color``/espelho do Atalho) não há
  retângulo nem ANSI nenhum: a URL vai pura e íntegra numa linha só,
  fora da caixa, pronta para copiar.
- **COMMENT destrinchado e agrupado** (:func:`partes_comentario` +
  :meth:`Apresentacao.linhas_comentario`): o COMMENT técnico nunca sai
  como uma massa só -- cada parte ganha a própria linha, agrupada pela
  categoria do registro único (``ultra_core.comentario``: ``01 ORIGEM``
  ... ``08 NOTAS``, cabeçalho só no painel, nunca na tag), na ordem dos
  endereços fixos, com o rótulo em accent, o valor na cor padrão e a
  coluna de valores fixa no maior rótulo canônico (sem ``Máx.``, a
  coluna não anda; slot vazio colapsa). Link vira segmento clicável
  como no painel LINKS, dentro do retângulo. Vale no painel de pares,
  no ``Painel.kv`` do inspect (``OUTRAS TAGS``) e no diff de tags.
- **painel de opção alterada**
  (:meth:`Apresentacao.painel_opcao_alterada`): ``OPÇÃO ALTERADA``
  com pares ``Opção``/``Antes``/``Agora`` no mesmo desenho.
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

import hashlib
import os
import re
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from ultra_core.comentario import (
    CATEGORIAS_COMENTARIO,
    SLOTS_COMENTARIO,
    analisar_comentario,
    largura_rotulo_comentario,
    slot_por_rotulo_comentario,
)
from ultra_core.ui.cor import AMARELO, CINZA, NEGRITO, RESET, VERDE, VERMELHO
from ultra_core.ui.terminal import BOX_RULE, LinhaLogica, TerminalUI
from ultra_core.ui.texto import (
    _largura_caractere,
    largura_celulas,
    preencher,
    quebrar_com_prefixo,
    quebrar_linhas,
)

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


# Status do item do resumo de download -> (glifo bonito, glifo ASCII, cor).
# Baixada sai na cor padrão (só o marcador); pulada/existente levam o
# amarelo de atenção e falha o vermelho de erro, só no marcador.
_STATUS_ITEM_RESUMO: dict[str, tuple[str, str, str]] = {
    "ok": ("•", "-", ""),
    "baixada": ("•", "-", ""),
    "baixado": ("•", "-", ""),
    # Estados do pipeline compartilhado (ultra_core.pipeline):
    # quem passa o estado direto não pode ver parcial como "ok"
    # nem já-existia sem o amarelo de atenção.
    "pronta": ("•", "-", ""),
    "pronto": ("•", "-", ""),
    "completada": ("•", "-", ""),
    "existente": ("•", "-", AMARELO),
    "ja_existente": ("•", "-", AMARELO),
    "ja_existia": ("•", "-", AMARELO),
    "já existia": ("•", "-", AMARELO),
    "existing": ("•", "-", AMARELO),
    "pulada": ("↷", "-", AMARELO),
    "pulado": ("↷", "-", AMARELO),
    "skip": ("↷", "-", AMARELO),
    "skipped": ("↷", "-", AMARELO),
    "indisponivel": ("↷", "-", AMARELO),
    "indisponível": ("↷", "-", AMARELO),
    "parcial": ("↷", "-", AMARELO),
    "incompleta": ("↷", "-", AMARELO),
    "incompleto": ("↷", "-", AMARELO),
    "falha": ("✖", "!", VERMELHO),
    "falhou": ("✖", "!", VERMELHO),
    "failed": ("✖", "!", VERMELHO),
    "erro": ("✖", "!", VERMELHO),
    "error": ("✖", "!", VERMELHO),
}

# Status que NUNCA são resumidos fora da lista: falha, pulada e
# parcial/incompleta saem todas, mesmo com max_itens pequeno --
# parcial escondida no "… e mais N" era o incompleto virando ok.
_STATUS_ATENCAO = frozenset(
    {
        "pulada",
        "pulado",
        "skip",
        "skipped",
        "indisponivel",
        "indisponível",
        "parcial",
        "incompleta",
        "incompleto",
        "falha",
        "falhou",
        "failed",
        "erro",
        "error",
    }
)


@dataclass(frozen=True)
class ItemResumo:
    """Um item do resumo de download (faixa/álbum/vídeo baixado ou não).

    ``status``: ``ok``/``baixada`` (resumível: só os primeiros
    ``max_itens`` saem, o resto vira ``… e mais N``), ``existente``,
    ``pulada``/``indisponivel`` e ``falha``/``erro`` (puladas e falhas
    saem SEMPRE todas, com marcador de atenção/erro). ``indice`` aceita
    ``(1, 15)`` (vira ``[01/15]``, com zeros até a largura do total),
    texto pronto (``"01/15"``) ou vazio (a posição na lista dada).
    ``detalhe`` é o motivo curto (ex.: ``"indisponível na região"``),
    que sai depois do título separado por ``—``.
    """

    titulo: str
    status: str = "ok"
    indice: Any = ""
    detalhe: str = ""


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


@dataclass(frozen=True)
class LinkPainel:
    """Um link do painel LINKS: rótulo legível + URL íntegra.

    ``descricao`` opcional vai depois do rótulo, na cor padrão (ex.:
    "página do álbum"); a URL sai sempre sozinha na linha seguinte,
    recuada, como uma linha lógica só (ver
    :meth:`Apresentacao.painel_links`).
    """

    rotulo: str
    url: str
    descricao: str = ""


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


# Sequência de escape completa (CSI/OSC) ou ESC solto: sai da URL antes
# de ela virar OSC 8, para um link vindo da plataforma não injetar ANSI
# no terminal de quem só pediu para ver os links.
_RE_ESCAPE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))?")


def _url_limpa(url: Any) -> str:
    """URL pronta para OSC 8/exibição: sem controle nem espaço cru.

    Controle (ESC/BEL/quebra de linha) sairia da sequência OSC 8 e
    poderia injetar ANSI; espaço cru quebraria a URL ao copiar, então
    vira ``%20``. O resto vai como veio -- nada de reescrever
    esquema/host/query, que é onde a URL deixaria de ser a URL.
    """
    texto = _RE_ESCAPE.sub("", str(url or "").strip())
    texto = "".join(c for c in texto if ord(c) >= 0x20 and ord(c) != 0x7F)
    return texto.replace(" ", "%20")


# Esquemas que podem virar clique. ``javascript:``/``data:``/esquema
# inventado vindo de tag da plataforma nunca vira OSC 8: texto comum.
ESQUEMAS_LINK = ("http://", "https://", "file://", "mailto:")


def esquema_link_seguro(url: Any) -> bool:
    """A URL pode virar OSC 8? Só http/https/file/mailto."""
    return _url_limpa(url).lower().startswith(ESQUEMAS_LINK)


def hiperlink(
    url: Any,
    texto: str | None = None,
    terminal: TerminalUI | None = None,
    *,
    identificador: str | None = None,
    terminador: str = "st",
) -> str:
    """URL clicável via OSC 8; sem cor/espelho, texto puro.

    Com cor ligada (TTY, sem ``NO_COLOR``/``--no-color``) devolve
    ``ESC ] 8 ; params ; URL ESC \\ texto ESC ] 8 ;; ESC \\``
    (terminador ST): o terminal torna o texto clicável para a URL.
    ``identificador`` vira o parâmetro ``id=`` do OSC 8: segmentos
    visuais do MESMO link (URL quebrada dentro do retângulo) levam o
    mesmo ``id`` e a URI inteira, para o terminal tratar os pedaços
    como um link só; links diferentes levam ``id`` diferente. Sem
    cor devolve só o texto (por padrão, a própria URL), sem ANSI
    nenhum. ``texto`` troca o exibido mantendo o alvo; URL vazia ou de
    esquema fora de :data:`ESQUEMAS_LINK` devolve o texto puro.
    ``terminador="bel"`` usa BEL em vez de ST para terminal antigo que
    não entende ST (o padrão continua ST, o que os painéis usam).
    """
    limpa = _url_limpa(url)
    exibido = limpa if texto is None else str(texto)
    term = terminal if terminal is not None else TerminalUI()
    # Espelho do Atalho é texto puro: OSC 8 lá dentro só poluiria a
    # cópia (mesma regra das pontes locais do qobuz/tidal).
    if (
        not limpa
        or not esquema_link_seguro(limpa)
        or not term.cor_ligada
        or getattr(term, "espelho", None) is not None
    ):
        return exibido
    params = ""
    if identificador:
        seguro = re.sub(r"[^A-Za-z0-9._-]", "-", str(identificador))
        if seguro:
            params = f"id={seguro}"
    fim = "\x07" if terminador.lower() == "bel" else "\x1b\\"
    return f"\x1b]8;{params};{limpa}{fim}{exibido}\x1b]8;;{fim}"


def link_arquivo(
    caminho: str,
    texto: str | None = None,
    terminal: TerminalUI | None = None,
    *,
    identificador: str | None = None,
) -> str:
    """Caminho local clicável (``file://`` com escape correto).

    Espaço/acento viram percent-encoding e ``C:\\Users\\...`` vira
    ``file:///C:/Users/...`` -- montar na mão quebra nos dois.
    """
    bruto = str(caminho)
    # Prefixo estendido \\?\C:\... é caminho local; \\?\UNC\servidor\...
    # é UNC explícito. Sem distinguir, "?" virava servidor da URI.
    estendido = re.match(r"^[\\\\/]{2}\?[\\\\/](.*)$", bruto)
    if estendido:
        resto_estendido = estendido.group(1)
        if resto_estendido.lower().startswith(("unc\\", "unc/")):
            bruto = "\\\\" + resto_estendido[4:]
        else:
            bruto = resto_estendido
    unc = re.match(r"^[\\\\/]{2}([^\\\\/]+)[\\\\/](.*)$", bruto)
    if unc and bruto.startswith("\\\\"):
        # UNC \\servidor\musica\01.flac -> file://servidor/musica/01.flac
        # (achatar as barras apontaria para arquivo local homônimo).
        servidor, resto = unc.group(1), unc.group(2).replace("\\", "/")
        uri = f"file://{servidor}/" + urllib.parse.quote(resto, safe="/:@")
        return hiperlink(
            uri,
            texto if texto is not None else bruto,
            terminal,
            identificador=identificador,
        )
    if re.match(r"^[A-Za-z]:[\\\\/]", bruto):
        # Letra de unidade (também na simulação fora do Windows):
        # C:\Musica\01.flac -> file:///C:/Musica/01.flac
        caminho_uri = "/" + bruto.replace("\\", "/")
        return hiperlink(
            "file://" + urllib.parse.quote(caminho_uri, safe="/:@"),
            texto if texto is not None else str(caminho),
            terminal,
            identificador=identificador,
        )
    absoluto = os.path.abspath(os.path.expanduser(bruto))
    uri = urllib.request.pathname2url(absoluto)
    # pathname2url mudou entre versões (3.14 devolve "//home/..."):
    # normaliza para uma barra só, file:///caminho em todo Python.
    uri = "/" + uri.lstrip("/")
    return hiperlink(
        "file://" + urllib.parse.quote(uri, safe="/:@%"),
        texto if texto is not None else str(caminho),
        terminal,
        identificador=identificador,
    )


_RE_OSC8 = re.compile(r"\x1b\]8;(?P<params>[^;\x07\x1b]*);(?P<uri>[^\x07\x1b]*)(?:\x07|\x1b\\)")


def extrair_links(texto: str) -> list[tuple[str, str]]:
    """``[(uri, id)]`` de cada OSC 8 de abertura em ``texto``."""
    return [
        (casamento.group("uri"), casamento.group("params").removeprefix("id="))
        for casamento in _RE_OSC8.finditer(str(texto))
        if casamento.group("uri")
    ]


def remover_osc8(texto: str) -> str:
    """Texto sem as sequências OSC 8 (o exibido fica, o alvo sai)."""
    return _RE_OSC8.sub("", str(texto))


def _eh_url_web(url: str) -> bool:
    """Só ``http(s)`` vira clique: esquema alheio de tag é texto comum."""
    return url.lower().startswith(("http://", "https://"))


def _segmentos_url(url: str, largura: int) -> list[str]:
    """Parte a URL em segmentos de até ``largura`` células, sem inserir nada.

    A concatenação dos segmentos é a URL exata: é o que mantém o link
    inteiro (sem quebra nem espaço dentro dele) quando ele quebra
    visualmente dentro do retângulo, com cada segmento clicável para
    o destino completo.
    """
    limite = max(1, int(largura))
    segmentos: list[str] = []
    atual = ""
    largura_atual = 0
    for char in url:
        # URL não carrega ANSI: a largura é aditiva por caractere,
        # sem remediar o segmento inteiro a cada caractere.
        largura_char = _largura_caractere(char)
        if atual and largura_atual + largura_char > limite:
            segmentos.append(atual)
            atual = char
            largura_atual = largura_char
        else:
            atual += char
            largura_atual += largura_char
    if atual:
        segmentos.append(atual)
    return segmentos or [""]


# ---------------------------------------------------------------------------
# COMMENT técnico destrinchado: uma parte por linha, rótulo em accent
# ---------------------------------------------------------------------------
# O COMMENT que os programas gravam é uma linha por item
# ("Fonte: Tidal", "Qualidade: FLAC 24-bit / 96 kHz", "Máx. no Tidal:
# ...", "Hi-res: Sim", "Trk ID: ...", "Faixa Tidal: https://...",
# "Letra: ..."). No inspect ele caía em OUTRAS TAGS como um valor só e
# a quebra por palavras colapsava os "\n" numa massa agarrada -- e,
# quando o valor chega juntado com " / " (multi-valor do inspect), a
# massa já vem pronta. O parser abaixo separa as partes nos dois
# formatos, sem inventar parte onde não há: linha sem rótulo é parte
# livre, e "96 kHz" depois de " / " não vira parte (não tem ":").
_ROTULO_COMENTARIO = r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ0-9 .'\-]{0,31}?"
_RE_PARTE_COMENTARIO = re.compile(rf"^({_ROTULO_COMENTARIO}):(?:\s+(.*))?$")
# " / " é a massa do inspect (multi-valor fundido); " | " é o
# separador legado do COMMENT ID3/MP3 antigo, que o leitor de tags e
# a extração de links do núcleo já reconhecem -- mas só no formato
# legado de LINHA ÚNICA e diante de rótulo técnico conhecido do
# COMMENT: em COMMENT multilinha as quebras já separam os campos, e
# "Nota: edição | Mix: original" é valor, não campo novo ("Mix" não
# é rótulo técnico). "Capa: Apple | 3000x3000" também não parte.
_RE_MASSA_COMENTARIO = re.compile(rf"\s+/\s+(?={_ROTULO_COMENTARIO}:\s)")
_ROTULOS_LEGADO = (
    r"(?:Fonte|Qualidade|Máx\. no (?:Qobuz|Tidal)|Hi-res|Duração|Tipo|"
    r"Lançamento|Trk ID|Faixa [^:|/]{0,24}?|Álbum [^:|/]{0,24}?|"
    r"Artista [^:|/]{0,24}?|Capa(?: embutida)?|Letra|Cover[^:|/]{0,16}?|"
    r"Track [^:|/]{0,24}?|Album [^:|/]{0,24}?|Artist [^:|/]{0,24}?)"
)
_RE_LEGADO_COMENTARIO = re.compile(rf"\s+(?:/\s+(?={_ROTULO_COMENTARIO}:\s)|\|\s+(?={_ROTULOS_LEGADO}:\s))")


def partes_comentario(valor: Any) -> list[Par]:
    """COMMENT técnico -> ``[Par(rótulo, valor)]``, uma parte por item.

    Aceita o COMMENT como gravado (uma linha ``Rótulo: valor`` por
    item), como lista de valores (multi-valor) e como massa juntada
    com ``" / "`` (o formato que o inspect monta ao fundir valores).
    Linha sem rótulo reconhecível vira ``Par("", texto)`` -- nada se
    perde. URL solta não é rótulo (``https:`` não destrincha), e o
    ``" / "`` dentro de um valor (``FLAC 24-bit / 96 kHz``) não parte
    a parte, porque o que segue não é ``Rótulo:``.
    """
    # Separador escolhido por valor original: numa lista, um valor
    # legado de linha única ("Fonte: Qobuz | Faixa Qobuz: https://...")
    # destrincha pelo " | " mesmo havendo outro valor ao lado, e um
    # valor já multilinha mantém o " | " dentro do valor.
    valores = (
        [str(v) for v in valor if v is not None]
        if isinstance(valor, (list, tuple))
        else ["" if valor is None else str(valor)]
    )
    partes: list[Par] = []
    for texto in valores:
        linhas = texto.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        uma_linha = len([linha for linha in linhas if linha.strip()]) <= 1
        separador = _RE_LEGADO_COMENTARIO if uma_linha else _RE_MASSA_COMENTARIO
        for linha in linhas:
            for trecho in separador.split(linha.strip()):
                trecho = trecho.strip()
                if not trecho:
                    continue
                casamento = _RE_PARTE_COMENTARIO.match(trecho)
                rotulo = casamento.group(1).strip() if casamento else ""
                if casamento and rotulo.lower() not in ("http", "https") and largura_celulas(rotulo) <= 32:
                    valor_parte = (casamento.group(2) or "").strip()
                    # Campo de link legado seguido de nota ("Faixa
                    # Qobuz: https://... | Nota: ..."): a URL isolada
                    # fecha o campo e a nota vira parte própria, sem
                    # engolir o link; pipe literal em nota comum fica.
                    url_nota = re.match(
                        rf"^(https?://\S+)\s+\|\s+({_ROTULO_COMENTARIO}):\s+(.*)$",
                        valor_parte,
                    )
                    if url_nota:
                        partes.append(Par(rotulo=rotulo, valor=url_nota.group(1)))
                        partes.append(Par(rotulo=url_nota.group(2).strip(), valor=url_nota.group(3).strip()))
                    else:
                        partes.append(Par(rotulo=rotulo, valor=valor_parte))
                else:
                    partes.append(Par(rotulo="", valor=trecho))
    return partes


def _destrinchavel(rotulo: str, valor: Any) -> list[Par]:
    """As partes, se o valor é um COMMENT/massa rotulada; senão ``[]``.

    Destrincha quando há 2+ partes rotuladas e o valor veio em linhas
    (``\\n`` ou lista de valores, como ``ler_tags`` devolve), quando o
    campo é o próprio COMMENT (mesmo juntado com ``" / "``/``" | "``)
    ou quando a massa tem 3+ partes rotuladas. Valor comum de uma
    linha com ``": "`` dentro continua valor comum.
    """
    partes = partes_comentario(valor)
    rotuladas = [p for p in partes if p.rotulo]
    if len(rotuladas) < 2:
        return []
    texto = "\n".join(str(v) for v in valor) if isinstance(valor, (list, tuple)) else str(valor or "")
    if "\n" in texto or len(rotuladas) >= 3:
        return partes
    if str(rotulo).strip().upper() in ("COMMENT", "COMENTÁRIO", "COMENTARIO"):
        return partes
    return []


_ORDEM_SLOT_COMENTARIO = {slot.chave: indice for indice, slot in enumerate(SLOTS_COMENTARIO)}


def _classificar_partes_comentario(
    partes: list[Par],
) -> list[tuple[int, Par, str, str]]:
    """(índice original, parte, slot, serviço detectado) de cada parte.

    Classifica pelo registro único (legado inclusive); parte sem slot
    técnico é nota (08). O índice original mantém a ordem relativa das
    notas e o ``id`` estável dos links segmentados.
    """
    classificadas: list[tuple[int, Par, str, str]] = []
    for indice, parte in enumerate(partes):
        texto = str(parte.valor or "")
        slot = slot_por_rotulo_comentario(parte.rotulo, texto) if parte.rotulo else None
        servico = ""
        if slot is not None:
            analisada = analisar_comentario(f"{parte.rotulo}: {texto}")
            servico = analisada[0].servico_detectado if analisada else ""
            classificadas.append((indice, parte, slot.chave, servico))
            continue
        if not parte.rotulo and indice == 0:
            # Nome de serviço solto só é fonte como primeira parte;
            # depois de outro campo é nota (devin-ai).
            analisada = analisar_comentario(texto)
            if analisada and analisada[0].tecnica:
                linha = analisada[0]
                classificadas.append((indice, parte, linha.slot, linha.servico_detectado))
                continue
        classificadas.append((indice, parte, "notas", ""))
    return classificadas


def _grupos_partes_comentario(
    partes: list[Par],
) -> list[tuple[Any, list[tuple[int, Par, str, str]]]]:
    """Partes agrupadas por categoria, na ordem dos endereços fixos.

    Slot técnico vazio colapsa; duplicata aparece (o painel mostra o
    que está no arquivo); notas fecham em 08 na ordem relativa.
    """
    classificadas = [
        item
        for item in _classificar_partes_comentario(partes)
        if item[2] == "notas" or str(item[1].valor or "").strip()
    ]
    classificadas.sort(key=lambda item: (_ORDEM_SLOT_COMENTARIO[item[2]], item[0]))
    grupos: list[tuple[Any, list[tuple[int, Par, str, str]]]] = []
    for categoria in CATEGORIAS_COMENTARIO:
        do_grupo = [item for item in classificadas if item[2] in {slot.chave for slot in categoria.slots}]
        if do_grupo:
            grupos.append((categoria, do_grupo))
    return grupos


def _servico_das_partes(
    classificadas: Iterable[tuple[int, Par, str, str]], servico: str | None
) -> str | None:
    if servico:
        return servico
    for _indice, parte, slot, detectado in classificadas:
        if detectado:
            return detectado
        if slot == "fonte" and str(parte.valor or "").strip().casefold() in (
            "qobuz",
            "tidal",
            "amazon music",
            "deezer",
        ):
            return str(parte.valor).strip()
    return None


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
        texto = "\n".join(str(linha) for linha in bloco) if isinstance(bloco, (list, tuple)) else str(bloco)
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

    def __init__(self, terminal: TerminalUI | None = None, *, largura: int | None = None) -> None:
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
            largura for largura in (largura_celulas(p.rotulo.rstrip(":")) for p in pares) if largura <= teto
        ]
        return max(candidatos, default=teto)

    def _linhas_par(
        self,
        par: Par,
        largura_linha: int,
        prefixo: str,
        largura_rotulo: int,
        *,
        coluna_fixa: bool = False,
    ) -> list[str]:
        rotulo = str(par.rotulo).rstrip(":")
        valor = "" if par.valor is None else str(par.valor)
        explicacao = str(par.explicacao or "")
        # COMMENT/massa rotulada nunca sai agarrada: o rótulo do campo
        # ganha a linha e cada parte desce recuada, na própria linha
        # (ver partes_comentario/linhas_comentario). O valor original
        # vai ao parser -- lista de valores (ler_tags) convertida em
        # texto antes esconderia os rótulos atrás de colchetes/aspas.
        if _destrinchavel(rotulo, par.valor):
            cor_cabeca = self._codigo_tom(par.tom_rotulo) or self.terminal.accent.escape
            cabeca = prefixo + self._pintar(cor_cabeca, f"{rotulo}:")
            if explicacao:
                cabeca += f"  {explicacao}"
            recuo = " " * largura_celulas(prefixo) + "   "
            return [
                cabeca,
                *self.linhas_comentario(
                    par.valor,
                    largura_linha=largura_linha,
                    prefixo=recuo,
                    agrupar=True
                    if rotulo.strip().upper() in ("COMMENT", "COMENTÁRIO", "COMENTARIO")
                    else None,
                ),
            ]
        texto = valor
        if explicacao:
            texto = f"{valor}  {explicacao}" if valor else explicacao
        cor_rotulo = self._codigo_tom(par.tom_rotulo) or self.terminal.accent.escape
        espaco_valor = largura_linha - len(prefixo) - largura_rotulo - 2
        # Empilha quando o rótulo não cabe na coluna OU quando a coluna
        # do valor espremeria o texto numa tirinha (resumo explicado em
        # tela estreita: "Erros : 0 falhas ao / gravar no / arquivo").
        # Valor curto continua na mesma linha, alinhado como sempre.
        # Coluna fixa (COMMENT agrupado): o valor quebra sob a coluna
        # mesmo no estreito -- a coluna não anda nem some por atalho.
        empilhar = largura_celulas(rotulo) > largura_rotulo or (
            not coluna_fixa and bool(texto) and espaco_valor < 20 and largura_celulas(texto) > espaco_valor
        )
        if empilhar:
            cabeca = self._pintar(cor_rotulo, f"{rotulo}:")
            if not texto:
                return [prefixo + cabeca]
            if largura_celulas(rotulo) + 2 + largura_celulas(texto) <= (largura_linha - len(prefixo)):
                # Rótulo longo, mas rótulo + valor curto cabem na linha:
                # uma linha só, sem alinhar com a coluna do grupo.
                return [prefixo + cabeca + " " + self._colorir_segmento(texto, valor, par.tom)]
            recuo = " " * (len(prefixo) + 3)
            linhas = [prefixo + cabeca]
            segmentos = quebrar_com_prefixo(texto, largura_linha, recuo, recuo)
            if segmentos:
                segmentos[0] = recuo + self._colorir_segmento(segmentos[0][len(recuo) :], valor, par.tom)
            linhas += segmentos
            return linhas
        rotulo_txt = preencher(rotulo, largura_rotulo) + ":"
        # Recuo do valor só com espaços: o bullet do prefixo não se repete
        # nas linhas de continuação.
        prefixo_valor = " " * (len(prefixo) + largura_rotulo + 2)
        if not texto:
            return [prefixo + self._pintar(cor_rotulo, rotulo_txt)]
        segmentos = quebrar_com_prefixo(texto, largura_linha, prefixo_valor, prefixo_valor)
        # A primeira linha troca o recuo pelo rótulo colorido (mesma largura).
        primeira = self._colorir_segmento(segmentos[0][len(prefixo_valor) :], valor, par.tom)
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

    def _pode_clicar(self) -> bool:
        """OSC 8 só com cor/TTY e fora do espelho do Atalho (texto puro)."""
        return bool(self.terminal.cor_ligada) and getattr(self.terminal, "espelho", None) is None

    def _linhas_url(
        self,
        url: str,
        largura_linha: int,
        prefixo: str,
        *,
        identificador: str = "ultra-link",
    ) -> list[Any]:
        """URL dentro do retângulo: segmentos clicáveis ou linha lógica.

        Com clique e URL ``http(s)``, a URL é cortada/quebrada para a
        linha de baixo POR CAUSA do retângulo: cada segmento visual
        que cabe na largura interna fecha/reabre o OSC 8 (ST) com a
        URI INTEIRA e o MESMO ``id`` -- um link só, clicável em
        qualquer pedaço, sem vazar da borda e sem aumentar o painel.
        O ``id`` leva um resumo da URL: outro painel/comando na mesma
        sessão não reaproveita o mesmo ``id`` para um endereço
        diferente. Sem clique (``NO_COLOR``/sem TTY/espelho),
        a URL vai íntegra numa :class:`LinhaLogica` só, copiável.
        Esquema não-web nunca vira clique: sai como texto segmentado
        dentro do retângulo, sem perder o conteúdo.
        """
        limpa = _url_limpa(url)
        recuo = prefixo + "   "
        if not self._pode_clicar():
            return [LinhaLogica(recuo + limpa)]
        largura_segmento = largura_linha - largura_celulas(recuo)
        if _eh_url_web(limpa):
            resumo = hashlib.sha256(limpa.encode("utf-8")).hexdigest()[:12]
            identificador_url = f"{identificador}-{resumo}"
            return [
                recuo + hiperlink(limpa, segmento, terminal=self.terminal, identificador=identificador_url)
                for segmento in _segmentos_url(limpa, largura_segmento)
            ]
        return [recuo + segmento for segmento in _segmentos_url(limpa, largura_segmento)]

    def linhas_comentario(
        self,
        valor: Any,
        *,
        largura_linha: int | None = None,
        prefixo: str = "",
        servico: str | None = None,
        agrupar: bool | None = None,
    ) -> list[Any]:
        """COMMENT destrinchado e agrupado por categoria, coluna fixa.

        Cada parte na própria linha, sob o cabeçalho da categoria dela
        (``01 ORIGEM`` ... ``08 NOTAS`` -- só no painel, nunca na tag),
        na ordem dos endereços fixos do registro único, rótulo em
        accent e valor na cor padrão alinhado na coluna fixa do maior
        rótulo canônico (``largura_rotulo_comentario``: sem ``Máx.``, a
        coluna não anda; slot vazio colapsa; valor longo quebra alinhado
        sob a coluna fixa, inclusive no estreito). Parte cujo valor
        é uma URL sozinha ganha o rótulo na linha e a URL abaixo,
        segmentada clicável dentro do retângulo como no painel LINKS
        (sem clique, íntegra e copiável numa linha lógica; qualquer
        segmento abre o endereço inteiro). Nota do usuário/desconhecida
        fecha em ``08 NOTAS``, na ordem relativa dela. É o desenho do
        COMMENT em OUTRAS TAGS do inspect, igual nos dois programas;
        ``largura_linha`` é a largura interna disponível (padrão: a
        interna do painel), ``prefixo`` o recuo de todas as linhas,
        ``servico`` fixa o nome usado na largura canônica (detectado do
        próprio COMMENT sem ele) e ``agrupar`` força/desliga o
        agrupamento (``None``: agrupa quando há slot técnico; massa
        rotulada comum continua no desenho antigo).
        """
        partes = partes_comentario(valor)
        if not partes:
            return []
        largura = self.largura - 4 if largura_linha is None else int(largura_linha)

        def _parte_url(parte: Par) -> bool:
            texto = str(parte.valor or "")
            return bool(parte.rotulo) and _eh_url_web(_url_limpa(texto)) and " " not in texto

        classificadas = _classificar_partes_comentario(partes)
        deve_agrupar = (
            any(slot != "notas" for _i, _p, slot, _s in classificadas) if agrupar is None else agrupar
        )
        linhas: list[Any] = []
        if deve_agrupar:
            largura_rotulo = largura_rotulo_comentario(_servico_das_partes(classificadas, servico))
            for categoria, do_grupo in _grupos_partes_comentario(partes):
                linhas.append(prefixo + self._accent(categoria.cabecalho))
                for indice, parte, _slot, _detectado in do_grupo:
                    texto = str(parte.valor or "")
                    if _parte_url(parte):
                        linhas.append(prefixo + self._accent(f"{parte.rotulo}:"))
                        linhas += self._linhas_url(
                            texto,
                            largura,
                            prefixo,
                            identificador=f"ultra-comentario-{indice + 1}",
                        )
                    elif parte.rotulo:
                        linhas += self._linhas_par(parte, largura, prefixo, largura_rotulo, coluna_fixa=True)
                    else:
                        linhas += quebrar_com_prefixo(texto, largura, prefixo, prefixo + "   ")
            return linhas
        comuns = [parte for parte in partes if parte.rotulo and not _parte_url(parte)]
        largura_rotulo = self._largura_rotulo(comuns, largura, prefixo) if comuns else 0
        for indice, parte in enumerate(partes):
            texto = str(parte.valor or "")
            if _parte_url(parte):
                linhas.append(prefixo + self._accent(f"{parte.rotulo}:"))
                linhas += self._linhas_url(
                    texto, largura, prefixo, identificador=f"ultra-comentario-{indice + 1}"
                )
            elif parte.rotulo:
                linhas += self._linhas_par(parte, largura, prefixo, largura_rotulo)
            else:
                linhas += quebrar_com_prefixo(texto, largura, prefixo, prefixo + "   ")
        return linhas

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
        if not lista_pares and not any(linha is not None and str(linha).strip() for linha in lista_linhas):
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
        return self.terminal.caixa(str(titulo), internas, largura_exata=self.largura)

    # -- painel de links e de opção alterada --------------------------------------
    @staticmethod
    def _link(item: Any) -> LinkPainel:
        if isinstance(item, LinkPainel):
            return item
        if isinstance(item, dict):
            return LinkPainel(
                rotulo=str(item.get("rotulo", "") or ""),
                url=str(item.get("url", "") or ""),
                descricao=str(item.get("descricao", "") or ""),
            )
        if isinstance(item, (tuple, list)):
            partes = tuple(item)
            if len(partes) <= 1:
                return LinkPainel(rotulo="", url=str(partes[0]) if partes else "")
            return LinkPainel(
                rotulo=str(partes[0] or ""),
                url=str(partes[1] or ""),
                descricao=str(partes[2] or "") if len(partes) > 2 else "",
            )
        return LinkPainel(rotulo="", url=str(item or ""))

    def painel_links(
        self,
        links: Iterable[Any],
        *,
        titulo: str = "LINKS",
    ) -> list[str]:
        """Painel LINKS: rótulo em accent, URL íntegra e clicável abaixo.

        Desenho (o mesmo em 40 e em 72 colunas)::

            ╭─ LINKS ────────────────────────────╮
            │ Álbum:                             │
            │    https://exemplo.invalid/a/123   │
            │                                    │
            │ Artista: página do artista         │
            │    https://exemplo.invalid/b/456   │
            ╰────────────────────────────────────╯

        O painel mantém a largura única (não alarga para a URL caber)
        e o link mora dentro do retângulo, com a borda fechando em
        toda linha. Com clique (cor/TTY, fora do espelho do Atalho),
        a URL quebra só visualmente em segmentos que cabem na largura
        interna e CADA segmento fecha/reabre o OSC 8 (terminador ST,
        :func:`hiperlink`) com a URI inteira e o mesmo ``id`` -- um
        link só, sem vazar da borda: tocar
        qualquer trecho -- inclusive a continuação no iPhone estreito
        -- abre o endereço completo, e concatenar os trechos visíveis
        devolve a URL exata, sem espaço nem borda dentro dela. (A
        linha lógica única transbordando a caixa quebrava o retângulo
        e dependia do soft wrap do terminal; segmento com destino
        completo é o que o a-Shell/SwiftTerm resolve pelo OSC 8
        explícito, antes da detecção implícita do texto visível.)
        Sem clique (``NO_COLOR``/sem TTY/``--no-color``/espelho) não
        há retângulo nem ANSI nenhum: rótulo/descrição em texto puro e
        a URL pura e íntegra numa linha só, fora da caixa, pronta para
        copiar (segmentar sem clique só colocaria borda no meio da
        cópia). Esquema não-web nunca vira clique (com clique, texto
        segmentado dentro da caixa). A ``descricao``
        opcional vai depois do
        rótulo, na cor padrão (empilhada recuada no estreito, como
        qualidade/diagnóstico do resumo). Aceita :class:`LinkPainel`,
        ``(rótulo, url[, descrição])``, dict ou URL solta (sem
        rótulo). Sem nenhum link com URL, devolve ``[]``.
        """
        lista = [link for link in (self._link(item) for item in links) if _url_limpa(link.url)]
        if not lista:
            return []
        if not self._pode_clicar():
            simples: list[str] = []
            for i, link in enumerate(lista):
                if i:
                    simples.append("")
                rotulo = _RE_ESCAPE.sub("", str(link.rotulo or "")).strip().rstrip(":")
                descricao = _RE_ESCAPE.sub("", str(link.descricao or "")).strip()
                if rotulo and descricao:
                    simples.append(f"{rotulo}: {descricao}")
                elif rotulo:
                    simples.append(f"{rotulo}:")
                elif descricao:
                    simples.append(descricao)
                simples.append(_url_limpa(link.url))
            return simples
        interno = self.largura - 4
        internas: list[Any] = []
        for i, link in enumerate(lista):
            if i:
                internas.append("")  # respiro entre links
            rotulo = str(link.rotulo or "").strip().rstrip(":")
            descricao = str(link.descricao or "").strip()
            if rotulo and largura_celulas(rotulo) + 1 > interno:
                # Rótulo comprido demais para a caixa: quebra em accent,
                # com a continuação recuada (a caixa não parte ANSI).
                internas += [
                    self._accent(segmento)
                    for segmento in quebrar_com_prefixo(f"{rotulo}:", interno, "", "   ")
                ]
                if descricao:
                    internas += quebrar_com_prefixo(descricao, interno, "   ", "   ")
            elif rotulo:
                internas += self._linhas_rotulo_texto(rotulo, descricao, interno)
            elif descricao:
                internas += quebrar_linhas(descricao, interno)
            internas += self._linhas_url(link.url, interno, "", identificador=f"ultra-links-{i + 1}")
        return self.terminal.caixa(str(titulo), internas, largura_exata=self.largura)

    def painel_opcao_alterada(
        self,
        opcao: Any,
        antes: Any,
        agora: Any,
        *,
        titulo: str = "OPÇÃO ALTERADA",
    ) -> list[str]:
        """Painel OPÇÃO ALTERADA: ``Opção``/``Antes``/``Agora`` alinhados.

        É o recibo do ``config set`` no desenho único: rótulos em
        accent (os três têm a mesma largura), valores na cor padrão e
        EXATOS -- espaços internos são preservados, para um caminho
        com dois espaços não sair com um só e ``Antes``/``Agora``
        parecerem iguais no recibo (o formatador de pares normaliza
        espaços ao quebrar; aqui não). Valor que não cabe ao lado do
        rótulo desce recuado como uma linha lógica única
        (:class:`LinhaLogica`), sem partir nem normalizar; o terminal
        quebra só visualmente. Escape/controle do valor é removido
        (não injeta ANSI), e valor vazio sai como ``(vazio)``, para a
        remoção ficar explícita como no diff. Sem opção, ``[]``.
        """
        if not str(opcao or "").strip():
            return []

        def _valor(valor: Any) -> str:
            texto = "" if valor is None else str(valor)
            texto = _RE_ESCAPE.sub("", texto)
            texto = "".join(c for c in texto if ord(c) >= 0x20 and ord(c) != 0x7F)
            return texto if texto.strip() else "(vazio)"

        interno = self.largura - 4
        internas: list[Any] = []
        for rotulo, valor in (
            ("Opção", _valor(opcao)),
            ("Antes", _valor(antes)),
            ("Agora", _valor(agora)),
        ):
            cabeca = self._accent(f"{rotulo}:")
            if largura_celulas(rotulo) + 2 + largura_celulas(valor) <= interno:
                internas.append(f"{cabeca} {valor}")
            else:
                internas.append(cabeca)
                internas.append(LinhaLogica("   " + valor))
        return self.terminal.caixa(str(titulo), internas, largura_exata=self.largura)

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
            segmentos = quebrar_com_prefixo(explicacao, self.largura, prefixo, prefixo)
            primeira = segmentos[0][len(prefixo) :]
            folga = " " * (largura_palavra - largura_celulas(palavra))
            linhas.append(f"   {marca}{folga}{primeira}")
            linhas += segmentos[1:]
        return linhas

    # -- bloco por item -------------------------------------------------------------
    def _linhas_diff(self, diff: DiffCampo) -> list[str]:
        linhas = ["      " + self._pintar(VERDE, f"~ {diff.campo}:")]
        eh_comentario = str(diff.campo).strip().upper() in (
            "COMMENT",
            "COMENTÁRIO",
            "COMENTARIO",
        )
        for sinal, cor, valores in (
            ("-", AMARELO, diff.antigos),
            ("+", VERDE, diff.novos),
        ):
            exibidos = list(valores) if valores else [""]
            for indice_valor, valor in enumerate(exibidos):
                texto = str(valor) if str(valor) else "(vazio)"
                prefixo = f"          {sinal} "
                recuo = " " * len(prefixo)
                # COMMENT no diff também destrincha e agrupa: uma parte
                # por linha sob o cabeçalho da categoria (01--08, só na
                # exibição), na ordem dos endereços fixos e com a coluna
                # de valores fixa -- reordenação pura não vira massa
                # diferente. Link vai pelo mesmo renderizador dos
                # painéis (segmento OSC 8 para a URL inteira; sem
                # clique, URL íntegra copiável), nunca partido como
                # texto comum. Multi-valor: cada valor chega isolado,
                # então um par rótulo-URL sozinho também é parte do
                # COMMENT.
                partes = _destrinchavel(diff.campo, texto)
                if not partes and eh_comentario:
                    candidatas = partes_comentario(texto)
                    if len(candidatas) == 1 and candidatas[0].rotulo:
                        partes = candidatas
                if not partes:
                    for segmento in quebrar_com_prefixo(texto, self.largura, prefixo, recuo):
                        linhas.append(self._pintar(cor, segmento))
                    continue
                if eh_comentario:
                    classificadas = _classificar_partes_comentario(partes)
                    largura_rotulo = largura_rotulo_comentario(_servico_das_partes(classificadas, None))
                    prefixo_parte = prefixo + "  "
                    recuo_parte = " " * len(prefixo_parte)
                    for categoria, do_grupo in _grupos_partes_comentario(partes):
                        linhas.append(self._pintar(cor, prefixo + categoria.cabecalho))
                        for indice_parte, parte, _slot, _detectado in do_grupo:
                            valor_parte = str(parte.valor or "")
                            if (
                                parte.rotulo
                                and _eh_url_web(_url_limpa(valor_parte))
                                and " " not in valor_parte
                            ):
                                linhas.append(self._pintar(cor, prefixo_parte + f"{parte.rotulo}:"))
                                lado = "antes" if sinal == "-" else "depois"
                                linhas += self._linhas_url(
                                    valor_parte,
                                    self.largura,
                                    recuo_parte,
                                    identificador=(
                                        f"ultra-diff-{lado}-{indice_valor + 1}-{indice_parte + 1}"
                                    ),
                                )
                                continue
                            if parte.rotulo:
                                rotulo_txt = preencher(parte.rotulo, largura_rotulo) + ":"
                                recuo_valor = " " * (len(prefixo_parte) + largura_rotulo + 2)
                                segmentos = quebrar_com_prefixo(
                                    valor_parte, self.largura, recuo_valor, recuo_valor
                                )
                                if segmentos:
                                    segmentos[0] = (
                                        prefixo_parte + rotulo_txt + " " + segmentos[0][len(recuo_valor) :]
                                    )
                                else:
                                    segmentos = [prefixo_parte + rotulo_txt]
                            else:
                                segmentos = quebrar_com_prefixo(
                                    valor_parte,
                                    self.largura,
                                    prefixo_parte,
                                    recuo_parte + "   ",
                                )
                            for segmento in segmentos:
                                linhas.append(self._pintar(cor, segmento))
                    continue
                for indice_parte, parte in enumerate(partes):
                    valor_parte = str(parte.valor or "")
                    if parte.rotulo and _eh_url_web(_url_limpa(valor_parte)) and " " not in valor_parte:
                        linhas.append(self._pintar(cor, prefixo + f"{parte.rotulo}:"))
                        lado = "antes" if sinal == "-" else "depois"
                        linhas += self._linhas_url(
                            valor_parte,
                            self.largura,
                            recuo,
                            identificador=f"ultra-diff-{lado}-{indice_valor + 1}-{indice_parte + 1}",
                        )
                        continue
                    item = f"{parte.rotulo}: {valor_parte}" if parte.rotulo else valor_parte
                    for segmento in quebrar_com_prefixo(item, self.largura, prefixo, recuo):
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
            for segmento in quebrar_com_prefixo(cabecalho, self.largura, prefixo, " " * len(prefixo))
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
                linhas += self._linhas_par(self._par(detalhe), self.largura, "   ", largura_rotulo)
            else:
                for segmento in quebrar_com_prefixo(str(detalhe), self.largura, "   ", "   "):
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
            for segmento in quebrar_com_prefixo(str(texto), self.largura, prefixo, " " * len(prefixo))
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
            segmentos = quebrar_com_prefixo(str(comando), self.largura, " " * len(cabeca), "    ")
            primeira = segmentos[0][len(cabeca) :]
            linhas.append(self._accent(cabeca.rstrip()) + " " + self._accent(primeira))
            linhas += [self._accent(s) for s in segmentos[1:]]
        else:
            linhas.append(self._accent(cabeca.rstrip()))
            linhas += [
                self._accent(s) for s in quebrar_com_prefixo(str(comando), self.largura, "    ", "    ")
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
            blocos.append(self.comando_sugerido(comando, rotulo=rotulo_comando, sufixo=sufixo_comando))
        texto = juntar_blocos(*blocos)
        return texto.split("\n") if texto else []

    # -- resumo de download ----------------------------------------------------------
    @staticmethod
    def _item_resumo(item: Any) -> ItemResumo:
        if isinstance(item, ItemResumo):
            return item
        if isinstance(item, dict):
            return ItemResumo(
                titulo=str(item.get("titulo", "")),
                status=str(item.get("status", "ok") or "ok"),
                indice=item.get("indice", ""),
                detalhe=str(item.get("detalhe", "") or ""),
            )
        if isinstance(item, (tuple, list)):
            partes = tuple(item)
            return ItemResumo(
                titulo=str(partes[0]) if partes else "",
                status=str(partes[1]) if len(partes) > 1 and partes[1] else "ok",
                indice=partes[2] if len(partes) > 2 else "",
                detalhe=str(partes[3]) if len(partes) > 3 and partes[3] else "",
            )
        return ItemResumo(titulo=str(item))

    def _linhas_item_resumo(
        self, item: ItemResumo, posicao: int, total_itens: int, interno: int
    ) -> list[str]:
        status = str(item.status or "ok").strip().lower()
        bonito, ascii_, cor = _STATUS_ITEM_RESUMO.get(status, _STATUS_ITEM_RESUMO["ok"])
        marcador = self._glifo(bonito, ascii_)
        if isinstance(item.indice, (tuple, list)) and len(item.indice) == 2:
            numero, total = item.indice
            largura_numero = len(str(total))
            indice_txt = f"[{int(numero):0{largura_numero}d}/{total}] "
        elif item.indice:
            texto_indice = str(item.indice).strip()
            indice_txt = f"{texto_indice} " if texto_indice.startswith("[") else f"[{texto_indice}] "
        else:
            largura_numero = len(str(total_itens))
            indice_txt = f"[{posicao:0{largura_numero}d}/{total_itens}] "
        prefixo = f"{marcador} {indice_txt}"
        recuo = " " * largura_celulas(prefixo)
        texto = str(item.titulo)
        if item.detalhe:
            texto = f"{texto} — {item.detalhe}" if texto else str(item.detalhe)
        linhas = quebrar_com_prefixo(texto, interno, prefixo, recuo)
        if cor and linhas:
            # Só o marcador leva a cor do status; título na cor padrão.
            linhas[0] = self._pintar(cor, marcador) + linhas[0][len(marcador) :]
        return linhas

    def _linhas_rotulo_texto(self, rotulo: str, texto: str, interno: int) -> list[str]:
        """``Rótulo: texto`` -- mesma linha no largo, empilhado no estreito.

        No estreito o rótulo (accent) ganha a linha e o texto desce
        recuado de 3, com a continuação alinhada; no largo o texto
        começa na mesma linha e a continuação alinha sob ele.
        """
        rotulo = str(rotulo).rstrip(":")
        cabeca = self._accent(f"{rotulo}:")
        texto = str(texto).strip()
        if not texto:
            return [cabeca]
        if interno >= 48 or largura_celulas(rotulo) + 2 + largura_celulas(texto) <= interno:
            prefixo = " " * (largura_celulas(rotulo) + 2)
            segmentos = quebrar_com_prefixo(texto, interno, prefixo, prefixo)
            segmentos[0] = cabeca + " " + segmentos[0][len(prefixo) :]
            return segmentos
        return [cabeca, *quebrar_com_prefixo(texto, interno, "   ", "   ")]

    def resumo_download(
        self,
        titulo: str,
        *,
        subtitulo: str = "",
        pares: Iterable[Any] = (),
        itens: Iterable[Any] = (),
        rotulo_itens: str = "Itens",
        unidade_itens: str = "faixas",
        max_itens: int | None = 5,
        qualidade: str = "",
        rotulo_qualidade: str = "Qualidade entregue",
        diagnostico: str = "",
        rotulo_diagnostico: str = "Diagnóstico",
        notas: Iterable[Any] = (),
    ) -> list[str]:
        """Painel final do download, estruturado, no desenho único.

        Substitui a caixa antiga de 48 colunas com ``notes`` em texto
        livre cinza: largura ``min(72, terminal - 1)``, respiro entre
        seções e nada cinza. As seções, na ordem:

        - ``subtitulo``: nome do álbum/playlist (negrito, cor padrão),
          com divisória abaixo;
        - ``pares``: ``(rótulo, valor[, explicação[, tom]])`` ou
          :class:`Par` alinhados numa coluna só -- rótulo + ``:`` em
          accent, valor na cor padrão (tom só quando semântico, ex.:
          ``Baixadas`` verde);
        - ``itens``: TODOS os itens (:class:`ItemResumo`, tupla
          ``(título, status[, índice[, detalhe]])``, dict ou texto).
          Saem os primeiros ``max_itens`` baixados/existentes +
          ``• … e mais N faixas``; puladas e falhas saem sempre todas,
          depois dos resumidos. Prefixo curto ``[01/15]`` e
          continuação alinhada sob o título. ``max_itens=None`` lista
          todos; ``rotulo_itens``/``unidade_itens`` nomeiam a seção
          (``Itens: 15 faixas``);
        - ``qualidade``/``diagnostico``: frase única de cada um, com o
          rótulo em accent -- empilhados no estreito (rótulo na linha,
          texto recuado), na mesma linha no largo. Decimais com
          vírgula são de quem monta o texto (``44,1kHz``);
        - ``notas``: texto livre de compatibilidade, agora na cor
          padrão com rótulo curto em accent -- prefira as seções
          estruturadas acima.

        Devolve as linhas da caixa (sem escrever); sem nenhuma seção,
        devolve ``[]``.
        """
        interno = self.largura - 4
        secoes: list[list[Any]] = []

        lista_pares = [self._par(p) for p in pares]
        if lista_pares:
            largura_rotulo = self._largura_rotulo(lista_pares, interno, "")
            secao: list[Any] = []
            for par in lista_pares:
                secao += self._linhas_par(par, interno, "", largura_rotulo)
            secoes.append(secao)

        lista_itens = [self._item_resumo(i) for i in itens]
        if lista_itens:
            total_itens = len(lista_itens)
            unidade = str(unidade_itens or "itens")
            unidade_um = unidade[:-1] if unidade.endswith("s") else unidade
            contagem = unidade_um if total_itens == 1 else unidade
            secao = [self._accent(f"{str(rotulo_itens).rstrip(':')}:") + f" {total_itens} {contagem}"]
            resumiveis = [
                (pos, item)
                for pos, item in enumerate(lista_itens, start=1)
                if str(item.status or "ok").strip().lower() not in _STATUS_ATENCAO
            ]
            atencao = [
                (pos, item)
                for pos, item in enumerate(lista_itens, start=1)
                if str(item.status or "ok").strip().lower() in _STATUS_ATENCAO
            ]
            exibidos = resumiveis if max_itens is None else resumiveis[: max(0, max_itens)]
            for pos, item in exibidos:
                secao += self._linhas_item_resumo(item, pos, total_itens, interno)
            restantes = len(resumiveis) - len(exibidos)
            if restantes > 0:
                bullet = self._glifo("•", "-")
                contagem_resto = unidade_um if restantes == 1 else unidade
                secao.append(f"{bullet} … e mais {restantes} {contagem_resto}")
            for pos, item in atencao:
                secao += self._linhas_item_resumo(item, pos, total_itens, interno)
            secoes.append(secao)

        secao_qualidade: list[Any] = []
        if qualidade:
            secao_qualidade += self._linhas_rotulo_texto(rotulo_qualidade, qualidade, interno)
        if diagnostico:
            secao_qualidade += self._linhas_rotulo_texto(rotulo_diagnostico, diagnostico, interno)
        if secao_qualidade:
            secoes.append(secao_qualidade)

        lista_notas = [str(n) for n in notas if n and str(n).strip()]
        if lista_notas:
            secao = []
            for nota in lista_notas:
                for parte in quebrar_linhas(nota, interno):
                    secao.append(colorir_rotulo(parte, self.terminal))
            secoes.append(secao)

        if not secoes and not str(subtitulo).strip():
            return []
        internas: list[Any] = []
        if str(subtitulo).strip():
            reset = self.terminal.c(RESET)
            negrito = self.terminal.c(NEGRITO)
            internas += [
                f"{negrito}{parte}{reset}" if negrito else parte
                for parte in quebrar_linhas(str(subtitulo), interno)
            ]
            if secoes:
                internas.append(BOX_RULE)
        for i, secao in enumerate(secoes):
            if i:
                internas.append("")  # respiro entre seções
            internas += secao
        return self.terminal.caixa(str(titulo), internas, largura_exata=self.largura)

    # -- texto e lista ---------------------------------------------------------------
    def texto(self, texto: str, *, recuo: int = 0) -> list[str]:
        """Parágrafo na cor padrão, quebrado na largura única.

        Rótulo curto no início (``Atenção: ...``) leva accent pela
        heurística; o resto do parágrafo fica na cor padrão.
        """
        prefixo = " " * recuo
        return [
            colorir_rotulo(segmento, self.terminal)
            for segmento in quebrar_com_prefixo(str(texto), self.largura, prefixo, prefixo)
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
            for segmento in quebrar_com_prefixo(str(item), self.largura, prefixo, recuo_cont):
                linhas.append(self._pintar(codigo, segmento) if codigo else segmento)
        return linhas

    def titulo_secao(self, titulo: str) -> list[str]:
        """Título de seção aberta: accent + negrito, sem régua solta.

        Para agrupar blocos abertos (ex.: ``CAPAS`` depois do resumo);
        quando o conteúdo é pares, prefira :meth:`painel` ou
        :meth:`resumo`, que já trazem o título no desenho.
        """
        return [
            " "
            + self._pintar(
                self.terminal.accent.escape + self.terminal.c(NEGRITO),
                str(titulo).rstrip(":") + ":",
            )
        ]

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
