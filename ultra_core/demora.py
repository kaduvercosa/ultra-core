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

Regras de exibição (linha viva aprovada em vídeo, 2026-12-27):

- Etapa (``imediata=True``: capa/letra/áudio/catálogo/identificar
  link/login): a viva nasce com a etapa em TTY, com spinner ASCII
  ``|/-\\`` e flush, atualizando etapa/provedor/tempo 1x/s
  (``[|] Capa: Apple · 0s``, ``[/] Letra: Musixmatch · 6s de
  15s`` com ``prazo``). Só sai substituída pela próxima linha
  permanente e repõe embaixo se a etapa continua
  (:func:`redesenhar_linha_viva`, que o terminal compartilhado
  chama após cada permanente). Sem índice/título duplicado: a
  largada/bloco já identificam; a viva é só etapa/provedor/tempo
  (e ``sem resposta``/``trocando de provedor`` quando valem).
  Espera genérica (trava/banco/HTTP solto) segue o limiar de 5 s
  para não piscar a cada acesso interno nem disputar a etapa --
  havendo etapa viva, a genérica não entra nem na contagem.
- ``· sem resposta`` aos ~18 s sem resposta/byte novo
  (:meth:`EsperaDemora.registrar_resposta`/
  :meth:`EsperaDemora.registrar_bytes` renovam o relógio; áudio
  fluindo nunca ganha o rótulo). Timeout de provedor:
  :meth:`EsperaDemora.trocar_provedor` mostra
  ``· trocando de provedor`` por 3 s e já nomeia o próximo,
  sem spam permanente. No TTY não há permanente de 30 s nem
  fechamento repetindo o que a viva já mostrou.
- Espera conhecida >= 4 s (Retry-After/cooldown/pausa configurada):
  avisa de imediato, com contagem regressiva curta
  (``tenta em 20s``), sem somar decorrido na mesma linha.
- Não-TTY/pipe/log: sem linha transitória nem ANSI; aí sim a
  permanente ``[!]`` aos 30 s (depois no máximo 1/min) e o
  fechamento curto são o sinal. :meth:`VigiaDemora.resumo` lista
  as esperas >= 30 s por serviço/motivo/total, também curto.
- Paralelo: uma viva agregada só (``2 esperas: Letra Musixmatch
  · 20s · sem resposta``), representante pela mais travada
  (trocando > sem resposta > letra/capa > demais > áudio
  fluindo), nunca uma linha por faixa. Postfix ``sem dados ·
  Xs`` (:func:`postfix_sem_dados`) segue p/ barra legada.
- Qualquer largura (inclusive iPhone estreito): a viva desce em
  linhas físicas alinhadas pela guia vertical (``  │ ``) sem
  cortar etapa/provedor/tempo/qualidade e sem ocupar a última
  coluna; a substituição apaga todas as linhas físicas, sem
  fantasma (79/60/48/40/37, CJK/combinantes/emoji com VS16).
  JSON: stdout intocado -- nada de texto, só evento estruturado
  (com item/motivo completos) no canal de eventos, nos limiares
  de sempre. ``quiet``: nada até 60 s. Atalho: nada aqui (o
  heartbeat/banner é dele, nunca do terminal).
  ``NO_COLOR``/sem Unicode: ASCII.
- Delegação (``udl`` -> programa dono): :func:`suspender_linha_viva`
  limpa e segura a viva do núcleo enquanto o filho é dono do
  terminal, para não duplicar a linha dele; ao voltar, repõe se
  a etapa do núcleo continua.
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
    async with vigiar_async("buscando capa", servico="Apple", item=album, imediata=True):
        ...
    with vigiar("buscando letra", servico="Musixmatch", imediata=True, prazo=15) as espera:
        espera.trocar_provedor("LrcRed")  # timeout: 3 s de "trocando de provedor"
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
from contextlib import AbstractContextManager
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
    "DURACAO_TROCANDO_PROVEDOR_S",
    "LIMIAR_ESPERA_CONHECIDA_S",
    "LIMIAR_LINHA_VIVA_S",
    "LIMIAR_PERMANENTE_S",
    "LIMIAR_QUIET_S",
    "LIMIAR_SEM_DADOS_S",
    "LIMIAR_SEM_RESPOSTA_S",
    "MOTIVOS",
    "QUADROS_SPINNER",
    "ConfigDemora",
    "EsperaDemora",
    "EventoDemora",
    "VigiaDemora",
    "configurar_demora",
    "dormir_async",
    "dormir_sync",
    "formatar_espera",
    "limpar_linha_viva",
    "motivo_de_status",
    "postfix_sem_dados",
    "quebrar_linha_viva",
    "redesenhar_linha_viva",
    "reiniciar_demora_para_testes",
    "resumo_esperas",
    "suspender_linha_viva",
    "tela_espera_atalho",
    "vigia_padrao",
    "vigiar",
    "vigiar_async",
]

# Espera genérica ganha a viva aos 5 s; etapa (``imediata=True``)
# nasce com ela. Sem resposta/byte há ~18 s ganha o rótulo, e o
# postfix da barra legada segue aos 5 s sem bytes.
LIMIAR_LINHA_VIVA_S = 5.0
LIMIAR_ESPERA_CONHECIDA_S = 4.0
LIMIAR_PERMANENTE_S = 30.0
LIMIAR_QUIET_S = 60.0
LIMIAR_SEM_RESPOSTA_S = 18.0
LIMIAR_SEM_DADOS_S = 5.0
DURACAO_TROCANDO_PROVEDOR_S = 3.0
QUADROS_SPINNER = "|/-\\"
_INTERVALO_PERMANENTE_S = 60.0

# Vocabulário fechado de motivos (código -> texto pt-BR exibido).
MOTIVOS: dict[str, str] = {
    "aguardando": "aguardando",
    "limite": "limite de requisições (429)",
    "servidor_instavel": "servidor instável (503)",
    "servidor_erro": "erro do servidor",
    "sem_resposta": "sem resposta",
    "trocando_provedor": "trocando de provedor",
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
    "trocando_provedor": "trocando de provedor",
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


def _celulas_caractere(caractere: str) -> int:
    """Células de um caractere solto (combinante/VS/ZWJ = 0)."""
    if unicodedata.combining(caractere) or caractere in "\u200d\ufe0e\ufe0f":
        return 0
    codigo = ord(caractere)
    if (
        0x1F000 <= codigo <= 0x1FAFF  # pictogramas/emoticons/bandeiras
        or 0x2600 <= codigo <= 0x27BF  # símbolos diversos e dingbats
        or codigo in (0x2B50, 0x2B55)
        or unicodedata.east_asian_width(caractere) in {"W", "F"}
    ):
        return 2
    return 1


def _agrupar_grafemas(texto: str) -> list[str]:
    """Agrupa base+combinantes/VS e sequências ZWJ num grafema só.

    Quebrar/cortar nunca separa combinante da base, VS16 do emoji
    nem parte uma sequência ZWJ (família/profissão) no meio.
    """
    grupos: list[str] = []
    for caractere in texto:
        if grupos and (
            unicodedata.combining(caractere)
            or caractere in "\u200d\ufe0e\ufe0f"
            or grupos[-1].endswith("\u200d")
        ):
            grupos[-1] += caractere
        else:
            grupos.append(caractere)
    return grupos


def _celulas_grafema(grafema: str) -> int:
    """Células de um grafema: VS16 promove emoji a 2 (``⬇️``/``❤️``)."""
    if "\u200d" in grafema:
        return 2  # sequência ZWJ exibe um pictograma só
    largura = max((_celulas_caractere(c) for c in grafema), default=0)
    if "\ufe0f" in grafema and largura == 1:
        return 2
    return largura


def _largura_celulas(texto: str) -> int:
    """Largura visível em células, sem ANSI (CJK/emoji=2, combinante=0)."""
    return sum(_celulas_grafema(g) for g in _agrupar_grafemas(_ANSI.sub("", texto)))


def quebrar_linha_viva(texto: str, largura: int, *, unicode: bool = True) -> list[str]:
    """Quebra a viva em linhas físicas sem cortar nada.

    Largura útil é ``largura - 1`` (nunca a última coluna: no
    a-Shell ela quebra sozinha e o redesenho vira permanente
    repetido). A continuação desce alinhada pela guia vertical
    (``  │ ``; ASCII ``  | ``), igual à árvore. CJK/emoji contam
    2 células, combinante/ZWJ 0 e nunca abrem linha; palavra
    maior que a tela parte entre linhas sem perder caractere.
    ANSI do rótulo (accent só até o ``:``) fica intacto na
    primeira linha. Aditiva: programa com núcleo antigo usa a
    quebra local dele como reserva.
    """
    limite = max(8, int(largura) - 1)
    bruto = str(texto or "")
    if not bruto:
        return []
    guia = "  │ " if unicode else "  | "
    linhas: list[str] = []
    atual = ""
    largura_atual = 0

    def fechar() -> None:
        nonlocal atual, largura_atual
        linhas.append(atual.rstrip())
        atual = guia
        largura_atual = _largura_celulas(guia)

    for palavra in bruto.split(" "):
        if not palavra:
            continue
        celulas = _largura_celulas(palavra)
        separador = 1 if atual.strip(" │|") else 0
        if largura_atual + separador + celulas <= limite:
            atual += (" " if separador else "") + palavra
            largura_atual += separador + celulas
            continue
        if separador:
            fechar()
        # Palavra que sozinha não cabe: parte por grafemas, sem
        # começar linha com combinante nem estourar com CJK/emoji.
        resto = palavra
        while resto:
            disponivel = limite - largura_atual
            corte = 0
            usadas = 0
            for grafema in _agrupar_grafemas(resto):
                celulas_grafema = _celulas_grafema(_ANSI.sub("", grafema))
                if usadas and usadas + celulas_grafema > disponivel:
                    break
                # Sequência ANSI colada no grafema não ocupa célula
                # e nunca é partida: avança junto com ele.
                while resto[corte : corte + 1] == "\x1b":
                    fim_ansi = _ANSI.match(resto, corte)
                    if fim_ansi is None:
                        break
                    corte = fim_ansi.end()
                corte += len(grafema)
                usadas += celulas_grafema
                if usadas >= disponivel:
                    break
            if not corte:  # grafema maior que o espaço: vai inteiro
                corte = len(_agrupar_grafemas(resto)[0])
            atual += resto[:corte]
            largura_atual += usadas
            resto = resto[corte:]
            if resto:
                fechar()
    if atual.strip(" │|"):
        linhas.append(atual.rstrip())
    return linhas or [bruto]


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
    if "baixando" in op or "download" in op or "audio" in op:
        return "Áudio", servico or "aguardando"
    if "identific" in op:
        return "Identificando", servico or "aguardando"
    if "catalogo" in op:
        return "Catálogo", servico or "aguardando"
    if "tags" in op or "etiqueta" in op:
        return "Tags", servico or "aguardando"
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


@dataclass
class ConfigDemora:
    """Superfície do vigia; quem chama traduz a própria CLI para isto."""

    accent: Any = None  # Accent da UI, "R;G;B" ou tupla RGB
    largura: int | None = None  # None = terminal (COLUMNS/shutil)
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
    limiar_sem_resposta: float = LIMIAR_SEM_RESPOSTA_S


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
    imediata: bool = False  # etapa: a viva nasce com ela (sem limiar)
    prazo: float | None = None  # orçamento da etapa ("6s de 15s")
    resposta_em: float = 0.0  # última resposta/byte/provedor novo
    trocando_ate: float | None = None  # "trocando de provedor" até aqui
    servico_pendente: str = ""  # próximo provedor, após a troca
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
        prazo: float | None = None,
        imediata: bool | None = None,
    ) -> None:
        """Atualiza o que a linha mostra (motivo é código fechado).

        ``servico`` novo é provedor novo: o relógio do ``sem
        resposta`` recomeça nele. ``prazo`` é o orçamento da etapa
        (``6s de 15s``); ``imediata`` promove a espera a etapa.
        """
        agora = self._vigia._agora()
        with self._vigia._trava:
            reg = self._registro
            if operacao is not None:
                reg.operacao = _limpo(operacao) or reg.operacao
            if servico is not None:
                novo = _limpo(servico, 40)
                if novo != reg.servico:
                    reg.resposta_em = agora
                reg.servico = novo
                reg.servico_pendente = ""
            if item is not None:
                reg.item = _limpo(item)
            if motivo is not None:
                reg.motivo = _motivo_codigo(motivo)
                if reg.motivo == "trocando_provedor":
                    reg.trocando_ate = agora + DURACAO_TROCANDO_PROVEDOR_S
                    reg.resposta_em = agora
            if tentativa is not None:
                reg.tentativa = max(1, int(tentativa))
            if total_tentativas is not None:
                reg.total_tentativas = max(1, int(total_tentativas))
            if proxima_em is not None:
                reg.espera_total = max(0.0, float(proxima_em))
                reg.espera_ate = agora + reg.espera_total
                # A tentativa nova só pode ficar sem resposta depois
                # de sair: o relógio começa no fim da regressiva.
                reg.resposta_em = reg.espera_ate
            if validade is not None:
                reg.validade_ate = agora + max(0.0, float(validade))
            if prazo is not None:
                reg.prazo = max(0.0, float(prazo)) or None
            if imediata is not None:
                reg.imediata = bool(imediata)
        self._vigia.tick(forcar=True)

    def trocar_provedor(self, novo_servico: str = "") -> None:
        """Timeout da fonte: ``· trocando de provedor`` por 3 s.

        O provedor antigo fica nomeado durante a troca; vencidos os
        3 s a viva já nomeia ``novo_servico`` (se dado) sem quem
        chama precisar acordar para isso, e o relógio do ``sem
        resposta`` é o da fonte nova. Sem linha permanente.
        """
        agora = self._vigia._agora()
        with self._vigia._trava:
            reg = self._registro
            reg.motivo = "trocando_provedor"
            reg.trocando_ate = agora + DURACAO_TROCANDO_PROVEDOR_S
            reg.servico_pendente = _limpo(novo_servico, 40)
            reg.resposta_em = agora
            reg.espera_ate = None
            reg.espera_total = 0.0
        self._vigia.tick(forcar=True)

    def registrar_resposta(self) -> None:
        """Resposta/progresso da fonte: o ``sem resposta`` some."""
        with self._vigia._trava:
            self._registro.resposta_em = self._vigia._agora()

    def registrar_bytes(self) -> None:
        """Bytes fluindo: a barra anda, o postfix e o sem-resposta somem."""
        agora = self._vigia._agora()
        with self._vigia._trava:
            self._registro.ultimo_byte = agora
            self._registro.resposta_em = agora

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
        self._linhas_viva = 0  # linhas físicas do bloco transitório
        self._quadro_spinner = 0
        self._suspensoes = 0  # delegado é dono do terminal
        self._ultima_viva_em = 0.0
        self._ultimo_permanente_em: float | None = None
        self._tarefa: asyncio.Task[None] | None = None
        self._tarefa_loop: asyncio.AbstractEventLoop | None = None
        self._armado_ate = 0.0

    # -- superfície resolvida -------------------------------------------
    def _agora(self) -> float:
        return float(self.config.relogio())

    def _largura(self) -> int:
        if self.config.largura:
            return max(20, int(self.config.largura))
        try:
            return max(20, shutil.get_terminal_size().columns)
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
        imediata: bool = False,
        prazo: float | None = None,
    ) -> EsperaDemora:
        """Registra a espera; ``imediata=True`` é etapa (viva já nasce).

        ``prazo`` é o orçamento da etapa em segundos, exibido como
        ``6s de 15s``. Aditivo: quem não passa nada mantém o limiar
        genérico de 5 s de sempre (compatível com núcleo antigo via
        detecção de recurso nos programas).
        """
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
            imediata=bool(imediata),
            prazo=(max(0.0, float(prazo)) or None) if prazo is not None else None,
            resposta_em=agora,
        )
        if espera_conhecida is not None:
            registro.espera_total = max(0.0, float(espera_conhecida))
            registro.espera_ate = agora + registro.espera_total
            registro.resposta_em = registro.espera_ate
        if validade is not None:
            registro.validade_ate = agora + max(0.0, float(validade))
        if registro.motivo == "trocando_provedor":
            registro.trocando_ate = agora + DURACAO_TROCANDO_PROVEDOR_S
        with self._trava:
            self._proximo_id += 1
            self._ativos[self._proximo_id] = registro
        self.tick(forcar=True)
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
            # No TTY a viva já contou tudo: _linha_permanente emite
            # só o evento e não imprime fechamento (sem spam). Em
            # pipe/quiet o fechamento é o sinal e sai impresso.
            rotulo = "Encerrada" if not falhou else "Interrompida"
            self._linha_permanente(registro, agora, rotulo=rotulo, tipo="fechamento")
        if restantes:
            # A próxima etapa/espera já entra com a viva no lugar.
            self.tick(forcar=True)
        elif self._linhas_viva:
            # Some só p/ a próxima permanente ocupar o lugar dela.
            self._limpar_viva()
        return decorrido

    # -- desenho ----------------------------------------------------------
    def _aplicar_troca(self, registro: _Registro, agora: float) -> None:
        """Vencida a troca, o provedor pendente vira o nomeado."""
        if registro.trocando_ate is not None and agora >= registro.trocando_ate:
            registro.trocando_ate = None
            if registro.motivo == "trocando_provedor":
                registro.motivo = "aguardando"
            if registro.servico_pendente:
                registro.servico = registro.servico_pendente
                registro.servico_pendente = ""

    def _trocando(self, registro: _Registro, agora: float) -> bool:
        return registro.trocando_ate is not None and agora < registro.trocando_ate

    def _sem_resposta(self, registro: _Registro, agora: float) -> bool:
        """~18 s sem resposta/byte novo (nunca em espera conhecida)."""
        if registro.aguardando_usuario or self._trocando(registro, agora):
            return False
        if registro.validade_ate is not None:
            return False
        if registro.espera_ate is not None and registro.espera_ate > agora:
            return False
        if registro.motivo == "sem_resposta":
            return True  # falha conhecida (408/425): já é o motivo
        return agora - registro.resposta_em >= self.config.limiar_sem_resposta

    def _texto(
        self,
        registro: _Registro,
        agora: float,
        *,
        rotulo: str = "",
        esperas: int = 1,
        fechamento: bool = False,
    ) -> str:
        """Linha lógica ``Rótulo: provedor · tempo`` (sem título/item).

        ``rotulo`` troca a etapa (fechamento), ``esperas`` > 1 agrega
        o paralelo na representante e ``fechamento`` mostra o total
        decorrido em vez de contagem regressiva/validade. Nada é
        cortado aqui: quem desenha quebra pela guia vertical sem
        perder etapa/provedor/tempo (ver :func:`quebrar_linha_viva`).
        """
        self._aplicar_troca(registro, agora)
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
            # Sem resposta/trocando vão DEPOIS do tempo, como no
            # desenho aprovado ("18s · sem resposta").
            if (
                curto
                and registro.motivo not in {"sem_resposta", "trocando_provedor"}
                and curto != detalhe
                and curto not in detalhe
            ):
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
        elif registro.prazo:
            tempo = f"{_duracao(decorrido)} de {_duracao(registro.prazo)}"
        else:
            tempo = _duracao(decorrido)
        sep = " · " if self._unicode() else " | "
        partes = [detalhe, *extras, tempo] if detalhe else [*extras, tempo]
        texto = f"{rotulo}: {sep.join(partes)}"
        if not fechamento and self._trocando(registro, agora):
            texto += f"{sep}trocando de provedor"
        elif not fechamento and self._sem_resposta(registro, agora):
            texto += f"{sep}sem resposta"
        return texto

    def _decorar(self, texto: str, *, permanente: bool, quadro: str = "|") -> str:
        """Prefixo + accent só até o ``:`` + quebra pela guia.

        A viva leva o spinner ASCII (``[|]``/``[/]``/``[-]``/``[\\]``);
        a permanente, ``[!]``. Nunca ocupa a última coluna e nunca
        corta: desce em linhas físicas alinhadas pela guia.
        """
        if not self._unicode():
            texto = _sem_acento(texto)
        prefixo = "[!] " if permanente else f"[{quadro}] "
        for velho in ("[*] ", "[!] ", "[|] ", "[/] ", "[-] ", "[\\] "):
            texto = texto.removeprefix(velho)
        if ": " in texto:
            cabeca, resto = texto.split(": ", 1)
            rotulo = f"{prefixo}{cabeca}:"
            corpo = f" {resto}"
        else:
            rotulo, corpo = prefixo.rstrip(), f" {texto}"
        if self._cor() and self._tty():
            escape = _escape_accent(self.config.accent)
            if escape:
                # Accent só até o ":" -- o espaço e o resto já são
                # da cor padrão do terminal.
                rotulo = f"{escape}{rotulo}{_RESET}"
        linhas = quebrar_linha_viva(rotulo + corpo, self._largura(), unicode=self._unicode())
        return "\n".join(linhas)

    def _apagar_viva(self) -> bool:
        """Apaga TODAS as linhas físicas da viva; cursor na primeira.

        O cursor está no fim da última linha escrita: apaga ela,
        sobe apagando cada continuação e termina na primeira,
        pronta p/ a permanente ou p/ o próximo bloco. Sem viva,
        nada escreve (e devolve ``False``).
        """
        if not self._linhas_viva:
            return False
        if self._tty() and not self.config.json_modo:
            partes = []
            for indice in range(self._linhas_viva - 1, -1, -1):
                partes.append("\r\033[K")
                if indice:
                    partes.append("\033[A")
            self._escrever("".join(partes))
        self._linhas_viva = 0
        return True

    def _limpar_viva(self) -> None:
        self._apagar_viva()
        # Redesenho imediato no próximo tick: quem limpa p/ imprimir
        # linha permanente não pode deixar a espera muda por ~1 s.
        self._ultima_viva_em = 0.0

    def limpar_linha_viva(self) -> None:
        """Limpa a viva antes de uma linha permanente.

        Sem isto, o print permanente (stdout) cola no fim da viva
        (stderr, sem "\n") e confirma as duas na mesma linha
        física. A espera continua registrada: quem imprime a
        permanente chama :meth:`redesenhar` em seguida e a viva
        repõe embaixo, se a etapa continua.
        """
        self._limpar_viva()

    def redesenhar(self) -> None:
        """Repõe a viva embaixo da permanente que acabou de sair."""
        self.tick(forcar=True)

    @contextlib.contextmanager
    def suspender(self) -> Iterator[None]:
        """Segura a viva enquanto outro programa é dono do terminal.

        Delegação do ``udl``: limpa a viva do núcleo antes de o
        filho herdar o terminal e não desenha nada (nem permanente)
        enquanto ele roda -- a linha dele é a única. Ao voltar,
        repõe se alguma etapa do núcleo continua. Eventos
        estruturados seguem no canal deles.
        """
        self._suspensoes += 1
        self._limpar_viva()
        try:
            yield
        finally:
            self._suspensoes = max(0, self._suspensoes - 1)
            if not self._suspensoes:
                self.tick(forcar=True)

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
        if self._suspensoes:
            return  # o delegado é dono do terminal: nada intercala
        if self._tty() and not self.config.quiet:
            # TTY com viva: permanente/fechamento só repetiriam o
            # que ela já mostrou (spam). Pipe/log/quiet imprimem.
            return
        self._limpar_viva()
        texto = self._texto(registro, agora, rotulo=rotulo, esperas=esperas, fechamento=tipo == "fechamento")
        self._escrever(self._decorar(texto, permanente=True) + "\n")
        self.tick(forcar=True)

    def _postfix(self, registro: _Registro) -> str:
        if registro.ultimo_byte is None:
            return ""
        sem = self._agora() - registro.ultimo_byte
        if sem < LIMIAR_SEM_DADOS_S:
            return ""
        sep = " · " if self._unicode() else " | "
        texto = f"sem dados{sep}{_duracao(sem)}"
        return texto if self._unicode() else _sem_acento(texto)

    def _prioridade(self, registro: _Registro, agora: float) -> tuple[int, float]:
        """Representante do paralelo: a mais travada manda na viva."""
        etapa, _detalhe = _etapa_curta(registro.operacao, registro.servico, registro.motivo)
        if self._trocando(registro, agora):
            nivel = 0
        elif self._sem_resposta(registro, agora):
            nivel = 1
        elif etapa in {"Letra", "Capa"}:
            nivel = 2
        elif etapa == "Áudio" and registro.ultimo_byte is not None and agora - registro.ultimo_byte < 5.0:
            nivel = 5  # áudio fluindo: a barra/árvore já conta
        elif etapa in {"Identificando", "Catálogo", "Login"}:
            nivel = 3
        else:
            nivel = 4
        return (nivel, registro.inicio)

    # -- vigia ------------------------------------------------------------
    def tick(self, agora: float | None = None, *, forcar: bool = False) -> None:
        """Redesenha o que venceu; barato e seguro de chamar sempre.

        ``forcar`` ignora o respiro de ~1 s entre redesenhos (nasce
        etapa, troca provedor, permanente acabou de sair e a viva
        repõe embaixo já, sem esperar o próximo segundo).
        """
        if not self.config.ativo or self.config.atalho:
            return
        instante = self._agora() if agora is None else float(agora)
        with self._trava:
            ativos = list(self._ativos.values())
        if not ativos:
            self._limpar_viva()
            return
        if self._suspensoes:
            self._limpar_viva()
            return
        for registro in ativos:
            self._aplicar_troca(registro, instante)
            # Stall observado (byte parou) entra no histórico mesmo
            # se o fluxo voltar depois.
            if registro.ultimo_byte is not None and instante - registro.ultimo_byte >= LIMIAR_SEM_DADOS_S:
                registro.teve_stall = True
        limiar = self.config.limiar_quiet if self.config.quiet else self.config.limiar_viva
        permanente = self.config.limiar_quiet if self.config.quiet else self.config.limiar_permanente

        def devida(registro: _Registro, *, texto: bool) -> bool:
            decorrido = instante - registro.inicio
            conhecida = (
                registro.espera_total >= self.config.limiar_conhecida
                and registro.espera_ate is not None
                and instante < registro.espera_ate
            )
            if self.config.quiet:
                return not texto and decorrido >= limiar
            if conhecida:
                return True
            if texto and registro.imediata:
                return True  # etapa: a viva nasce com ela
            if (
                registro.ultimo_byte is not None
                and instante - registro.ultimo_byte < LIMIAR_SEM_DADOS_S
                and not registro.imediata
            ):
                return False  # bytes fluindo não é demora genérica
            return decorrido >= limiar

        devidos = [r for r in ativos if devida(r, texto=True)]
        # Etapa viva manda na tela: espera genérica (HTTP solto,
        # trava) não disputa nem entra na contagem do paralelo.
        etapas = [r for r in devidos if r.imediata]
        if etapas and not self.config.quiet:
            devidos = etapas
        # Permanente: aos 30 s (60 no quiet), depois <= 1/min -- um
        # aviso só para o grupo paralelo, com limite compartilhado.
        # No TTY vira só evento (a viva já mostrou); pipe imprime.
        atrasados = [
            r
            for r in ativos
            if not r.aguardando_usuario
            and instante - r.inicio >= permanente
            and not (r.ultimo_byte is not None and instante - r.ultimo_byte < LIMIAR_SEM_DADOS_S)
        ]
        if atrasados and (
            self._ultimo_permanente_em is None
            or instante - self._ultimo_permanente_em >= _INTERVALO_PERMANENTE_S
        ):
            self._ultimo_permanente_em = instante
            for registro in atrasados:
                registro.permanente_em = instante
                registro.agregado = len(atrasados) > 1
            representante = min(atrasados, key=lambda r: self._prioridade(r, instante))
            self._linha_permanente(representante, instante, esperas=len(atrasados))
            if self._suspensoes:
                return
        if self.config.json_modo:
            # Evento só no canal de eventos, nos limiares de sempre
            # (a etapa imediata não vira spam de evento por segundo
            # desde o 0 s), no máximo 1x/s no agregado.
            devidos_evento = [r for r in ativos if devida(r, texto=False)]
            if devidos_evento and instante - self._ultima_viva_em >= 1.0:
                self._ultima_viva_em = instante
                representante = min(devidos_evento, key=lambda r: self._prioridade(r, instante))
                self._emitir_evento(
                    EventoDemora(
                        tipo="aviso",
                        operacao=representante.operacao,
                        servico=representante.servico,
                        item=representante.item,
                        motivo=representante.motivo,
                        decorrido_s=max(0.0, instante - representante.inicio),
                        tentativa=representante.tentativa,
                        total_tentativas=representante.total_tentativas,
                        proxima_em_s=(
                            max(0.0, representante.espera_ate - instante)
                            if representante.espera_ate is not None
                            else None
                        ),
                        esperas=len(devidos_evento),
                    )
                )
            return
        if not devidos:
            # Nada devido (ex.: bytes voltaram a fluir numa espera
            # genérica): a viva anterior some em vez de ficar velha.
            self._limpar_viva()
            return
        if not self._tty():
            return  # pipe/log: só permanentes, sem transitória nem ANSI
        if not forcar and instante - self._ultima_viva_em < 0.9 and self._linhas_viva:
            return
        self._ultima_viva_em = instante
        representante = min(devidos, key=lambda r: self._prioridade(r, instante))
        texto = self._texto(representante, instante, esperas=len(devidos))
        for registro in devidos:
            registro.avisou = True
        quadro = QUADROS_SPINNER[self._quadro_spinner % len(QUADROS_SPINNER)]
        self._quadro_spinner += 1
        linhas = self._decorar(texto, permanente=False, quadro=quadro).split("\n")
        # Substituição apaga TODAS as físicas anteriores (sem
        # fantasma) e escreve o bloco novo com flush.
        apagou = self._apagar_viva()
        prefixo = "" if apagou else "\r\033[K"
        self._escrever(prefixo + "\r\n".join(linhas))
        self._linhas_viva = len(linhas)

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
        self._tarefa = loop.create_task(self._vigiar_loop())

    async def _vigiar_loop(self) -> None:
        try:
            while True:
                with self._trava:
                    tem = bool(self._ativos)
                if not tem and time.monotonic() >= self._armado_ate:
                    return
                self.tick()
                await asyncio.sleep(min(1.0, max(0.05, self.config.limiar_viva)))
        except asyncio.CancelledError:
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
            sep = " · " if self._unicode() else " | "
            partes = [nome, *extras, tempo]
            linhas.append(f"Espera longa: {sep.join(partes)}")
        return linhas

    def emitir_resumo(self) -> list[str]:
        linhas = self.resumo()
        for linha in linhas:
            self._emitir_evento(EventoDemora("resumo", linha, "", "", "aguardando", 0.0))
            if not self.config.json_modo and not self.config.atalho and self.config.ativo:
                self._limpar_viva()
                self._escrever(self._decorar(linha, permanente=True) + "\n")
        if linhas:
            self.tick(forcar=True)  # etapa que continua repõe embaixo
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
    if sem < LIMIAR_SEM_DADOS_S:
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
    prazo: float | None = None,
    largura: int = 80,
    unicode: bool = True,
    quadro: str = "|",
) -> str:
    """Linha de espera pura (sem ANSI), p/ adaptadores/testes.

    Mesmo formato da linha viva (``[|] Capa: Apple · 0s``), sem o
    ``item`` (título já visível na largada), sem ocupar a última
    coluna e sem cortar etapa/provedor/tempo: em tela estreita
    desce pela guia vertical (linhas físicas separadas por
    ``\n``). ``decorrido`` >= 18 s sem ``proxima_em`` ganha
    ``· sem resposta``, como a viva de verdade.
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
        prazo=(max(0.0, float(prazo)) or None) if prazo is not None else None,
        resposta_em=0.0,
    )
    if proxima_em is not None:
        registro.espera_ate = float(decorrido) + float(proxima_em)
        registro.resposta_em = registro.espera_ate
    texto = vigia._texto(registro, float(decorrido))
    return vigia._decorar(texto, permanente=False, quadro=quadro if quadro in QUADROS_SPINNER else "|")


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


def redesenhar_linha_viva() -> None:
    """Repõe a viva do vigia padrão embaixo da permanente que saiu.

    O terminal compartilhado chama após cada linha permanente: se
    a etapa continua, a viva volta embaixo já (sem esperar 1 s);
    se terminou, nada aparece. Aditiva p/ os programas.
    """
    vigia_padrao().redesenhar()


def suspender_linha_viva() -> AbstractContextManager[None]:
    """Segura a viva do vigia padrão (delegado dono do terminal)."""
    return vigia_padrao().suspender()


def resumo_esperas() -> list[str]:
    """Linhas do resumo final do vigia padrão (esperas >= 30 s)."""
    return vigia_padrao().resumo()
