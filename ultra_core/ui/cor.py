"""Cor de destaque (``accent_color``) e detecção de cor do terminal.

Extraído do ``color.py`` do qobuz-dl-ultra (mesmo formato ``R;G;B``, mesmos
presets do assistente, mesmos derivados), sem as duas amarras do original.
Além do ``R;G;B``, ``accent_color`` aceita nome de cor básico em inglês ou
pt-BR (``red``/``vermelho``...): a tabela única é :data:`CORES_NOMEADAS` e
quem resolve é :func:`analisar_rgb`, então UI, seletor e a validação da
configuração compartilham a mesma regra -- cor é cosmética e nunca pode
bloquear um comando do programa.

- **sem colorama**: as sequências ANSI são escritas à mão (são constantes
  SGR simples); o núcleo não ganha dependência nova e nada compila no
  a-Shell. Quem precisa ligar o VT no Windows legado continua chamando o
  ``just_fix_windows_console`` do próprio programa, se quiser.
- **sem ler ``config.ini`` nem env do programa**: o valor de
  ``accent_color`` entra como parâmetro (``Accent.de_texto``); a detecção
  de cor recebe ``env``/``argv``/``isatty`` injetáveis. O núcleo não sabe
  onde cada programa guarda a configuração.

Uso típico na adoção::

    accent = Accent.de_texto(settings.accent_color)  # inválido -> padrão
    terminal = TerminalUI(accent=accent, estilo_caixa=os.environ.get("QOBUZ_DL_BOX"))
"""

from __future__ import annotations

import os
import sys
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

# Sequências SGR fixas (antes vindas do colorama; valores idênticos).
RESET = "\033[0m"
NEGRITO = "\033[1m"
ESMAECIDO = "\033[2m"
VERMELHO = "\033[31m"
VERDE = "\033[32m"
AMARELO = "\033[33m"
AZUL = "\033[34m"
MAGENTA = "\033[35m"
VERMELHO_CLARO = "\033[91m"
# Cinzas neutros de 256 cores: o DIM só esmaece a cor corrente e muda de
# aparência conforme o terminal; estes são cinzas fixos (mesmos do qobuz).
CINZA = "\033[38;5;245m"  # "nada a fazer" / letras
CINZA_CLARO = "\033[38;5;250m"
CINZA_ESCURO = "\033[38;5;240m"  # métricas

ANSI_LIMPAR_TELA = "\033[2J\033[H"
ANSI_LIMPAR_LINHA = "\033[K"

RGB = tuple[int, int, int]

# Azul-aço: o padrão histórico dos dois programas.
ACCENT_PADRAO_RGB: RGB = (95, 168, 211)
ACCENT_PADRAO = "95;168;211"

# Nomes básicos de cor aceitos em ``accent_color``, em inglês e pt-BR,
# nos valores RGB usuais (CSS). As chaves já estão normalizadas (sem
# acento, espaço, hífen ou sublinhado): ``azul-marinho``, ``azul marinho``
# e ``AzulMarinho`` caem todos em ``azulmarinho``. ``azulaco``/``menta``/
# ``lavanda`` apontam para os presets homônimos do assistente.
CORES_NOMEADAS: dict[str, RGB] = {
    "black": (0, 0, 0),
    "preto": (0, 0, 0),
    "white": (255, 255, 255),
    "branco": (255, 255, 255),
    "red": (255, 0, 0),
    "vermelho": (255, 0, 0),
    "green": (0, 128, 0),
    "verde": (0, 128, 0),
    "blue": (0, 0, 255),
    "azul": (0, 0, 255),
    "yellow": (255, 255, 0),
    "amarelo": (255, 255, 0),
    "orange": (255, 165, 0),
    "laranja": (255, 165, 0),
    "purple": (128, 0, 128),
    "roxo": (128, 0, 128),
    "pink": (255, 192, 203),
    "rosa": (255, 192, 203),
    "cyan": (0, 255, 255),
    "ciano": (0, 255, 255),
    "magenta": (255, 0, 255),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "cinza": (128, 128, 128),
    "brown": (165, 42, 42),
    "marrom": (165, 42, 42),
    "lime": (0, 255, 0),
    "verdelima": (0, 255, 0),
    "teal": (0, 128, 128),
    "verdeazulado": (0, 128, 128),
    "navy": (0, 0, 128),
    "azulmarinho": (0, 0, 128),
    "maroon": (128, 0, 0),
    "vinho": (128, 0, 0),
    "olive": (128, 128, 0),
    "oliva": (128, 128, 0),
    "silver": (192, 192, 192),
    "prata": (192, 192, 192),
    "gold": (255, 215, 0),
    "dourado": (255, 215, 0),
    "coral": (255, 127, 80),
    "salmon": (250, 128, 114),
    "salmao": (250, 128, 114),
    "violet": (238, 130, 238),
    "violeta": (238, 130, 238),
    "indigo": (75, 0, 130),
    "turquoise": (64, 224, 208),
    "turquesa": (64, 224, 208),
    "beige": (245, 245, 220),
    "bege": (245, 245, 220),
    "azulaco": ACCENT_PADRAO_RGB,
    "menta": (100, 220, 160),
    "lavanda": (180, 140, 255),
}


def _normalizar_nome_cor(texto: str) -> str:
    """``"Azul-Marinho"``/``"salmão"`` -> chave de :data:`CORES_NOMEADAS`."""
    sem_acento = unicodedata.normalize("NFKD", texto.strip().lower())
    # Só espaço/hífen/sublinhado somem: pontuação fica e faz a busca
    # falhar ("red!" é inválido, não vermelho silencioso).
    return "".join(
        c for c in sem_acento if not (c.isspace() or c in "-_" or unicodedata.combining(c))
    )


def detectar_cor(
    env: Mapping[str, str] | None = None,
    argv: Sequence[str] | None = None,
    isatty: bool | None = None,
) -> bool:
    """Decide se a saída pode levar cor (mesma regra do ``color.py``).

    ``NO_COLOR`` presente ou ``--no-color`` no argv desligam; ``FORCE_COLOR``
    liga mesmo em pipe; ``TERM=dumb``/vazio (fora do Windows) desliga; no
    resto vale o ``isatty`` do stdout. Tudo injetável para teste sem TTY.
    """
    ambiente = os.environ if env is None else env
    argumentos = sys.argv if argv is None else argv
    if "NO_COLOR" in ambiente:  # https://no-color.org/
        return False
    if "--no-color" in argumentos:
        return False
    if ambiente.get("FORCE_COLOR"):
        return True
    if ambiente.get("TERM", "").lower() in ("dumb", "") and os.name != "nt":
        return False
    if isatty is not None:
        return bool(isatty)
    try:
        return bool(sys.stdout.isatty())
    except Exception:
        return False


def detectar_unicode(encoding: str | None = None) -> bool:
    """Glifos Unicode valem se a codificação do stdout contiver ``utf``."""
    codificacao = encoding
    if codificacao is None:
        codificacao = getattr(sys.stdout, "encoding", None) or ""
    return "utf" in codificacao.lower()


def analisar_rgb(texto: object) -> RGB | None:
    """``"95;168;211"`` (também aceita vírgula/espaço) -> ``(95, 168, 211)``.

    Nome básico de cor em inglês ou pt-BR (``"red"``/``"vermelho"``, ver
    :data:`CORES_NOMEADAS`) resolve para o RGB dele. Devolve ``None`` para
    qualquer coisa inválida: quem chama decide entre cair no padrão
    (boot/config) ou pedir outro valor (seletor do assistente).
    """
    if isinstance(texto, str):
        nomeada = CORES_NOMEADAS.get(_normalizar_nome_cor(texto))
        if nomeada is not None:
            return nomeada
    if isinstance(texto, (tuple, list)) and len(texto) == 3:
        partes = list(texto)
    else:
        bruto = str(texto or "").strip().replace(",", ";").replace(" ", ";")
        partes = [p for p in bruto.split(";") if p]
    try:
        valores = tuple(int(p) for p in partes)
    except (TypeError, ValueError):
        return None
    if len(valores) != 3 or not all(0 <= v <= 255 for v in valores):
        return None
    return valores[0], valores[1], valores[2]


def formatar_rgb(rgb: RGB) -> str:
    """``(95, 168, 211)`` -> ``"95;168;211"`` (o formato do config.ini)."""
    return ";".join(str(v) for v in rgb)


def escurecer(rgb: RGB, fator: float = 0.55) -> RGB:
    """Variante escura do accent (bordas/elementos secundários): ×0,55."""
    r, g, b = (max(0, min(255, int(canal * fator))) for canal in rgb)
    return r, g, b


def tom(rgb: RGB, fator: float) -> RGB:
    """Clareia (fator > 0, mistura com branco) ou escurece (fator < 0).

    É o ``_shade`` da TUI do qobuz: diferencia tipos/qualidades em tons da
    mesma cor escolhida, sem cadastrar cor fixa para cada um. O fator é
    limitado a [-1, 1] para o canal nunca passar de 255.
    """
    fator = max(-1.0, min(1.0, float(fator)))
    canais = []
    for canal in rgb:
        if fator > 0:
            canais.append(canal + (255 - canal) * fator)
        else:
            canais.append(canal * (1 + fator))
    r, g, b = (max(0, min(255, int(c))) for c in canais)
    return r, g, b


def rgb_para_hex(rgb: RGB) -> str:
    """``(95, 168, 211)`` -> ``"#5fa8d3"`` (formato do prompt_toolkit)."""
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def escape_rgb(rgb: RGB) -> str:
    """Sequência ANSI TrueColor de primeiro plano para ``rgb``."""
    return f"\033[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


@dataclass(frozen=True)
class Accent:
    """A cor de destaque resolvida, com os derivados que a UI usa.

    ``escape`` é a cor principal (HIGHLIGHT/INFO/PROGRESS do qobuz são
    apelidos dela); ``escape_escuro`` é o derivado ×0,55 (ACCENT_DARK);
    ``hex``/``hex_escuro`` servem à TUI (prompt_toolkit). Com ``cor=False``
    os escapes nascem vazios -- mesma porta única do ``color.py`` original,
    para nenhum ``print`` solto vazar ANSI com ``--no-color``.
    """

    rgb: RGB = ACCENT_PADRAO_RGB
    cor: bool = True

    @classmethod
    def de_texto(cls, texto: object, *, cor: bool = True) -> Accent:
        """Resolve o ``accent_color`` do config; inválido/vazio -> padrão.

        Nunca levanta: isto roda no boot do programa, antes de qualquer
        logging, e um config corrompido não pode impedir a abertura.
        """
        return cls(rgb=analisar_rgb(texto) or ACCENT_PADRAO_RGB, cor=cor)

    @property
    def texto(self) -> str:
        """O valor para gravar em ``accent_color`` (``"R;G;B"``)."""
        return formatar_rgb(self.rgb)

    @property
    def escape(self) -> str:
        return escape_rgb(self.rgb) if self.cor else ""

    @property
    def rgb_escuro(self) -> RGB:
        return escurecer(self.rgb)

    @property
    def escape_escuro(self) -> str:
        return escape_rgb(self.rgb_escuro) if self.cor else ""

    @property
    def hex(self) -> str:
        return rgb_para_hex(self.rgb)

    @property
    def hex_escuro(self) -> str:
        # A TUI escurece ×0,8 (fundo do item sob o cursor), não ×0,55.
        return rgb_para_hex(escurecer(self.rgb, 0.8))

    def tom_hex(self, fator: float) -> str:
        """Tom do accent em hex (ver :func:`tom`)."""
        return rgb_para_hex(tom(self.rgb, fator))

    def tons_qualidade(self) -> list[str]:
        """4 degraus de qualidade em tons do accent (escuro -> claro)."""
        return [self.tom_hex(f) for f in (-0.35, 0.0, 0.25, 0.5)]


@dataclass(frozen=True)
class PresetAccent:
    """Uma opção do seletor do assistente; ``rgb=None`` é a personalizada."""

    nome: str
    rgb: str | None

    @property
    def escape(self) -> str:
        rgb = analisar_rgb(self.rgb)
        return escape_rgb(rgb) if rgb else ""


# Os 8 presets do assistente do qobuz + RGB personalizado, na mesma ordem.
PRESETS_ACCENT: tuple[PresetAccent, ...] = (
    PresetAccent("Azul Aço     (padrão)", "95;168;211"),
    PresetAccent("Roxo Lavanda", "180;140;255"),
    PresetAccent("Verde Menta", "100;220;160"),
    PresetAccent("Laranja Âmbar", "255;165;80"),
    PresetAccent("Rosa Pastel", "255;130;180"),
    PresetAccent("Teal Aqua", "64;196;192"),
    PresetAccent("Dourado", "220;180;60"),
    PresetAccent("Coral", "255;100;100"),
    PresetAccent("Personalizada (RGB)...", None),
)

# Apelido no nome histórico do qobuz, para a adoção ser trocar o import.
ACCENT_PRESETS = PRESETS_ACCENT


def preview_accent(
    accent: Accent | RGB | str,
    *,
    cor: bool = True,
    largura: int = 80,
) -> str:
    """Amostra da cor em fundo escuro E claro (a do assistente do qobuz).

    Em tela estreita (< 115 colunas) quebra em duas linhas recuadas, com o
    recuo cedendo espaço para caber (a-Shell em Split View); em tela larga
    as duas amostras vão lado a lado.
    """
    if isinstance(accent, Accent):
        escape = accent.escape if cor else ""
    else:
        rgb = analisar_rgb(accent)
        escape = escape_rgb(rgb) if (rgb and cor) else ""

    def seq(codigo: str) -> str:
        return codigo if cor else ""

    reset = seq(RESET)
    fundo_escuro, fundo_claro = seq("\033[40m"), seq("\033[107m")
    texto_claro, texto_escuro = seq("\033[97m"), seq("\033[30m")
    if largura < 115:
        escuro = f"{fundo_escuro} {escape}[FX] {texto_claro}The Weeknd {reset}"
        claro = f"{fundo_claro} {escape}[FX] {texto_escuro}The Weeknd {reset}"
        recuo = " " * max(2, min(10, largura - 26))
        return f"\n\n{recuo}Escuro:  {escuro}\n{recuo}Claro:   {claro}\n"
    escuro = f"{fundo_escuro} {escape}[FAIXA] {texto_claro}ARTISTA {escape}The Weeknd {reset}"
    claro = f"{fundo_claro} {escape}[FAIXA] {texto_escuro}ARTISTA {escape}The Weeknd {reset}"
    return f"  Escuro: {escuro}    Claro: {claro}"


# Apelido histórico (color.accent_preview).
accent_preview = preview_accent


def escolher_accent(
    ler: Callable[[str], str] = input,
    escrever: Callable[[str], None] = print,
    *,
    cor: bool = True,
    largura: int = 80,
    titulo: str = "Cor de destaque do programa",
) -> str:
    """Seletor de ``accent_color`` do assistente, reutilizável pelos dois.

    Lista os presets com preview escuro/claro, aceita RGB personalizado,
    mostra o preview final e pede confirmação (``n`` recomeça). ``ler`` e
    ``escrever`` são injetáveis: em teste, sem TTY, basta uma fila de
    respostas e uma lista. Devolve o ``"R;G;B"`` para gravar no config.
    """
    while True:
        escrever(f"\n[ {titulo.upper()} ]")
        escrever("    Aparece em nomes de faixas, cabeçalhos, barras e progresso.")
        escrever("")
        for idx, preset in enumerate(PRESETS_ACCENT, 1):
            if preset.rgb:
                preview = preview_accent(preset.rgb, cor=cor, largura=largura)
                escrever(f" {idx:2}. {preset.nome:<22} {preview}")
            else:
                escrever(f" {idx:2}. {preset.nome}")
        escrever("")

        escolhido: PresetAccent | None = None
        while escolhido is None:
            total = len(PRESETS_ACCENT)
            prompt = f"Escolha (1-{total}) [Enter = 1 padrão]: "
            if len(prompt) > largura:
                prompt = f"Escolha 1-{total}: "
            resposta = ler(prompt).strip() or "1"
            try:
                idx = int(resposta)
            except ValueError:
                idx = 0
            if 1 <= idx <= total:
                escolhido = PRESETS_ACCENT[idx - 1]
            else:
                escrever(f" Por favor escolha entre 1 e {total}.")

        rgb_texto = escolhido.rgb
        nome = escolhido.nome
        if rgb_texto is None:
            escrever("\n Digite os valores RGB separados por ponto e vírgula,")
            escrever(" ou o nome da cor. Exemplo: 255;100;50, vermelho, teal\n")
            while rgb_texto is None:
                bruto = ler(" Código RGB (R;G;B) ou nome da cor: ").strip()
                rgb = analisar_rgb(bruto)
                if rgb is not None:
                    rgb_texto = formatar_rgb(rgb)
                    nome = f"Personalizada ({rgb_texto})"
                else:
                    escrever(" Formato inválido. Use três números de 0 a 255 (ex: 150;80;220)")
                    escrever(" ou um nome de cor (ex: vermelho, red, azul, teal).")

        escrever("\n Preview da sua cor:")
        escrever(preview_accent(rgb_texto, cor=cor, largura=largura))
        confirma = ler(" Confirmar esta cor? (Enter = sim, n = escolher outra): ")
        if confirma.strip().lower() in ("n", "nao", "não", "no"):
            continue
        escrever(f"\n Cor salva: {nome.strip()}")
        return rgb_texto
