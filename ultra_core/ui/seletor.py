"""Base testável do seletor interativo (TUI) e do prompt de busca.

O que está aqui é a parte PURA do seletor do qobuz-dl-ultra -- modelo,
ordenação, layout (tabela/cartão/compacto), linha compacta, painel de
detalhes, tons do accent e o tema em dict -- sem prompt_toolkit: o núcleo
não ganha a dependência, e quem chama monta ``Style.from_dict(tema)`` e
roda a tela em si (key bindings/navegação continuam no programa nesta
fatia; ver o relatório da Fase 4). Os itens entram como dicts ``meta``
que o programa monta a partir da própria API (``title``/``artist``/
``year``/``quality``/``type``/``count``...), então o núcleo não conhece
formato de resposta de serviço nenhum.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from ultra_core.ui.cor import Accent
from ultra_core.ui.terminal import LAYOUTS_INTERATIVOS, TerminalUI
from ultra_core.ui.texto import alinhar, largura_celulas

LAYOUTS = LAYOUTS_INTERATIVOS
CATEGORIAS = ("album", "track", "playlist", "artist")
# No "auto", compacto só sozinho até esta largura; 0 = nunca sozinho
# (padrão histórico do qobuz: sem tabela, cartão; compacto só por config).
LARGURA_MAXIMA_COMPACTO_AUTO = 0
LINHAS_DETALHE = 3

_MIN_FLEX = {"album": 34, "track": 42, "playlist": 28, "artist": 20}
_FIXED_W = {
    "album": 12 + 4 + 6 + 12 + 5 * 3,
    "track": 12 + 6 + 9 + 5 * 3,
    "playlist": 6 + 10 + 3 * 3,
    "artist": 15 + 1 * 3,
}
_RE_QUALIDADE = re.compile(r"(\d+)\s*b(?:it)?\s*/\s*(\d+(?:[.,]\d+)?)\s*kHz", re.I)


def tema_seletor(accent: Accent | str | None = None) -> dict[str, str]:
    """Tema do seletor como dict p/ ``prompt_toolkit.styles.Style.from_dict``.

    Tipos e qualidade em tons do accent (qualidade: 4 degraus, escuro ->
    claro), como na TUI do qobuz -- nada de dourado fixo.
    """
    cor = accent if isinstance(accent, Accent) else Accent.de_texto(accent)
    qualidade = cor.tons_qualidade()
    return {
        "title": f"fg:{cor.hex} bold",
        "pointer": "ansiyellow bold",
        "checkbox": f"fg:{cor.hex}",
        "hovered": f"bg:{cor.hex_escuro} fg:#ffffff bold",
        "meta": "",
        "highlight": f"fg:{cor.hex} bold",
        "footer": "ansiyellow",
        "table_header": "bold",
        "item_title": f"fg:{cor.hex} bold",
        "type_album": f"fg:{cor.hex}",
        "type_ep": f"fg:{cor.tom_hex(0.2)}",
        "type_single": f"fg:{cor.tom_hex(-0.2)}",
        "type_track": f"fg:{cor.tom_hex(0.3)}",
        "type_comp": f"fg:{cor.tom_hex(-0.3)}",
        "type_other": f"fg:{cor.tom_hex(0.3)}",
        "quality_0": f"fg:{qualidade[0]}",
        "quality_1": f"fg:{qualidade[1]}",
        "quality_2": f"fg:{qualidade[2]} bold",
        "quality_3": f"fg:{qualidade[3]} bold",
    }


def tema_prompt(accent: Accent | str | None = None) -> dict[str, str]:
    """Tema do prompt de busca (cursor no accent)."""
    cor = accent if isinstance(accent, Accent) else Accent.de_texto(accent)
    return {
        "prompt_text": "fg:#ffffff bold",
        "prompt_hint": "fg:#888888",
        "prompt_cursor": f"fg:{cor.hex} bold",
    }


def duracao_curta(valor: Any) -> str:
    """``"00:03:20"`` -> ``"03:20"``; fora do padrão volta igual."""
    partes = str(valor or "").split(":")
    if len(partes) == 3 and all(p.isdigit() for p in partes):
        horas, minutos, seg = (int(p) for p in partes)
        return f"{minutos:02d}:{seg:02d}" if horas == 0 else f"{horas}:{minutos:02d}:{seg:02d}"
    return str(valor or "")


def qualidade_curta(valor: Any) -> str:
    """``"24b/44.1kHz"`` -> ``"24/44"``; fora do padrão volta igual."""
    casamento = _RE_QUALIDADE.search(str(valor or ""))
    if not casamento:
        return str(valor or "")
    taxa = int(float(casamento.group(2).replace(",", ".")))
    return f"{casamento.group(1)}/{taxa}"


def degrau_qualidade(valor: Any) -> int:
    """Degrau de cor da qualidade (0 menor .. 3 maior), p/ ``quality_N``."""
    casamento = _RE_QUALIDADE.search(str(valor or ""))
    if not casamento or int(casamento.group(1)) < 24:
        return 0
    taxa = float(casamento.group(2).replace(",", "."))
    if taxa <= 48:
        return 1
    return 2 if taxa <= 96 else 3


# Apelidos históricos do qobuz.
_short_duration = duracao_curta
_short_quality = qualidade_curta
_quality_tier = degrau_qualidade
_align_text = alinhar


def layout_tabela(
    columns: int, is_multi: bool, item_category: str, album_role: bool = False
) -> tuple[bool, list[int], list[str], dict[str, str]]:
    """Cabe tabela nesta largura/categoria? Devolve larguras/cabeçalhos/bordas.

    A tabela só aparece quando a coluna de texto livre fica com pelo menos
    o mínimo da categoria; senão o seletor cai no cartão.
    """
    if item_category not in _MIN_FLEX:
        return False, [], [], {}
    prefix_len = 5 if is_multi else 3
    safe_columns = columns - prefix_len - 4
    flex = safe_columns - _FIXED_W[item_category]
    if flex < _MIN_FLEX[item_category]:
        return False, [], [], {}
    if item_category == "album":
        w_tit = int(flex * 0.55)
        widths = [w_tit, flex - w_tit, 12, 4, 6, 12]
        headers = [
            "ÁLBUM",
            "ARTISTA",
            "FUNÇÃO" if album_role else "TIPO",
            "ANO",
            "FAIXAS",
            "QUALIDADE",
        ]
    elif item_category == "track":
        w_tit = int(flex * 0.40)
        w_art = int(flex * 0.30)
        widths = [w_tit, w_art, flex - w_tit - w_art, 12, 6, 9]
        headers = ["FAIXA", "ARTISTA", "ÁLBUM", "FUNÇÃO", "ANO", "QUALIDADE"]
    elif item_category == "playlist":
        w_nom = int(flex * 0.60)
        widths = [w_nom, flex - w_nom, 6, 10]
        headers = ["NOME DA PLAYLIST", "CRIADOR", "FAIXAS", "DURAÇÃO"]
    else:  # artist
        widths = [flex, 15]
        headers = ["NOME DO ARTISTA", "LANÇAMENTOS"]
    bordas = {
        "top": "┌─" + "─┬─".join("─" * w for w in widths) + "─┐",
        "mid": "├─" + "─┼─".join("─" * w for w in widths) + "─┤",
        "bot": "└─" + "─┴─".join("─" * w for w in widths) + "─┘",
    }
    return True, widths, headers, bordas


_get_table_layout = layout_tabela


def resolver_layout(
    preferencia: Any,
    tabela_cabe: bool,
    item_category: str,
    columns: int,
    largura_max_compacto: int = LARGURA_MAXIMA_COMPACTO_AUTO,
) -> str:
    """Escolhe ``"tabela"``/``"cartao"``/``"compacto"`` (ver docstring do qobuz).

    ``preferencia`` vem de ``interactive_layout``; inválida vale ``auto``.
    Menus simples (categoria fora das conhecidas) ficam sempre em cartão.
    """
    if item_category not in _MIN_FLEX:
        return "cartao"
    pref = preferencia if preferencia in LAYOUTS else "auto"
    if pref == "cartao":
        return "cartao"
    if pref == "compacto":
        return "compacto"
    if tabela_cabe:
        return "tabela"
    return "compacto" if columns <= largura_max_compacto else "cartao"


resolve_layout = resolver_layout


def _sem_acento(texto: Any) -> str:
    normalizado = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in normalizado if not unicodedata.combining(c)).casefold()


def ordenar_itens(itens: list[dict[str, Any]], criterio: str = "relevancia") -> list[dict[str, Any]]:
    """Ordena resultados sem mutar a lista original.

    Critérios: ``relevancia`` (ordem da API), ``data``/``data_desc`` (ano),
    ``titulo``/``artista`` (alfabético sem acento), ``qualidade`` (degrau,
    maior primeiro). Critério desconhecido devolve a ordem original.
    """
    lista = list(itens)
    if criterio in ("data", "data_desc"):
        def ano(item: dict[str, Any]) -> int:
            try:
                return int(str(item.get("year", "") or "")[:4])
            except ValueError:
                return 0

        return sorted(lista, key=ano, reverse=criterio == "data_desc")
    if criterio == "titulo":
        return sorted(
            lista, key=lambda i: _sem_acento(i.get("title") or i.get("name"))
        )
    if criterio == "artista":
        return sorted(lista, key=lambda i: _sem_acento(i.get("artist") or i.get("owner")))
    if criterio == "qualidade":
        return sorted(
            lista, key=lambda i: degrau_qualidade(i.get("quality")), reverse=True
        )
    return lista


def _fit(texto: Any, largura: int) -> str:
    """Corta para ``largura`` células com ``…`` no fim."""
    texto = "" if texto is None else str(texto)
    if largura <= 0:
        return ""
    if largura_celulas(texto) <= largura:
        return texto
    if largura == 1:
        return "…"
    saida, usado = "", 0
    for char in texto:
        cw = largura_celulas(char)
        if usado + cw > largura - 1:
            break
        saida += char
        usado += cw
    return saida + "…"


def _linhas_do_titulo(texto: Any, largura: int, maximo: int = 2) -> list[str]:
    texto = "" if texto is None else str(texto)
    linhas: list[str] = []
    while texto and len(linhas) < maximo:
        if len(linhas) == maximo - 1:
            linhas.append(_fit(texto, largura))
            break
        corte, usado = 0, 0
        for char in texto:
            cw = largura_celulas(char)
            if usado + cw > largura:
                break
            usado += cw
            corte += 1
        corte = max(1, corte)
        if corte < len(texto):
            espaco = texto.rfind(" ", 0, corte)
            if espaco > corte // 2:
                corte = espaco + 1
        linhas.append(texto[:corte].rstrip())
        texto = texto[corte:].lstrip()
    return linhas


def textos_linha_compacta(
    meta: dict[str, Any] | None,
    item_category: str,
    columns: int,
    album_role: bool = False,
) -> tuple[str, str, str, str]:
    """``(principal, secundario, ano, qualidade)`` de uma linha compacta."""
    meta = meta or {}
    qualidade = qualidade_curta(meta.get("quality", "")) if meta.get("quality") else ""
    ano = str(meta.get("year", "") or "").strip()
    mostrar_ano = bool(ano) and (columns >= 56 or bool(album_role and meta.get("show_role")))
    if item_category == "playlist":
        count = meta.get("count", "")
        return (
            str(meta.get("name", "")),
            str(meta.get("owner", "")),
            "",
            f"{count} fx" if count != "" else "",
        )
    if item_category == "artist":
        count = meta.get("count", "")
        return (
            str(meta.get("name", "")),
            "",
            "",
            f"{count} lanç." if count != "" else "",
        )
    if album_role and meta.get("show_role"):
        secundario = str(meta.get("role") or meta.get("type") or "")
    else:
        secundario = str(meta.get("artist", ""))
    return (
        str(meta.get("title", "")),
        secundario,
        ano if mostrar_ano else "",
        qualidade,
    )


compact_row_texts = textos_linha_compacta


def fragmentos_compactos(
    prefix: str, principal: str, secundario: str, ano: str, qualidade: str, columns: int
) -> list[tuple[str, str]]:
    """Fragmentos ``(tipo, texto)`` de uma linha compacta (≤ ``columns - 1``).

    Tipos: ``prefix``, ``title``, ``sub``, ``fill``, ``year``, ``quality``.
    O ano cede primeiro, depois o secundário; a qualidade é a última a sair.
    """
    limite = max(1, columns - 1)
    direita: list[tuple[str, str]] = []
    if ano:
        direita.append(("year", ano))
    if qualidade:
        if direita:
            direita.append(("fill", " "))
        direita.append(("quality", qualidade))
    largura_direita = sum(largura_celulas(t) for _k, t in direita)
    sobra = limite - largura_celulas(prefix) - (largura_direita + 1 if direita else 0)
    if sobra < 8 and ano:
        direita = [(k, t) for k, t in direita if k == "quality"]
        largura_direita = sum(largura_celulas(t) for _k, t in direita)
        sobra = limite - largura_celulas(prefix) - (largura_direita + 1 if direita else 0)
    if sobra < 4:
        direita, largura_direita = [], 0
        sobra = limite - largura_celulas(prefix)
    if secundario and sobra >= 24 and largura_celulas(principal) > sobra * 0.62:
        titulo = _fit(principal, int(sobra * 0.62))
    else:
        titulo = _fit(principal, sobra)
    fragmentos: list[tuple[str, str]] = [("prefix", prefix), ("title", titulo)]
    usado = largura_celulas(prefix) + largura_celulas(titulo)
    folga = sobra - largura_celulas(titulo)
    if secundario and folga >= 6:
        sub = _fit(f" · {secundario}", folga)
        fragmentos.append(("sub", sub))
        usado += largura_celulas(sub)
    if direita:
        miolo = max(1, limite - usado - largura_direita)
        fragmentos.append(("fill", " " * miolo))
        fragmentos.extend(direita)
    return fragmentos


compact_fragments = fragmentos_compactos


def linhas_detalhe_compacto(
    meta: dict[str, Any] | None,
    item_category: str,
    columns: int,
    album_role: bool = False,
) -> list[tuple[str, str]]:
    """Painel de detalhes do item focado: sempre ``LINHAS_DETALHE`` linhas."""
    largura = max(8, columns - 2)
    meta = meta or {}
    titulo = meta.get("title") or meta.get("name") or ""
    linhas = [("class:item_title", f" {t}") for t in _linhas_do_titulo(titulo, largura)]
    qualidade = meta.get("quality", "")
    partes: list[str] = []
    if item_category in {"album", "track"}:
        if meta.get("artist"):
            partes.append(f"👤 {meta['artist']}")
        if item_category == "track" and meta.get("album"):
            partes.append(f"💿 {meta['album']}")
        if meta.get("year"):
            partes.append(f"📅 {str(meta['year']).strip()}")
        tipo = (
            meta.get("role_full") or meta.get("role")
            if album_role and meta.get("show_role")
            else meta.get("type")
        )
        if tipo and tipo != "--":
            partes.append(f"🎭 {tipo}")
        if qualidade:
            partes.append(f"🎚 {qualidade}")
        if item_category == "album" and meta.get("tracks_count"):
            partes.append(f"{meta['tracks_count']} faixas")
        if meta.get("duration") and meta["duration"] != "--:--":
            partes.append(duracao_curta(meta["duration"]))
    elif item_category == "playlist":
        if meta.get("owner"):
            partes.append(f"👤 {meta['owner']}")
        if meta.get("count") not in (None, ""):
            partes.append(f"{meta['count']} faixas")
        if meta.get("duration") and meta["duration"] != "--:--":
            partes.append(duracao_curta(meta["duration"]))
    elif item_category == "artist":
        if meta.get("count") not in (None, ""):
            partes.append(f"{meta['count']} lançamentos")
    dados = ""
    for parte in partes:
        candidato = f"{dados} · {parte}" if dados else parte
        if largura_celulas(candidato) <= largura:
            dados = candidato
        elif not dados:
            dados = _fit(parte, largura)
    if dados:
        linhas.append(("class:meta", f" {dados}"))
    linhas = linhas[:LINHAS_DETALHE]
    while len(linhas) < LINHAS_DETALHE:
        linhas.append(("", ""))
    return linhas


compact_detail_lines = linhas_detalhe_compacto


class HistoricoBusca:
    """Histórico ↑↓ do prompt de busca (modelo puro, sem prompt_toolkit)."""

    def __init__(self, limite: int = 50) -> None:
        self._itens: list[str] = []
        self._limite = max(1, limite)
        self._posicao: int | None = None
        self._rascunho = ""

    def registrar(self, texto: str) -> None:
        texto = texto.strip()
        if texto and (not self._itens or self._itens[-1] != texto):
            self._itens.append(texto)
            del self._itens[: -self._limite]
        self._posicao = None
        self._rascunho = ""

    def anterior(self, atual: str = "") -> str:
        """↑: entrada anterior (guarda o rascunho na primeira subida)."""
        if not self._itens:
            return atual
        if self._posicao is None:
            self._rascunho = atual
            self._posicao = len(self._itens) - 1
        elif self._posicao > 0:
            self._posicao -= 1
        return self._itens[self._posicao]

    def proxima(self, atual: str = "") -> str:
        """↓: entrada seguinte; passando da última, volta ao rascunho."""
        if self._posicao is None:
            return atual
        if self._posicao < len(self._itens) - 1:
            self._posicao += 1
            return self._itens[self._posicao]
        self._posicao = None
        return self._rascunho

    def __len__(self) -> int:
        return len(self._itens)


def render_caixa_busca(
    tipo: str,
    *,
    largura: int = 80,
    terminal: TerminalUI | None = None,
    pergunta: str = "O que você deseja ouvir?",
) -> str:
    """A caixa ``NOVA PESQUISA`` como texto (o prompt em si é do programa).

    Serve de referência visual/fallback sem prompt_toolkit: título na
    borda, ``Buscando em: <tipo>`` e a pergunta com o cursor ``❯``.
    """
    term = terminal if terminal is not None else TerminalUI(cor=False, largura=largura)
    total = max(31, min(largura - 1, 72))
    linhas = term.caixa(
        "🔎 NOVA PESQUISA",
        [f"Buscando em: {tipo}", f"❯ {pergunta}"],
        largura_exata=total,
    )
    return "\n".join(linhas)
