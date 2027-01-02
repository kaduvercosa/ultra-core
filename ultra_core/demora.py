"""Aviso de demora: nenhuma espera possível fica muda.

Desenho aprovado (2026-12-23): vigia no núcleo, adaptador fino nos
programas. Sem thread nova (a-Shell): no caminho assíncrono uma única
tarefa do laço principal acorda 1x/s e redesenha; no síncrono quem
espera de propósito (cooldown/retry/pausa) dorme em fatias de até 1 s
e chama :meth:`VigiaDemora.tick` entre elas, e uma operação síncrona
bloqueante rodando no executor existente é vigiada pela tarefa do
laço principal (o registro é seguro entre threads). Operação síncrona
bloqueante sem laço principal nem fatias só ganha o fechamento ao
terminar se passar de 30 s -- nunca inventamos thread para isso.

Regras de exibição:

- 0--4 s sem progresso: nada. Aos 5 s, linha viva sobrescritível em
  TTY, atualizada 1x/s, curta e sem repetir o que a tela já mostra
  (título/item da largada nunca volta): ``Capa: Apple · 5s``,
  ``Aguardando: MusicBrainz · 17s``, ``Letra: Musixmatch · 6s``.
  Etapa e provedor aparecem uma vez só; motivo/tentativa só quando
  informam algo novo (``limite (429)``, ``2/4``).
- Espera conhecida >= 4 s (Retry-After/cooldown/pausa configurada):
  avisa de imediato, com contagem regressiva curta
  (``tenta em 20s``), sem somar decorrido na mesma linha.
- Aos 30 s, uma linha permanente ``[!]`` no mesmo formato curto;
  depois no máximo 1/min. Fim após aviso permanente (ou espera
  >= 30 s): fechamento curto com o total. :meth:`VigiaDemora.resumo`
  lista as esperas >= 30 s por serviço/motivo/total, também curto.
- Paralelo: um aviso agregado (``2 esperas: MusicBrainz · 17s``,
  a mais antiga), nunca uma linha por faixa. Barra com bytes
  fluindo não avisa; barra sem bytes há 5 s ganha o postfix
  ``sem dados · Xs`` (:func:`postfix_sem_dados`).
- Uma linha viva só na tela, seja ela da demora ou da etapa
  (``step_inline`` da UI): as duas dividem o mesmo slot físico
  (:func:`assumir_linha_viva`), quem escreve depois atualiza no
  mesmo lugar -- nunca termina a linha da outra e abre outra
  abaixo, que era a duplicação/salto da foto do deezer no
  a-Shell/iPad (``Aguardando: MusicBrainz · 5s`` e ``· 7s`` com a
  etapa repetida e brancos no meio). O slot nasce com exatamente
  um branco antes; limpar apaga no lugar, sem avançar linha, e a
  próxima saída permanente (ou o prompt) ocupa o slot, com um
  branco antes dela e o próximo respiro vindo da saída seguinte
  -- nenhum branco a mais ao sair. Dentro de um bloco aberto
  (``Baixando: nome`` ... ``Concluído: nome`` da faixa) não há
  branco interno: a viva nasce colada no bloco, a permanente que
  a substitui (``Capa salva``) fica na mesma linha e o respiro só
  volta entre blocos/painel.
- Qualquer largura (inclusive iPhone estreito): uma linha física
  só, sem ocupar a última coluna; o truncamento conta células e o
  prefixo, derruba motivo/tentativa primeiro e preserva etapa,
  provedor e tempo. A largura viva do TTY (stderr/stdout) vence
  ``COLUMNS`` e teto configurado maior: ``COLUMNS`` velho ou
  largura do boot maior que a janela atual (Split View/rotação no
  iPad) fazia a linha quebrar fisicamente e cada redesenho virar
  uma linha permanente nova. Não-TTY/pipe/log: sem linha transitória nem
  ANSI, só permanentes. JSON: stdout intocado -- nada de texto, só
  evento estruturado (com item/motivo completos) no canal de
  eventos configurado. ``quiet``: nada até 60 s.
  ``NO_COLOR``/sem Unicode: ASCII.
- Login/QR/servidor (``aguardando_usuario=True``): espera do usuário
  não é demora incomum (sem permanente); a linha viva mostra a
  contagem de validade quando quem chama informa ``validade``.
- Motivo é vocabulário fechado pt-BR (:data:`MOTIVOS`); operação,
  serviço e item são limpos de URL/query/token/ANSI antes de exibir.
  Nunca token, URL com código/query ou segredo na linha.
- Rótulo em ``accent_color``, resto na cor padrão do terminal.

Uso pelos programas (adaptador fino)::

    from ultra_core.demora import configurar_demora, vigiar, vigiar_async

    configurar_demora(accent=settings.accent_color, quiet=quiet,
                      json_modo=json_modo, eventos=emitir_evento)
    async with vigiar_async("buscando capa", servico="Apple", item=album):
        ...
    with vigiar("organizando", item=pasta) as espera:
        espera.atualizar(motivo="processando", tentativa=2, total_tentativas=5)
        ...

O vigia padrão já nasce ativo escrevendo em stderr (stdout/JSON
intocados), respeitando ``NO_COLOR`` e ``ULTRA_CORE_DEMORA=off|quiet|json``;
quem tem superfície própria (Atalho, quiet, JSON, barra do tqdm)
configura uma vez no boot. Compatível com Python 3.10--3.15 e
a-Shell: só stdlib, nenhuma thread nova.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import sys
import threading
import time
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from types import TracebackType
from typing import Any

# Sem importar ultra_core.ui aqui: a UI importa utilidades, que importa
# este módulo (trava/limitador vigiados) -- importar a UI fecharia um
# ciclo. Accent entra como objeto com ``escape`` (o Accent da UI), texto
# "R;G;B" ou tupla RGB; detecção de cor/Unicode é a regra curta abaixo.
_RESET = "\033[0m"
_ACCENT_PADRAO_RGB = (95, 168, 211)


def _escape_accent(accent: Any) -> str:
    escape = getattr(accent, "escape", None)
    if isinstance(escape, str):
        return escape
    rgb: tuple[int, int, int] | None = None
    if isinstance(accent, (tuple, list)) and len(accent) == 3:
        try:
            rgb = (int(accent[0]), int(accent[1]), int(accent[2]))
        except (TypeError, ValueError):
            rgb = None
    elif isinstance(accent, str) and accent.strip():
        partes = accent.replace(",", ";").replace(" ", ";").split(";")
        try:
            valores = [int(parte) for parte in partes if parte]
        except ValueError:
            valores = []
        if len(valores) == 3 and all(0 <= v <= 255 for v in valores):
            rgb = (valores[0], valores[1], valores[2])
    if rgb is None:
        rgb = _ACCENT_PADRAO_RGB
    return f"\033[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def _detectar_cor(tty: bool) -> bool:
    if "NO_COLOR" in os.environ or "--no-color" in sys.argv:
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    if os.environ.get("TERM", "").lower() in ("dumb", "") and os.name != "nt":
        return False
    return tty


def _detectar_unicode() -> bool:
    return "utf" in (getattr(sys.stderr, "encoding", None) or "").lower()


__all__ = [
    "LIMIAR_ESPERA_CONHECIDA_S",
    "LIMIAR_LINHA_VIVA_S",
    "LIMIAR_PERMANENTE_S",
    "LIMIAR_QUIET_S",
    "MOTIVOS",
    "ConfigDemora",
    "EsperaDemora",
    "EventoDemora",
    "VigiaDemora",
    "assumir_linha_viva",
    "configurar_demora",
    "dormir_async",
    "dormir_sync",
    "estado_linha_viva",
    "formatar_espera",
    "limpar_linha_viva",
    "limpar_slot_vivo",
    "motivo_de_status",
    "postfix_sem_dados",
    "registrar_saida_permanente",
    "reiniciar_demora_para_testes",
    "reiniciar_linha_viva",
    "resumo_esperas",
    "tela_espera_atalho",
    "vigia_padrao",
    "vigiar",
    "vigiar_async",
]

LIMIAR_LINHA_VIVA_S = 5.0
LIMIAR_ESPERA_CONHECIDA_S = 4.0
LIMIAR_PERMANENTE_S = 30.0
LIMIAR_QUIET_S = 60.0
_INTERVALO_PERMANENTE_S = 60.0

# Vocabulário fechado de motivos (código -> texto pt-BR exibido).
MOTIVOS: dict[str, str] = {
    "aguardando": "aguardando",
    "limite": "limite de requisições (429)",
    "servidor_instavel": "servidor instável (503)",
    "servidor_erro": "erro do servidor",
    "sem_resposta": "sem resposta",
    "reconectando": "reconectando",
    "aguardando_vaga": "aguardando vaga",
    "processando": "processando no aparelho",
    "pausa": "pausa configurada",
    "cooldown": "pausa pedida pelo serviço",
    "trava": "aguardando trava de arquivo",
    "banco": "aguardando banco de dados",
    "fila": "aguardando na fila",
    "usuario": "aguardando você",
    "sonda": "verificando o programa",
    "atualizacao": "verificando atualização",
    "hook": "executando comando configurado",
    "rede": "aguardando a rede",
}
_MOTIVOS_POR_TEXTO = {texto: codigo for codigo, texto in MOTIVOS.items()}

# Motivo curto da linha (o texto completo de MOTIVOS fica no evento
# estruturado). ``None`` = motivo redundante com o rótulo/detalhe
# ("aguardando vaga" depois de "Aguardando: MusicBrainz" só repete),
# então some da linha; os demais só entram quando informam algo novo.
_MOTIVOS_CURTOS: dict[str, str | None] = {
    "aguardando": None,
    "limite": "limite (429)",
    "servidor_instavel": "instável (503)",
    "servidor_erro": "erro do servidor",
    "sem_resposta": "sem resposta",
    "reconectando": "reconectando",
    "aguardando_vaga": None,
    "processando": "processando",
    "pausa": None,
    "cooldown": "pausa do serviço",
    "trava": "trava de arquivo",
    "banco": "banco de dados",
    "fila": None,
    "usuario": None,
    "sonda": None,
    "atualizacao": None,
    "hook": "comando configurado",
    "rede": None,
}

_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE)
_SEGREDO = re.compile(
    r"\b(token|access_token|refresh_token|code|codigo|senha|password|secret|"
    r"authorization|cookie|session|api[_-]?key)\s*[:=]\s*\S+",
    re.IGNORECASE,
)
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
_CONTROLE = re.compile(r"[\x00-\x1f\x7f]+")


def _limpo(texto: object, limite: int = 60) -> str:
    """Texto exibível: sem URL/query/token/ANSI/controle, uma linha só."""
    bruto = _ANSI.sub("", str(texto or ""))
    bruto = _URL.sub("", bruto)
    bruto = _SEGREDO.sub("", bruto)
    bruto = _CONTROLE.sub(" ", bruto)
    bruto = " ".join(bruto.split()).strip(" ·|-,;:")
    if len(bruto) > limite:
        bruto = bruto[: max(1, limite - 1)].rstrip() + "…"
    return bruto


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)).replace(
        "…", "..."
    )


def _motivo_codigo(motivo: object) -> str:
    bruto = str(motivo or "").strip().lower()
    if bruto in MOTIVOS:
        return bruto
    if bruto in _MOTIVOS_POR_TEXTO:
        return _MOTIVOS_POR_TEXTO[bruto]
    return "aguardando"


def motivo_de_status(status: int) -> str:
    """Código de motivo fechado para um status HTTP de retry."""
    if status == 429:
        return "limite"
    if status == 503:
        return "servidor_instavel"
    if status in (408, 425):
        return "sem_resposta"
    return "servidor_erro"


def _largura_celulas(texto: str) -> int:
    """Largura visível aproximada (CJK=2, combinante=0), sem ANSI."""
    total = 0
    for caractere in _ANSI.sub("", texto):
        if unicodedata.combining(caractere):
            continue
        total += 2 if unicodedata.east_asian_width(caractere) in {"W", "F"} else 1
    return total


def _truncar_celulas(texto: str, limite: int, *, unicode: bool = True) -> str:
    """Trunca p/ caber em ``limite`` células, sem fatiar número.

    Derruba segmentos inteiros do meio (``·``); o fim carrega
    tempo no fim ("tenta em 30s") e fica
    intacto -- corte pelo meio transformava 646 em …6.
    """
    if limite <= 0:
        return ""
    if _largura_celulas(texto) <= limite:
        return texto
    reticencias = "…" if unicode else "."
    sep = " · " if unicode else " | "
    segmentos = texto.split(sep)
    # Segmentos do meio cedem primeiro; o tempo do fim fica.
    cortou = False
    while len(segmentos) > 3 and _largura_celulas(sep.join(segmentos)) > limite:
        segmentos.pop(0)
        cortou = True
    if cortou:
        segmentos.insert(0, reticencias)
    texto = sep.join(segmentos)
    if _largura_celulas(texto) > limite:
        # Último recurso: cauda (contagem/motivo) intacta, cabeça corta.
        cauda = segmentos[-1] if segmentos else texto
        if _largura_celulas(cauda) > limite - 2:
            corte = []
            largura = 0
            for caractere in cauda:
                celulas = (
                    0
                    if unicodedata.combining(caractere)
                    else (2 if unicodedata.east_asian_width(caractere) in {"W", "F"} else 1)
                )
                if largura + celulas > limite - 1:
                    break
                corte.append(caractere)
                largura += celulas
            return "".join(corte).rstrip() + reticencias
        cabeca = sep.join(segmentos[:-1])
        if _largura_celulas(cauda) + 4 > limite:
            return reticencias + cauda
        cabe = limite - _largura_celulas(cauda) - 4
        corte = []
        largura = 0
        for caractere in cabeca:
            celulas = (
                0
                if unicodedata.combining(caractere)
                else (2 if unicodedata.east_asian_width(caractere) in {"W", "F"} else 1)
            )
            if largura + celulas > cabe:
                break
            corte.append(caractere)
            largura += celulas
        texto = "".join(corte).rstrip() + reticencias + sep + cauda
    return texto


def _duracao(segundos: float) -> str:
    total = max(0, round(segundos))
    if total < 60:
        return f"{total}s"
    minutos, resto = divmod(total, 60)
    return f"{minutos}min{resto:02d}s" if resto else f"{minutos}min"


def _etapa_curta(operacao: str, servico: str, motivo: str) -> tuple[str, str]:
    """(rótulo, detalhe) curtos, sem repetir etapa/provedor/título.

    A operação livre dos programas ("buscando capa", "consultando
    MusicBrainz") vira etapa de uma palavra + provedor uma vez só;
    sem provedor, o detalhe é o motivo curto ou a própria operação
    (que aí é a única informação). O item/título nunca entra: já
    está na largada da faixa (``[02/12] Baixando: ...``).
    """
    op = _sem_acento(operacao).lower()
    if "capa" in op:
        return "Capa", servico or "aguardando"
    if "letra" in op:
        return "Letra", servico or "aguardando"
    if "login" in op or motivo == "usuario":
        return "Login", servico or "aguardando você"
    if "baixando" in op or "download" in op:
        return "Download", servico or "aguardando"
    if "atualiza" in op:
        return "Atualização", servico or "aguardando"
    if "biblioteca" in op:
        return "Biblioteca", servico or "aguardando"
    if "relatorio" in op:
        return "Relatório", servico or "aguardando"
    if "trava" in op:
        return "Trava", servico or "aguardando"
    if "hook" in op or motivo == "hook":
        return "Hook", servico or "executando"
    if "verificando programa" in op or motivo == "sonda":
        return "Programa", servico or "verificando"
    if "organizando" in op or "organizar" in op:
        return "Organizando", servico or "aguardando"
    if servico:
        # "consultando MusicBrainz" + servico MusicBrainz: o provedor
        # já diz tudo; repetir a operação era a linha longa da foto.
        return "Aguardando", servico
    if "nova tentativa" in op:
        return "Aguardando", "nova tentativa"
    if "vaga" in op:
        return "Aguardando", "vaga"
    curto = _MOTIVOS_CURTOS.get(motivo)
    if curto:
        return "Aguardando", curto
    return "Aguardando", operacao


def _cortar_celulas(texto: str, limite: int, *, unicode: bool = True) -> str:
    """Corta ``texto`` p/ ``limite`` células com reticências no fim."""
    if _largura_celulas(texto) <= limite:
        return texto
    reticencias = "…" if unicode else "..."
    if limite <= len(reticencias):
        return reticencias[: max(0, limite)]
    corte: list[str] = []
    largura = 0
    for caractere in texto:
        celulas = (
            0
            if unicodedata.combining(caractere)
            else (2 if unicodedata.east_asian_width(caractere) in {"W", "F"} else 1)
        )
        if largura + celulas > limite - len(reticencias):
            break
        corte.append(caractere)
        largura += celulas
    return "".join(corte).rstrip() + reticencias


def _montar_curta(
    rotulo: str,
    detalhe: str,
    extras: list[str],
    tempo: str,
    limite: int,
    *,
    unicode: bool = True,
    rotulo_curto: str = "",
    tempo_curto: str = "",
) -> str:
    """``Rótulo: detalhe · extra · tempo`` cabendo em ``limite`` células.

    Extras (motivo/tentativa) caem primeiro, na ordem dada; depois o
    detalhe encurta com reticências (ou some, se não sobra espaço
    legível) e só então o rótulo. Etapa/provedor/tempo sobrevivem
    sempre que fisicamente cabem -- nunca fatiar o número do tempo.
    """
    sep = " · " if unicode else " | "

    def montar(rot: str, det: str, ext: list[str]) -> str:
        partes = [det, *ext, tempo] if det else [*ext, tempo]
        return f"{rot}: {sep.join(partes)}"

    extras = list(extras)
    texto = montar(rotulo, detalhe, extras)
    while extras and _largura_celulas(texto) > limite:
        extras.pop(0)
        texto = montar(rotulo, detalhe, extras)
    if _largura_celulas(texto) <= limite:
        return texto
    # Rótulo/tempo abreviam antes de o provedor (detalhe) cortar.
    if rotulo_curto and rotulo_curto != rotulo:
        rotulo = rotulo_curto
        texto = montar(rotulo, detalhe, extras)
        if _largura_celulas(texto) <= limite:
            return texto
    if tempo_curto and tempo_curto != tempo:
        tempo = tempo_curto
        texto = montar(rotulo, detalhe, extras)
        if _largura_celulas(texto) <= limite:
            return texto
    # Sobra p/ o detalhe: limite - "Rótulo: " - sep - tempo.
    sobra = limite - _largura_celulas(rotulo) - 2 - _largura_celulas(sep) - _largura_celulas(tempo)
    if sobra >= 4:
        return montar(rotulo, _cortar_celulas(detalhe, sobra, unicode=unicode), extras)
    texto = montar(rotulo, "", extras)
    if _largura_celulas(texto) <= limite:
        return texto
    sobra_rotulo = limite - 2 - _largura_celulas(tempo)
    if sobra_rotulo >= 1:
        return montar(_cortar_celulas(rotulo, sobra_rotulo, unicode=unicode), "", [])
    return _cortar_celulas(tempo, limite, unicode=unicode)


@dataclass
class ConfigDemora:
    """Superfície do vigia; quem chama traduz a própria CLI para isto."""

    accent: Any = None  # Accent da UI, "R;G;B" ou tupla RGB
    largura: int | None = None  # teto; TTY vivo menor vence (ver _largura)
    tty: bool | None = None  # None = stderr.isatty()
    cor: bool | None = None  # None = detectar_cor() (NO_COLOR etc.)
    unicode: bool | None = None  # None = detectar_unicode()
    quiet: bool = False
    json_modo: bool = False
    atalho: bool = False  # texto puro do Atalho: nada de linha aqui
    ativo: bool = True
    escrever: Callable[[str], None] | None = None  # None = stderr
    eventos: Callable[[dict[str, Any]], None] | None = None
    relogio: Callable[[], float] = time.monotonic
    limiar_viva: float = LIMIAR_LINHA_VIVA_S
    limiar_permanente: float = LIMIAR_PERMANENTE_S
    limiar_quiet: float = LIMIAR_QUIET_S
    limiar_conhecida: float = LIMIAR_ESPERA_CONHECIDA_S


@dataclass(frozen=True)
class EventoDemora:
    """Evento estruturado (canal JSON/eventos; nunca vai ao stdout)."""

    tipo: str  # "aviso" | "permanente" | "fechamento" | "resumo"
    operacao: str
    servico: str
    item: str
    motivo: str
    decorrido_s: float
    tentativa: int | None = None
    total_tentativas: int | None = None
    proxima_em_s: float | None = None
    esperas: int = 1

    def como_dict(self) -> dict[str, Any]:
        return {
            "evento": "demora",
            "tipo": self.tipo,
            "operacao": self.operacao,
            "servico": self.servico,
            "item": self.item,
            "motivo": MOTIVOS.get(self.motivo, self.motivo),
            "decorrido_s": round(self.decorrido_s, 1),
            "tentativa": self.tentativa,
            "total_tentativas": self.total_tentativas,
            "proxima_em_s": (round(self.proxima_em_s, 1) if self.proxima_em_s is not None else None),
            "esperas": self.esperas,
        }


@dataclass
class _Registro:
    operacao: str
    servico: str
    item: str
    motivo: str
    inicio: float
    tentativa: int | None = None
    total_tentativas: int | None = None
    espera_ate: float | None = None  # relógio em que a próxima tentativa sai
    espera_total: float = 0.0
    aguardando_usuario: bool = False
    validade_ate: float | None = None
    ultimo_byte: float | None = None
    permanente_em: float | None = None  # última linha permanente
    avisou: bool = False
    teve_stall: bool = False  # demora real observada (sem bytes)
    agregado: bool = False  # permanente saiu no aviso agregado do grupo


class EsperaDemora:
    """Handle de uma operação vigiada; atualizar/concluir são baratos."""

    def __init__(self, vigia: VigiaDemora, registro: _Registro) -> None:
        self._vigia = vigia
        self._registro = registro
        self._fechada = False

    @property
    def decorrido(self) -> float:
        return max(0.0, self._vigia._agora() - self._registro.inicio)

    def atualizar(
        self,
        *,
        operacao: str | None = None,
        servico: str | None = None,
        item: str | None = None,
        motivo: str | None = None,
        tentativa: int | None = None,
        total_tentativas: int | None = None,
        proxima_em: float | None = None,
        validade: float | None = None,
    ) -> None:
        """Atualiza o que a linha mostra (motivo é código fechado)."""
        with self._vigia._trava:
            reg = self._registro
            if operacao is not None:
                reg.operacao = _limpo(operacao) or reg.operacao
            if servico is not None:
                reg.servico = _limpo(servico, 40)
            if item is not None:
                reg.item = _limpo(item)
            if motivo is not None:
                reg.motivo = _motivo_codigo(motivo)
            if tentativa is not None:
                reg.tentativa = max(1, int(tentativa))
            if total_tentativas is not None:
                reg.total_tentativas = max(1, int(total_tentativas))
            if proxima_em is not None:
                reg.espera_total = max(0.0, float(proxima_em))
                reg.espera_ate = self._vigia._agora() + reg.espera_total
            if validade is not None:
                reg.validade_ate = self._vigia._agora() + max(0.0, float(validade))
        self._vigia.tick()

    def registrar_bytes(self) -> None:
        """Bytes fluindo: a barra anda e o postfix some."""
        with self._vigia._trava:
            self._registro.ultimo_byte = self._vigia._agora()

    def postfix(self) -> str:
        return self._vigia._postfix(self._registro)

    def concluir(self, *, falhou: bool = False) -> float:
        """Fecha a espera; devolve o decorrido. Idempotente."""
        if self._fechada:
            return self.decorrido
        self._fechada = True
        return self._vigia._fechar(self._registro, falhou=falhou)

    def __enter__(self) -> EsperaDemora:
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        valor: BaseException | None,
        _rastro: TracebackType | None,
    ) -> None:
        self.concluir(falhou=tipo is not None)

    async def __aenter__(self) -> EsperaDemora:
        self._vigia._garantir_tarefa()
        return self

    async def __aexit__(
        self,
        tipo: type[BaseException] | None,
        valor: BaseException | None,
        _rastro: TracebackType | None,
    ) -> None:
        self.concluir(falhou=tipo is not None)


class VigiaDemora:
    """Registro de esperas + desenho das linhas (ver docstring do módulo)."""

    def __init__(self, config: ConfigDemora | None = None) -> None:
        self.config = config or ConfigDemora()
        self._trava = threading.Lock()
        self._ativos: dict[int, _Registro] = {}
        self._proximo_id = 0
        self._historico: list[_Registro] = []  # esperas >= permanente
        self._duracoes: list[float] = []
        self._linha_viva = False
        # Slot físico único da linha viva (demora x etapa da UI) e o
        # estado da tela p/ o respiro exato: "desconhecido" (nada
        # registrado), "conteudo"/"branco"/"parcial" (última saída
        # permanente), "viva" (slot ocupado, cursor nele),
        # "slot_limpo" (slot apagado no lugar, branco antes dele já
        # existe) e "demora_permanente" (bloco [!] recém-impresso).
        self._slot_dono: str | None = None
        self._estado_tela = "desconhecido"
        # Última permanente/slot dentro de bloco aberto (faixa):
        # sem branco interno, respiro só entre blocos/painel.
        self._em_bloco = False
        self._ultima_viva_em = 0.0
        self._ultimo_permanente_em: float | None = None
        self._tarefa: asyncio.Task[None] | None = None
        self._tarefa_loop: asyncio.AbstractEventLoop | None = None
        self._armado_ate = 0.0

    # -- superfície resolvida -------------------------------------------
    def _agora(self) -> float:
        return float(self.config.relogio())

    def _largura_tty_viva(self) -> int | None:
        """Colunas reais do terminal agora (stderr, depois stdout)."""
        for fluxo in (sys.stderr, sys.stdout):
            try:
                if fluxo.isatty():
                    colunas = os.get_terminal_size(fluxo.fileno()).columns
                    if colunas > 0:
                        return colunas
            except Exception:
                continue
        return None

    def _largura(self) -> int:
        # A janela viva vence: shutil.get_terminal_size() prefere
        # COLUMNS ao TTY, e COLUMNS/largura do boot podem estar
        # maiores que a janela atual no a-Shell/iPad (Split View,
        # rotação, teclado) -- linha maior que a janela quebra
        # fisicamente, o "\r" cai na segunda linha física e cada
        # redesenho deixa a anterior permanente (duplicação). Teto
        # configurado menor continua valendo; piso baixo de
        # propósito: piso acima da janela também quebraria a linha.
        candidatas: list[int] = []
        if self.config.largura:
            candidatas.append(int(self.config.largura))
        if self._tty():
            viva = self._largura_tty_viva()
            if viva:
                candidatas.append(viva)
        if candidatas:
            return max(8, min(candidatas))
        try:
            return max(8, shutil.get_terminal_size().columns)
        except Exception:
            return 80

    def _tty(self) -> bool:
        if self.config.tty is not None:
            return bool(self.config.tty)
        try:
            return bool(sys.stderr.isatty())
        except Exception:
            return False

    def _cor(self) -> bool:
        if self.config.cor is not None:
            return bool(self.config.cor)
        return _detectar_cor(self._tty())

    def _unicode(self) -> bool:
        if self.config.unicode is not None:
            return bool(self.config.unicode)
        return _detectar_unicode()

    def _escrever(self, texto: str) -> None:
        if self.config.escrever is not None:
            self.config.escrever(texto)
            return
        with contextlib.suppress(Exception):
            sys.stderr.write(texto)
            sys.stderr.flush()

    def _emitir_evento(self, evento: EventoDemora) -> None:
        if self.config.eventos is not None:
            with contextlib.suppress(Exception):
                self.config.eventos(evento.como_dict())

    # -- slot único da linha viva (demora x etapa) -------------------------
    def estado_linha_viva(self) -> str:
        """Estado da tela p/ o respiro (ver ``_estado_tela`` no init)."""
        return self._estado_tela

    def dono_linha_viva(self) -> str:
        """Quem ocupa o slot vivo (``demora``/``etapa``/``""``).

        A vigia de faixa aberta da UI cede o slot quando a demora
        já nomeia espera/motivo: uma linha viva só, nunca duas
        disputando a mesma linha física.
        """
        return self._slot_dono or ""

    def assumir_linha_viva(self, dono: str = "etapa", *, em_bloco: bool | None = None) -> str:
        """Ocupa o slot vivo e devolve o prefixo a escrever antes do texto.

        Quem chama escreve ``prefixo + texto`` (sem ``"\\n"`` final) na
        própria superfície (stdout da etapa, stderr da demora -- o
        mesmo terminal). Slot já ocupado/limpo ou branco já impresso:
        prefixo só apaga no lugar (``"\\r\\033[K"``), um branco antes
        já existe e nada salta. Conteúdo permanente colado: um
        ``"\\n"`` abre o branco exato antes do slot. Saída parcial
        (sem quebra): termina a linha e abre o branco. Assumir pela
        etapa apaga a marca da demora (a linha dela não está mais na
        tela; o tick redesenha por cima no mesmo slot, sem duplicar).
        ``em_bloco`` (bloco de faixa aberto, ``Baixando`` já na tela):
        sem branco interno -- a viva nasce colada na linha seguinte
        do bloco e a permanente que a substitui fica na mesma linha;
        o respiro só volta entre blocos/painel. ``None`` mantém o
        contexto registrado pela última saída permanente.
        """
        if em_bloco is not None:
            self._em_bloco = bool(em_bloco)
        if self._estado_tela in ("viva", "slot_limpo", "branco"):
            prefixo = "\r\033[K"
        elif self._estado_tela == "parcial":
            prefixo = "\n\r\033[K" if self._em_bloco else "\n\n\r\033[K"
        elif self._em_bloco and self._estado_tela in ("conteudo", "demora_permanente"):
            prefixo = "\r\033[K"  # colada no bloco, sem branco interno
        else:  # conteudo, demora_permanente, desconhecido
            prefixo = "\n\r\033[K"
        if dono != "demora":
            self._linha_viva = False
        self._slot_dono = dono
        self._estado_tela = "viva"
        return prefixo

    def limpar_slot_vivo(self) -> str:
        """Libera o slot sem escrever; devolve o estado anterior.

        ``"viva"`` = há linha física p/ quem chama apagar no lugar
        (``"\\r\\033[K"``, sem avançar); ``"slot_limpo"`` = slot já
        apagado, a próxima saída permanente ocupa o lugar dele.
        Outro estado = nenhum slot, nada a apagar.
        """
        anterior = self._estado_tela
        if anterior in ("viva", "slot_limpo"):
            self._linha_viva = False
            self._slot_dono = None
            self._estado_tela = "slot_limpo"
            # Redesenho imediato no próximo tick: quem limpa p/
            # imprimir permanente não deixa a espera muda por ~1 s.
            self._ultima_viva_em = 0.0
        return anterior

    def registrar_saida_permanente(
        self, *, ultima_vazia: bool, parcial: bool = False, em_bloco: bool = False
    ) -> None:
        """Registra a última saída permanente (respiro do próximo slot).

        ``em_bloco``: a permanente faz parte de bloco aberto (faixa
        ``Baixando``...``Concluído``); a próxima viva/permanente da
        demora nasce colada, sem branco interno.
        """
        self._em_bloco = bool(em_bloco)
        if parcial:
            self._estado_tela = "parcial"
        elif ultima_vazia:
            self._estado_tela = "branco"
        else:
            self._estado_tela = "conteudo"
        self._slot_dono = None
        self._linha_viva = False

    def reiniciar_linha_viva(self) -> None:
        """Esquece slot/estado da tela (boot novo no mesmo processo)."""
        self._linha_viva = False
        self._slot_dono = None
        self._estado_tela = "desconhecido"
        self._em_bloco = False
        self._ultima_viva_em = 0.0

    # -- registro ---------------------------------------------------------
    def iniciar(
        self,
        operacao: str,
        *,
        servico: str = "",
        item: str = "",
        motivo: str = "aguardando",
        tentativa: int | None = None,
        total_tentativas: int | None = None,
        espera_conhecida: float | None = None,
        aguardando_usuario: bool = False,
        validade: float | None = None,
    ) -> EsperaDemora:
        agora = self._agora()
        registro = _Registro(
            operacao=_limpo(operacao) or "aguardando",
            servico=_limpo(servico, 40),
            item=_limpo(item),
            motivo=_motivo_codigo(motivo),
            inicio=agora,
            tentativa=tentativa,
            total_tentativas=total_tentativas,
            aguardando_usuario=bool(aguardando_usuario),
        )
        if espera_conhecida is not None:
            registro.espera_total = max(0.0, float(espera_conhecida))
            registro.espera_ate = agora + registro.espera_total
        if validade is not None:
            registro.validade_ate = agora + max(0.0, float(validade))
        with self._trava:
            self._proximo_id += 1
            self._ativos[self._proximo_id] = registro
        self.tick()
        return EsperaDemora(self, registro)

    def _fechar(self, registro: _Registro, *, falhou: bool) -> float:
        agora = self._agora()
        decorrido = max(0.0, agora - registro.inicio)
        with self._trava:
            for chave, valor in list(self._ativos.items()):
                if valor is registro:
                    del self._ativos[chave]
            # Download longo com bytes fluindo o tempo todo não é
            # espera longa: sem stall observado, nada de histórico/
            # resumo/fechamento só pela duração total.
            fluxo_sem_stall = registro.ultimo_byte is not None and not registro.teve_stall
            if (
                decorrido >= self.config.limiar_permanente
                and not registro.aguardando_usuario
                and not fluxo_sem_stall
            ):
                self._historico.append(registro)
                self._duracoes.append(decorrido)
            restantes = bool(self._ativos)
            if not restantes:
                # Limite de repetição é do grupo em andamento: grupo
                # novo (pausa sequencial seguinte) avisa de novo.
                self._ultimo_permanente_em = None
        limiar_emissao = self.config.limiar_quiet if self.config.quiet else self.config.limiar_permanente
        with self._trava:
            grupo_restante = any(r.agregado for r in self._ativos.values())
        if registro.agregado and grupo_restante:
            pass  # fechamento do grupo sai uma vez, no último que terminar
        elif registro.permanente_em is not None or (
            decorrido >= limiar_emissao
            and not registro.aguardando_usuario
            and not (registro.ultimo_byte is not None and not registro.teve_stall)
        ):
            rotulo = "Encerrada" if not falhou else "Interrompida"
            self._linha_permanente(registro, agora, rotulo=rotulo, tipo="fechamento")
        elif self._linha_viva and not restantes:
            self._limpar_viva()
        if restantes:
            self.tick()
        return decorrido

    # -- desenho ----------------------------------------------------------
    def _texto(
        self,
        registro: _Registro,
        agora: float,
        *,
        rotulo: str = "",
        esperas: int = 1,
        fechamento: bool = False,
    ) -> str:
        """Linha curta ``Rótulo: provedor · tempo`` (sem título/item).

        ``rotulo`` troca a etapa (fechamento), ``esperas`` > 1 agrega
        o paralelo na mais antiga e ``fechamento`` mostra o total
        decorrido em vez de contagem regressiva/validade. O limite já
        desconta prefixo (``[*] ``/``[!] ``) e a última coluna.
        """
        decorrido = max(0.0, agora - registro.inicio)
        etapa, detalhe = _etapa_curta(registro.operacao, registro.servico, registro.motivo)
        if esperas > 1:
            rotulo = f"{esperas} esperas"
            if etapa != "Aguardando" and detalhe != "aguardando":
                detalhe = f"{etapa} {detalhe}"
            elif detalhe == "aguardando":
                detalhe = etapa
        elif rotulo:
            # Fechamento: etapa+provedor viram o detalhe, uma vez só.
            if etapa != "Aguardando" and detalhe != "aguardando":
                detalhe = f"{etapa} {detalhe}"
            elif detalhe == "aguardando":
                detalhe = etapa
        else:
            rotulo = etapa
        extras: list[str] = []
        if not fechamento:
            curto = _MOTIVOS_CURTOS.get(registro.motivo)
            if registro.motivo in {"banco", "trava"} and etapa in {"Biblioteca", "Trava", "Relatório"}:
                curto = None  # a etapa já diz onde travou
            if curto and curto != detalhe and curto not in detalhe:
                extras.append(curto)
            if registro.tentativa:
                if registro.total_tentativas:
                    extras.append(f"{registro.tentativa}/{registro.total_tentativas}")
                else:
                    extras.append(f"tentativa {registro.tentativa}")
        if fechamento:
            tempo = _duracao(decorrido)
        elif registro.validade_ate is not None:
            tempo = f"válido {_duracao(max(0.0, registro.validade_ate - agora))}"
        elif registro.espera_ate is not None and registro.espera_ate > agora:
            tempo = f"tenta em {_duracao(registro.espera_ate - agora)}"
        else:
            tempo = _duracao(decorrido)
        limite = max(1, self._largura() - 1 - 4)
        return _montar_curta(rotulo, detalhe, extras, tempo, limite, unicode=self._unicode())

    def _decorar(self, texto: str, *, permanente: bool) -> str:
        if not self._unicode():
            texto = _sem_acento(texto)
        prefixo = "[!] " if permanente else "[*] "
        texto = texto.removeprefix("[*] ").removeprefix("[!] ")
        # Rótulo antes de ':' em accent, resto na cor padrão (regra
        # das telas), na viva e na permanente igual.
        if ": " in texto:
            cabeca, resto = texto.split(": ", 1)
            rotulo = f"{prefixo}{cabeca}: "
        else:
            rotulo, resto = prefixo, texto
        # A linha NUNCA pode ocupar a última coluna: terminal que
        # avança ao escrever nela (a-Shell) quebra a linha, o próximo
        # "\r" cai na linha seguinte e cada redesenho vira uma linha
        # permanente repetida de "Aguardando" (foto 2026-12-26). O
        # prefixo conta na largura -- era ele que estourava. O _texto
        # já monta curto cabendo; aqui é só a rede de segurança p/
        # resumo/rótulo longo, preservando o tempo no fim do resto.
        limite = max(1, self._largura() - 1)
        if _largura_celulas(rotulo) > limite - 8:
            rotulo = _cortar_celulas(rotulo, max(4, limite - 8), unicode=self._unicode())
        resto = _truncar_celulas(resto, max(1, limite - _largura_celulas(rotulo)), unicode=self._unicode())
        if self._cor() and self._tty():
            escape = _escape_accent(self.config.accent)
            if escape:
                return f"{escape}{rotulo}{_RESET}{resto}"
        return f"{rotulo}{resto}"

    def _limpar_viva(self, *, somente_propria: bool = True) -> None:
        """Apaga a linha viva no lugar, sem avançar (sem salto/branco a mais).

        ``somente_propria`` (tick/fim da espera): se a etapa assumiu o
        slot, a linha na tela é dela e fica. Sem ela (permanente da
        demora, limpeza pública): apaga quem estiver no slot, que a
        próxima saída permanente ocupa o lugar dele.
        """
        if somente_propria and self._slot_dono != "demora":
            self._linha_viva = False
            return
        if self._estado_tela == "viva" and self._tty() and not self.config.json_modo:
            self._escrever("\r\033[K")
        self.limpar_slot_vivo()

    def limpar_linha_viva(self) -> None:
        """Limpa a linha transitória antes de uma linha permanente.

        Sem isto, o print permanente (stdout) cola no fim da linha
        viva (stderr, sem "\n") e confirma as duas na mesma linha
        física -- o "[10/20] Baixando" grudado no "Aguardando" da
        foto. Apaga no lugar, sem avançar: a permanente ocupa o slot
        (um branco antes, já existente) e a espera continua
        registrada, redesenhando no tick seguinte com um branco
        abaixo da permanente: uma linha só, sempre.
        """
        self._limpar_viva(somente_propria=False)

    def _linha_permanente(
        self,
        registro: _Registro,
        agora: float,
        *,
        rotulo: str = "",
        tipo: str = "permanente",
        esperas: int = 1,
    ) -> None:
        registro.avisou = True
        evento = EventoDemora(
            tipo=tipo,
            operacao=registro.operacao,
            servico=registro.servico,
            item=registro.item,
            motivo=registro.motivo,
            decorrido_s=max(0.0, agora - registro.inicio),
            tentativa=registro.tentativa,
            total_tentativas=registro.total_tentativas,
            proxima_em_s=(max(0.0, registro.espera_ate - agora) if registro.espera_ate else None),
            esperas=esperas,
        )
        self._emitir_evento(evento)
        if self.config.json_modo or self.config.atalho or not self.config.ativo:
            return
        texto = self._texto(registro, agora, rotulo=rotulo, esperas=esperas, fechamento=tipo == "fechamento")
        self._escrever_permanente(self._decorar(texto, permanente=True))

    def _escrever_permanente(self, linha: str) -> None:
        """Permanente da demora com respiro exato (só em TTY; pipe intacto).

        Slot vivo/limpo ou branco já impresso: ocupa o lugar, um
        branco antes já existe. Conteúdo colado registrado pela UI:
        um branco antes. Bloco de permanentes da demora seguido:
        sem branco entre elas. Estado desconhecido (nenhuma saída
        registrada): sem inventar branco no topo da tela.
        """
        if not self._tty():
            self._escrever(linha + "\n")
            return
        if self._estado_tela in ("viva", "slot_limpo"):
            self._limpar_viva(somente_propria=False)
            prefixo = ""
        elif self._estado_tela == "conteudo":
            prefixo = "" if self._em_bloco else "\n"
        elif self._estado_tela == "parcial":
            prefixo = "\n" if self._em_bloco else "\n\n"
        else:  # branco, demora_permanente, desconhecido
            prefixo = ""
        self._escrever(prefixo + linha + "\n")
        self._slot_dono = None
        self._linha_viva = False
        self._estado_tela = "demora_permanente"

    def _postfix(self, registro: _Registro) -> str:
        if registro.ultimo_byte is None:
            return ""
        sem = self._agora() - registro.ultimo_byte
        if sem < self.config.limiar_viva:
            return ""
        sep = " · " if self._unicode() else " | "
        texto = f"sem dados{sep}{_duracao(sem)}"
        return texto if self._unicode() else _sem_acento(texto)

    # -- vigia ------------------------------------------------------------
    def tick(self, agora: float | None = None) -> None:
        """Redesenha o que venceu; barato e seguro de chamar sempre."""
        if not self.config.ativo or self.config.atalho:
            return
        instante = self._agora() if agora is None else float(agora)
        with self._trava:
            ativos = list(self._ativos.values())
        if not ativos:
            self._limpar_viva()
            return
        limiar = self.config.limiar_quiet if self.config.quiet else self.config.limiar_viva
        permanente = self.config.limiar_quiet if self.config.quiet else self.config.limiar_permanente
        devidos: list[_Registro] = []
        for registro in ativos:
            # Bytes fluindo não é demora: a árvore/barra já é o
            # progresso (desenho aprovado). Só stall/retry -- sem
            # byte novo há >= limiar -- ganha linha "Aguardando".
            if registro.ultimo_byte is not None and instante - registro.ultimo_byte < self.config.limiar_viva:
                continue
            decorrido = instante - registro.inicio
            conhecida = (
                registro.espera_total >= self.config.limiar_conhecida
                and registro.espera_ate is not None
                and instante < registro.espera_ate
            )
            if (conhecida and not self.config.quiet) or decorrido >= limiar:
                devidos.append(registro)
        # Permanente: aos 30 s (60 no quiet), depois <= 1/min -- um
        # aviso só para o grupo paralelo, com limite compartilhado.
        atrasados = [
            r
            for r in ativos
            if not r.aguardando_usuario
            and instante - r.inicio >= permanente
            and not (r.ultimo_byte is not None and instante - r.ultimo_byte < self.config.limiar_viva)
        ]
        if atrasados and (
            self._ultimo_permanente_em is None
            or instante - self._ultimo_permanente_em >= _INTERVALO_PERMANENTE_S
        ):
            self._ultimo_permanente_em = instante
            for registro in atrasados:
                registro.permanente_em = instante
                registro.agregado = len(atrasados) > 1
            mais_antiga = min(atrasados, key=lambda r: r.inicio)
            self._linha_permanente(mais_antiga, instante, esperas=len(atrasados))
        if not devidos:
            # Nada devido (ex.: bytes voltaram a fluir): a linha viva
            # anterior some em vez de ficar velha na tela.
            self._limpar_viva()
            return
        if self.config.json_modo:
            # Evento só no canal de eventos, no máximo 1x/s no agregado.
            if instante - self._ultima_viva_em >= 1.0:
                self._ultima_viva_em = instante
                mais_antiga = min(devidos, key=lambda r: r.inicio)
                self._emitir_evento(
                    EventoDemora(
                        tipo="aviso",
                        operacao=mais_antiga.operacao,
                        servico=mais_antiga.servico,
                        item=mais_antiga.item,
                        motivo=mais_antiga.motivo,
                        decorrido_s=max(0.0, instante - mais_antiga.inicio),
                        tentativa=mais_antiga.tentativa,
                        total_tentativas=mais_antiga.total_tentativas,
                        proxima_em_s=(
                            max(0.0, mais_antiga.espera_ate - instante)
                            if mais_antiga.espera_ate is not None
                            else None
                        ),
                        esperas=len(devidos),
                    )
                )
            return
        if not self._tty():
            return  # pipe/log: só permanentes, sem transitória nem ANSI
        if instante - self._ultima_viva_em < 0.9 and self._linha_viva:
            return
        self._ultima_viva_em = instante
        mais_antiga = min(devidos, key=lambda r: r.inicio)
        texto = self._texto(mais_antiga, instante, esperas=len(devidos))
        for registro in devidos:
            registro.avisou = True
            if registro.ultimo_byte is not None:
                registro.teve_stall = True
        linha = self._decorar(texto, permanente=False)
        # Slot único: se a etapa está na tela, a demora atualiza por
        # cima no mesmo lugar (nunca termina a etapa e abre outra
        # linha abaixo); se há branco/slot limpo, sem branco novo.
        prefixo = self.assumir_linha_viva("demora")
        self._escrever(prefixo + linha)
        self._linha_viva = True

    def _garantir_tarefa(self) -> None:
        """Uma tarefa do laço principal (sem thread nova) enquanto há espera."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        # Carência: quem arma (executor) registra a espera no worker
        # um instante depois; sem ela a tarefa via zero ativos e morria.
        self._armado_ate = time.monotonic() + 5.0
        if self._tarefa is not None and not self._tarefa.done() and self._tarefa_loop is loop:
            return
        self._tarefa_loop = loop
        tarefa = loop.create_task(self._vigiar_loop())
        self._tarefa = tarefa

        def _ao_encerrar(encerrada: asyncio.Task[None]) -> None:
            # Cancelada antes do primeiro passo, o corpo nem roda:
            # sem isto a viva ficava congelada/marcada p/ sempre.
            if self._tarefa is encerrada:
                self._tarefa = None
            if encerrada.cancelled():
                with contextlib.suppress(Exception):
                    self._limpar_viva()

        tarefa.add_done_callback(_ao_encerrar)

    async def _vigiar_loop(self) -> None:
        try:
            while True:
                with self._trava:
                    tem = bool(self._ativos)
                if not tem and time.monotonic() >= self._armado_ate:
                    return
                # Tick falhou: a vigia sobrevive, display não congela.
                with contextlib.suppress(Exception):
                    self.tick()
                await asyncio.sleep(min(1.0, max(0.05, self.config.limiar_viva)))
        except asyncio.CancelledError:
            # Timeout/cancelamento da vigia não deixa linha viva
            # congelada na tela nem slot preso: limpa a própria e
            # a próxima espera recria a tarefa (_garantir_tarefa).
            with contextlib.suppress(Exception):
                self._limpar_viva()
            return
        finally:
            if self._tarefa is asyncio.current_task():
                self._tarefa = None

    # -- esperas conhecidas -------------------------------------------------
    def dormir_sync(self, segundos: float, espera: EsperaDemora | None = None) -> None:
        """Dorme em fatias <= 1 s tickando (cooldown/retry/pausa síncronos)."""
        restante = max(0.0, float(segundos))
        if espera is not None:
            espera.atualizar(proxima_em=restante)
        while restante > 0:
            fatia = min(1.0, restante)
            time.sleep(fatia)
            restante -= fatia
            self.tick()

    async def dormir_async(self, segundos: float, espera: EsperaDemora | None = None) -> None:
        restante = max(0.0, float(segundos))
        if espera is not None:
            espera.atualizar(proxima_em=restante)
        self._garantir_tarefa()
        while restante > 0:
            fatia = min(1.0, restante)
            await asyncio.sleep(fatia)
            restante -= fatia
            self.tick()

    # -- resumo -------------------------------------------------------------
    def resumo(self) -> list[str]:
        """Esperas >= 30 s agrupadas por serviço/motivo/total (resumo final)."""
        grupos: dict[tuple[str, str], list[float]] = {}
        for registro, duracao in zip(self._historico, self._duracoes, strict=False):
            etapa, detalhe = _etapa_curta(registro.operacao, registro.servico, registro.motivo)
            nome = detalhe if etapa == "Aguardando" or detalhe == "aguardando" else f"{etapa} {detalhe}"
            if detalhe == "aguardando":
                nome = etapa
            chave = (nome, registro.motivo)
            grupos.setdefault(chave, []).append(duracao)
        linhas = []
        for (nome, motivo), duracoes in sorted(grupos.items()):
            curto = _MOTIVOS_CURTOS.get(motivo)
            extras = [curto] if curto and curto not in nome else []
            tempo = _duracao(sum(duracoes))
            if len(duracoes) > 1:
                tempo = f"total {tempo} · {len(duracoes)}x"
            limite = max(1, self._largura() - 1 - 4)
            linhas.append(
                _montar_curta(
                    "Espera longa",
                    nome,
                    extras,
                    tempo,
                    limite,
                    unicode=self._unicode(),
                    rotulo_curto="Espera",
                    tempo_curto=_duracao(sum(duracoes)),
                )
            )
        return linhas

    def emitir_resumo(self) -> list[str]:
        linhas = self.resumo()
        for linha in linhas:
            self._emitir_evento(EventoDemora("resumo", linha, "", "", "aguardando", 0.0))
            if not self.config.json_modo and not self.config.atalho and self.config.ativo:
                self._escrever_permanente(self._decorar(linha, permanente=True))
        return linhas

    @contextlib.contextmanager
    def vigiar(self, operacao: str, **kwargs: Any) -> Iterator[EsperaDemora]:
        espera = self.iniciar(operacao, **kwargs)
        try:
            yield espera
        except BaseException:
            espera.concluir(falhou=True)
            raise
        else:
            espera.concluir()

    @contextlib.asynccontextmanager
    async def vigiar_async(self, operacao: str, **kwargs: Any):
        espera = self.iniciar(operacao, **kwargs)
        self._garantir_tarefa()
        try:
            yield espera
        except BaseException:
            espera.concluir(falhou=True)
            raise
        else:
            espera.concluir()


# ---------------------------------------------------------------------------
# Vigia padrão do processo (o que o núcleo instrumenta por dentro)
# ---------------------------------------------------------------------------

_PADRAO: VigiaDemora | None = None
_TRAVA_PADRAO = threading.Lock()


def _config_do_ambiente() -> ConfigDemora:
    modo = os.environ.get("ULTRA_CORE_DEMORA", "").strip().lower()
    return ConfigDemora(
        ativo=modo not in {"off", "0", "nao", "não", "false"},
        quiet=modo == "quiet",
        json_modo=modo == "json",
    )


def vigia_padrao() -> VigiaDemora:
    global _PADRAO
    with _TRAVA_PADRAO:
        if _PADRAO is None:
            _PADRAO = VigiaDemora(_config_do_ambiente())
        return _PADRAO


def configurar_demora(**kwargs: Any) -> VigiaDemora:
    """Configura a superfície do vigia padrão (uma vez, no boot).

    Aceita os campos de :class:`ConfigDemora`: ``accent``, ``largura``,
    ``tty``, ``cor``, ``unicode``, ``quiet``, ``json_modo``, ``atalho``,
    ``ativo``, ``escrever``, ``eventos``. Devolve o vigia.
    """
    vigia = vigia_padrao()
    for chave, valor in kwargs.items():
        if not hasattr(vigia.config, chave):
            raise TypeError(f"configuração de demora desconhecida: {chave}")
        setattr(vigia.config, chave, valor)
    return vigia


def reiniciar_demora_para_testes() -> None:
    global _PADRAO
    with _TRAVA_PADRAO:
        _PADRAO = None


def vigiar(operacao: str, **kwargs: Any):
    """Contexto síncrono no vigia padrão: ``with vigiar(...) as espera:``."""
    return vigia_padrao().vigiar(operacao, **kwargs)


def vigiar_async(operacao: str, **kwargs: Any):
    """Contexto assíncrono no vigia padrão (tarefa no laço principal)."""
    return vigia_padrao().vigiar_async(operacao, **kwargs)


def dormir_sync(segundos: float, espera: EsperaDemora | None = None) -> None:
    vigia_padrao().dormir_sync(segundos, espera)


async def dormir_async(segundos: float, espera: EsperaDemora | None = None) -> None:
    await vigia_padrao().dormir_async(segundos, espera)


def postfix_sem_dados(ultimo_byte_em: float | None, *, agora: float | None = None) -> str:
    """Postfix da barra sem bytes há >= 5 s (``sem dados · Xs``) ou ``""``."""
    if ultimo_byte_em is None:
        return ""
    instante = time.monotonic() if agora is None else float(agora)
    sem = instante - float(ultimo_byte_em)
    if sem < LIMIAR_LINHA_VIVA_S:
        return ""
    return f"sem dados · {_duracao(sem)}"


def formatar_espera(
    operacao: str,
    *,
    servico: str = "",
    item: str = "",
    motivo: str = "aguardando",
    decorrido: float = 0.0,
    tentativa: int | None = None,
    total_tentativas: int | None = None,
    proxima_em: float | None = None,
    largura: int = 80,
    unicode: bool = True,
) -> str:
    """Linha de espera curta e pura (sem ANSI), p/ adaptadores/testes.

    Mesmo formato da linha viva (``[*] Capa: Apple · 5s``), sem o
    ``item`` (título já visível na largada) e sem ocupar a última
    coluna: truncamento por células contando o prefixo.
    """
    vigia = VigiaDemora(ConfigDemora(largura=largura, tty=False, cor=False, unicode=unicode))
    registro = _Registro(
        operacao=_limpo(operacao) or "aguardando",
        servico=_limpo(servico, 40),
        item=_limpo(item),
        motivo=_motivo_codigo(motivo),
        inicio=0.0,
        tentativa=tentativa,
        total_tentativas=total_tentativas,
    )
    if proxima_em is not None:
        registro.espera_ate = float(decorrido) + float(proxima_em)
    texto = f"[*] {vigia._texto(registro, float(decorrido))}"
    if not unicode:
        texto = _sem_acento(texto)
    return _truncar_celulas(texto, max(1, largura - 1), unicode=unicode)


def tela_espera_atalho(
    servico: str = "",
    *,
    decorrido: float = 0.0,
    proxima_em: float | None = None,
    tentativa: int = 0,
    total_tentativas: int = 0,
) -> str:
    """Heartbeat do Atalho: texto puro, <= 32 caracteres, sem ANSI/JSON."""
    from ultra_core.atalho import tela_espera

    if proxima_em is not None and proxima_em > 0:
        return tela_espera(segundos=round(proxima_em))
    return tela_espera(
        programa=_limpo(servico, 20),
        tentativa=tentativa,
        tentativas=total_tentativas,
        segundos=0,
    )


def limpar_linha_viva() -> None:
    """Limpa a linha viva do vigia padrão (antes de linha permanente)."""
    vigia_padrao().limpar_linha_viva()


def assumir_linha_viva(dono: str = "etapa", *, em_bloco: bool | None = None) -> str:
    """Ocupa o slot vivo do vigia padrão; devolve o prefixo a escrever.

    É a porta da etapa (``step_inline`` da UI) p/ dividir a mesma
    linha física com a demora: escrever ``prefixo + texto`` sem
    quebra final, no máximo largura do terminal menos uma coluna.
    """
    return vigia_padrao().assumir_linha_viva(dono, em_bloco=em_bloco)


def limpar_slot_vivo() -> str:
    """Libera o slot do vigia padrão sem escrever; devolve o estado anterior."""
    return vigia_padrao().limpar_slot_vivo()


def estado_linha_viva() -> str:
    """Estado da tela do vigia padrão (respiro da linha viva)."""
    return vigia_padrao().estado_linha_viva()


def dono_linha_viva() -> str:
    """Dono do slot vivo do vigia padrão (``demora``/``etapa``/``""``)."""
    return vigia_padrao().dono_linha_viva()


def registrar_saida_permanente(*, ultima_vazia: bool, parcial: bool = False, em_bloco: bool = False) -> None:
    """Registra a última saída permanente no vigia padrão (respiro exato)."""
    vigia_padrao().registrar_saida_permanente(ultima_vazia=ultima_vazia, parcial=parcial, em_bloco=em_bloco)


def reiniciar_linha_viva() -> None:
    """Esquece slot/estado da tela do vigia padrão (boot novo)."""
    vigia_padrao().reiniciar_linha_viva()


def resumo_esperas() -> list[str]:
    """Linhas do resumo final do vigia padrão (esperas >= 30 s)."""
    return vigia_padrao().resumo()
