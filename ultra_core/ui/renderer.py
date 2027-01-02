"""Renderer único dos programas ultra: blocos, painel, faixa e linha viva.

É a API que qobuz/tidal/deezer devem consumir para TODA saída de
terminal. O programa entrega conteúdo estruturado (painel, bloco de
faixa, seção, linha viva) e quem decide espaçamento é só este módulo
junto do :class:`~ultra_core.ui.terminal.TerminalUI` -- nenhum programa
emite linha em branco, ``separator``/``blank`` ou ``"\\n"`` de respiro
por conta própria, porque foi assim que os três divergiram (branco
entre ``Baixando``/``Concluído`` num, painel agarrado no outro).

Contrato de espaçamento (o mesmo nos três, estreito ou largo,
sequencial ou paralelo):

- **Painel** (caixa fechada, cabeçalho, resumo): exatamente UM branco
  antes e UM depois; branco já impresso não duplica e o respiro
  seguinte não soma o segundo.
- **Bloco de faixa** (``Baixando`` ... ``Concluído``): nenhum branco
  interno nem entre blocos de faixa, mesmo no paralelo com outra
  faixa concluindo no meio. Download paralelo NÃO é ordenado nem
  segurado: Baixando/Concluído de cada faixa saem com flush à
  medida que acontecem, na ordem em que acontecerem entre faixas.
  Só a coerência da MESMA faixa é garantida: Baixando sempre antes
  do Concluído (largada sintetizada se o fechamento chegar antes;
  Baixando tardio após o Concluído é suprimido).
- **Seção** (bloco de apresentação: pares, legenda, conclusão do
  Digital Booklet, item de ``tags``): exatamente um branco entre
  seções, entre seção e painel e entre seção e o primeiro
  ``Baixando`` seguinte, mesmo quando cada seção sai numa chamada
  separada.
- **Linha comum**: colada na anterior (é continuação, não seção).
- **Linha viva**: um slot só (etapa, demora e vigia de faixa aberta
  dividem a mesma linha física); após 5 s sem saída permanente com
  faixa aberta, ela nomeia a espera/motivo (``Aguardando: [01/15]
  Título · sem atualização há 7s``), cedendo o slot à demora quando
  ela já nomeia o motivo; a permanente que a substitui ocupa o
  mesmo lugar, sem branco nem salto. Timeout/cancelamento de vigia
  limpa a viva e não congela o display.
- **``tags``**: continua ordenado por álbum/faixa via
  :meth:`Renderer.emissor_ordenado` -- ordenação é só dele, nunca
  do download.

Uso::

    from ultra_core.ui import Renderer

    tela = Renderer(accent=settings.accent_color, largura=None)
    tela.cabecalho("ÁLBUM", [("Título", titulo), ("Qualidade", qualidade)])
    with tela.bloco_faixa("01/15", paralelo=True) as faixa:
        faixa.baixando("Baixando: Faixa")
        faixa.anotar_ramo("Capa", "Apple HQ")
        faixa.concluir("Faixa", sucesso=True)
    tela.resumo_downloads("DO ÁLBUM", titulo, success=15, total=15)

Compatibilidade: ``TerminalUI``, ``Apresentacao``, ``Painel`` e a
fachada de módulo continuam existindo com as mesmas assinaturas --
clone editável desencontrado (núcleo novo, programa antigo ou o
contrário) não quebra. A migração de cada programa é trocar as
chamadas de desenho/espaçamento próprias por esta API, sem mudar o
conteúdo: o desenho continua saindo do mesmo ``TerminalUI``/
``Apresentacao`` de sempre.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

from ultra_core.ui.terminal import TerminalUI

if TYPE_CHECKING:
    from ultra_core.ui.apresentacao import Apresentacao
    from ultra_core.ui.emissor import EmissorOrdenado, GrupoEmissao

__all__ = [
    "Bloco",
    "FaixaRenderer",
    "Renderer",
    "TipoBloco",
    "juntar_blocos",
    "respiro_entre",
]


class TipoBloco(str, Enum):
    """O papel do bloco na tela -- é ele que decide o respiro."""

    PAINEL = "painel"  # caixa fechada: um branco antes e um depois
    FAIXA = "faixa"  # bloco de faixa: colado, sem branco interno/entre
    SECAO = "secao"  # bloco de apresentação: um branco entre seções
    LINHA = "linha"  # linha comum: colada na anterior


def _linhas_de(conteudo: Any) -> tuple[str, ...]:
    if conteudo is None:
        return ()
    if isinstance(conteudo, Bloco):
        return conteudo.linhas
    if isinstance(conteudo, (list, tuple)):
        linhas = [str(linha) for linha in conteudo]
    else:
        linhas = str(conteudo).split("\n")
    # Branco nas bordas do bloco é respiro, e respiro quem põe é o
    # renderer: bloco nunca nasce nem termina com linha em branco.
    while linhas and not linhas[0].strip():
        linhas.pop(0)
    while linhas and not linhas[-1].strip():
        linhas.pop()
    return tuple(linhas)


@dataclass(frozen=True)
class Bloco:
    """Um bloco pronto para a tela, com o tipo que manda no respiro."""

    linhas: tuple[str, ...]
    tipo: TipoBloco = TipoBloco.SECAO

    def __post_init__(self) -> None:
        if self.tipo is TipoBloco.FAIXA:
            # Bloco de faixa pronto também não tem branco interno:
            # nem composto fora da vista ele chega ao terminal.
            object.__setattr__(self, "linhas", tuple(linha for linha in self.linhas if linha.strip()))

    @classmethod
    def painel(cls, conteudo: Any) -> Bloco:
        return cls(_linhas_de(conteudo), TipoBloco.PAINEL)

    @classmethod
    def faixa(cls, conteudo: Any) -> Bloco:
        return cls(_linhas_de(conteudo), TipoBloco.FAIXA)

    @classmethod
    def secao(cls, conteudo: Any) -> Bloco:
        return cls(_linhas_de(conteudo), TipoBloco.SECAO)

    @classmethod
    def linha(cls, conteudo: Any) -> Bloco:
        return cls(_linhas_de(conteudo), TipoBloco.LINHA)

    @property
    def texto(self) -> str:
        return "\n".join(self.linhas)

    def __bool__(self) -> bool:
        return any(linha.strip() for linha in self.linhas)


def _como_bloco(bloco: Any) -> Bloco:
    if isinstance(bloco, Bloco):
        return bloco
    # Lista/texto solto é seção: o comportamento histórico de
    # ``juntar_blocos``/``Apresentacao.emitir`` (um respiro entre).
    return Bloco.secao(bloco)


def respiro_entre(anterior: TipoBloco, seguinte: TipoBloco) -> bool:
    """Há linha em branco entre dois blocos vizinhos?

    Só não há entre blocos de faixa (colados, na ordem) nem colado
    em linha comum; painel sempre respira um branco, inclusive
    junto de linha comum no mesmo lote.
    """
    if TipoBloco.PAINEL in (anterior, seguinte):
        return True
    if TipoBloco.LINHA in (anterior, seguinte):
        return False
    return not (anterior is TipoBloco.FAIXA and seguinte is TipoBloco.FAIXA)


def juntar_blocos(*blocos: Any) -> str:
    """Junta blocos com o respiro do contrato, sem branco nas pontas.

    Aceita :class:`Bloco`, ``list[str]``, texto com ``\\n``, ``None``
    e bloco vazio (ignorados). O resultado nunca começa nem termina
    com linha em branco -- o respiro inicial variável entre modos
    acaba aqui. Para escrever na tela prefira
    :meth:`Renderer.emitir`, que também acerta o respiro contra o
    que já saiu antes e o branco depois de painel.
    """
    partes: list[Bloco] = []
    for bruto in blocos:
        bloco = _como_bloco(bruto)
        if bloco:
            partes.append(bloco)
    saida: list[str] = []
    for i, bloco in enumerate(partes):
        if i and respiro_entre(partes[i - 1].tipo, bloco.tipo):
            saida.append("")
        saida.extend(bloco.linhas)
    return "\n".join(saida)


class FaixaRenderer:
    """O bloco de UMA faixa, aberto por :meth:`Renderer.bloco_faixa`.

    ``baixando`` abre o bloco, ramos/letras entram na árvore e
    ``concluir`` fecha com o ``└─`` -- sem nenhum branco interno ou
    entre blocos, sequencial ou paralelo.
    """

    def __init__(self, renderer: Renderer) -> None:
        self._renderer = renderer
        self._terminal = renderer.terminal

    def baixando(self, mensagem: Any) -> None:
        self._terminal.progress(mensagem)

    def etapa(self, mensagem: Any) -> None:
        """Etapa viva no slot único, colada dentro do bloco."""
        self._terminal.step_inline(mensagem)

    def anotar_ramo(self, rotulo: str, *itens: Any) -> None:
        self._terminal.anotar_ramo(rotulo, *itens)

    def letras(self, mensagem: Any) -> None:
        self._terminal.lyrics(mensagem)

    def audio_transferido(self, mensagem: Any) -> None:
        self._terminal.done(mensagem)

    def existente(self, mensagem: Any) -> None:
        """Já existe/repetida: aviso, sem fechar árvore."""
        self._terminal.skip(mensagem)

    def concluir(self, titulo: Any, sucesso: bool = True) -> None:
        self._terminal.finish_track_view(titulo, sucesso)


class Renderer:
    """A tela de um programa: um desenho e um espaçamento só.

    Sem ``terminal=``, cria o :class:`TerminalUI` com os mesmos
    parâmetros dele (``accent``, ``cor``, ``largura``, ``saida``...).
    Com ``terminal=``, adota o terminal já configurado do programa --
    é o caminho de migração sem trocar o resto das chamadas.
    """

    def __init__(self, terminal: TerminalUI | None = None, **kwargs: Any) -> None:
        if terminal is not None and kwargs:
            raise TypeError("Renderer: passe terminal= ou os parâmetros do TerminalUI, não os dois")
        self.terminal = terminal if terminal is not None else TerminalUI(**kwargs)

    def configure(self, **kwargs: Any) -> None:
        self.terminal.configure(**kwargs)

    @property
    def apresentacao(self) -> Apresentacao:
        return self.terminal.apresentacao()

    # -- blocos e respiro -----------------------------------------------------
    def emitir(self, *blocos: Any, sempre: bool = False) -> None:
        """Escreve blocos com o respiro do contrato contra a tela atual.

        Um branco antes da primeira seção/painel se já saiu algo (sem
        duplicar branco impresso), um entre blocos conforme o tipo e
        um depois de painel no fim. Dentro de bloco de faixa, nenhum
        branco entra. ``sempre=True`` ignora o ``--quiet``.
        """
        self.terminal.emitir_blocos(*blocos, sempre=sempre)

    def painel_linhas(
        self,
        titulo: Any,
        *,
        pares: Iterable[Any] = (),
        linhas: Iterable[Any] = (),
        **kwargs: Any,
    ) -> Bloco:
        """Painel de apresentação como :class:`Bloco` (sem escrever)."""
        return Bloco.painel(self.apresentacao.painel(titulo, pares=pares, linhas=linhas, **kwargs))

    def painel(
        self,
        titulo: Any,
        *,
        pares: Iterable[Any] = (),
        linhas: Iterable[Any] = (),
        sempre: bool = False,
        **kwargs: Any,
    ) -> None:
        """Painel fechado na tela, com um branco antes e um depois."""
        self.emitir(self.painel_linhas(titulo, pares=pares, linhas=linhas, **kwargs), sempre=sempre)

    def cabecalho(self, kind: Any, rows: Iterable[tuple[Any, Any]], **kwargs: Any) -> None:
        """Cabeçalho de operação (``ÁLBUM``/``PLAYLIST``...) na caixa única."""
        self.terminal.header(kind, rows, **kwargs)

    def resumo(self, title: Any, rows: Iterable[tuple[Any, Any, str]] = (), **kwargs: Any) -> None:
        self.terminal.summary(title, rows, **kwargs)

    def resumo_downloads(self, kind: Any, name: Any, success: int, total: int, **kwargs: Any) -> None:
        self.terminal.summary_downloads(kind, name, success, total, **kwargs)

    # -- gate do Atalho (comum aos três) -----------------------------------------
    def definir_atalho(self, ligado: bool) -> None:
        """Liga o gate: intermediário espelha/bufferiza, só o resumo sai."""
        self.terminal.definir_atalho(ligado)
        if ligado:
            self.terminal.garantir_logging_atalho()

    def resultado_atalho(self, texto: Any = "") -> None:
        self.terminal.emitir_resultado_atalho(texto)

    def encerrar_atalho(self) -> None:
        self.terminal.encerrar_saida_atalho()

    def separador(self) -> None:
        """Respiro de seção: um branco, nunca dois, nunca dentro da faixa."""
        self.terminal.separator()

    # -- faixa e linha viva ------------------------------------------------------
    @contextlib.contextmanager
    def bloco_faixa(
        self, indice: str | None = None, *, paralelo: bool = False, titulo: Any = None
    ) -> Iterator[FaixaRenderer]:
        """Abre a vista da faixa (índice + árvore) e fecha ao sair.

        Quem chama só entrega conteúdo via :class:`FaixaRenderer`;
        índice, vista e respiro são do renderer, iguais nos três
        programas e nas duas rotas (direta e delegada). ``titulo``
        opcional nomeia a faixa na linha viva de espera antes mesmo
        do ``Baixando``; programa antigo sem ele continua igual
        (clone desencontrado: quem chama com ``titulo=`` num núcleo
        anterior detecta o recurso antes, como nos outros contratos).
        Nada aqui segura nem ordena o paralelo.
        """
        token_indice = self.terminal.set_track_index(indice)
        token_vista = self.terminal.begin_track_view(parallel=paralelo, titulo=titulo)
        try:
            yield FaixaRenderer(self)
        finally:
            self.terminal.end_track_view(token_vista)
            self.terminal.reset_track_index(token_indice)

    def linha_viva(self, mensagem: Any) -> None:
        """Etapa viva no slot único (mesma linha da demora)."""
        self.terminal.step_inline(mensagem)

    def limpar_linha_viva(self) -> None:
        self.terminal.limpar_linha_viva()

    def permanente(self, mensagem: Any, *, sempre: bool = False) -> None:
        """Linha permanente: ocupa o lugar da viva, sem branco extra."""
        if sempre:
            self.terminal.emit_always(mensagem)
        else:
            self.terminal.emit(mensagem)

    # -- mensagens ---------------------------------------------------------------
    def etapa(self, mensagem: Any) -> None:
        self.terminal.step(mensagem)

    def ok(self, mensagem: Any) -> None:
        self.terminal.ok(mensagem)

    def aviso(self, mensagem: Any) -> None:
        self.terminal.warn(mensagem)

    def erro(self, mensagem: Any) -> None:
        self.terminal.error(mensagem)

    def detalhe(self, mensagem: Any, indent: int = 4) -> None:
        self.terminal.detail(mensagem, indent=indent)

    # -- emissão ordenada (tags streaming) ---------------------------------------
    def emissor_ordenado(
        self,
        grupos: Sequence[GrupoEmissao],
        *,
        texto_viva: Any = None,
        espera_viva_s: float = 5.0,
        relogio: Any = None,
    ) -> EmissorOrdenado:
        """``EmissorOrdenado`` já ligado a esta tela.

        Painel do grupo uma vez, blocos na ordem certa com o respiro
        do contrato e linha viva após ``espera_viva_s`` sem bloco --
        o programa só entrega ``concluir(item, bloco)``.
        """
        import time

        from ultra_core.ui.emissor import EmissorOrdenado

        # Linha viva só com superfície apagável: saída redirecionada
        # não grava aviso temporário como linha permanente no arquivo.
        viva = self.linha_viva if self.terminal.suporta_linha_viva() else None
        return EmissorOrdenado(
            grupos,
            emitir=lambda bloco: self.emitir(bloco),
            linha_viva=viva,
            limpar_viva=self.limpar_linha_viva,
            texto_viva=texto_viva,
            espera_viva_s=espera_viva_s,
            relogio=relogio or time.monotonic,
        )
