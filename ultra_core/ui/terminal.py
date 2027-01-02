"""Terminal único dos dois programas: mensagens, caixas e árvore de faixa.

Extraído do ``ui.py`` do qobuz-dl-ultra (o desenhista único de caixas
coloridas e a árvore com bloco atômico no paralelo), parametrizado para o
núcleo não conhecer nenhum serviço:

- a cor entra como :class:`~ultra_core.ui.cor.Accent` (de ``accent_color``);
- estilo/teto de caixa entram como parâmetros (``estilo_caixa``/
  ``teto_caixa``) -- o núcleo NÃO lê ``QOBUZ_DL_BOX`` nem env de programa
  nenhum; quem chama traduz a própria env;
- largura, saída, quiet/verbose/cor/unicode são injetáveis (teste sem TTY
  injeta ``largura=48, cor=False, saida=lista.append``-equivalente);
- a árvore não sabe o que é Qobuz/Tidal: o programa injeta título, nome
  do serviço/qualidade nas métricas e os rótulos dos ramos.

Duas formas de uso, o mesmo desenho:

1. **Instância** (recomendado em código novo/teste): ``TerminalUI(...)``.
2. **Fachada de módulo** (adoção do qobuz/tidal): as funções soltas deste
   módulo delegam para uma instância padrão configurada uma vez no boot
   com :func:`configure` -- trocar ``from qobuz_dl import ui`` por
   ``from ultra_core.ui import terminal as ui`` mantém as chamadas.

A escrita passa por UM lock e, por padrão, pelo ``tqdm.write`` (já é
dependência do núcleo) para não cortar barras de progresso; sem tqdm,
cai para ``print``. Nenhuma dependência nova.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from typing import Any, ClassVar

from ultra_core.ui.cor import (
    AMARELO,
    CINZA,
    CINZA_ESCURO,
    ESMAECIDO,
    NEGRITO,
    RESET,
    VERDE,
    VERMELHO,
    Accent,
    detectar_cor,
    detectar_unicode,
)
from ultra_core.ui.texto import (
    largura_celulas,
    preencher,
    quebrar_com_prefixo,
    quebrar_linha_ansi,
    quebrar_linhas,
    truncar,
)

# Larguras e breakpoints -- fonte única para os dois programas.
MIN_WIDTH = 32  # piso: pipes/CI às vezes relatam 0 colunas
MAX_WIDTH = 100  # teto: linha longa demais cansa de ler em monitor grande
FALLBACK = (80, 24)
NARROW = 60  # celular / a-Shell no iPhone / Split View estreito
MEDIUM = 90  # iPad retrato, terminal de meia tela
COMPACT_WIDTH = 72  # abaixo/igual: atalhos e metadados compactos na TUI
LAYOUT_NARROW = "narrow"
LAYOUT_MEDIUM = "medium"
LAYOUT_WIDE = "wide"
LAYOUTS_INTERATIVOS = ("auto", "cartao", "compacto", "tabela")
REPORT_MAX_WIDTH = 120
REPORT_MIN_WIDTH = MIN_WIDTH
ALBUM_BOX_COLS = 90
PAINEL_COLS = 72

# Caixas: teto compacto (48 header/resumo, 72 Painel, 90 álbum retroativo),
# piso 31, largura = min(teto, terminal - 1). A coluna a menos evita que a
# linha cheia quebre em terminais que avançam o cursor na última coluna.
BOX_MAX = 48
BOX_MIN = 31

# (sup.esq, sup.dir, inf.esq, inf.dir, horizontal, vertical, junção esq/dir)
ESTILOS_CAIXA: dict[str, tuple[str, ...]] = {
    "round": ("╭", "╮", "╰", "╯", "─", "│", "├", "┤"),
    "square": ("┌", "┐", "└", "┘", "─", "│", "├", "┤"),
    "double": ("╔", "╗", "╚", "╝", "═", "║", "╠", "╣"),
    "heavy": ("┏", "┓", "┗", "┛", "━", "┃", "┣", "┫"),
    "ascii": ("+", "+", "+", "+", "-", "|", "+", "+"),
}

# Item de `linhas` que vira divisória horizontal dentro da caixa.
BOX_RULE = None


class LinhaLogica(str):
    """Linha que a caixa NÃO parte: sai como uma linha lógica só.

    Para conteúdo que não pode ganhar quebra nem espaço inserido (a
    URL clicável via OSC 8 do painel LINKS): se passar da largura
    interna, a caixa não a fatia em linhas físicas -- quem quebra é o
    terminal, só visualmente (soft wrap), e a borda direita fecha
    depois do conteúdo, na mesma linha lógica. Linha comum continua
    quebrada por ``quebrar_linhas`` como sempre.
    """


# Tons dos resumos/painéis: (glifo bonito, glifo ASCII, cor). Verde = ok,
# amarelo = pulou, vermelho = falhou, accent = informação.
_TAIL_GAP = "   "  # respiro entre o nome da faixa e as métricas
_TAIL_MARK = "\x1f"  # separa nome das métricas até a montagem da linha
_LARGURA_ARVORE_ROTULADA = 60  # abaixo disso a árvore sai sem rótulos
_RE_CONEXOES = re.compile(r"\d+ conex(?:ão|ões)")
_INDEX_AFTER_LABEL = re.compile(r"(: )\[\d+(?:[./]\d+)?\]\s+")
_VELOCIDADE_MIN_BYTES = 1024 * 1024
_VELOCIDADE_MIN_S = 0.5
# Faixa aberta sem nenhuma saída permanente há este tempo ganha a
# linha viva única nomeando a espera (mesmo limiar da demora): o
# terminal nunca parece travado, mesmo numa espera que nenhum
# instrumento de demora registrou.
LIMIAR_VIVA_FAIXA_S = 5.0

Saida = Callable[[str, str], None]


def _saida_padrao(texto: str, fim: str) -> None:
    """Escrita real: ``tqdm.write`` se houver, senão ``print`` com fallback."""
    try:
        from tqdm import tqdm

        tqdm.write(str(texto), end=fim)
        # Flush imediato: Baixando/Concluído aparecem à medida que
        # acontecem (paralelo sem segurar), nunca presos no buffer
        # do stdout -- no a-Shell isso lia como terminal travado.
        sys.stdout.flush()
    except Exception:
        try:
            print(texto, end=fim, flush=True)
        except UnicodeEncodeError:
            enc = getattr(sys.stdout, "encoding", None) or "ascii"
            print(
                str(texto).encode(enc, errors="replace").decode(enc),
                end=fim,
                flush=True,
            )


def largura_bruta(fallback: tuple[int, int] = FALLBACK) -> int:
    """Largura atual do terminal sem teto/piso (TTY ao vivo, COLUMNS, fallback)."""
    try:
        if hasattr(sys.stdout, "isatty") and sys.stdout.isatty():
            return os.get_terminal_size(sys.stdout.fileno()).columns
    except (OSError, ValueError, AttributeError):
        pass
    env = os.environ.get("COLUMNS")
    if env:
        try:
            valor = int(env)
            if valor > 0:
                return valor
        except (TypeError, ValueError):
            pass
    try:
        return shutil.get_terminal_size(fallback=fallback).columns
    except Exception:
        return fallback[0]


def altura_bruta(fallback: tuple[int, int] = FALLBACK) -> int:
    """Altura atual do terminal em linhas (par de :func:`largura_bruta`)."""
    try:
        if hasattr(sys.stdout, "isatty") and sys.stdout.isatty():
            return os.get_terminal_size(sys.stdout.fileno()).lines
    except (OSError, ValueError, AttributeError):
        pass
    env = os.environ.get("LINES")
    if env:
        try:
            valor = int(env)
            if valor > 0:
                return valor
        except (TypeError, ValueError):
            pass
    try:
        return shutil.get_terminal_size(fallback=fallback).lines
    except Exception:
        return fallback[1]


class _VistaFaixa:
    """Estado de apresentação de UMA faixa (local à tarefa, via contextvars)."""

    __slots__ = (
        "aberto",
        "audio",
        "baixando_emitido",
        "bloco_aberto",
        "concluido_emitido",
        "erro",
        "existente",
        "indice",
        "inicio",
        "letras",
        "paralelo",
        "ramos",
        "titulo",
    )

    def __init__(
        self, paralelo: bool, titulo: str = "", indice: str = "", inicio: float | None = None
    ) -> None:
        self.paralelo = bool(paralelo)
        self.audio = ""
        self.letras: list[str] = []
        self.existente = False
        self.aberto = False  # sequencial: há ├─ impresso sem o └─ final
        self.bloco_aberto = False  # Baixando na tela, Concluído ainda não
        # Coerência da mesma faixa (foto qobuz): Concluído nunca sai
        # antes do Baixando nem Baixando tardio depois do Concluído,
        # mesmo com as chamadas fora de ordem no paralelo. Entre
        # faixas NÃO há ordenação: cada uma sai quando acontece.
        self.baixando_emitido = False
        self.concluido_emitido = False
        self.titulo = str(titulo or "")
        self.indice = str(indice or "")
        self.inicio = time.monotonic() if inicio is None else float(inicio)
        self.erro = False  # erro de letra: o bloco sai mesmo em --quiet
        self.ramos: dict[str, list[str]] = {}  # ramos extras anotados


class TerminalUI:
    """O terminal de um programa: estado, saída e desenho num objeto só.

    Parâmetros principais: ``accent`` (``Accent``, ``"R;G;B"`` ou ``None``
    = padrão), ``cor``/``unicode`` (``None`` = detectar), ``quiet``/
    ``verbose``, ``largura`` (int fixo, callable ou ``None`` = terminal),
    ``estilo_caixa`` (``round|square|double|heavy|ascii``; sem Unicode cai
    para ASCII sozinho), ``teto_caixa`` (troca o teto de 48) e ``saida``
    (callable ``(texto, fim)``; padrão ``tqdm.write``/``print``).
    """

    def __init__(
        self,
        accent: Accent | str | None = None,
        *,
        cor: bool | None = None,
        unicode: bool | None = None,
        quiet: bool = False,
        verbose: bool = False,
        largura: int | Callable[[], int] | None = None,
        altura: int | Callable[[], int] | None = None,
        estilo_caixa: str | None = None,
        teto_caixa: int | None = None,
        saida: Saida | None = None,
        espelho: Callable[[Any], None] | None = None,
        ui_mode: str | None = None,
        layout_interativo: str = "auto",
    ) -> None:
        self._cor_forcada = cor
        self._unicode_forcado = unicode
        self._accent_base = accent if isinstance(accent, Accent) else Accent.de_texto(accent)
        self.quiet = bool(quiet)
        self.verbose = bool(verbose)
        self._largura = largura
        self._altura = altura
        self.estilo_caixa = estilo_caixa
        self.teto_caixa = teto_caixa
        self._saida = saida or _saida_padrao
        self.espelho = espelho
        self.ui_mode = ui_mode
        self.layout_interativo = layout_interativo
        self.print_lock = threading.RLock()
        # Gate do Atalho (comum aos três, antes duplicado em cada
        # programa): ligado, aviso/erro/log intermediário
        # (emit_always) não imprime -- espelha p/ o banner e espera
        # no buffer, descartado quando o resumo total sai e
        # descarregado se o processo morrer antes dele.
        self.atalho = False
        self._atalho_buffer: list[tuple[str, str]] = []
        self._atalho_resumo_emitido = False
        self._pending_status = False
        self._ultima_linha_vazia = False
        self._teve_saida = False
        # Respiro de seção pendente: a última permanente fora de
        # faixa foi seção (ex.: "Concluído: Digital Booklet") e o
        # primeiro Baixando seguinte respira exatamente um branco;
        # bloco de faixa seguinte nasce colado (sem branco entre
        # blocos). Painel/branco já impresso consome o respiro.
        self._respiro_secao_pendente = False
        self._ultima_parcial = False
        # Vigia da faixa aberta (linha viva após 5 s sem permanente):
        # registro das vistas abertas + uma tarefa só no laço
        # principal (sem thread nova, a-Shell), relógio injetável.
        self._faixas_abertas: dict[int, _VistaFaixa] = {}
        self._vigia_faixa: asyncio.Task[None] | None = None
        self._viva_faixa_ativa = False
        self._ultima_permanente_em = time.monotonic()
        self._ultima_viva_faixa_em = 0.0
        self.relogio = time.monotonic
        self._indice = contextvars.ContextVar("ui_indice_faixa", default="")
        self._vista: contextvars.ContextVar[_VistaFaixa | None] = contextvars.ContextVar(
            "ui_vista_faixa", default=None
        )

    # -- configuração -------------------------------------------------------
    def configure(
        self,
        *,
        accent: Accent | str | None = None,
        quiet: bool | None = None,
        verbose: bool | None = None,
        color: bool | None = None,
        cor: bool | None = None,
        unicode: bool | None = None,
        largura: int | Callable[[], int] | None = None,
        estilo_caixa: str | None = None,
        teto_caixa: int | None = None,
        saida: Saida | None = None,
        ui_mode: str | None = None,
        layout_interativo: str | None = None,
        espelho: Callable[[Any], None] | None = None,
        atalho: bool | None = None,
    ) -> None:
        """Ajuste único no boot da CLI; ``None`` mantém o valor atual.

        ``color`` é o nome que o qobuz já usa; ``cor`` é o mesmo parâmetro.
        ``espelho``/``atalho`` são o gate do Atalho comum aos três
        (antes cada programa mantinha o seu fora do núcleo).
        """
        self._pending_status = False
        self._ultima_linha_vazia = False
        self._teve_saida = False
        self._respiro_secao_pendente = False
        self._ultima_parcial = False
        self._ultima_permanente_em = self.relogio()
        try:
            from ultra_core.demora import reiniciar_linha_viva

            reiniciar_linha_viva()
        except Exception:
            pass
        if accent is not None:
            self._accent_base = accent if isinstance(accent, Accent) else Accent.de_texto(accent)
        if quiet is not None:
            self.quiet = bool(quiet)
        if verbose is not None:
            self.verbose = bool(verbose)
        if color is not None:
            cor = color
        if cor is not None:
            self._cor_forcada = bool(cor)
        if unicode is not None:
            self._unicode_forcado = bool(unicode)
        if largura is not None:
            self._largura = largura
        if estilo_caixa is not None:
            self.estilo_caixa = estilo_caixa
        if teto_caixa is not None:
            self.teto_caixa = teto_caixa
        if saida is not None:
            self._saida = saida
        if ui_mode is not None:
            if ui_mode not in ("auto", "compact", "comfortable"):
                raise ValueError(f"modo de UI inválido: {ui_mode}")
            self.ui_mode = None if ui_mode == "auto" else ui_mode
        if layout_interativo is not None:
            if layout_interativo not in LAYOUTS_INTERATIVOS:
                raise ValueError(f"layout interativo inválido: {layout_interativo}")
            self.layout_interativo = layout_interativo
        if espelho is not None:
            self.espelho = espelho
        if atalho is not None:
            self.definir_atalho(bool(atalho))

    @property
    def cor_ligada(self) -> bool:
        if self._cor_forcada is None:
            self._cor_forcada = detectar_cor()
        return self._cor_forcada

    def color_enabled(self) -> bool:
        return self.cor_ligada

    @property
    def unicode_ligado(self) -> bool:
        if self._unicode_forcado is None:
            self._unicode_forcado = detectar_unicode()
        return self._unicode_forcado

    def unicode_enabled(self) -> bool:
        return self.unicode_ligado

    @property
    def accent(self) -> Accent:
        """O accent já resolvido com a decisão de cor desta instância."""
        return Accent(rgb=self._accent_base.rgb, cor=self.cor_ligada)

    def c(self, codigo: str) -> str:
        """O código ANSI, ou ``""`` com a cor desligada (porta única)."""
        return codigo if self.cor_ligada else ""

    def _glifo(self, bonito: str, ascii_: str) -> str:
        return bonito if self.unicode_ligado else ascii_

    def heavy_bar_char(self) -> str:
        return self._glifo("━", "=")

    def light_bar_char(self) -> str:
        return self._glifo("─", "-")

    def block_char(self) -> str:
        return self._glifo("█", "#")

    def tree_last(self) -> str:
        """Ramo final da árvore (``└─``); ASCII: crase + hífen."""
        return self._glifo("└─", "`-")

    def tree_mid(self) -> str:
        """Ramo intermediário (``├─``); ASCII: ``|-``."""
        return self._glifo("├─", "|-")

    # -- largura ------------------------------------------------------------
    def raw_width(self, fallback: tuple[int, int] = FALLBACK) -> int:
        if callable(self._largura):
            return int(self._largura())
        if self._largura is not None:
            return int(self._largura)
        return largura_bruta(fallback)

    def raw_height(self, fallback: tuple[int, int] = FALLBACK) -> int:
        if callable(self._altura):
            return int(self._altura())
        if self._altura is not None:
            return int(self._altura)
        return altura_bruta(fallback)

    def width(self, max_width: int = MAX_WIDTH, min_width: int = MIN_WIDTH) -> int:
        """Largura utilizável, com teto e piso aplicados."""
        return max(min(self.raw_width(), max_width), min_width)

    def report_width(self) -> int:
        return self.width(max_width=REPORT_MAX_WIDTH, min_width=REPORT_MIN_WIDTH)

    def layout(self) -> str:
        if self.ui_mode == "compact":
            return LAYOUT_NARROW
        if self.ui_mode == "comfortable":
            return LAYOUT_WIDE
        cols = self.raw_width()
        if cols < NARROW:
            return LAYOUT_NARROW
        if cols < MEDIUM:
            return LAYOUT_MEDIUM
        return LAYOUT_WIDE

    def is_narrow(self) -> bool:
        return self.layout() == LAYOUT_NARROW

    def compact_mode(self, columns: int | None = None) -> bool:
        if self.ui_mode == "compact":
            return True
        if self.ui_mode == "comfortable":
            return False
        return (self.raw_width() if columns is None else columns) <= COMPACT_WIDTH

    def progress_ncols(self) -> int:
        return max(min(self.raw_width() - 1, MAX_WIDTH), 20)

    # -- saída: um único caminho ---------------------------------------------
    def _espelhar(self, texto: Any) -> None:
        if self.espelho is None:
            return
        try:
            self.espelho(texto)
        except Exception:
            self.espelho = None  # espelho com defeito se desliga sozinho

    def _limpar_pendente(self) -> bool:
        """Apaga o slot vivo (etapa ou demora) no lugar, sem avançar.

        Devolve ``True`` se havia slot (ocupado ou já limpo): a
        próxima saída permanente ocupa o lugar dele, com o branco
        que já existe antes do slot -- avançar linha aqui deixava
        branco a mais e fazia a tela saltar a cada alternância
        etapa/demora (foto do deezer, MusicBrainz 5 s/7 s). Uma
        limpeza só, na superfície da UI, apague quem estiver no slot.
        """
        try:
            stdout_tty = bool(sys.stdout.isatty())
        except Exception:
            stdout_tty = False
        try:
            from ultra_core.demora import estado_linha_viva, limpar_linha_viva, limpar_slot_vivo

            if estado_linha_viva() == "viva" and not stdout_tty:
                # Superfícies distintas: a viva está no terminal
                # (stderr) e a permanente vai p/ arquivo/pipe. Apaga
                # o aviso na superfície dele, sem mandar ANSI p/ o
                # arquivo nem liberar o slot sem apagar (devin #120);
                # a permanente não ocupa slot de tela nenhum.
                limpar_linha_viva()
                self._pending_status = False
                return False
            anterior = limpar_slot_vivo()
        except Exception:
            anterior = "viva" if self._pending_status else ""
        if anterior == "viva" and stdout_tty:
            try:
                sys.stdout.write("\r\033[2K")
                sys.stdout.flush()
            except Exception:
                pass
        self._pending_status = False
        return stdout_tty and anterior in ("viva", "slot_limpo")

    def _registrar(self, texto: Any, fim: str) -> None:
        self._ultima_linha_vazia = fim == "\n" and (str(texto) == "" or str(texto).endswith("\n"))
        self._teve_saida = self._teve_saida or bool(str(texto)) or bool(fim)
        self._ultima_parcial = fim != "\n" and bool(str(texto).strip())
        if fim == "\n" and str(texto).strip():
            # Permanente de verdade: a vigia da faixa aberta conta
            # os 5 s daqui (linha viva não reseta o próprio relógio).
            self._ultima_permanente_em = self.relogio()

    def _em_bloco_aberto(self) -> bool:
        vista = self._vista.get()
        return bool(vista is not None and vista.bloco_aberto)

    def _emit_permanente(self, texto: Any, end: str, tipo: str | None = None) -> None:
        # ``tipo``: "secao" (fora de faixa), "faixa_inicio" (primeiro
        # Baixando/existente do bloco), "faixa" (resto do bloco) ou
        # "painel". Sem tipo, a vista decide: dentro dela é faixa,
        # fora é seção. É ele que manda no respiro seção -> faixa.
        if tipo is None:
            tipo = "faixa" if self._vista.get() is not None else "secao"
        with self.print_lock:
            havia_slot = self._limpar_pendente()
            # Bloco de faixa nasce colado no anterior: respiro é só o
            # do painel/seção (contrato em ultra_core.ui.renderer).
            texto_saida = str(texto)
            if havia_slot:
                if texto_saida == "" and end == "\n":
                    # Branco/separador com slot limpo: o respiro já
                    # existe antes do slot; avançar criaria o segundo
                    # branco. A próxima permanente ocupa o slot.
                    self._ultima_linha_vazia = True
                    self._teve_saida = True
                    return
                # Lead da caixa/prefixo da faixa é o branco antes do
                # bloco -- antes do slot ele já existe, não repete.
                # A permanente (ex.: "Capa salva") fica na mesma
                # linha da viva, sem "\n" extra na transição.
                texto_saida = texto_saida.removeprefix("\n")
            elif self._vista.get() is not None:
                if texto_saida == "" and end == "\n":
                    return  # sem branco interno/entre blocos de faixa
                texto_saida = texto_saida.removeprefix("\n")
                # Branco interno de texto multilinha do chamador
                # colapsa dentro da vista da faixa (painel tem o
                # respiro próprio, fora da vista).
                while "\n\n" in texto_saida:
                    texto_saida = texto_saida.replace("\n\n", "\n")
            if (
                tipo == "faixa_inicio"
                and self._respiro_secao_pendente
                and self._teve_saida
                and not self._ultima_linha_vazia
                and not self._ultima_parcial
                and not havia_slot
                and texto_saida.strip()
            ):
                # Seção -> primeiro Baixando: exatamente um branco
                # (foto qobuz: "Concluído: Digital Booklet" agarrado
                # no "[01/15] Baixando"). Entre blocos de faixa não
                # entra: a permanente anterior de faixa já consumiu
                # o respiro pendente.
                texto_saida = "\n" + texto_saida.lstrip("\n")
            if self._em_bloco_aberto() and end == "\n" and tipo != "faixa_inicio":
                # Painel/resumo dentro do bloco não deixa branco
                # interno no fim: o respiro é só entre blocos/painel.
                texto_saida = texto_saida.rstrip("\n")
            elif self._ultima_linha_vazia and not havia_slot:
                # Respiro exato: branco já impresso (ex.: o de depois
                # do painel) não ganha segundo branco de lead, de
                # separator/blank manual nem de emit("") do chamador.
                texto_saida = texto_saida.removeprefix("\n")
                if texto_saida == "" and end == "\n":
                    return
            self._saida(texto_saida, end)
            self._registrar(texto_saida, end)
            self._viva_faixa_ativa = False
            if texto_saida.strip():
                # Seção arma o respiro do próximo Baixando; faixa e
                # painel consomem (painel já deixa o branco depois).
                self._respiro_secao_pendente = tipo == "secao"
            elif end == "\n":
                self._respiro_secao_pendente = False  # branco impresso
            try:
                # Só registra estado de tela se a permanente foi p/ a
                # tela: saída redirecionada não ocupa slot nem muda o
                # respiro do aviso que vive no terminal (stderr).
                if sys.stdout.isatty():
                    from ultra_core.demora import registrar_saida_permanente

                    registrar_saida_permanente(
                        ultima_vazia=self._ultima_linha_vazia,
                        parcial=end != "\n" and bool(texto_saida),
                        em_bloco=self._em_bloco_aberto(),
                    )
            except Exception:
                pass

    def emit(self, texto: Any = "", end: str = "\n", *, _tipo: str | None = None) -> None:
        """Único ponto de escrita; respeita ``--quiet``."""
        self._espelhar(texto)
        if self.quiet:
            return
        self._emit_permanente(texto, end, tipo=_tipo)

    def emit_always(self, texto: Any = "", end: str = "\n", *, _tipo: str | None = None) -> None:
        """Igual a :meth:`emit`, ignorando ``--quiet`` (erros, prompts).

        Com o gate do Atalho ligado, não imprime: espelha p/ o
        banner e guarda no buffer (ver :meth:`definir_atalho`).
        """
        self._espelhar(texto)
        if self.atalho:
            self._atalho_buffer.append((str(texto), end))
            return
        self._emit_permanente(texto, end, tipo=_tipo)

    # -- gate do Atalho (comum aos três programas) ------------------------------
    def definir_atalho(self, ligado: bool) -> None:
        """Liga/desliga o gate sem perder linha guardada.

        Ligar começa um resultado novo. Desligar antes do resumo
        (comando que não baixa, ex.: ``fila listar --atalho``)
        descarrega o buffer: aquilo era saída de verdade.
        """
        if ligado and not self.atalho:
            self._atalho_buffer.clear()
            self._atalho_resumo_emitido = False
        elif not ligado and self.atalho and not self._atalho_resumo_emitido:
            self._descarregar_buffer_atalho()
        self.atalho = bool(ligado)

    def _descarregar_buffer_atalho(self) -> None:
        linhas = list(self._atalho_buffer)
        self._atalho_buffer.clear()
        with self.print_lock:
            for texto, fim in linhas:
                self._saida(texto, fim)
                self._registrar(texto, fim)

    def emitir_resultado_atalho(self, texto: Any = "", end: str = "\n") -> None:
        """Imprime O resultado do Atalho (resumo total/texto final).

        Descarta o buffer intermediário e marca o resumo emitido:
        nada depois entra no resultado. Fora do Atalho, é um
        ``emit_always`` comum.
        """
        self._atalho_buffer.clear()
        self._atalho_resumo_emitido = True
        estava = self.atalho
        self.atalho = False
        try:
            self.emit_always(texto, end=end)
        finally:
            self.atalho = estava

    def encerrar_saida_atalho(self) -> None:
        """Fecha a saída do Atalho no fim do processo.

        Resumo emitido: buffer tardio descartado. Sem resumo (erro
        fatal, uso errado, login): o buffer é o resultado e sai
        inteiro, em vez de resultado vazio.
        """
        if self.atalho and not self._atalho_resumo_emitido:
            self._descarregar_buffer_atalho()
        else:
            self._atalho_buffer.clear()
        self.atalho = False
        self._atalho_resumo_emitido = False

    def garantir_logging_atalho(self) -> None:
        """Handler de log com gate instalado na raiz, nível preservado.

        Sem ele o logging cai no ``lastResort`` do stdlib e escreve
        direto no stderr, vazando do resultado do Atalho.
        """
        raiz = logging.getLogger()
        if not any(isinstance(h, _HandlerTerminal) for h in raiz.handlers):
            self.install_logging(level=raiz.level or None)

    def emit_json(self, dados: Any) -> None:
        """JSON (UTF-8, recuo 2) no stdout, mesmo com ``--quiet``."""
        self.emit_always(json.dumps(dados, ensure_ascii=False, indent=2, default=str))

    def suporta_linha_viva(self) -> bool:
        """Há superfície interativa apagável p/ o slot vivo?"""
        try:
            return bool(sys.stdout.isatty())
        except Exception:
            return False

    def limpar_linha_viva(self) -> None:
        """Apaga o slot vivo (etapa/demora) sem avançar linha."""
        with self.print_lock:
            self._limpar_pendente()

    def emitir_painel(self, linhas: Iterable[Any], *, lead: bool = True, sempre: bool = False) -> None:
        """Painel já desenhado na tela, com o respiro exato do contrato.

        Exatamente UMA linha em branco antes (``lead``; branco já
        impresso não duplica) e UMA depois -- a linha seguinte (ex.:
        a informação da capa logo após o painel do álbum) nunca sai
        agarrada na borda de baixo, e separator/blank/lead do bloco
        seguinte não soma o segundo branco. É o caminho único de
        ``emit_box``/``header``/``summary``/``Painel``/renderer.
        """
        escrever = self.emit_always if sempre else self.emit
        inicio = "\n" if lead and not self._ultima_linha_vazia else ""
        escrever(inicio + "\n".join(str(linha) for linha in linhas) + "\n", _tipo="painel")

    def emitir_blocos(self, *blocos: Any, sempre: bool = False) -> None:
        """Blocos (``Bloco``/lista/texto) com o respiro do renderer.

        Um branco entre blocos conforme o tipo, um antes da primeira
        seção/painel se já saiu algo (sem duplicar branco impresso) e
        um depois de painel no fim; dentro de vista de faixa nenhum
        branco entra. Lista/texto solto é seção, como sempre foi em
        ``Apresentacao.emitir`` -- quem chama não põe respiro próprio.
        """
        from ultra_core.ui.renderer import TipoBloco, _como_bloco, juntar_blocos

        uteis = [bloco for bloco in (_como_bloco(b) for b in blocos) if bloco]
        if not uteis:
            return
        texto = juntar_blocos(*uteis)
        if self._vista.get() is None:
            # Painel respira antes mesmo sendo a primeira saída (igual
            # ao header/emit_box); seção só respira contra saída anterior.
            if not self._ultima_linha_vazia and (
                uteis[0].tipo is TipoBloco.PAINEL or (self._teve_saida and uteis[0].tipo is TipoBloco.SECAO)
            ):
                texto = "\n" + texto
            if uteis[-1].tipo is TipoBloco.PAINEL:
                texto += "\n"
        # Entrada: bloco de faixa após seção respira um branco pelo
        # caminho único; saída: o último bloco manda no respiro do
        # próximo Baixando (seção arma, faixa/painel consome).
        tipo_entrada = {
            TipoBloco.FAIXA: "faixa_inicio",
            TipoBloco.PAINEL: "painel",
            TipoBloco.SECAO: "secao",
            TipoBloco.LINHA: "secao",
        }[uteis[0].tipo]
        if sempre:
            self.emit_always(texto, _tipo=tipo_entrada)
        else:
            self.emit(texto, _tipo=tipo_entrada)
        if not self.quiet or sempre:
            self._respiro_secao_pendente = uteis[-1].tipo in (TipoBloco.SECAO, TipoBloco.LINHA)

    def renderer(self) -> Any:
        """O renderer único ligado a este terminal (ver
        :mod:`ultra_core.ui.renderer`): blocos, painel, faixa e
        linha viva com o espaçamento do núcleo, p/ os três programas
        consumirem a mesma API."""
        from ultra_core.ui.renderer import Renderer

        return Renderer(self)

    def separator(self) -> None:
        """Linha em branco entre seções, nunca duas seguidas.

        Com vista de faixa aberta (``Baixando``...``Concluído``,
        sequencial ou paralelo) não entra: branco interno/entre
        blocos de faixa não existe em nenhum programa; respiro é
        só o do painel.
        """
        if self._vista.get() is not None:
            return
        if not self._ultima_linha_vazia:
            self.emit("")

    def blank(self) -> None:
        """Nome histórico do mesmo respiro de :meth:`separator`."""
        self.separator()

    def step_inline(self, mensagem: Any) -> None:
        """Etapa viva no slot único: atualiza no lugar, 1 branco antes.

        Divide a linha física com a demora (``ultra_core.demora``):
        se a demora está na tela, a etapa escreve por cima no mesmo
        lugar e vice-versa -- nunca termina a linha da outra e abre
        outra abaixo (duplicação/salto da foto do deezer no
        a-Shell/iPad). Dentro do bloco da faixa nasce colada (sem
        branco entre ``Baixando`` e ``Concluído``); fora dele, um
        branco antes. Sem ocupar a última coluna nem passar da
        largura viva do terminal, p/ nunca quebrar fisicamente.
        """
        if self.quiet:
            return
        try:
            interativo = bool(sys.stdout.isatty())
        except Exception:
            interativo = False
        if not interativo:
            self.step(mensagem)
            return
        with self.print_lock:
            texto = self._tagged(self.accent.escape, "*", mensagem)[0]
            limite = max(8, min(self.raw_width(), largura_bruta()) - 1)
            if largura_celulas(texto) > limite:
                texto = truncar(texto, limite)
                if self.c(RESET) and not texto.endswith(RESET):
                    texto += self.c(RESET)
            # Primeira saída da faixa: o respiro vem do slot (branco
            # já existente ou um "\n" do assumir), sem prefixo extra.
            try:
                from ultra_core.demora import assumir_linha_viva, estado_linha_viva

                estado = estado_linha_viva()
                prefixo = assumir_linha_viva("etapa", em_bloco=self._em_bloco_aberto())
            except Exception:
                estado = ""
                prefixo = "\r\033[2K" if self._pending_status else ("\n" if self._teve_saida else "")
            if estado == "desconhecido" and not self._teve_saida:
                prefixo = "\r\033[K"  # primeira saída: sem branco no topo
            texto = prefixo + texto
            self._saida(texto, "")
            self._registrar(texto, "")
            self._pending_status = True
            self._viva_faixa_ativa = False

    # -- índice e vista da faixa ---------------------------------------------
    @staticmethod
    def format_index(
        track: Any,
        total: Any = None,
        disc: Any = None,
        disc_total: Any = 1,
        playlist: bool = False,
    ) -> str:
        """``01/15`` disco único | ``02.05`` multi-disco | ``05`` playlist."""
        try:
            numero = int(track)
        except (TypeError, ValueError):
            return ""
        try:
            multi = int(disc_total or 1) > 1 and disc is not None
        except (TypeError, ValueError):
            multi = False
        if multi:
            return f"{int(disc):02d}.{numero:02d}"
        if playlist or not total:
            return f"{numero:02d}"
        try:
            return f"{numero:02d}/{int(total):02d}"
        except (TypeError, ValueError):
            return f"{numero:02d}"

    def index_from_meta(
        self,
        track_meta: dict[str, Any] | None,
        album_meta: dict[str, Any] | None = None,
        display_index: Any = None,
    ) -> str:
        track_meta = track_meta or {}
        album_meta = album_meta or {}
        nested = track_meta.get("album") or {}
        total = album_meta.get("tracks_count") or nested.get("tracks_count")
        discs = album_meta.get("media_count") or nested.get("media_count") or 1
        if display_index:
            return self.format_index(display_index, playlist=True)
        return self.format_index(track_meta.get("track_number"), total, track_meta.get("media_number"), discs)

    def set_track_index(self, valor: str | None) -> contextvars.Token[str]:
        return self._indice.set(valor or "")

    def reset_track_index(self, token: contextvars.Token[str]) -> None:
        # token de outro contexto: nada a restaurar
        with contextlib.suppress(ValueError):
            self._indice.reset(token)

    def begin_track_view(
        self, parallel: bool = False, titulo: Any = None
    ) -> contextvars.Token[_VistaFaixa | None]:
        """Abre a vista da faixa nesta tarefa (estado via ``contextvars``).

        ``titulo`` opcional (programa novo; clone antigo sem ele
        continua igual): nomeia a faixa na linha viva de espera
        mesmo antes do ``Baixando`` sair. Abrir a vista NÃO segura
        nem ordena nada: no paralelo cada faixa imprime à medida
        que acontece; só a coerência da mesma faixa é garantida.
        """
        vista = _VistaFaixa(
            parallel, titulo=str(titulo or ""), indice=self._indice.get(), inicio=self.relogio()
        )
        token = self._vista.set(vista)
        with self.print_lock:
            self._faixas_abertas[id(vista)] = vista
        self._garantir_vigia_faixa()
        return token

    def _garantir_vigia_faixa(self) -> None:
        """Uma vigia só no laço principal (sem thread nova: a-Shell).

        Sem laço rodando (chamada síncrona), nada é criado -- a
        demora síncrona continua tickando pelos caminhos dela.
        Vigia morta por timeout/cancelamento é recriada na próxima
        faixa: display nunca fica congelado por vigia encerrada.
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._vigia_faixa is not None and not self._vigia_faixa.done():
            return
        tarefa = loop.create_task(self._vigiar_faixas())
        self._vigia_faixa = tarefa

        def _ao_encerrar(encerrada: asyncio.Task[None]) -> None:
            # Cancelada antes do primeiro passo, o corpo nem roda:
            # a limpeza da viva congelada é daqui.
            if self._vigia_faixa is encerrada:
                self._vigia_faixa = None
            if encerrada.cancelled() and self._viva_faixa_ativa:
                with contextlib.suppress(Exception):
                    self.limpar_linha_viva()
                self._viva_faixa_ativa = False

        tarefa.add_done_callback(_ao_encerrar)

    async def _vigiar_faixas(self) -> None:
        try:
            # A vigia não é faixa nenhuma: sem índice herdado da
            # tarefa que a criou (o índice vai no texto, da faixa
            # mais antiga). O try cobre até o cancelamento antes
            # do primeiro passo (timeout na largada).
            self._indice.set("")
            self._vista.set(None)
            while True:
                with self.print_lock:
                    abertas = bool(self._faixas_abertas)
                if not abertas:
                    return
                # Escrita/texto falhou: a vigia sobrevive.
                with contextlib.suppress(Exception):
                    self.verificar_linha_viva_faixa()
                await asyncio.sleep(0.25)
        except asyncio.CancelledError:
            # Timeout/cancelamento não deixa linha viva congelada.
            if self._viva_faixa_ativa:
                with contextlib.suppress(Exception):
                    self.limpar_linha_viva()
                self._viva_faixa_ativa = False
            raise
        finally:
            if self._vigia_faixa is asyncio.current_task():
                self._vigia_faixa = None

    def verificar_linha_viva_faixa(self) -> bool:
        """Linha viva única após 5 s sem permanente, com faixa aberta.

        Nomeia a espera e o motivo (``Aguardando: [01/15] Título ·
        sem atualização há 7s``; paralelo agrega a contagem). Se a
        demora já ocupa o slot nomeando o motivo dela, cede -- um
        slot só, nunca duas linhas vivas. Quiet/Atalho/sem TTY:
        nada de transitória (permanente da demora cobre o quiet).
        Devolve se desenhou (teste sem dormir).
        """
        if self.quiet or self.atalho or not self.suporta_linha_viva():
            return False
        agora = self.relogio()
        if agora - self._ultima_viva_faixa_em < 0.9 and self._viva_faixa_ativa:
            return False
        with self.print_lock:
            abertas = [v for v in self._faixas_abertas.values() if not v.concluido_emitido]
        if not abertas:
            return False
        # A espera conta da abertura da faixa mais antiga ou da
        # última permanente, o que for depois (devin #137): silêncio
        # anterior à faixa não dispara a viva na largada.
        referencia = max(self._ultima_permanente_em, min(v.inicio for v in abertas))
        if agora - referencia < LIMIAR_VIVA_FAIXA_S:
            return False
        try:
            from ultra_core.demora import dono_linha_viva

            if dono_linha_viva() == "demora":
                return False  # a demora já nomeia espera/motivo
        except Exception:
            pass
        mais_antiga = min(abertas, key=lambda v: v.inicio)
        nome = mais_antiga.titulo or "faixa"
        if mais_antiga.indice:
            nome = f"[{mais_antiga.indice}] {nome}"
        if len(abertas) > 1:
            nome = f"{len(abertas)} faixas · {nome}"
        espera = int(agora - referencia)
        self._ultima_viva_faixa_em = agora
        self.step_inline(f"Aguardando: {nome} · sem atualização há {espera}s")
        self._viva_faixa_ativa = True
        return True

    def end_track_view(self, token: contextvars.Token[_VistaFaixa | None]) -> None:
        vista = self._vista.get()
        if vista is not None:
            with self.print_lock:
                self._faixas_abertas.pop(id(vista), None)
                restantes = bool(self._faixas_abertas)
            if not restantes and self._viva_faixa_ativa:
                # Última faixa fechou sem permanente ocupar o slot
                # (existente/quiet): nada de viva congelada.
                self.limpar_linha_viva()
                self._viva_faixa_ativa = False
        if vista is not None and vista.bloco_aberto:
            # Bloco encerrado sem finish: o próximo respiro volta a
            # ser entre blocos (slot vivo, se houver, fica intacto).
            vista.bloco_aberto = False
            try:
                from ultra_core.demora import estado_linha_viva, registrar_saida_permanente

                if sys.stdout.isatty() and estado_linha_viva() in (
                    "conteudo",
                    "branco",
                    "demora_permanente",
                ):
                    registrar_saida_permanente(ultima_vazia=self._ultima_linha_vazia, em_bloco=False)
            except Exception:
                pass
        self._vista.reset(token)

    def anotar_ramo(self, rotulo: str, *itens: Any) -> None:
        """Anota um ramo extra da árvore (ex.: ``"Capa"``, ``"Qualidade"``).

        No paralelo entra no bloco atômico do fechamento, na ordem em que
        foi anotado (depois de Arquivo/Origem/Letras); no sequencial sai
        ao vivo como ``├─ Rótulo  itens``. Sem vista aberta, vira detalhe.
        """
        partes = [str(i) for i in itens if i]
        if not partes:
            return
        vista = self._vista.get()
        if vista is None:
            self.detail(f"{rotulo}: {self.join_meta(*partes)}")
            return
        if vista.concluido_emitido:
            return  # ramo tardio nunca sai depois do Concluído
        if vista.paralelo:
            destino = vista.ramos.setdefault(str(rotulo), [])
            for parte in partes:
                for item in self._dividir_meta(parte):
                    if item not in destino:
                        destino.append(item)
            return
        self._emit_kind(
            "lyrics",
            self.tail(f"{self.tree_mid()} {rotulo}", self.join_meta(*partes)),
        )
        vista.aberto = True

    # -- mensagens com tag [+]/[!]/[*]/[-] ------------------------------------
    def _tons(self) -> dict[str, tuple[str, str]]:
        accent = self.accent.escape
        return {
            "step": (accent, "*"),
            "ok": (VERDE, "+"),
            "skip": (ESMAECIDO, "-"),
            "warn": (AMARELO, "!"),
            "error": (VERMELHO, "!"),
            "progress": (accent, "*"),
            "search": (CINZA, "*"),
            "done": (VERDE, "+"),
            "lyrics": (CINZA, "+"),
            "lyrics_note": (CINZA, "-"),
        }

    def faint(self, texto: Any) -> str:
        """Cinza apagado das métricas; sem cor, devolve o texto."""
        return f"{self.c(CINZA_ESCURO)}{texto}{self.c(RESET)}"

    def dim(self, texto: Any) -> str:
        """Texto em cinza fixo (não o DIM, que desbota a cor corrente)."""
        return f"{self.c(CINZA)}{texto}{self.c(RESET)}"

    def tail(self, mensagem: str, texto: Any) -> str:
        """Anexa métricas ao fim; a montagem põe respiro e cinza."""
        if not texto:
            return mensagem
        return f"{mensagem}{_TAIL_MARK}{texto}"

    def join_meta(self, *partes: Any) -> str:
        """Junta métricas com ``·`` (vírgula sem Unicode), pulando vazias."""
        return self._glifo(" · ", ", ").join(str(p) for p in partes if p)

    def _tagged(self, cor: str, tag: str, mensagem: Any) -> list[str]:
        indice = self._indice.get()
        marca = f"[{indice}]" if indice else f"[{tag}]"
        largura_marca = largura_celulas(marca) + 1
        limite = max(self.width() - largura_marca, 12)
        texto = str(mensagem).strip()
        rotulo = texto.partition(_TAIL_MARK)[0]
        rotulos_resultado = (
            "Concluído:",
            "Concluída:",
            "Não concluída:",
            "Áudio transferido",
            "Nenhuma letra encontrada:",
            "Falha ao gravar letras",
            "Erro na pesquisa de letras",
            "Letras:",
        )
        if rotulo.startswith(rotulos_resultado):
            texto = f"{self.tree_last()} {texto}"
        rotulo_puro = rotulo
        for ramo in (self.tree_last(), self.tree_mid()):
            if rotulo_puro.startswith(ramo):
                rotulo_puro = rotulo_puro[len(ramo) :].lstrip()
        if rotulo_puro.startswith(("Procurando letras:", "Letras:", "Nenhuma letra encontrada:")):
            cor = CINZA
        concluida = rotulo_puro.startswith(("Concluído:", "Concluída:"))
        if indice:
            texto = _INDEX_AFTER_LABEL.sub(r"\1", texto, count=1)
        cabeca, sep, cauda = texto.partition(_TAIL_MARK)
        cabeca = cabeca.strip()
        if sep:
            cauda = cauda.strip()
            if largura_celulas(cabeca) + len(_TAIL_GAP) + largura_celulas(cauda) <= limite:
                partes = [f"{cabeca}{_TAIL_GAP}{self.faint(cauda)}"]
            else:
                partes = quebrar_linhas(cabeca, limite)
                if largura_celulas(partes[-1]) + len(_TAIL_GAP) + largura_celulas(cauda) <= limite:
                    partes[-1] = f"{partes[-1]}{_TAIL_GAP}{self.faint(cauda)}"
                else:
                    partes.extend(self.faint(p) for p in quebrar_linhas(cauda, limite))
        elif "\n" not in texto and largura_celulas(texto) <= limite:
            partes = [texto]
        else:
            partes = quebrar_linhas(texto, limite)
        recuo = " " * largura_marca
        reset = self.c(RESET)
        cor_seq = self.c(cor)
        if reset and cor_seq:
            partes = [p.replace(reset, reset + cor_seq) for p in partes]
        if indice:
            cor_indice = CINZA if concluida else cor
            primeira = f"{self.c(cor_indice)}{marca}{reset} {cor_seq}{partes[0]}{reset}"
        else:
            primeira = f"{cor_seq}{marca} {partes[0]}{reset}"
        return [primeira] + [f"{recuo}{cor_seq}{p}{reset}" for p in partes[1:]]

    _ROTULOS_LETRA = (
        "Letras:",
        "Nenhuma letra encontrada:",
        "Falha ao gravar letras",
        "Erro na pesquisa de letras",
    )
    _ROTULOS_ERRO_LETRA = ("Falha ao gravar letras", "Erro na pesquisa de letras")

    def _sem_ramo(self, texto: str) -> str:
        texto = texto.strip()
        for ramo in (self.tree_last(), self.tree_mid()):
            if texto.startswith(ramo):
                return texto[len(ramo) :].lstrip()
        return texto

    def _rotulo_letra(self, mensagem: Any) -> str | None:
        cabeca = self._sem_ramo(str(mensagem).partition(_TAIL_MARK)[0])
        for rotulo in self._ROTULOS_LETRA:
            if cabeca.startswith(rotulo):
                return rotulo
        return None

    def _anotar_letra(self, vista: _VistaFaixa, rotulo: str, mensagem: Any) -> None:
        detalhe = str(mensagem).partition(_TAIL_MARK)[2].strip()
        if rotulo == "Letras:":
            if detalhe:
                vista.letras.append("letras: " + detalhe)
            return
        texto = {
            "Nenhuma letra encontrada:": "nenhuma letra encontrada",
            "Falha ao gravar letras": "falha ao gravar letras",
            "Erro na pesquisa de letras": "erro na pesquisa de letras",
        }[rotulo]
        vista.letras.append("letras: " + self.join_meta(texto, detalhe))
        if rotulo in self._ROTULOS_ERRO_LETRA:
            vista.erro = True

    def tagged_lines(self, kind: str, message: Any) -> list[str]:
        """Linhas formatadas de ``kind`` sem escrever (uso dentro do lock).

        Dentro de uma faixa, resultado de letra no paralelo é anotado para
        o bloco atômico (devolve ``[]``) e ``Procurando letras`` é
        suprimido; no sequencial vira ramo ``├─`` ao vivo.
        """
        vista = self._vista.get()
        rotulo = self._rotulo_letra(message) if vista else None
        if vista and vista.paralelo:
            if kind == "search":
                return []
            if rotulo:
                self._anotar_letra(vista, rotulo, message)
                return []
            if kind in {"lyrics", "lyrics_note"}:
                _cabeca, _sep, detalhe = str(message).partition(_TAIL_MARK)
                if detalhe:
                    prefixo = "letras: " if kind == "lyrics" else ""
                    vista.letras.append(prefixo + detalhe.strip())
                return []
        if vista and not vista.paralelo and (rotulo or kind in {"lyrics", "lyrics_note"}):
            # Filho da faixa: nunca é o └─ final (quem fecha é o Concluído).
            # A engine de letras já manda "└─ Letras:"; sem ramo, põe o ├─.
            texto_msg = str(message).replace(self.tree_last(), self.tree_mid(), 1)
            if not texto_msg.strip().startswith((self.tree_mid(), self.tree_last())):
                texto_msg = f"{self.tree_mid()} {texto_msg.strip()}"
            message = texto_msg
            vista.aberto = True
        if vista and not vista.paralelo and kind == "search":
            message = f"{self.tree_mid()} {message}"
            vista.aberto = True
        cor, tag = self._tons()[kind]
        return self._tagged(cor, tag, message)

    def _emit_tagged(
        self, cor: str, tag: str, mensagem: Any, sempre: bool = False, tipo: str | None = None
    ) -> None:
        escrever = self.emit_always if sempre else self.emit
        for linha in self._tagged(cor, tag, mensagem):
            escrever(linha, _tipo=tipo)

    def _emit_kind(self, kind: str, mensagem: Any, tipo: str | None = None) -> None:
        cor, tag = self._tons()[kind]
        self._emit_tagged(cor, tag, mensagem, tipo=tipo)

    def ok(self, mensagem: Any) -> None:
        """Sucesso: ``[+]`` verde."""
        self._emit_tagged(VERDE, "+", mensagem)

    def warn(self, mensagem: Any) -> None:
        """Aviso: ``[!]`` amarelo; ignora ``--quiet`` (promessa da flag)."""
        self._emit_tagged(AMARELO, "!", mensagem, sempre=True)

    def error(self, mensagem: Any) -> None:
        """Erro: ``[!]`` vermelho; ignora ``--quiet``."""
        self._emit_tagged(VERMELHO, "!", mensagem, sempre=True)

    def step(self, mensagem: Any) -> None:
        """Etapa em andamento: ``[*]`` na cor de destaque."""
        self._emit_tagged(self.accent.escape, "*", mensagem)

    def info(self, mensagem: Any) -> None:
        self.emit(mensagem)

    def skip(self, mensagem: Any) -> None:
        """Item pulado: ``[-]`` cinza; já-existente é aviso amarelo e não
        fecha a árvore da faixa."""
        vista = self._vista.get()
        normalizado = str(mensagem).casefold()
        existente = (
            "ja existe" in normalizado
            or "já existe" in normalizado
            or "consta no banco local" in normalizado
            or ("já baixada" in normalizado and "id " in normalizado)
            or ("ja baixada" in normalizado and "id " in normalizado)
        )
        repetida = "mesma faixa repetida" in normalizado
        if vista and vista.concluido_emitido:
            return  # aviso tardio nunca sai depois do Concluído
        if vista and (existente or repetida):
            vista.existente = True
        # Existente/repetida é a primeira (e única) linha do bloco:
        # após seção respira um branco, entre faixas nasce colada.
        tipo = "faixa_inicio" if vista and (existente or repetida) else None
        if existente:
            self._emit_tagged(AMARELO, "!", mensagem, sempre=True, tipo=tipo)
        else:
            self._emit_tagged(CINZA, "-", mensagem, tipo=tipo)

    def detail(self, mensagem: Any, indent: int = 4) -> None:
        """Linha secundária recuada, na cor padrão do terminal."""
        mensagem = str(mensagem)
        recuo = " " * indent
        if largura_celulas(mensagem) + indent <= self.width():
            self.emit(f"{self.c(RESET)}{recuo}{mensagem}")
            return
        for linha in quebrar_linhas(mensagem, self.width() - indent):
            self.emit(f"{self.c(RESET)}{recuo}{linha}")

    def debug(self, mensagem: Any) -> None:
        if self.verbose:
            self.emit(f"{self.c(ESMAECIDO)}[debug] {mensagem}{self.c(RESET)}")

    def rule(self, char: str | None = None, cols: int | None = None) -> None:
        """Régua divisória na cor de destaque."""
        ch = char or self.heavy_bar_char()
        n = cols if cols is not None else self.width()
        self.emit(f"{self.accent.escape}{ch * n}{self.c(RESET)}")

    # -- árvore de downloads ---------------------------------------------------
    def progress(self, mensagem: Any) -> None:
        """Largada da faixa: ``[01/15] Baixando: título   métricas``.

        Sai na hora, com flush, à medida que acontece -- no
        paralelo nada segura nem ordena faixas entre si. Abre o
        bloco: até o ``Concluído``, viva/permanente nascem coladas,
        sem branco interno; respiro de seção só antes do primeiro
        Baixando. Baixando tardio (após o Concluído da mesma faixa)
        é suprimido: a ordem dentro da faixa é sempre Baixando ->
        Concluído.
        """
        vista = self._vista.get()
        if vista:
            if vista.concluido_emitido:
                return
            mensagem = str(mensagem).replace("Em Progresso:", "Baixando:", 1)
            vista.bloco_aberto = True
            vista.baixando_emitido = True
            if not vista.titulo:
                cabeca = str(mensagem).partition(_TAIL_MARK)[0]
                vista.titulo = cabeca.partition("Baixando:")[2].strip() or cabeca.strip()
            if not vista.indice:
                vista.indice = self._indice.get()
        self._emit_kind("progress", mensagem, tipo="faixa_inicio")

    def search(self, mensagem: Any) -> None:
        vista = self._vista.get()
        if vista and vista.concluido_emitido:
            return
        if vista and not vista.paralelo:
            mensagem = f"{self.tree_mid()} {mensagem}"
            vista.aberto = True
        elif vista and vista.paralelo:
            return  # no paralelo, "Procurando letras" é suprimido
        self._emit_kind("search", mensagem)

    def done(self, mensagem: Any) -> None:
        """Áudio transferido: anota as métricas (paralelo) ou ramo ao vivo."""
        vista = self._vista.get()
        if vista is None:
            self._emit_kind("done", mensagem)
            return
        if vista.concluido_emitido:
            return
        _cabeca, sep, detalhe = str(mensagem).partition(_TAIL_MARK)
        vista.audio = detalhe.strip() if sep else ""
        if not vista.paralelo:
            self._emit_kind("lyrics", self.tail(f"{self.tree_mid()} Áudio transferido", vista.audio))
            vista.aberto = True

    def lyrics(self, mensagem: Any) -> None:
        vista = self._vista.get()
        if vista is not None and vista.concluido_emitido:
            return
        # Passa por tagged_lines para respeitar a anotação no paralelo.
        for linha in self.tagged_lines("lyrics", mensagem):
            self.emit(linha)

    def _dividir_meta(self, texto: Any) -> list[str]:
        separador = self._glifo(" · ", ", ")
        return [p.strip() for p in str(texto).split(separador) if p.strip()]

    def _quebrar_meta(self, partes: list[str], limite: int) -> list[str]:
        separador = self._glifo(" · ", ", ")
        linhas: list[str] = []
        atual = ""
        for parte in partes:
            candidata = f"{atual}{separador}{parte}" if atual else parte
            if not atual or largura_celulas(candidata) <= limite:
                atual = candidata
                continue
            linhas.append(atual)
            atual = parte
        if atual:
            linhas.append(atual)
        return [p for linha in linhas for p in quebrar_linhas(linha, limite)]

    def _ramos_do_bloco(self, vista: _VistaFaixa) -> list[tuple[str, list[str]]]:
        """(rótulo, métricas): Arquivo, Origem, Letras + ramos anotados."""
        arquivo: list[str] = []
        conexoes: list[str] = []
        for parte in self._dividir_meta(vista.audio):
            (conexoes if _RE_CONEXOES.fullmatch(parte) else arquivo).append(parte)
        letras: list[str] = []
        origem: list[str] = []
        for entrada in vista.letras:
            texto = entrada[len("letras: ") :] if entrada.startswith("letras: ") else entrada
            for parte in self._dividir_meta(texto):
                destino = origem if parte.startswith("via ") else letras
                if parte not in destino:
                    destino.append(parte)
        ramos = [
            ("Arquivo", arquivo),
            ("Origem", [*origem, *conexoes]),
            ("Letras", letras),
        ]
        ramos += [(rotulo, itens) for rotulo, itens in vista.ramos.items()]
        return [(rotulo, itens) for rotulo, itens in ramos if itens]

    def _linhas_do_bloco(self, titulo: Any, vista: _VistaFaixa, concluida: bool = True) -> list[str]:
        if concluida:
            linhas = self._tagged(VERDE, "+", f"Concluído: {titulo}")
        else:
            linhas = self._tagged(AMARELO, "!", f"Não concluída: {titulo}")
        ramos = self._ramos_do_bloco(vista)
        if not ramos:
            return linhas
        indice = self._indice.get()
        marca = f"[{indice}]" if indice else "[+]"
        recuo = " " * (largura_celulas(marca) + 1) + "   "
        rotulado = self.width() >= _LARGURA_ARVORE_ROTULADA
        larg_rotulo = max(len(r) for r, _ in ramos) if rotulado else 0
        for i, (rotulo, itens) in enumerate(ramos):
            ramo = self.tree_last() if i == len(ramos) - 1 else self.tree_mid()
            prefixo = f"{ramo} "
            if rotulado:
                prefixo += f"{rotulo.ljust(larg_rotulo)}  "
            limite = max(self.width() - largura_celulas(recuo) - largura_celulas(prefixo), 12)
            partes = self._quebrar_meta(itens, limite)
            continuacao = " " * largura_celulas(prefixo)
            linhas.append(f"{recuo}{self.faint(prefixo + partes[0])}")
            linhas += [f"{recuo}{self.faint(continuacao + p)}" for p in partes[1:]]
        return linhas

    def _emit_bloco_faixa(self, texto: str, vista: _VistaFaixa, sempre: bool = False) -> None:
        """Emite uma faixa inteira sem misturar workers, colada na anterior."""
        if self.quiet and not sempre:
            return
        with self.print_lock:
            # Sem prefixo em branco: no paralelo, outra faixa pode
            # concluir entre o Baixando e o Concluído desta -- o
            # branco de separação caía dentro do bloco dela (foto
            # do deezer). Respiro só o do painel/seção.
            escrever = self.emit_always if sempre else self.emit
            escrever(texto, _tipo="faixa")

    def _emit_bloco(self, titulo: Any, vista: _VistaFaixa, concluida: bool = True) -> None:
        # Uma escrita só: faixas em paralelo não misturam linhas. Com erro
        # de letra no bloco, sai mesmo em --quiet (erro não some).
        self._emit_bloco_faixa(
            "\n".join(self._linhas_do_bloco(titulo, vista, concluida)),
            vista,
            sempre=vista.erro,
        )

    def finish_track_view(self, title: Any, success: bool) -> None:
        """Fecha a árvore: UM só ``└─`` por faixa, sempre na última linha.

        Sequencial: ramos ao vivo com ``├─`` e este é o ``└─``; sem
        conclusão, só fecha se houver ramo aberto. Paralelo: o bloco
        de fechamento sai numa escrita atômica, à medida que a faixa
        conclui (sem ordenar contra as outras). Faixa já existente
        não fecha árvore. Coerência da mesma faixa: Concluído sem
        Baixando anterior emite o Baixando antes (chamadas fora de
        ordem no paralelo, foto qobuz) e segundo fechamento não sai.
        """
        vista = self._vista.get()
        if not vista or vista.existente or vista.concluido_emitido:
            return
        vai_fechar = bool(
            success
            or (vista.paralelo and (vista.letras or vista.ramos))
            or (not vista.paralelo and vista.aberto)
        )
        if not vai_fechar:
            return
        if not vista.baixando_emitido:
            # Largada sintetizada pelo núcleo, com o respiro de
            # seção do primeiro Baixando; o Baixando tardio do
            # programa é suprimido depois (concluido_emitido).
            self.progress(f"Baixando: {title}")
        vista.titulo = vista.titulo or str(title)
        # Marca antes de imprimir: nada da faixa sai depois do
        # Concluído, nem reentrante nem tardio.
        vista.concluido_emitido = True
        # Fecha o bloco antes da linha final: o Concluído ocupa o
        # slot da viva se houver, e o próximo respiro é entre blocos.
        vista.bloco_aberto = False
        if vista.paralelo:
            if success:
                self._emit_bloco(title, vista)
            elif vista.letras or vista.ramos:
                self._emit_bloco(title, vista, concluida=False)
            return
        if success:
            self._emit_kind("done", self.tail(f"{self.tree_last()} Concluído: {title}", ""))
            vista.aberto = False
        elif vista.aberto:
            self._emit_kind("warn", self.tail(f"{self.tree_last()} Não concluída: {title}", ""))
            vista.aberto = False

    # -- caixas/painéis ---------------------------------------------------------
    def nome_estilo_caixa(self) -> str:
        """Estilo em uso: parâmetro validado; sem Unicode, ASCII."""
        if not self.unicode_ligado:
            return "ascii"
        nome = (self.estilo_caixa or "round").strip().lower()
        return nome if nome in ESTILOS_CAIXA else "round"

    def box_style_name(self) -> str:
        return self.nome_estilo_caixa()

    def largura_caixa(self, cols: int | None = None) -> int:
        """Largura total da caixa: teto compacto, nunca a linha inteira."""
        teto = cols if cols is not None else (self.teto_caixa or BOX_MAX)
        return max(BOX_MIN, min(int(teto), self.width() - 1))

    def box_width(self, cols: int | None = None) -> int:
        return self.largura_caixa(cols)

    def caixa(
        self,
        titulo: Any,
        linhas: Iterable[Any],
        cols: int | None = None,
        cor_borda: str | None = None,
        largura_exata: int | None = None,
        neutro: bool = False,
    ) -> list[str]:
        """Monta a caixa fechada e devolve as linhas prontas.

        Título embutido na borda de cima (negrito + accent), bordas no
        accent, ``BOX_RULE`` vira divisória, preenchimento por células.
        Linha :class:`LinhaLogica` nunca é partida (URL do painel
        LINKS): passa da largura interna como uma linha lógica só e
        o terminal quebra só visualmente.
        ``largura_exata`` fixa a largura total (painéis de home/doctor, até
        110); sem ele vale o teto compacto. ``cor_borda`` troca a cor das
        bordas (doctor usa cinza com título accent). ``neutro=True``
        (home/ajuda) deixa bordas e título na cor padrão do terminal --
        lá só os comandos levam accent.
        """
        tl, tr, bl, br, h, v, ml, mr = ESTILOS_CAIXA[self.nome_estilo_caixa()]
        total = max(BOX_MIN, int(largura_exata)) if largura_exata is not None else self.largura_caixa(cols)
        interno = total - 4
        borda = "" if neutro else (self.c(cor_borda) if cor_borda is not None else self.accent.escape)
        reset = self.c(RESET)
        reset_borda = reset if borda else ""  # neutro: sem ANSI à toa nas bordas
        if titulo:
            titulo_txt = f" {truncar(titulo, max(1, total - 6))} "
            falta = max(0, total - 3 - largura_celulas(titulo_txt))
            estilo_titulo = "" if neutro else f"{self.accent.escape}{self.c(NEGRITO)}"
            topo = (
                f"{borda}{tl}{h}{reset_borda}{estilo_titulo}"
                f"{titulo_txt}{reset_borda}{borda}{h * falta}{tr}{reset_borda}"
            )
        else:
            topo = f"{borda}{tl}{h * (total - 2)}{tr}{reset_borda}"
        saida = [topo]
        for linha in linhas:
            if linha is BOX_RULE:
                saida.append(f"{borda}{ml}{h * (total - 2)}{mr}{reset_borda}")
                continue
            texto = str(linha)
            if isinstance(linha, LinhaLogica) or largura_celulas(texto) <= interno:
                partes = [texto]
            else:
                partes = quebrar_linhas(texto, interno)
            for parte in partes:
                pad = " " * max(0, interno - largura_celulas(parte))
                saida.append(f"{borda}{v}{reset_borda} {parte}{reset}{pad} {borda}{v}{reset_borda}")
        saida.append(f"{borda}{bl}{h * (total - 2)}{br}{reset_borda}")
        return saida

    def box(
        self, title: Any, lines: Iterable[Any], cols: int | None = None, color: str | None = None
    ) -> list[str]:
        return self.caixa(title, lines, cols=cols, cor_borda=color)

    def emit_box(
        self,
        title: Any,
        lines: Iterable[Any],
        cols: int | None = None,
        color: str | None = None,
        always: bool = False,
        lead: bool = True,
    ) -> None:
        """Imprime a caixa numa escrita só, com respiro exato.

        Exatamente UMA linha em branco antes (``lead``; branco já
        impresso não duplica) e UMA depois -- a linha seguinte (ex.:
        a informação da capa logo após o painel do álbum) nunca sai
        agarrada na borda de baixo, e separator/blank/lead do bloco
        seguinte não soma o segundo branco.
        """
        self.emitir_painel(self.box(title, lines, cols=cols, color=color), lead=lead, sempre=always)

    def _linhas_kv(
        self,
        rows: Iterable[tuple[Any, Any]],
        interno: int,
        largura_rotulo: int | None = None,
    ) -> list[str]:
        rows = [(str(rotulo), valor) for rotulo, valor in rows]
        if largura_rotulo is None:
            largura_rotulo = max((largura_celulas(r) for r, _ in rows), default=0)
        largura_rotulo = min(largura_rotulo, max(4, interno // 2))
        espaco_valor = max(12, interno - largura_rotulo - 2)
        linhas: list[Any] = []
        for rotulo, valor in rows:
            # COMMENT/massa rotulada (OUTRAS TAGS do inspect) destrincha:
            # campo na própria linha e cada parte recuada, rótulo em
            # accent -- nunca a massa agarrada com os "\n" colapsados.
            from ultra_core.ui.apresentacao import _destrinchavel

            if _destrinchavel(rotulo, valor):
                linhas.append(f"{self.accent.escape}{rotulo.upper()}{self.c(RESET)}")
                linhas += self.apresentacao().linhas_comentario(
                    valor,
                    largura_linha=interno,
                    prefixo="   ",
                    agrupar=True
                    if rotulo.strip().upper() in ("COMMENT", "COMENTÁRIO", "COMENTARIO")
                    else None,
                )
                continue
            partes = quebrar_linhas(valor, espaco_valor)
            tag = preencher(truncar(rotulo.upper(), largura_rotulo), largura_rotulo)
            linhas.append(f"{self.accent.escape}{tag}{self.c(RESET)}  {partes[0]}")
            linhas.extend(" " * (largura_rotulo + 2) + p for p in partes[1:])
        return linhas

    def header(
        self,
        kind: Any,
        rows: Iterable[tuple[Any, Any]],
        cols: int | None = None,
        fit: bool = False,
        lead: bool = True,
    ) -> None:
        """Cabeçalho de operação: caixa com tipo na borda e pares alinhados."""
        rows = list(rows)
        if fit:
            teto = cols if cols is not None else (self.teto_caixa or BOX_MAX)
            rotulo_max = max((largura_celulas(str(r)) for r, _ in rows), default=0)
            valor_max = max((largura_celulas(str(v)) for _, v in rows), default=0)
            natural = max(rotulo_max + 2 + valor_max + 4, largura_celulas(str(kind)) + 6)
            cols = min(natural, teto)
        interno = self.largura_caixa(cols) - 4
        self.emit_box(str(kind), self._linhas_kv(rows, interno), cols=cols, lead=lead)

    def painel(self, titulo: Any, cols: int | None = None) -> Painel:
        return Painel(titulo, cols=cols, terminal=self)

    def apresentacao(self, largura: int | None = None) -> Any:
        """A apresentação unificada ligada a este terminal (ver
        :mod:`ultra_core.ui.apresentacao`): painel com conteúdo, pares
        ``rótulo: valor``, legenda, bloco por item e resumo explicado,
        no mesmo desenho para todos os modos dos dois programas."""
        from ultra_core.ui.apresentacao import Apresentacao

        return Apresentacao(self, largura=largura)

    def _tons_resumo(self) -> dict[str, tuple[str, str, str]]:
        return {
            "ok": ("✔", "+", VERDE),
            "warn": ("↷", "-", AMARELO),
            "err": ("✖", "!", VERMELHO),
            "info": ("•", "*", self.accent.escape),
        }

    # Tom histórico das linhas (rows) -> tom do valor no desenho novo.
    # "info" não colore o valor: só status semântico leva cor.
    _TOM_LINHA_RESUMO: ClassVar[dict[str, str]] = {
        "ok": "verde",
        "warn": "amarelo",
        "err": "vermelho",
        "info": "",
    }

    def summary(
        self,
        title: Any,
        rows: Iterable[tuple[Any, Any, str]] = (),
        notes: Iterable[Any] = (),
        cols: int | None = None,
        subtitle: str = "",
        elapsed: float | None = None,
        lead: bool = True,
        *,
        itens: Iterable[Any] = (),
        rotulo_itens: str = "Itens",
        unidade_itens: str = "faixas",
        max_itens: int | None = 5,
        qualidade: str = "",
        rotulo_qualidade: str = "Qualidade entregue",
        diagnostico: str = "",
        rotulo_diagnostico: str = "Diagnóstico",
    ) -> None:
        """Resumo fechado no desenho único (painel de até 72 colunas).

        ``rows`` são ``(rótulo, valor, tom)`` com tom ``ok``/``warn``/
        ``err``/``info``: viram pares ``rótulo: valor`` alinhados, com o
        rótulo em accent e o valor na cor padrão (verde/amarelo/
        vermelho só no valor semântico). ``notes`` em texto livre
        continuam aceitas por compatibilidade -- agora na cor padrão,
        com rótulo curto em accent, sem o cinza inteiro de antes -- mas
        o conteúdo rico vai nas seções estruturadas ``itens``/
        ``qualidade``/``diagnostico`` (ver
        :meth:`Apresentacao.resumo_download`). Nota em tupla de 3
        ``(rótulo, valor, tom)`` continua virando linha de par.
        ``cols`` só encolhe o teto de 72.
        """
        notas = list(notes)
        todas = list(rows) + [tuple(n) for n in notas if isinstance(n, (tuple, list)) and len(n) == 3]
        if elapsed is not None:
            todas.append(self.elapsed_row(elapsed))
        pares = [
            (
                str(rotulo),
                valor,
                "",
                self._TOM_LINHA_RESUMO.get(
                    str(tom),
                    str(tom) if str(tom) in ("verde", "amarelo", "vermelho", "cinza", "accent") else "",
                ),
            )
            for rotulo, valor, tom in todas
        ]
        linhas = self.apresentacao(cols).resumo_download(
            str(title),
            subtitulo=str(subtitle or ""),
            pares=pares,
            itens=itens,
            rotulo_itens=rotulo_itens,
            unidade_itens=unidade_itens,
            max_itens=max_itens,
            qualidade=qualidade,
            rotulo_qualidade=rotulo_qualidade,
            diagnostico=diagnostico,
            rotulo_diagnostico=rotulo_diagnostico,
            notas=[n for n in notas if n and isinstance(n, str)],
        )
        if linhas:
            self.emitir_painel(linhas, lead=lead)

    def summary_downloads(
        self,
        kind: Any,
        name: Any,
        success: int,
        total: int,
        skipped: int = 0,
        failed: int = 0,
        notes: Iterable[Any] = (),
        existing: int = 0,
        elapsed: float | None = None,
        total_bytes: float | None = None,
        *,
        itens: Iterable[Any] = (),
        rotulo_itens: str = "Itens",
        unidade_itens: str = "faixas",
        max_itens: int | None = 5,
        qualidade: str = "",
        rotulo_qualidade: str = "Qualidade entregue",
        diagnostico: str = "",
        rotulo_diagnostico: str = "Diagnóstico",
        pares: Iterable[Any] = (),
        cols: int | None = None,
        lead: bool = True,
    ) -> None:
        """Resumo consolidado de download (``RESUMO DO ÁLBUM`` etc.).

        Os contadores viram pares ``rótulo: valor`` (``Baixadas`` verde,
        ``Já existentes``/``Puladas / indisponíveis`` amarelo,
        ``Falhas`` vermelho, tamanho/velocidade/tempo na cor padrão,
        decimais com vírgula) e o conteúdo rico entra estruturado:
        ``itens`` (todos, com status -- baixadas resumidas nos
        primeiros ``max_itens``, falhas/puladas sempre todas),
        ``qualidade`` e ``diagnostico`` em frase única, ``pares``
        extras depois dos contadores. ``notes`` em texto livre é
        compatibilidade (cor padrão, sem cinza); prefira as seções.
        Assinatura completa e desenho em
        :meth:`Apresentacao.resumo_download`.
        """
        tom_ok = "ok" if success else ("err" if failed else "info")
        rows: list[tuple[Any, Any, str]] = [("Baixadas", f"{success}/{total}", tom_ok)]
        if existing:
            rows.append(("Já existentes", str(existing), "warn"))
        if skipped:
            rows.append(("Puladas / indisponíveis", str(skipped), "warn"))
        if failed:
            rows.append(("Falhas", str(failed), "err"))
        if total_bytes:
            rows.append(("Tamanho baixado", self.format_bytes(total_bytes), "info"))
            if elapsed:
                rows.append(("Velocidade média", self.format_speed(total_bytes, elapsed), "info"))
        # Pares extras do programa entram depois dos contadores, no
        # mesmo alinhamento (tupla de 3 aqui é (rótulo, valor, tom)).
        notas = list(notes)
        for par in pares:
            if hasattr(par, "rotulo") and hasattr(par, "valor"):
                rows.append((par.rotulo, par.valor, getattr(par, "tom", "") or "info"))
            elif isinstance(par, (tuple, list)) and len(par) == 3:
                rows.append((par[0], par[1], par[2]))
            elif isinstance(par, (tuple, list)) and len(par) >= 2:
                rows.append((par[0], par[1], "info"))
            else:
                notas.append(par)
        self.summary(
            f"RESUMO {kind}",
            rows,
            notes=notas,
            cols=cols,
            subtitle=name,
            elapsed=elapsed,
            lead=lead,
            itens=itens,
            rotulo_itens=rotulo_itens,
            unidade_itens=unidade_itens,
            max_itens=max_itens,
            qualidade=qualidade,
            rotulo_qualidade=rotulo_qualidade,
            diagnostico=diagnostico,
            rotulo_diagnostico=rotulo_diagnostico,
        )

    # -- formatação de números ---------------------------------------------------
    def stats_text(
        self,
        size_bytes: float | None,
        seconds: float | None,
        transferred: float | None = None,
    ) -> str:
        """``57,4 MB · 3,7 s · 15,5 MB/s``; velocidade só com dados reais.

        Decimais com vírgula, como no resto do desenho (pt-BR).
        """
        partes: list[str] = []
        if size_bytes and size_bytes > 0:
            mb = size_bytes / (1024 * 1024)
            partes.append(
                f"{mb / 1024:.2f} GB".replace(".", ",") if mb >= 1024 else f"{mb:.1f} MB".replace(".", ",")
            )
        if seconds is not None and seconds >= 0:
            partes.append(f"{seconds:.1f} s".replace(".", ","))
        if transferred and seconds and transferred >= _VELOCIDADE_MIN_BYTES and seconds >= _VELOCIDADE_MIN_S:
            partes.append(f"{transferred / (1024 * 1024) / seconds:.1f} MB/s".replace(".", ","))
        return self.join_meta(*partes)

    @staticmethod
    def format_elapsed(seconds: Any) -> str:
        secs = max(0.0, float(seconds))
        if secs < 59.95:
            return f"{secs:.1f} s".replace(".", ",")
        total = round(secs)
        horas, resto = divmod(total, 3600)
        minutos, seg = divmod(resto, 60)
        if horas:
            return f"{horas} h {minutos:02d} min"
        return f"{minutos} min {seg:02d} s"

    @staticmethod
    def format_bytes(size: Any) -> str:
        valor = max(0.0, float(size))
        for unidade in ("B", "KB", "MB", "GB", "TB"):
            if valor < 1000 or unidade == "TB":
                if unidade == "B":
                    return f"{int(valor)} B"
                if valor >= 100:
                    return f"{valor:.0f} {unidade}"
                return f"{valor:.1f} {unidade}".replace(".", ",")
            valor /= 1000
        return f"{valor:.0f} TB"

    def format_speed(self, size: Any, seconds: Any) -> str:
        try:
            if float(seconds) <= 0:
                return ""
            return f"{self.format_bytes(float(size) / float(seconds))}/s"
        except (TypeError, ValueError, ZeroDivisionError):
            return ""

    @staticmethod
    def format_clock(seconds: Any) -> str:
        try:
            total = round(float(seconds))
        except (TypeError, ValueError):
            return ""
        if total <= 0:
            return ""
        horas, resto = divmod(total, 3600)
        minutos, seg = divmod(resto, 60)
        if horas:
            return f"{horas:02d}:{minutos:02d}:{seg:02d}"
        return f"{minutos:02d}:{seg:02d}"

    def elapsed_row(self, seconds: Any) -> tuple[str, str, str]:
        return ("Tempo total", self.format_elapsed(seconds), "info")

    def bar_gauge(self, value: float, peak: float | None, max_blocks: int | None = None) -> str:
        if max_blocks is None:
            max_blocks = max(6, min(24, self.width() - 56))
        peak = peak or 1
        comprimento = max(1, round(value * max_blocks / peak)) if value else 0
        return f"{self.accent.escape}{self.block_char() * comprimento}{self.c(RESET)}"

    # -- texto corrido / relatórios ----------------------------------------------
    def wrapped(self, texto: Any, indent: int = 0, cols: int | None = None) -> None:
        n = (cols if cols is not None else self.width()) - indent
        recuo = " " * indent
        for linha in quebrar_linhas(texto, n):
            self.emit(f"{self.c(RESET)}{recuo}{linha}")

    def emit_wrapped(self, linha: Any, cols: int | None = None) -> None:
        for trecho in str(linha).split("\n"):
            for parte in quebrar_linha_ansi(trecho, cols or self.report_width()):
                self.emit(parte)

    def wrap_indented(self, texto: Any, indent: int, cols: int | None = None) -> list[str]:
        cols = cols or self.report_width()
        prefixo = " " * indent
        return quebrar_com_prefixo(texto, cols - 1, prefixo, prefixo) or [prefixo]

    def labeled_lines(self, rotulo: str, texto: Any, cols: int) -> list[str]:
        return quebrar_com_prefixo(texto, cols - 1, f"   {preencher(rotulo, 6)} ", " " * 10) or [
            f"   {rotulo}"
        ]

    def resumo_linhas(
        self,
        rotulo: str,
        valor: Any,
        explicacao: str = "",
        *,
        larg_rotulo: int = 26,
        cols: int | None = None,
    ) -> list[str]:
        """``• Rótulo : valor  explicação`` (explicação desce em tela estreita)."""
        cols = int(cols or self.report_width())
        valor = str(valor)
        if cols >= NARROW:
            linha = f" • {preencher(rotulo, larg_rotulo)}: {valor}"
            if explicacao:
                linha += f"  {explicacao}"
            return quebrar_linha_ansi(linha, cols)
        saida = quebrar_linha_ansi(f" • {rotulo}: {valor}", cols)
        if explicacao:
            saida += quebrar_linha_ansi(f"   {explicacao}", cols)
        return saida

    # -- logging -------------------------------------------------------------------
    def install_logging(self, level: int | None = None) -> logging.Handler:
        """Roteia o ``logging`` da raiz por este terminal (lock + quiet)."""
        explicito = level is not None
        if level is None:
            level = logging.WARNING if self.quiet else logging.DEBUG if self.verbose else logging.INFO
        raiz = logging.getLogger()
        for handler in list(raiz.handlers):
            raiz.removeHandler(handler)
        handler = _HandlerTerminal(self, bypass_quiet=explicito)
        handler.setFormatter(logging.Formatter("%(message)s"))
        raiz.addHandler(handler)
        raiz.setLevel(level)
        for ruidoso in ("httpx", "httpcore", "urllib3", "asyncio", "PIL"):
            logging.getLogger(ruidoso).setLevel(max(level, logging.WARNING))
        return handler


class _HandlerTerminal(logging.Handler):
    """Handler que escreve pelo terminal (avisos/erros escapam do quiet)."""

    def __init__(self, terminal: TerminalUI, bypass_quiet: bool = False) -> None:
        super().__init__()
        self._terminal = terminal
        self.bypass_quiet = bypass_quiet

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
        except Exception:
            self.handleError(record)
            return
        terminal = self._terminal
        if record.levelno >= logging.ERROR:
            cor = terminal.c(VERMELHO)
        elif record.levelno >= logging.WARNING:
            cor = terminal.c(AMARELO)
        else:
            cor = ""
        if cor and "\x1b[" not in msg:
            reset = terminal.c(RESET)
            msg = "\n".join(f"{cor}{x}{reset}" if x else x for x in msg.split("\n"))
        if record.levelno >= logging.WARNING or self.bypass_quiet:
            terminal.emit_always(msg)
        else:
            terminal.emit(msg)


# Nome histórico do qobuz.
TqdmLoggingHandler = _HandlerTerminal


class Painel:
    """Caixa de relatório: pares rótulo/valor e mensagens, um desenho só.

    Monte encadeando (``kv``/``ok``/``warn``/``error``/``info``/``text``/
    ``detail``/``rule``) e imprima de uma vez com :meth:`emit`. Sem
    ``terminal=``, usa a instância padrão do módulo (fachada).
    """

    def __init__(self, titulo: Any, cols: int | None = None, terminal: TerminalUI | None = None) -> None:
        self.titulo = str(titulo)
        self.title = self.titulo
        self.cols = PAINEL_COLS if cols is None else cols
        self._terminal = terminal
        self._items: list[tuple[Any, ...]] = []

    @property
    def terminal(self) -> TerminalUI:
        return self._terminal if self._terminal is not None else padrao

    def kv(self, rotulo: Any, valor: Any) -> Painel:
        # Valor original preservado: lista de valores do COMMENT
        # (ler_tags) precisa chegar ao parser sem virar texto com
        # colchetes/aspas; a formatação genérica converte depois.
        self._items.append(("kv", str(rotulo), valor))
        return self

    def _msg(self, tom: str, texto: Any) -> Painel:
        self._items.append(("msg", tom, str(texto)))
        return self

    def ok(self, texto: Any) -> Painel:
        return self._msg("ok", texto)

    def warn(self, texto: Any) -> Painel:
        return self._msg("warn", texto)

    def error(self, texto: Any) -> Painel:
        return self._msg("err", texto)

    def info(self, texto: Any) -> Painel:
        return self._msg("info", texto)

    def text(self, texto: Any, indent: int = 0) -> Painel:
        self._items.append(("text", int(indent), str(texto)))
        return self

    def detail(self, texto: Any, indent: int = 0) -> Painel:
        self._items.append(("detail", int(indent), str(texto)))
        return self

    def rule(self) -> Painel:
        self._items.append(("rule",))
        return self

    def __bool__(self) -> bool:
        return bool(self._items)

    def lines(self) -> list[Any]:
        """Linhas internas da caixa (sem a moldura)."""
        terminal = self.terminal
        interno = terminal.largura_caixa(self.cols) - 4
        reset = terminal.c(RESET)
        largura_rotulo = max((largura_celulas(i[1]) for i in self._items if i[0] == "kv"), default=0)
        saida: list[Any] = []
        for item in self._items:
            tipo = item[0]
            if tipo == "kv":
                saida.extend(terminal._linhas_kv([(item[1], item[2])], interno, largura_rotulo))
            elif tipo == "msg":
                bonito, ascii_, cor = terminal._tons_resumo().get(item[1], terminal._tons_resumo()["info"])
                marca = f"{terminal.c(cor)}{terminal._glifo(bonito, ascii_)}{reset}"
                partes = quebrar_linhas(item[2], interno - 2)
                saida.append(f"{marca} {partes[0]}")
                saida.extend("  " + p for p in partes[1:])
            elif tipo == "text":
                recuo = " " * item[1]
                saida.extend(recuo + p for p in quebrar_linhas(item[2], interno - item[1]))
            elif tipo == "detail":
                # Nada de cinza inteiro: rótulo curto antes de ":" em
                # accent e o resto na cor padrão (a regra do desenho
                # único); em "Comando: ..." o comando também leva
                # accent, como o comando sugerido da Apresentacao.
                from ultra_core.ui.apresentacao import colorir_rotulo, parece_rotulo

                recuo = " " * item[1]
                partes = quebrar_linhas(item[2], interno - item[1])
                cabeca, sep, _cauda = item[2].partition(":")
                eh_comando = (
                    bool(sep) and parece_rotulo(cabeca) and (cabeca.strip().lower().startswith("comando"))
                )
                for i, parte in enumerate(partes):
                    if i == 0 and eh_comando:
                        rotulo, _, resto = parte.partition(":")
                        linha = (
                            f"{terminal.accent.escape}{rotulo}:{reset}{terminal.accent.escape}{resto}{reset}"
                        )
                    elif i == 0:
                        linha = colorir_rotulo(parte, terminal)
                    elif eh_comando:
                        linha = f"{terminal.accent.escape}{parte}{reset}"
                    else:
                        linha = parte
                    saida.append(recuo + linha)
            else:
                saida.append(BOX_RULE)
        return saida

    def render(self) -> list[str]:
        """A caixa inteira como linhas (sem escrever)."""
        return self.terminal.box(self.titulo, self.lines(), cols=self.cols)

    def emit(self, lead: bool = True) -> None:
        if self._items:
            self.terminal.emit_box(self.titulo, self.lines(), cols=self.cols, lead=lead)


# ---------------------------------------------------------------------------
# Fachada de módulo: instância padrão + funções soltas (adoção trocar-import)
# ---------------------------------------------------------------------------
padrao = TerminalUI()
print_lock = padrao.print_lock


def configure(**kwargs: Any) -> None:
    """Configura a instância padrão (ver :meth:`TerminalUI.configure`)."""
    padrao.configure(**kwargs)


@contextlib.contextmanager
def estado_temporario(**campos: Any) -> Iterator[TerminalUI]:
    """Muda campos da instância padrão no bloco e restaura ao sair.

    Aceita ``quiet``/``verbose``/``cor``/``unicode``/``largura``/
    ``estilo_caixa``/``teto_caixa``/``accent``/``saida``.
    """
    antes = {
        "quiet": padrao.quiet,
        "verbose": padrao.verbose,
        "_cor_forcada": padrao._cor_forcada,
        "_unicode_forcado": padrao._unicode_forcado,
        "_largura": padrao._largura,
        "estilo_caixa": padrao.estilo_caixa,
        "teto_caixa": padrao.teto_caixa,
        "_accent_base": padrao._accent_base,
        "_saida": padrao._saida,
        "ui_mode": padrao.ui_mode,
        "layout_interativo": padrao.layout_interativo,
    }
    mapa = {
        "quiet": "quiet",
        "verbose": "verbose",
        "cor": "_cor_forcada",
        "color_enabled": "_cor_forcada",
        "unicode": "_unicode_forcado",
        "unicode_enabled": "_unicode_forcado",
        "largura": "_largura",
        "estilo_caixa": "estilo_caixa",
        "teto_caixa": "teto_caixa",
        "accent": "_accent_base",
        "saida": "_saida",
        "ui_mode": "ui_mode",
        "layout_interativo": "layout_interativo",
    }
    for nome in campos:
        if nome not in mapa:
            raise AttributeError(f"estado_temporario não conhece '{nome}'")
    try:
        for nome, valor in campos.items():
            if nome == "accent" and not isinstance(valor, Accent):
                valor = Accent.de_texto(valor)
            setattr(padrao, mapa[nome], valor)
        yield padrao
    finally:
        for nome, valor in antes.items():
            setattr(padrao, nome, valor)


def redefinir_estado() -> None:
    """Volta a instância padrão ao estado inicial (cor/unicode redetectam)."""
    global padrao, print_lock
    padrao = TerminalUI()
    print_lock = padrao.print_lock


# Funções soltas delegando para a instância padrão. Escrita à mão (não
# gerada) para o mypy/vulture enxergarem a API e os nomes serem estáveis.
def raw_width(fallback: tuple[int, int] = FALLBACK) -> int:
    return padrao.raw_width(fallback)


def raw_height(fallback: tuple[int, int] = FALLBACK) -> int:
    return padrao.raw_height(fallback)


def width(max_width: int = MAX_WIDTH, min_width: int = MIN_WIDTH) -> int:
    return padrao.width(max_width, min_width)


def report_width() -> int:
    return padrao.report_width()


def layout() -> str:
    return padrao.layout()


def is_narrow() -> bool:
    return padrao.is_narrow()


def compact_mode(columns: int | None = None) -> bool:
    return padrao.compact_mode(columns)


def progress_ncols() -> int:
    return padrao.progress_ncols()


def color_enabled() -> bool:
    return padrao.color_enabled()


def unicode_enabled() -> bool:
    return padrao.unicode_enabled()


def c(codigo: str) -> str:
    return padrao.c(codigo)


def heavy_bar_char() -> str:
    return padrao.heavy_bar_char()


def light_bar_char() -> str:
    return padrao.light_bar_char()


def block_char() -> str:
    return padrao.block_char()


def tree_last() -> str:
    return padrao.tree_last()


def tree_mid() -> str:
    return padrao.tree_mid()


def emit(texto: Any = "", end: str = "\n") -> None:
    padrao.emit(texto, end=end)


def emit_always(texto: Any = "", end: str = "\n") -> None:
    padrao.emit_always(texto, end=end)


def emit_json(dados: Any) -> None:
    padrao.emit_json(dados)


def emit_wrapped(linha: Any, cols: int | None = None) -> None:
    padrao.emit_wrapped(linha, cols)


def separator() -> None:
    padrao.separator()


def blank() -> None:
    padrao.blank()


def step_inline(mensagem: Any) -> None:
    padrao.step_inline(mensagem)


def format_index(
    track: Any,
    total: Any = None,
    disc: Any = None,
    disc_total: Any = 1,
    playlist: bool = False,
) -> str:
    return TerminalUI.format_index(track, total, disc, disc_total, playlist)


def index_from_meta(
    track_meta: dict[str, Any] | None,
    album_meta: dict[str, Any] | None = None,
    display_index: Any = None,
) -> str:
    return padrao.index_from_meta(track_meta, album_meta, display_index)


def set_track_index(valor: str | None) -> contextvars.Token[str]:
    return padrao.set_track_index(valor)


def reset_track_index(token: contextvars.Token[str]) -> None:
    padrao.reset_track_index(token)


def begin_track_view(parallel: bool = False, titulo: Any = None) -> contextvars.Token[_VistaFaixa | None]:
    return padrao.begin_track_view(parallel, titulo=titulo)


def end_track_view(token: contextvars.Token[_VistaFaixa | None]) -> None:
    padrao.end_track_view(token)


def finish_track_view(title: Any, success: bool) -> None:
    padrao.finish_track_view(title, success)


def anotar_ramo(rotulo: str, *itens: Any) -> None:
    padrao.anotar_ramo(rotulo, *itens)


def tagged_lines(kind: str, message: Any) -> list[str]:
    return padrao.tagged_lines(kind, message)


def ok(mensagem: Any) -> None:
    padrao.ok(mensagem)


def warn(mensagem: Any) -> None:
    padrao.warn(mensagem)


def error(mensagem: Any) -> None:
    padrao.error(mensagem)


def step(mensagem: Any) -> None:
    padrao.step(mensagem)


def info(mensagem: Any) -> None:
    padrao.info(mensagem)


def skip(mensagem: Any) -> None:
    padrao.skip(mensagem)


def detail(mensagem: Any, indent: int = 4) -> None:
    padrao.detail(mensagem, indent=indent)


def debug(mensagem: Any) -> None:
    padrao.debug(mensagem)


def rule(char: str | None = None, cols: int | None = None) -> None:
    padrao.rule(char, cols)


def progress(mensagem: Any) -> None:
    padrao.progress(mensagem)


def search(mensagem: Any) -> None:
    padrao.search(mensagem)


def done(mensagem: Any) -> None:
    padrao.done(mensagem)


def lyrics(mensagem: Any) -> None:
    padrao.lyrics(mensagem)


def faint(texto: Any) -> str:
    return padrao.faint(texto)


def dim(texto: Any) -> str:
    return padrao.dim(texto)


def tail(mensagem: str, texto: Any) -> str:
    return padrao.tail(mensagem, texto)


def join_meta(*partes: Any) -> str:
    return padrao.join_meta(*partes)


def box_style_name() -> str:
    return padrao.box_style_name()


def box_width(cols: int | None = None) -> int:
    return padrao.box_width(cols)


def box(title: Any, lines: Iterable[Any], cols: int | None = None, color: str | None = None) -> list[str]:
    return padrao.box(title, lines, cols=cols, color=color)


def emit_box(
    title: Any,
    lines: Iterable[Any],
    cols: int | None = None,
    color: str | None = None,
    always: bool = False,
    lead: bool = True,
) -> None:
    padrao.emit_box(title, lines, cols=cols, color=color, always=always, lead=lead)


def header(
    kind: Any,
    rows: Iterable[tuple[Any, Any]],
    cols: int | None = None,
    fit: bool = False,
    lead: bool = True,
) -> None:
    padrao.header(kind, rows, cols=cols, fit=fit, lead=lead)


def summary(
    title: Any,
    rows: Iterable[tuple[Any, Any, str]] = (),
    notes: Iterable[Any] = (),
    cols: int | None = None,
    subtitle: str = "",
    elapsed: float | None = None,
    lead: bool = True,
    **estruturado: Any,
) -> None:
    """Ver :meth:`TerminalUI.summary` (``itens``/``qualidade``/...)."""
    padrao.summary(
        title,
        rows,
        notes=notes,
        cols=cols,
        subtitle=subtitle,
        elapsed=elapsed,
        lead=lead,
        **estruturado,
    )


def summary_downloads(
    kind: Any,
    name: Any,
    success: int,
    total: int,
    skipped: int = 0,
    failed: int = 0,
    notes: Iterable[Any] = (),
    existing: int = 0,
    elapsed: float | None = None,
    total_bytes: float | None = None,
    **estruturado: Any,
) -> None:
    """Ver :meth:`TerminalUI.summary_downloads` (``itens``/``qualidade``/...)."""
    padrao.summary_downloads(
        kind,
        name,
        success,
        total,
        skipped=skipped,
        failed=failed,
        notes=notes,
        existing=existing,
        elapsed=elapsed,
        total_bytes=total_bytes,
        **estruturado,
    )


def stats_text(size_bytes: float | None, seconds: float | None, transferred: float | None = None) -> str:
    return padrao.stats_text(size_bytes, seconds, transferred)


def format_elapsed(seconds: Any) -> str:
    return TerminalUI.format_elapsed(seconds)


def format_bytes(size: Any) -> str:
    return TerminalUI.format_bytes(size)


def format_speed(size: Any, seconds: Any) -> str:
    return padrao.format_speed(size, seconds)


def format_clock(seconds: Any) -> str:
    return TerminalUI.format_clock(seconds)


def elapsed_row(seconds: Any) -> tuple[str, str, str]:
    return padrao.elapsed_row(seconds)


def bar_gauge(value: float, peak: float | None, max_blocks: int | None = None) -> str:
    return padrao.bar_gauge(value, peak, max_blocks)


def wrapped(texto: Any, indent: int = 0, cols: int | None = None) -> None:
    padrao.wrapped(texto, indent=indent, cols=cols)


def wrap_indented(texto: Any, indent: int, cols: int | None = None) -> list[str]:
    return padrao.wrap_indented(texto, indent, cols)


def labeled_lines(rotulo: str, texto: Any, cols: int) -> list[str]:
    return padrao.labeled_lines(rotulo, texto, cols)


def resumo_linhas(
    rotulo: str,
    valor: Any,
    explicacao: str = "",
    *,
    larg_rotulo: int = 26,
    cols: int | None = None,
) -> list[str]:
    return padrao.resumo_linhas(rotulo, valor, explicacao, larg_rotulo=larg_rotulo, cols=cols)


def install_logging(level: int | None = None) -> logging.Handler:
    return padrao.install_logging(level)


def apresentacao(largura: int | None = None) -> Any:
    """Apresentação unificada da instância padrão (ver TerminalUI.apresentacao)."""
    return padrao.apresentacao(largura=largura)


def emitir_blocos(*blocos: Any, sempre: bool = False) -> None:
    """Blocos com o respiro do renderer (ver TerminalUI.emitir_blocos)."""
    padrao.emitir_blocos(*blocos, sempre=sempre)


def limpar_linha_viva() -> None:
    padrao.limpar_linha_viva()


def renderer() -> Any:
    """Renderer único da instância padrão (ver TerminalUI.renderer)."""
    return padrao.renderer()


def definir_atalho(ligado: bool) -> None:
    padrao.definir_atalho(ligado)


def emitir_resultado_atalho(texto: Any = "", end: str = "\n") -> None:
    padrao.emitir_resultado_atalho(texto, end=end)


def encerrar_saida_atalho() -> None:
    padrao.encerrar_saida_atalho()


def garantir_logging_atalho() -> None:
    padrao.garantir_logging_atalho()


def run_in_executor(loop: Any, executor: Any, fn: Callable[..., Any], *args: Any) -> Any:
    """``run_in_executor`` preservando o contexto (índice/vista da faixa)."""
    ctx = contextvars.copy_context()
    return loop.run_in_executor(executor, ctx.run, fn, *args)
