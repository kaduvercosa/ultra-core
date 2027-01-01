"""Tradução automática opt-in da letra pelo Google Tradutor web não oficial.

Só entra em cena quando o usuário liga ``lyrics_auto_translation`` (padrão
desligado) e nenhuma fonte trouxe tradução humana: as linhas da letra são
enviadas ao endpoint web não oficial do Google Tradutor
(``translate.googleapis.com/translate_a/single``, ``client=dict-chrome-ex``,
``sl=auto``), que pode mudar ou limitar (429) sem aviso. Por isso tudo aqui é
fail-open: qualquer erro, limite, resposta adulterada ou dúvida de validação
devolve ``None`` e o chamador entrega a letra original, sem travar o download.

Desenho (reimplementação limpa, sem dependência nova, só a sessão HTTP já
existente): linhas repetidas são deduplicadas, vazias/pausas/vocalizações não
são enviadas, cabeçalho de seção vai sem colchetes e volta reembrulhado, tags
de sincronização por palavra (``<mm:ss.xx>``) saem do texto enviado, e os
lotes (~3000 caracteres) levam sentinelas próprias para mapear a resposta
linha a linha com validação dura (contagem, ordem, branco e vazamento de
marcador descartam tudo). Idioma detectado igual ao destino não traduz, e
proporção alta de linhas inalteradas também descarta. No máximo duas
traduções simultâneas (semáforo global) e cache em memória limitado, seguro
entre threads, por hash da letra + idioma de destino.
"""

from __future__ import annotations

import contextvars
import hashlib
import logging
import re
import threading
from collections import Counter, OrderedDict
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from ultra_core.http_resiliente import (
    HttpBudgetExceeded,
    request_sync,
    tempo_restante_orcamento,
    tempo_restante_requisicao,
)
from ultra_core.letras.ttml import texto_lrc_sincronizado_valido

logger = logging.getLogger(__name__)

URL_GOOGLE_TRADUTOR = "https://translate.googleapis.com/translate_a/single"
# Lote de ~3000 caracteres de texto; o teto codificado evita URL gigante
# quando a letra é toda acentuada/CJK (cada caractere vira %XX%XX... no GET).
_LIMITE_CARACTERES_LOTE = 3000
_LIMITE_CODIFICADO_LOTE = 4500
_CACHE_MAXIMO = 128
# Proporção de linhas únicas inalteradas a partir da qual a "tradução" é
# descartada: ou a letra já estava no idioma de destino, ou o serviço
# devolveu o original disfarçado.
_PROPORCAO_INALTERADA_MAXIMA = 0.8

_semaforo = threading.BoundedSemaphore(2)
_cache: OrderedDict[str, TraducaoAutomatica] = OrderedDict()
_cache_lock = threading.Lock()

_LINHA_LRC_RE = re.compile(r"^\s*((?:\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\])+)\s?(.*)$")
_TAG_LRC_RE = re.compile(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]")
_TAG_PALAVRA_RE = re.compile(r"<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>")
_SECAO_RE = re.compile(r"^\[(.+)\]$")
_IDIOMA_RE = re.compile(r"^[a-z]{2,3}(?:-[a-z0-9]{2,8})*$")
_SENTINELA_RE = re.compile(r"\[\[\s*ZXQ\s*(\d{1,4})\s*QXZ\s*\]\]", re.IGNORECASE)
# Vocalização: a linha inteira é só sons de apoio (oh, la la la, na na...),
# com repetições e alongamentos. Traduzir isso só duplicaria ruído.
_TOKENS_VOCALIZACAO = {
    "ah", "ay", "ba", "da", "eh", "ey", "ha", "haha", "hey", "hmm", "la",
    "mhm", "mm", "mmm", "na", "oh", "ooh", "oooh", "uh", "whoa", "woah",
    "woo", "yeah",
}  # fmt: skip
_TOKEN_ALONGADO_RE = re.compile(r"(?:o+h+|a+h+|e+h+|u+h+|m+|h+a+|w+o+a+h*|y+e+a+h*)")


@dataclass(frozen=True)
class TraducaoAutomatica:
    """Letra traduzida pronta para intercalar com a original (mesmos tempos)."""

    lrc: str
    idioma_origem: str
    idioma_destino: str


@dataclass(frozen=True)
class _Entrada:
    """Uma linha sincronizada da letra original e o que dela pode ser enviado."""

    tags: tuple[str, ...]
    enviavel: str | None  # texto limpo a traduzir; None = não enviar
    secao: bool = False  # cabeçalho [Chorus]: enviado sem colchetes


def normalizar_idioma_destino(valor: Any) -> str:
    """``pt-BR``/``PT_br`` -> ``pt-br``; valor inválido/vazio -> ``""``."""
    texto = str(valor or "").strip().lower().replace("_", "-")
    return texto if _IDIOMA_RE.fullmatch(texto) else ""


def _base_idioma(idioma: str) -> str:
    return idioma.split("-")[0]


def _eh_vocalizacao(texto: str) -> bool:
    tokens = re.findall(r"[^\W\d_]+", texto.lower(), flags=re.UNICODE)
    if not tokens:
        return True
    return all(token in _TOKENS_VOCALIZACAO or _TOKEN_ALONGADO_RE.fullmatch(token) for token in tokens)


def _texto_enviavel(texto: str) -> tuple[str, bool] | None:
    """(texto a enviar, é seção) ou None quando a linha não deve ser enviada."""
    limpo = _TAG_PALAVRA_RE.sub("", texto)
    limpo = " ".join(limpo.split()).strip()
    if not limpo:
        return None
    # Pausa instrumental e linhas só de símbolos/números não têm o que traduzir.
    if not any(caractere.isalpha() for caractere in limpo):
        return None
    secao = _SECAO_RE.fullmatch(limpo)
    if secao:
        interno = secao.group(1).strip()
        if not interno or _eh_vocalizacao(interno):
            return None
        return interno, True
    if _eh_vocalizacao(limpo):
        return None
    return limpo, False


def _analisar_lrc(lrc_text: str) -> list[_Entrada]:
    entradas: list[_Entrada] = []
    for linha in str(lrc_text or "").splitlines():
        casamento = _LINHA_LRC_RE.match(linha)
        if not casamento:
            continue  # metadado LRC ([ti:...]) e texto solto ficam fora
        tags = tuple(_TAG_LRC_RE.findall(casamento.group(1)))
        enviavel = _texto_enviavel(casamento.group(2))
        if enviavel is None:
            entradas.append(_Entrada(tags=tags, enviavel=None))
        else:
            texto, secao = enviavel
            entradas.append(_Entrada(tags=tags, enviavel=texto, secao=secao))
    return entradas


def _sentinela(indice: int) -> str:
    return f"[[ZXQ{indice:04d}QXZ]]"


def _lotes(unicos: list[str]) -> list[list[str]] | None:
    """Agrupa linhas únicas em lotes de ~3000 caracteres; None se uma não cabe."""
    lotes: list[list[str]] = []
    atual: list[str] = []
    caracteres = 0
    codificado = 0
    for texto in unicos:
        custo = len(_sentinela(len(atual) + 1)) + 1 + len(texto) + 1
        custo_codificado = len(quote(texto, safe="")) + len(_sentinela(1)) + 6
        if custo > _LIMITE_CARACTERES_LOTE or custo_codificado > _LIMITE_CODIFICADO_LOTE:
            return None  # linha gigante: não truncar nem enviar pela metade
        if atual and (
            caracteres + custo > _LIMITE_CARACTERES_LOTE
            or codificado + custo_codificado > _LIMITE_CODIFICADO_LOTE
        ):
            lotes.append(atual)
            atual = []
            caracteres = 0
            codificado = 0
            custo = len(_sentinela(1)) + 1 + len(texto) + 1
        atual.append(texto)
        caracteres += custo
        codificado += custo_codificado
    if atual:
        lotes.append(atual)
    return lotes


def _payload(lote: list[str]) -> str:
    return "\n".join(f"{_sentinela(i + 1)}\n{texto}" for i, texto in enumerate(lote))


def _extrair_lote(dados: Any, lote: list[str]) -> tuple[list[str], str] | None:
    """Valida a resposta de um lote: (traduções na ordem, idioma detectado).

    Qualquer desvio (formato, contagem/ordem das sentinelas, trecho em
    branco, vazamento de marcador, tamanho absurdo) devolve None e o
    chamador descarta a tradução inteira.
    """
    if not isinstance(dados, list) or len(dados) < 3:
        return None
    segmentos, detectado = dados[0], dados[2]
    if not isinstance(segmentos, list) or not isinstance(detectado, str):
        return None
    detectado = detectado.strip().lower().replace("_", "-")
    if not _IDIOMA_RE.fullmatch(detectado):
        return None
    pedacos: list[str] = []
    for segmento in segmentos:
        if not isinstance(segmento, list) or not segmento or not isinstance(segmento[0], str):
            return None
        pedacos.append(segmento[0])
    texto = "".join(pedacos)
    casamentos = list(_SENTINELA_RE.finditer(texto))
    if [int(c.group(1)) for c in casamentos] != list(range(1, len(lote) + 1)):
        return None
    if texto[: casamentos[0].start()].strip():
        return None  # sobrou texto antes da primeira sentinela: não é a nossa resposta
    traducoes: list[str] = []
    for i, casamento in enumerate(casamentos):
        fim = casamentos[i + 1].start() if i + 1 < len(casamentos) else len(texto)
        trecho = " ".join(texto[casamento.end() : fim].split()).strip()
        if not trecho:
            return None
        if "ZXQ" in trecho.upper() or "QXZ" in trecho.upper() or "[[" in trecho or "]]" in trecho:
            return None  # vazamento de marcador
        if _TAG_LRC_RE.search(trecho):
            return None  # timestamp vazado não é tradução de linha
        if len(trecho) > 6 * len(lote[i]) + 100:
            return None  # tamanho absurdo para a linha enviada
        traducoes.append(trecho)
    return traducoes, detectado


def _chave_cache(lrc_text: str, destino: str) -> str:
    return hashlib.sha256(f"{destino}\0{lrc_text}".encode()).hexdigest()


def _cache_buscar(chave: str) -> TraducaoAutomatica | None:
    with _cache_lock:
        resultado = _cache.get(chave)
        if resultado is not None:
            _cache.move_to_end(chave)
        return resultado


def _cache_guardar(chave: str, resultado: TraducaoAutomatica) -> None:
    with _cache_lock:
        _cache[chave] = resultado
        _cache.move_to_end(chave)
        while len(_cache) > _CACHE_MAXIMO:
            _cache.popitem(last=False)


def limpar_cache_traducao_automatica() -> None:
    """Esvazia o cache em memória (testes e quem quiser forçar nova consulta)."""
    with _cache_lock:
        _cache.clear()


def _comparavel(texto: str) -> str:
    return " ".join(texto.casefold().split()).strip(" .!?")


def traduzir_lrc_automatico(
    session: Any,
    lrc_text: str,
    idioma_destino: Any,
    *,
    user_agent: str | None = None,
    timeout: float = 8.0,
    on_provider: Any = None,
) -> TraducaoAutomatica | None:
    """Traduz as linhas de um LRC sincronizado; None em qualquer dúvida/falha.

    Devolve as linhas traduzidas com os MESMOS timestamps da original (para
    intercalar com ``_build_bilingual_lrc``), o idioma detectado e o destino
    normalizado. Nunca levanta por erro de rede/formato: 429, timeout,
    resposta adulterada, letra já no idioma de destino e proporção alta de
    linhas inalteradas viram None (o chamador mantém só a original).

    ``on_provider`` (opcional, aditivo): chamado com ``"Google Tradutor"``
    só quando a consulta realmente vai acontecer -- sem cache, com linhas
    enviáveis em lotes válidos e prazo vivo --, antes da espera do
    semáforo, para quem chama mostrar a etapa. Cache, prazo vencido e
    letra sem linha enviável não anunciam; exceção do callback é ignorada.
    Dentro de ``http_budget(..., limitar_timeout=True)``, semáforo e
    lotes compartilham o mesmo prazo: cada lote recebe só o timeout que
    resta e resposta que só chega depois do prazo é descartada.
    """
    destino = normalizar_idioma_destino(idioma_destino)
    if not destino or not texto_lrc_sincronizado_valido(lrc_text):
        return None  # Google sobre letra plana, nunca
    chave = _chave_cache(lrc_text, destino)
    em_cache = _cache_buscar(chave)
    if em_cache is not None:
        # Prazo total vencido entrega a original sem tradução, mesmo com
        # cache: o teto combinado não ganha uma entrega tardia de brinde.
        restante = tempo_restante_requisicao()
        return em_cache if restante is None or restante > 0 else None

    entradas = _analisar_lrc(lrc_text)
    # Únicas na ordem de aparição (refrão repetido é enviado uma vez só);
    # seção só conta como seção se toda ocorrência dela for cabeçalho.
    unicos: list[str] = []
    so_secao: dict[str, bool] = {}
    for entrada in entradas:
        if entrada.enviavel is None:
            continue
        if entrada.enviavel not in so_secao:
            unicos.append(entrada.enviavel)
            so_secao[entrada.enviavel] = entrada.secao
        elif not entrada.secao:
            so_secao[entrada.enviavel] = False
    if not unicos:
        return None
    lotes = _lotes(unicos)
    if lotes is None:
        return None

    headers = {"User-Agent": user_agent} if user_agent else {}
    traducoes: dict[str, str] = {}
    detectados: list[str] = []
    # A fila do semáforo também cabe no orçamento: sem vaga dentro do
    # prazo, desiste e a original segue sozinha, sem segurar o download
    # além do combinado esperando por traduções de outras faixas.
    espera = tempo_restante_orcamento()
    if espera is not None and espera <= 0:
        return None
    if on_provider is not None:
        try:
            on_provider("Google Tradutor")
        except Exception:  # evento é só aviso: nunca derruba a tradução
            logger.debug("on_provider falhou para Google Tradutor", exc_info=True)
        # O tempo do callback também sai do orçamento: recalcula a espera
        # do semáforo em vez de reutilizar o restante de antes dele.
        espera = tempo_restante_orcamento()
        if espera is not None and espera <= 0:
            return None

    def _executar() -> TraducaoAutomatica | None:
        # Dona da vaga do semáforo do início ao fim: só libera quando
        # a consulta realmente termina, mesmo se quem chamou já
        # desistiu no vencimento do prazo (cabeçalhos lentos não
        # furam o limite de duas consultas simultâneas).
        espera_vaga = tempo_restante_orcamento()
        if espera_vaga is not None and espera_vaga <= 0:
            return None
        adquiriu = _semaforo.acquire(timeout=espera_vaga) if espera_vaga is not None else _semaforo.acquire()
        if not adquiriu:
            logger.debug("tradução automática: sem vaga no prazo; mantendo a original")
            return None
        fios_abandonados: list[threading.Thread] = []
        try:
            # Outra thread pode ter traduzido a mesma letra enquanto esta
            # esperava o semáforo: não repetir a consulta. Se a espera
            # consumiu o prazo total, nem o cache entra: original sozinha.
            em_cache = _cache_buscar(chave)
            if em_cache is not None:
                restante = tempo_restante_requisicao()
                return em_cache if restante is None or restante > 0 else None
            for lote in lotes:
                resposta = request_sync(
                    session,
                    "GET",
                    URL_GOOGLE_TRADUTOR,
                    params={
                        "client": "dict-chrome-ex",
                        "sl": "auto",
                        "tl": destino,
                        "dt": "t",
                        "q": _payload(lote),
                    },
                    headers=headers,
                    timeout=timeout,
                    max_attempts=1,  # 429/erro: manter a original, sem insistir
                )
                restante = tempo_restante_requisicao()
                if restante is not None and restante <= 0:
                    # Cliente sem streaming pode devolver sucesso depois do
                    # prazo de parede: tradução tardia não entra.
                    logger.debug("tradução automática: resposta depois do prazo; descartada")
                    return None
                if getattr(resposta, "status_code", None) != 200:
                    logger.debug(
                        "tradução automática: Google respondeu HTTP %s; mantendo a original",
                        getattr(resposta, "status_code", "?"),
                    )
                    return None
                extraido = _extrair_lote(resposta.json(), lote)
                if extraido is None:
                    logger.debug("tradução automática: resposta fora do formato; descartada")
                    return None
                textos, detectado = extraido
                detectados.append(detectado)
                traducoes.update(zip(lote, textos, strict=True))
        except HttpBudgetExceeded as erro:
            # Fio HTTP abandonado no vencimento (cabeçalhos lentos):
            # guarda para esperar só ele antes de devolver a vaga.
            if erro.fio is not None:
                fios_abandonados.append(erro.fio)
            logger.debug("tradução automática: prazo vencido; mantendo a original")
            return None
        except Exception as erro:  # fail-open total: rede, orçamento, formato...
            logger.debug("tradução automática falhou (%s); mantendo a original", type(erro).__name__)
            return None
        finally:
            # Vaga só volta quando a consulta desta execução realmente
            # acabou, sem esperar consultas de outras faixas. Quem
            # chamou já foi liberado no prazo pela thread dona.
            for fio in fios_abandonados:
                fio.join()
            _semaforo.release()

        base_destino = _base_idioma(destino)
        if all(_base_idioma(detectado) == base_destino for detectado in detectados):
            return None  # a música já está no idioma de destino: não duplicar
        estrangeiros = [d for d in detectados if _base_idioma(d) != base_destino]
        idioma_origem = Counter(estrangeiros).most_common(1)[0][0]

        contaveis = [texto for texto in unicos if not so_secao[texto]]
        if contaveis:
            inalteradas = sum(1 for texto in contaveis if _comparavel(traducoes[texto]) == _comparavel(texto))
            if inalteradas / len(contaveis) >= _PROPORCAO_INALTERADA_MAXIMA:
                logger.debug("tradução automática: linhas demais inalteradas; descartada")
                return None

        linhas: list[str] = []
        for entrada in entradas:
            if entrada.enviavel is None:
                continue
            traduzido = traducoes[entrada.enviavel]
            # Verso que voltou igual ao texto limpo que o originou não entra:
            # comparando aqui, com a origem conhecida, a sincronia por palavra
            # da original (<00:05.000>Maria) não esconde a duplicata, e nenhuma
            # tolerância de horário é aplicada a verso diferente próximo.
            if _comparavel(traduzido) == _comparavel(entrada.enviavel):
                continue
            if entrada.secao and not (traduzido.startswith("[") and traduzido.endswith("]")):
                traduzido = f"[{traduzido}]"
            linhas.extend(f"{tag}{traduzido}" for tag in entrada.tags)
        if not linhas:
            return None
        resultado = TraducaoAutomatica(
            lrc="\n".join(linhas),
            idioma_origem=idioma_origem,
            idioma_destino=destino,
        )
        _cache_guardar(chave, resultado)
        return resultado

    if espera is None:
        return _executar()
    # Com orçamento, quem chamou espera no máximo o restante: vencido,
    # entrega a original na hora e a thread segue dona da vaga até a
    # consulta acabar; o resultado tardio é descartado (e nem entra
    # no cache, pela conferência de prazo dentro de _executar).
    caixa: dict[str, TraducaoAutomatica | None] = {}

    def _alvo() -> None:
        caixa["resultado"] = _executar()

    fio = threading.Thread(
        target=contextvars.copy_context().run,
        args=(_alvo,),
        daemon=True,
        name="ultra-traducao-google",
    )
    fio.start()
    fio.join(espera)
    if fio.is_alive():
        logger.debug("tradução automática: prazo vencido; mantendo a original")
        return None
    return caixa.get("resultado")


__all__ = [
    "URL_GOOGLE_TRADUTOR",
    "TraducaoAutomatica",
    "limpar_cache_traducao_automatica",
    "normalizar_idioma_destino",
    "traduzir_lrc_automatico",
]
