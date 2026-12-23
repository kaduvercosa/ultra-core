# MÓDULO: ultra_core/apple/memoria.py (extraído do apple_memoria.py do qobuz-dl-ultra)
# DESCRIÇÃO: diário de erros da busca de capa Apple/iTunes. Toda vez que a prova
#   de identidade (apple_certeza.py) recusa um candidato que as regras de texto
#   tinham aceitado, isso é um ERRO que a busca teria cometido. Ele é anotado
#   aqui, com o motivo, para (1) a próxima busca do mesmo pedido pular esse
#   candidato sem refazer a conta e sem baixar a imagem de novo e (2) você poder
#   ler o que foi recusado e por quê.
# ONDE PROCURAR: arquivo `apple_cover_erros.json` na pasta de config do
#   programa (ao lado do config.ini; quem diz a pasta é o VocabularioApple).
#   Para esquecer um erro, apague a entrada ou o arquivo. A variável do
#   vocabulário (`QOBUZ_DL_APPLE_COVER_ERROS`/`TIDAL_DL_APPLE_COVER_ERROS`)
#   com `=off` desliga o diário; `=/caminho/arquivo.json` troca o local.
#
# Só biblioteca padrão (gravação atômica própria). Nunca levanta exceção: o
# diário é ajuda, nunca pode derrubar uma busca de capa. As funções são
# síncronas: quem as chama de dentro de `async def` usa o executor
#   de disco dedicado (`ultra_core.executores.rodar`).

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from ultra_core.apple import capa as _ac
from ultra_core.apple.vocabulario import VocabularioApple, vocabulario_de
from ultra_core.auxiliares.arquivos import atomic_write_json, replace_atomic

logger = logging.getLogger(__name__)

ARQUIVO = "apple_cover_erros.json"
# Nome neutro; cada programa passa o histórico dele no vocabulário.
ENV_ARQUIVO = "ULTRA_APPLE_COVER_ERROS"
VALIDADE_DIAS = 365
MAX_ENTRADAS = 5000
FORMATO = 1

_trava = threading.Lock()

# Cache do diário parseado, validado pela assinatura do arquivo
# (inode, mtime_ns, tamanho): consultar/anotar relia e reparseava o
# JSON inteiro (até 5000 entradas) a cada busca de capa. Edição
# externa (apagar entrada à mão, outro processo) muda a assinatura
# -- a gravação atômica troca o inode -- e o cache é descartado.
# Limitado: um diário por programa/vocabulário, poucos arquivos.
_CACHE_MAXIMO = 4
_cache: dict[str, tuple[tuple | None, dict]] = {}


def caminho(vocabulario: VocabularioApple | None = None) -> str | None:
    """Onde o diário mora; None quando está desligado."""
    vocab = vocabulario_de(vocabulario)
    valor = os.environ.get(vocab.env_erros)
    if valor is not None:
        valor = valor.strip()
        if valor.lower() in ("off", "0", "none", "nao", "não", "desligado"):
            return None
        if valor:
            return valor
    if vocab.pasta_config is None:
        return None
    try:
        pasta = vocab.pasta_config()
    except Exception as exc:
        logger.debug("Diário de capas sem pasta de config: %s", exc)
        return None
    return os.path.join(pasta, ARQUIVO) if pasta else None


def chave(upc: Any, artista: Any, album: Any, faixa: Any) -> str:
    """Identifica o PEDIDO (o que o serviço tem), não o candidato da Apple."""
    base = "|".join(
        (
            _ac.extrair_essencia(str(artista or "")),
            _ac.titulo_album_comparavel(str(album or "")),
            _ac.extrair_titulo_comparavel(str(faixa or "")),
            str(upc or "").strip().lstrip("0"),
        )
    )
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]


def id_candidato(resultado: dict) -> str:
    """Identifica o candidato da Apple (álbum + faixa, ou a URL da arte)."""
    partes = []
    if resultado.get("collectionId"):
        partes.append(f"c{resultado['collectionId']}")
    if resultado.get("trackId"):
        partes.append(f"t{resultado['trackId']}")
    return "".join(partes) or str(resultado.get("artworkUrl100") or "?")


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _ler(arquivo: str) -> dict:
    """Lê o diário. Arquivo ilegível é guardado como .corrompido e ignorado."""
    try:
        with open(arquivo, encoding="utf-8") as f:
            dados = json.load(f)
        if isinstance(dados, dict) and isinstance(dados.get("erros"), dict):
            return dados
    except FileNotFoundError:
        return {"formato": FORMATO, "erros": {}}
    except (OSError, ValueError) as exc:
        logger.debug("Diário de capas ilegível (%s): %s", arquivo, exc)
    try:
        replace_atomic(arquivo, arquivo + ".corrompido")
    except OSError as exc:
        logger.debug("Não consegui separar o diário corrompido: %s", exc)
    return {"formato": FORMATO, "erros": {}}


def _assinatura(arquivo: str) -> tuple | None:
    try:
        st = os.stat(arquivo)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _ler_cacheado(arquivo: str) -> dict:
    """Diário parseado, do cache se a assinatura ainda casa com o disco.

    Quem chama NÃO pode mutar o resultado (é a entrada do cache):
    leitura copia o que devolve e ``anotar`` trabalha numa cópia.
    Só entra no cache se a assinatura for a mesma antes e depois da
    leitura -- arquivo trocado no meio (ou corrompido separado para
    ``.corrompido``) não deixa estado velho cacheado.
    """
    assinatura = _assinatura(arquivo)
    entrada = _cache.get(arquivo)
    if entrada is not None and entrada[0] == assinatura:
        return entrada[1]
    dados = _ler(arquivo)
    if _assinatura(arquivo) == assinatura:
        _cache[arquivo] = (assinatura, dados)
        while len(_cache) > _CACHE_MAXIMO:
            _cache.pop(next(iter(_cache)))
    else:
        _cache.pop(arquivo, None)
    return dados


def limpar_cache_diario() -> None:
    """Esvazia o cache do diário (testes; troca de arquivo/vocabulário)."""
    with _trava:
        _cache.clear()


def _vale(entrada: Any, regra_atual: int) -> bool:
    if not isinstance(entrada, dict) or entrada.get("regra") != regra_atual:
        return False
    try:
        quando = datetime.strptime(str(entrada.get("ultima_vez")), "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return False
    return _agora() - quando <= timedelta(days=VALIDADE_DIAS)


def erros_do_pedido(chave_pedido: str, vocabulario: VocabularioApple | None = None) -> dict[str, dict]:
    """Candidatos já recusados para este pedido: {id do candidato: entrada}."""
    from ultra_core.apple.certeza import REGRA_VERSAO

    arquivo = caminho(vocabulario)
    if not arquivo or not chave_pedido:
        return {}
    try:
        with _trava:
            dados = _ler_cacheado(arquivo)
        erros = dados["erros"].get(chave_pedido) or {}
        # Cópia por entrada: o original é a entrada do cache.
        return {
            cid: dict(entrada)
            for cid, entrada in erros.items()
            if _vale(entrada, REGRA_VERSAO)
        }
    except Exception as exc:
        logger.debug("Falha ao consultar o diário de capas: %s", exc)
        return {}


def anotar(entradas: list[dict], vocabulario: VocabularioApple | None = None) -> int:
    """Grava erros novos (ou soma `vezes` nos já anotados). Devolve quantos.

    Cada entrada: chave, candidato, tipo, motivo, pedido, achado.
    """
    from ultra_core.apple.certeza import REGRA_VERSAO

    arquivo = caminho(vocabulario)
    if not arquivo or not entradas:
        return 0
    try:
        agora = _agora().strftime("%Y-%m-%d %H:%M:%S")
        with _trava:
            # Cópia profunda: mutar a entrada do cache antes da
            # gravação confirmada deixaria estado não gravado
            # sendo servido se a escrita falhasse.
            dados = copy.deepcopy(_ler_cacheado(arquivo))
            erros = dados["erros"]
            for e in entradas:
                grupo = erros.setdefault(e["chave"], {})
                atual = grupo.get(e["candidato"])
                if not _vale(atual, REGRA_VERSAO):
                    atual = {
                        "primeira_vez": agora,
                        "vezes": 0,
                    }
                atual.update(
                    {
                        "tipo": e.get("tipo", ""),
                        "motivo": e.get("motivo", ""),
                        "pedido": e.get("pedido", ""),
                        "achado": e.get("achado", ""),
                        "regra": REGRA_VERSAO,
                        "ultima_vez": agora,
                    }
                )
                atual["vezes"] = int(atual.get("vezes", 0)) + 1
                grupo[e["candidato"]] = atual
            _aparar(erros)
            dados["formato"] = FORMATO
            os.makedirs(os.path.dirname(arquivo) or ".", exist_ok=True)
            atomic_write_json(arquivo, dados)
            # O que foi gravado vira a entrada do cache, já com a
            # assinatura nova: a próxima consulta não relê o disco.
            _cache[arquivo] = (_assinatura(arquivo), dados)
        return len(entradas)
    except Exception as exc:
        logger.debug("Falha ao anotar erro de capa Apple: %s", exc)
        return 0


def _aparar(erros: dict) -> None:
    """Mantém no máximo MAX_ENTRADAS, descartando as mais antigas."""
    excesso = sum(len(grupo) for grupo in erros.values()) - MAX_ENTRADAS
    if excesso <= 0:
        return
    todas = [
        (entrada.get("ultima_vez", ""), pedido, cid)
        for pedido, grupo in erros.items()
        for cid, entrada in grupo.items()
    ]
    for _quando, pedido, cid in sorted(todas)[:excesso]:
        erros[pedido].pop(cid, None)
        if not erros[pedido]:
            erros.pop(pedido, None)


def listar(vocabulario: VocabularioApple | None = None) -> list[dict]:
    """Todas as anotações em lista plana (mais recentes primeiro), para ler/exibir."""
    arquivo = caminho(vocabulario)
    if not arquivo:
        return []
    try:
        with _trava:
            dados = _ler_cacheado(arquivo)
        linhas = [
            {"pedido_id": pedido, "candidato": cid, **entrada}
            for pedido, grupo in dados["erros"].items()
            for cid, entrada in grupo.items()
            if isinstance(entrada, dict)
        ]
        return sorted(linhas, key=lambda x: x.get("ultima_vez", ""), reverse=True)
    except Exception as exc:
        logger.debug("Falha ao listar o diário de capas: %s", exc)
        return []
