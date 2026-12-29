"""Diário de erros que aprende (letras, capas e downloads).

O diário antigo da capa Apple (``ultra_core.apple.memoria``) só
aprendia candidato recusado pela prova de identidade. Este módulo é
o aprendizado geral compartilhado pelos três programas: fonte que
falhou ou demorou, motivo, prazo usado e fallback que funcionou,
para a próxima consulta não repetir trabalho inútil -- sem esconder
erro novo, sem transformar ausência legítima em falha eterna e sem
rebaixar qualidade, letra ou capa boa.

Regras:

- a chave guardada é sempre hash (identidade de faixa/álbum nunca
  vai crua para o disco) e o motivo é sanitizado e limitado: URL,
  token, cookie, ARL, JWT e qualquer segredo são redigidos antes
  de gravar, nunca depois;
- primeira falha temporária só reduz o prazo sugerido; pular a
  fonte exige falha repetida (2+) dentro do backoff. Vencido o
  backoff, tenta de novo (sonda); sucesso limpa a penalidade;
- ausência legítima (``tipo="ausencia"``) não é registrada como
  falha: quem chama só anota timeout/limite/rede/erro temporário;
- persistência atômica e limitada em arquivo irmão do diário da
  capa (``diario_erros.json``, ao lado do ``apple_cover_erros.json``,
  que continua intacto); arquivo corrompido é separado como
  ``.corrompido`` e ignorado, sem derrubar quem consulta;
- a variável de ambiente (``ULTRA_DIARIO_ERROS`` ou a do programa)
  com ``=off`` desliga tudo (nem memória); ``=/caminho.json`` troca
  o local. Sem caminho nem pasta de config, o aprendizado vale só
  na memória da instância (sessão), nunca levanta exceção.

Quem chama de dentro de ``async def`` usa o executor de disco
(``ultra_core.executores.rodar``) para as operações que gravam,
como já faz com o diário da capa. Só biblioteca padrão.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, ClassVar

from ultra_core.auxiliares.arquivos import atomic_write_json, replace_atomic
from ultra_core.utilidades import trava_de_arquivo

logger = logging.getLogger(__name__)

ARQUIVO = "diario_erros.json"
ENV_ARQUIVO = "ULTRA_DIARIO_ERROS"
FORMATO = 1
MAX_ENTRADAS = 2000
# Entrada sem falha nova por este tempo some na próxima gravação:
# aprendizado velho não vira proibição eterna.
VALIDADE_DIAS = 7
# Backoff por nº de falhas seguidas: 1ª só reduz prazo (60 s),
# repetida pula com espera crescente até o teto de 6 h.
_BACKOFF_S = (60.0, 300.0, 900.0, 3600.0, 6 * 3600.0)
_MOTIVO_MAX = 160

__all__ = [
    "ARQUIVO",
    "ENV_ARQUIVO",
    "FORMATO",
    "MAX_ENTRADAS",
    "VALIDADE_DIAS",
    "DecisaoDiario",
    "DiarioErros",
    "chave_segura",
    "diario_compartilhado",
    "reiniciar_diarios_compartilhados",
    "sanitizar_motivo",
]

_DESLIGADO = ("off", "0", "none", "nao", "não", "desligado")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
# chave=valor / chave: valor de qualquer nome que cheire a segredo.
_SEGREDO_RE = re.compile(
    r"\b(authorization|cookie|token|arl|jwt|password|senha|secret|api[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|bearer)\b\s*[:=]?\s*\S+",
    re.IGNORECASE,
)
# JWT (três blocos base64url) e sequência longa sem espaço (token/hash
# assinado colado no motivo): redige inteira.
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]{4,}){2}\b")
_LONGO_RE = re.compile(r"\b[A-Za-z0-9_+/=-]{40,}\b")
_SLUG_RE = re.compile(r"[^a-z0-9_-]+")


def sanitizar_motivo(motivo: Any) -> str:
    """Motivo curto e seguro para gravar: sem URL nem segredo.

    A redação acontece aqui, na entrada do diário, para nenhum
    chamador conseguir gravar URL assinada/token/cookie por descuido
    (o erro cru de rede costuma trazer a URL inteira).
    """
    texto = " ".join(str(motivo or "").split())
    texto = _URL_RE.sub("[url]", texto)
    texto = _JWT_RE.sub("[redigido]", texto)
    texto = _SEGREDO_RE.sub(lambda m: f"{m.group(1)}=[redigido]", texto)
    texto = _LONGO_RE.sub("[redigido]", texto)
    return texto[:_MOTIVO_MAX].strip()


def chave_segura(*partes: Any) -> str:
    """Hash estável da identidade (faixa/álbum/pedido), nunca o cru.

    Partes vazias são ignoradas; sem nenhuma parte, devolve "" e o
    diário não aprende (sem identidade não há o que repetir/pular).
    """
    limpas = [str(p).strip().casefold() for p in partes if str(p or "").strip()]
    if not limpas:
        return ""
    return hashlib.sha256("|".join(limpas).encode("utf-8")).hexdigest()[:32]


def _slug(valor: Any) -> str:
    return _SLUG_RE.sub("-", str(valor or "").strip().lower()).strip("-")[:40]


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _epoch(texto: Any) -> float | None:
    try:
        return datetime.strptime(str(texto), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class DecisaoDiario:
    """O que o diário manda fazer antes de consultar a fonte.

    ``acao``: ``tentar`` (normal), ``reduzir_prazo`` (falha recente
    única: consulta com ``prazo_sugerido_s``) ou ``pular`` (falha
    repetida dentro do backoff; ``proxima_tentativa_em`` diz quando
    a sonda volta). ``motivo`` é o motivo aprendido, já sanitizado,
    para o aviso nomear a causa sem inventar.
    """

    acao: str = "tentar"
    motivo: str = ""
    tipo: str = ""
    vezes: int = 0
    prazo_sugerido_s: float | None = None
    proxima_tentativa_em: float | None = None
    fallback_que_funcionou: str = ""
    entrada: dict[str, Any] = field(default_factory=dict)

    @property
    def pular(self) -> bool:
        return self.acao == "pular"


class DiarioErros:
    """Aprendizado persistente (ou só de sessão) de falhas por fonte.

    ``caminho`` é o arquivo JSON; ``pasta_config`` (função ou texto)
    é a pasta de config do programa, onde mora ``diario_erros.json``
    ao lado do diário da capa. ``env`` é o nome da variável do
    programa (``=off`` desliga, ``=/caminho`` troca o local) e tem
    prioridade sobre os dois. ``agora`` injeta o relógio (testes).
    Nenhum método levanta: diário é ajuda, nunca derruba a busca.
    """

    def __init__(
        self,
        caminho: str | None = None,
        pasta_config: Callable[[], str | None] | str | None = None,
        *,
        env: str = ENV_ARQUIVO,
        max_entradas: int = MAX_ENTRADAS,
        agora: Callable[[], float] | None = None,
    ) -> None:
        self._caminho_param = caminho
        self._pasta_config = pasta_config
        self._env = env
        self._max = max(1, int(max_entradas))
        self._agora = agora or time.time
        self._trava = threading.Lock()
        # Cache parseado validado pela assinatura do arquivo, igual
        # ao diário da capa: edição externa/outro processo invalida.
        self._cache: tuple[tuple | None, dict[str, Any]] | None = None
        # Sem arquivo: aprendizado só desta instância (sessão).
        self._memoria: dict[str, Any] = {"formato": FORMATO, "entradas": {}}

    # -- localização -------------------------------------------------
    def caminho(self) -> str | None:
        """Onde o diário mora; None = só memória (ou desligado)."""
        valor = os.environ.get(self._env)
        if valor is not None:
            valor = valor.strip()
            if valor.lower() in _DESLIGADO:
                return None
            if valor:
                return valor
        if self._caminho_param:
            return self._caminho_param
        pasta: str | None = None
        try:
            pasta = self._pasta_config() if callable(self._pasta_config) else self._pasta_config
        except Exception as exc:
            logger.debug("Diário de erros sem pasta de config: %s", exc)
            return None
        return os.path.join(pasta, ARQUIVO) if pasta else None

    @property
    def desligado(self) -> bool:
        valor = os.environ.get(self._env)
        return valor is not None and valor.strip().lower() in _DESLIGADO

    # -- leitura/gravação ---------------------------------------------
    # Trava por caminho entre INSTÂNCIAS do mesmo processo (capa e
    # letra abrem diários distintos para o mesmo arquivo): sem ela,
    # duas leituras simultâneas gravavam por cima e uma entrada
    # sumia. Entre processos, a trava de arquivo completa.
    _travas_por_caminho: ClassVar[dict[str, threading.Lock]] = {}
    _trava_travas: ClassVar[threading.Lock] = threading.Lock()

    @contextlib.contextmanager
    def _travar(self, arquivo: str | None) -> Iterator[None]:
        if arquivo is None:
            with self._trava:
                yield
            return
        chave_trava = os.path.abspath(arquivo)
        with DiarioErros._trava_travas:
            trava = DiarioErros._travas_por_caminho.setdefault(chave_trava, threading.Lock())
        with trava:
            os.makedirs(os.path.dirname(arquivo) or ".", exist_ok=True)
            with trava_de_arquivo(arquivo, timeout=5):
                yield

    def _assinatura(self, arquivo: str) -> tuple | None:
        try:
            st = os.stat(arquivo)
        except OSError:
            return None
        return (st.st_ino, st.st_mtime_ns, st.st_size)

    def _ler_arquivo(self, arquivo: str) -> dict[str, Any]:
        try:
            with open(arquivo, encoding="utf-8") as f:
                dados = json.load(f)
            if isinstance(dados, dict) and isinstance(dados.get("entradas"), dict):
                return dados
        except FileNotFoundError:
            return {"formato": FORMATO, "entradas": {}}
        except (OSError, ValueError) as exc:
            logger.debug("Diário de erros ilegível (%s): %s", arquivo, exc)
        try:
            replace_atomic(arquivo, arquivo + ".corrompido")
        except OSError as exc:
            logger.debug("Não consegui separar o diário corrompido: %s", exc)
        return {"formato": FORMATO, "entradas": {}}

    def _ler(self, arquivo: str | None) -> dict[str, Any]:
        """Dados atuais (cache ou memória). Quem chama não muta."""
        if arquivo is None:
            return self._memoria
        assinatura = self._assinatura(arquivo)
        if self._cache is not None and self._cache[0] == assinatura:
            return self._cache[1]
        dados = self._ler_arquivo(arquivo)
        if self._assinatura(arquivo) == assinatura:
            self._cache = (assinatura, dados)
        else:
            self._cache = None
        return dados

    def _gravar(self, arquivo: str | None, dados: dict[str, Any]) -> None:
        self._aparar(dados)
        dados["formato"] = FORMATO
        if arquivo is None:
            self._memoria = dados
            return
        os.makedirs(os.path.dirname(arquivo) or ".", exist_ok=True)
        atomic_write_json(arquivo, dados, privada=True)
        self._cache = (self._assinatura(arquivo), dados)

    def _aparar(self, dados: dict[str, Any]) -> None:
        entradas = dados.get("entradas") or {}
        limite = self._agora() - VALIDADE_DIAS * 86400
        for chave in list(entradas):
            entrada = entradas.get(chave)
            ultima = _epoch(entrada.get("ultima_vez")) if isinstance(entrada, dict) else None
            if ultima is None or ultima < limite:
                entradas.pop(chave, None)
        excesso = len(entradas) - self._max
        if excesso > 0:
            antigas = sorted(entradas, key=lambda c: str(entradas[c].get("ultima_vez", "")))
            for chave in antigas[:excesso]:
                entradas.pop(chave, None)
        dados["entradas"] = entradas

    @staticmethod
    def _chave_composta(operacao: str, fonte: str, chave: str) -> str:
        return f"{operacao}|{fonte}|{chave}"

    def _identidade(self, operacao: Any, fonte: Any, chave: Any) -> tuple[str, str, str] | None:
        op, fo = _slug(operacao), _slug(fonte)
        # Chave já-hash (32 hex de chave_segura/memoria.chave) fica;
        # qualquer outra coisa é hashada -- identidade crua (ISRC,
        # título, URL) nunca é gravada.
        texto = str(chave or "").strip()
        if not op or not fo or not texto:
            return None
        if not re.fullmatch(r"[0-9a-f]{16,64}", texto):
            texto = chave_segura(texto)
        return op, fo, texto

    # -- decisão -------------------------------------------------------
    def decisao(self, operacao: str, fonte: str, chave: str, *, min_vezes_pular: int = 2) -> DecisaoDiario:
        """Consultar antes da fonte: tentar, reduzir prazo ou pular.

        Só pula falha repetida (``min_vezes_pular``+, padrão 2;
        chave global da fonte usa limiar maior) ainda dentro do
        backoff; erro novo, backoff vencido ou entrada expirada
        tentam de novo -- o diário nunca esconde erro novo nem
        proíbe para sempre.
        """
        if self.desligado:
            return DecisaoDiario()
        identidade = self._identidade(operacao, fonte, chave)
        if identidade is None:
            return DecisaoDiario()
        try:
            with self._travar(self.caminho()):
                dados = self._ler(self.caminho())
                entrada = (dados.get("entradas") or {}).get(self._chave_composta(*identidade))
            if not isinstance(entrada, dict):
                return DecisaoDiario()
            agora = self._agora()
            ultima = _epoch(entrada.get("ultima_vez"))
            if ultima is None or agora - ultima > VALIDADE_DIAS * 86400:
                return DecisaoDiario()
            proxima = _epoch(entrada.get("proxima_tentativa"))
            vezes = int(entrada.get("vezes") or 0)

            def montar(acao: str, sugerido: float | None = None) -> DecisaoDiario:
                return DecisaoDiario(
                    acao=acao,
                    motivo=str(entrada.get("motivo") or ""),
                    tipo=str(entrada.get("tipo") or ""),
                    vezes=vezes,
                    prazo_sugerido_s=sugerido,
                    proxima_tentativa_em=proxima,
                    fallback_que_funcionou=str(entrada.get("fallback") or ""),
                    entrada=dict(entrada),
                )

            if proxima is None or agora >= proxima:
                return montar("tentar")
            if vezes >= max(2, int(min_vezes_pular)):
                return montar("pular")
            prazo = entrada.get("prazo_s")
            sugerido = max(2.0, float(prazo) / 2) if isinstance(prazo, (int, float)) and prazo else 5.0
            return montar("reduzir_prazo", sugerido)
        except Exception as exc:
            logger.debug("Falha ao consultar o diário de erros: %s", exc)
            return DecisaoDiario()

    def ordenar_fontes(self, operacao: str, fontes: Iterable[str], chave: str) -> list[str]:
        """Fontes com penalidade ativa vão para o fim, sem sumir.

        Para downloads (onde reordenar não rebaixa qualidade); a
        cascata de letras/capa mantém a prioridade e usa só
        pular/reduzir, para nunca trocar letra/capa boa por pior.
        """
        lista = list(fontes)
        penalizadas = [f for f in lista if self.decisao(operacao, f, chave).acao != "tentar"]
        return [f for f in lista if f not in penalizadas] + penalizadas

    # -- aprendizado ---------------------------------------------------
    def registrar_falha(
        self,
        operacao: str,
        fonte: str,
        chave: str,
        *,
        tipo: str = "erro",
        motivo: Any = "",
        prazo_s: float | None = None,
        duracao_s: float | None = None,
        fallback: str = "",
    ) -> bool:
        """Anota falha temporária e arma o backoff. True se gravou.

        ``tipo="ausencia"`` (a fonte respondeu que não tem) não é
        falha e não é registrada: ausência legítima não vira
        penalidade. Sucesso posterior limpa (``registrar_sucesso``).
        """
        if self.desligado or _slug(tipo) == "ausencia":
            return False
        identidade = self._identidade(operacao, fonte, chave)
        if identidade is None:
            return False
        try:
            agora = self._agora()
            arquivo = self.caminho()
            with self._travar(arquivo):
                dados = copy.deepcopy(self._ler(arquivo))
                entradas = dados.setdefault("entradas", {})
                composta = self._chave_composta(*identidade)
                atual = entradas.get(composta)
                if not isinstance(atual, dict) or (
                    (_epoch(atual.get("ultima_vez")) or 0) < agora - VALIDADE_DIAS * 86400
                ):
                    atual = {"primeira_vez": _iso(agora), "vezes": 0}
                vezes = int(atual.get("vezes") or 0) + 1
                backoff = _BACKOFF_S[min(vezes, len(_BACKOFF_S)) - 1]
                atual.update(
                    {
                        "operacao": identidade[0],
                        "fonte": identidade[1],
                        "chave": identidade[2],
                        "vezes": vezes,
                        "tipo": _slug(tipo) or "erro",
                        "motivo": sanitizar_motivo(motivo),
                        "prazo_s": float(prazo_s) if prazo_s else None,
                        "duracao_s": round(float(duracao_s), 3) if duracao_s is not None else None,
                        "ultima_vez": _iso(agora),
                        "proxima_tentativa": _iso(agora + backoff),
                        "validade_ate": _iso(agora + VALIDADE_DIAS * 86400),
                    }
                )
                if fallback:
                    atual["fallback"] = _slug(fallback)
                elif "fallback" not in atual:
                    atual["fallback"] = ""
                entradas[composta] = atual
                self._gravar(arquivo, dados)
            return True
        except Exception as exc:
            logger.debug("Falha ao anotar no diário de erros: %s", exc)
            return False

    def registrar_fallback(self, operacao: str, fonte: str, chave: str, fallback: str) -> bool:
        """Marca qual fallback funcionou para a fonte que falhou."""
        if self.desligado or not _slug(fallback):
            return False
        identidade = self._identidade(operacao, fonte, chave)
        if identidade is None:
            return False
        try:
            arquivo = self.caminho()
            with self._travar(arquivo):
                dados = copy.deepcopy(self._ler(arquivo))
                entrada = (dados.get("entradas") or {}).get(self._chave_composta(*identidade))
                if not isinstance(entrada, dict):
                    return False
                entrada["fallback"] = _slug(fallback)
                self._gravar(arquivo, dados)
            return True
        except Exception as exc:
            logger.debug("Falha ao anotar fallback no diário: %s", exc)
            return False

    def registrar_sucesso(self, operacao: str, fonte: str, chave: str) -> bool:
        """Sucesso limpa a penalidade: a fonte volta a ser tentada normal."""
        if self.desligado:
            return False
        identidade = self._identidade(operacao, fonte, chave)
        if identidade is None:
            return False
        try:
            arquivo = self.caminho()
            with self._travar(arquivo):
                dados = copy.deepcopy(self._ler(arquivo))
                entradas = dados.get("entradas") or {}
                if entradas.pop(self._chave_composta(*identidade), None) is None:
                    return False
                self._gravar(arquivo, dados)
            return True
        except Exception as exc:
            logger.debug("Falha ao limpar o diário de erros: %s", exc)
            return False

    def listar(self) -> list[dict[str, Any]]:
        """Entradas atuais, mais recentes primeiro (leitura/exibição)."""
        if self.desligado:
            return []
        try:
            with self._travar(self.caminho()):
                dados = self._ler(self.caminho())
            linhas = [
                dict(entrada)
                for entrada in (dados.get("entradas") or {}).values()
                if isinstance(entrada, dict)
            ]
            return sorted(linhas, key=lambda e: str(e.get("ultima_vez", "")), reverse=True)
        except Exception as exc:
            logger.debug("Falha ao listar o diário de erros: %s", exc)
            return []


# Instância compartilhada por (env, caminho/pasta): capa e letras do
# mesmo programa aprendem no mesmo diário sem cada busca criar uma.
_compartilhados: dict[tuple[str, str], DiarioErros] = {}
_trava_compartilhados = threading.Lock()


def diario_compartilhado(
    pasta_config: Callable[[], str | None] | str | None = None,
    *,
    env: str = ENV_ARQUIVO,
) -> DiarioErros:
    """Diário do programa (cacheado pela pasta de config/env)."""
    pasta: str | None = None
    try:
        pasta = pasta_config() if callable(pasta_config) else pasta_config
    except Exception:
        pasta = None
    chave_cache = (env, pasta or "")
    with _trava_compartilhados:
        diario = _compartilhados.get(chave_cache)
        if diario is None:
            diario = DiarioErros(pasta_config=pasta, env=env)
            _compartilhados[chave_cache] = diario
            while len(_compartilhados) > 8:
                _compartilhados.pop(next(iter(_compartilhados)))
        return diario


def reiniciar_diarios_compartilhados() -> None:
    """Esquece as instâncias compartilhadas (testes; troca de pasta)."""
    with _trava_compartilhados:
        _compartilhados.clear()
