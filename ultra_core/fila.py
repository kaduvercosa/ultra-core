"""Fila única compartilhada do udl e dos programas ultra.

Uma fila só para os quatro programas (udl, qobuz-dl-ultra,
tidal-dl-ultra e deezer-dl-ultra): adicionar, listar, nome, repetir,
retry, limpar, remover e baixar enxergam exatamente os mesmos itens,
não importa a porta (``udl fila``, ``qobuz-dl fila``, ``tidal-dl
fila``, ``deezer-dl fila`` ou ``python3 -m ultra_core.fila``). Cada
item sabe qual programa é dono do link; quem consome esvazia a fila
inteira na ordem global de chegada, baixando os próprios links e
delegando os dos outros programas ao dono (ver o contrato de
delegação em ``docs/ORQUESTRADOR.md`` e no ``SKILL.md`` do
repositório). Perfil não cria fila separada: quem adiciona com
perfil grava o perfil no item e a delegação usa esse perfil no
programa dono.

Armazenamento (sem trava, sem banco, Python puro -- a-Shell ok):

- pasta ``<config ultra-dl>/fila`` (``ULTRA_DL_FILA_DIR`` muda o lugar
  para todos de uma vez; sem ela, ``QOBUZ_DL_FILA_DIR``/
  ``TIDAL_DL_FILA_DIR``/``DEEZER_DL_FILA_DIR`` antigas apontam para o
  mesmo lugar);
- um arquivo por item: ``<instante>-<id>.link`` (pendente),
  ``.andamento`` (baixando agora) ou ``.falhou`` (não baixou ou
  baixou parcial; ``retry`` baixa de novo só o que faltou/falhou e
  ``repetir`` só devolve para pendente). Criar/renomear é atômico e a
  ordem global é a do nome do arquivo (instante em nanossegundos);
- conteúdo JSON com ``link``, ``programa``, ``perfil``, ``flags``,
  ``tentativas``, ``erro`` e ``criado_em`` (falho/parcial também pode
  guardar ``nome`` aprendido e ``parcial`` com o que falta; arquivo
  legado dos irmãos, link na 1ª linha e motivo na 2ª, continua
  legível);
- marca ``ativo`` compartilhada: o consumidor renova a cada poucos
  segundos e ela vale 30 s -- um consumidor só por vez, e se o iPhone
  matar o comando a marca expira sozinha;
- ``nomes.json`` compartilhado (chave ``programa:tipo:id``) e
  ``andamento.json`` do banner, como nas filas antigas dos irmãos.

Migração: na primeira execução as filas antigas (``fila.json`` do
udl, as pastas ``fila/`` do Qobuz e do Tidal e o ``fila.json`` do
Deezer na pasta de config dele, perfis inclusive) são fundidas na
ordem de chegada, sem duplicar link (vale a posição mais antiga),
com falhos/flags/tentativas/perfis preservados e ``.andamento``
órfão de volta a pendente. As fontes antigas ficam como backup com
marca de migradas; se uma versão antiga ainda gravar na fila velha,
a próxima leitura importa só os itens novos. Migração só roda sem
consumidor ativo e é idempotente.

Este módulo é leve de propósito (o ``adicionar`` do Atalho tem que
ser rápido): só biblioteca padrão mais ``ultra_core.plataforma``,
``ultra_core.executores`` (só stdlib; thread isolada da consulta de
nome) e o roteamento de ``ultra_core.orquestrador.referencia`` --
conhecer os hosts dos três programas é a exceção documentada do
orquestrador, e a fila compartilhada é dela. Nada de login nem
import pesado aqui:
nome de link sem cache/slug é perguntado ao módulo leve do programa
dono (``qobuz_dl.fila.buscar_nome``/``tidal_dl.fila.buscar_nome``/
``deezer_dl.fila.buscar_nome``, prazo curto, nome real gravado em
``nomes.json``; falha degrada com motivo curto, sem travar a fila
nem inventar nome) e o ``baixar`` importa o consumidor do
orquestrador só quando chamado.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import functools
import hashlib
import importlib
import importlib.util
import json
import logging
import os
import re
import subprocess
import sys
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ultra_core.demora import vigia_padrao
from ultra_core.executores import isolada, thread_isolada
from ultra_core.orquestrador.clone import ambiente_clone, clone_programa, comando_clone, modulo_fila_clone
from ultra_core.orquestrador.referencia import DEEZER, PROGRAMAS, QOBUZ, TIDAL, rotear
from ultra_core.plataforma import (
    detectar_dispositivo,
    dividir_comando,
    eh_windows,
    expandir_caminho,
    juntar_comando,
    pasta_config_nativa,
    preparar_terminal,
    resolver_executavel,
)

logger = logging.getLogger(__name__)

__all__ = [
    "ACOES",
    "ARQUIVO_ANDAMENTO",
    "ARQUIVO_ATIVO",
    "ARQUIVO_NOMES",
    "ATIVO_VALIDADE_S",
    "BATIMENTO_S",
    "BUSCA_TIMEOUT_S",
    "ENV_ANEL",
    "ENV_EXECUTADOS",
    "ENV_FILA_DIR",
    "ENV_MODO",
    "ENV_POSICAO",
    "ENV_PROGRESSO",
    "ENV_SESSAO",
    "LIMPAR_OPCOES",
    "LISTAR_ORCAMENTO_S",
    "MODO_DIRETO",
    "MODO_RETRY",
    "SUFIXO_ANDAMENTO",
    "SUFIXO_FALHOU",
    "SUFIXO_PENDENTE",
    "TOKEN",
    "Adicao",
    "Fila",
    "FilaCompartilhada",
    "FilaOcupada",
    "Item",
    "LinkInvalido",
    "Resultado",
    "chave_com_dono",
    "chave_do_link",
    "chave_instrucao",
    "consumir",
    "consumir_falhos",
    "consumir_falhos_sincrono",
    "consumir_sincrono",
    "detalhe_do_resultado",
    "detalhe_incompleto",
    "diretorio_padrao",
    "eh_tipo_colecao",
    "encerrar_andamento",
    "encurtar_nome",
    "executar",
    "fontes_migracao",
    "link_curto",
    "main",
    "migrar_filas_antigas",
    "motivo_do_detalhe",
    "pasta_config_ultra",
    "programa_do_link",
    "publicar_andamento",
    "rotulo_com_nome",
    "rotulo_do_link",
    "separar_instrucao",
    "titulo_direto",
    "titulo_falta",
    "titulo_retry",
    "ultimo_erro",
]

TOKEN = "@fila"

ENV_FILA_DIR = "ULTRA_DL_FILA_DIR"
ENV_CONFIG_DIR = "ULTRA_DL_CONFIG_DIR"
ENV_SEM_MIGRACAO = "ULTRA_DL_FILA_SEM_MIGRACAO"
# Contrato de delegação (quem consome -> programa dono do link):
# sessão externa do Atalho, posição do link na rodada e, na linha de
# comando, a flag --atalho-json que os irmãos já têm. O dono prefixa
# o banner com "Fila i/N ·" só quando a rodada tem mais de 1 link
# (desenho de 32 caracteres: "Fila 1/1 ·" sai), suprime o resumo do
# link (o resumo final é de quem consumiu) e devolve a linha JSON
# para agregar -- lida mesmo com código de saída 1 (parcial). No
# retry, ENV_MODO="retry" e a posição é entre os falhos: o dono
# prefixa o banner com "Retry i/N ·" (só com mais de 1 falho; tela
# ≤ 32, ver titulo_retry) e pula as faixas prontas pela
# verificação já-existe dele, baixando só o que faltou/falhou. No
# download direto do Atalho (``dl --atalho LINK``, sem @fila),
# ENV_MODO="direto" e a posição é entre os links diretos da rodada:
# o dono prefixa o banner com "Download i/N ·" (só com mais de 1
# link; tela ≤ 32, ver titulo_direto), suprime o resumo do link e
# devolve o JSON do mesmo jeito -- quem chamou agrega UM resumo
# total único, sem consumir pendentes da fila. Dono antigo que não
# conhece o modo direto degrada para o prefixo "Fila i/N ·", mas o
# resumo continua único porque quem chamou captura a saída.
ENV_SESSAO = "ULTRA_DL_FILA_SESSAO"
ENV_POSICAO = "ULTRA_DL_FILA_POSICAO"
# Posição na rodada EXECUTADA (`i/N`): a POSICAO é informativa
# (retry 1 de 2 falhos manda `1/2` executando um só) e ambígua p/
# decidir o `--done`; EXECUTADOS diz quantos itens esta rodada
# realmente roda. Dono novo sem canal/SEM_DONE só suprime o
# `--done` com EXECUTADOS `i < N`; sem o sinal (consumidor antigo)
# ele fecha, p/ o retry único não deixar o banner pendurado.
ENV_EXECUTADOS = "ULTRA_DL_FILA_EXECUTADOS"
ENV_MODO = "ULTRA_DL_FILA_MODO"
# Base cumulativa do anel do Atalho na rodada (``feito/total`` em
# unidades finas): o a-Shell guarda o maior ``done`` já enviado ao
# ``progress`` e rejeita menor, então o anel NÃO pode zerar entre
# links -- álbum de 20 faixas (20000/20000) seguido de um de 17
# mandava 17000, o anel nunca mais andava e o iOS dava timeout.
# Quem consome passa a base ao delegado e adota o total final do
# anel dele (JSON interno ``anel.feito/total``) como piso do
# próximo link. Dono antigo ignora a variável e degrada p/ o anel
# por link de antes.
ENV_ANEL = "ULTRA_DL_FILA_ANEL"
# Arquivo de progresso do banner: quem consome cria e passa o caminho;
# partida/emissor do dono anexam cada comando `progress ...` nele (flush
# por linha) em vez de chamar o comando nativo da thread do filho, que o
# ios_system do a-Shell não registra (só a primeira thread do processo, a
# do consumidor) -- era o banner em 0% com timeout no delegado. Quem
# consome lê o arquivo enquanto espera e reemite cada tela na thread
# principal, na ordem, com piso de anel; o `--done` é do consumidor.
# Dono antigo ignora a variável e degrada p/ o heartbeat do consumidor.
ENV_PROGRESSO = "ULTRA_DL_FILA_PROGRESSO"
MODO_RETRY = "retry"
MODO_DIRETO = "direto"

SUFIXO_PENDENTE = ".link"
SUFIXO_ANDAMENTO = ".andamento"
SUFIXO_FALHOU = ".falhou"
ARQUIVO_ATIVO = "ativo"
ARQUIVO_NOMES = "nomes.json"
ARQUIVO_ANDAMENTO = "andamento.json"
ARQUIVO_MIGRACAO = "migracao.json"
MARCA_MIGRADA = "MIGRADA.txt"

ATIVO_VALIDADE_S = 30.0  # idade máxima da marca para "está rodando"
ANDAMENTO_VALIDADE_S = 30.0  # o andamento é regravado a cada ~2 s
BATIMENTO_S = 5.0  # de quanto em quanto tempo o consumidor renova a marca

_ESTADO_POR_SUFIXO = {
    SUFIXO_PENDENTE: "pendente",
    SUFIXO_ANDAMENTO: "andamento",
    SUFIXO_FALHOU: "falhou",
}
_SUFIXO_POR_ESTADO = {estado: sufixo for sufixo, estado in _ESTADO_POR_SUFIXO.items()}

# Mesmas regras de link aceito dos irmãos (utils.get_url_info do qobuz
# e utils.parse_url do tidal), exigindo link de verdade: arquivo
# local ou texto solto não entra na fila compartilhada.
_LINK_QOBUZ = re.compile(
    # Esquema opcional: o roteador aceita host pelado
    # (``play.qobuz.com/album/<id>``) e a fila grava como digitado;
    # reconhecer aqui mantém nome/cache/coleção p/ item já gravado.
    r"^(?:https?://)?(?:(?:w{3}|open|play)\.)?qobuz\.com"
    r"(?:/[a-z]{2}-[a-z]{2})?/(album|artist|track|playlist|label)"
    # O id é o último segmento: com slug (/album/nome/123) ele não
    # pode ser confundido com o slug, mesmo slug sem hífen.
    r"(?:/[-\w]+)?/(\w+)(?:[/?#]|$)",
    re.IGNORECASE,
)
_LINK_TIDAL = re.compile(
    # Idem Tidal: ``tidal.com/browse/mix/<id>`` sem esquema e
    # ``tidal://mix/<id>`` do app são o mesmo link que a forma HTTPS.
    r"^(?:(?:https?://)?(?:www\.|listen\.)?tidal\.com/(?:browse/)?(?:album/\d+/)?|tidal://)"
    # Mix é coleção do Tidal como a playlist (``/mix/<id>`` e
    # ``/browse/mix/<id>``): tipo próprio p/ etiqueta/cache/dedup não
    # se confundirem com playlist de mesmo id, comportamento de
    # coleção igual ao dela (ver ``_TIPOS_COLECAO``).
    r"(album|track|playlist|mix|artist|video)/([0-9A-Za-z-]+)",
    re.IGNORECASE,
)
_LINK_DEEZER = re.compile(
    # Esquema opcional e idioma opcional no caminho
    # (``deezer.com/br/track/123``); id do Deezer é numérico.
    # ``deezer://track/123`` do app é a mesma referência.
    r"^(?:(?:https?://)?(?:www\.|open\.)?deezer\.com(?:/[a-z]{2})?/|deezer://(?:[a-z]{2}/)?)"
    r"(album|artist|track|playlist)/(\d+)(?:[/?#]|$)",
    re.IGNORECASE,
)
# Link curto do Deezer: o código não diz tipo/id (só o dono resolve o
# redirecionamento), mas o dono é inequívoco -- entra na fila com
# tipo próprio ``link`` p/ etiqueta/cache/dedup não se confundirem
# com a URL final de mesmo código.
_LINK_DEEZER_CURTO = re.compile(
    # Host entra na identidade: o mesmo código em domínios curtos
    # diferentes são links diferentes, e a caixa do caminho é
    # significativa (código curto diferencia maiúsculas).
    r"^(?:https?://)?(link\.deezer\.com|deezer\.page\.link|dzr\.page\.link)"
    r"/([0-9A-Za-z][^/?#\s]*(?:/[^/?#\s]+)*)/?(?:[?#]|$)",
    re.IGNORECASE,
)
_TIPOS = {
    "album": "Álbum",
    "artist": "Artista",
    "track": "Faixa",
    "playlist": "Playlist",
    "mix": "Mix",
    "label": "Gravadora",
    "video": "Vídeo",
    "link": "Link",
}
_SLUG_QOBUZ = re.compile(r"/(?:album|artist|track|playlist|label)/([-\w]+)/\w+", re.IGNORECASE)

# Variáveis antigas por programa: sem ULTRA_DL_FILA_DIR, elas apontam
# para o mesmo lugar (a fila compartilhada mora onde a antiga morava,
# e a outra fila antiga é importada para lá).
_ENVS_ANTIGAS = {QOBUZ: "QOBUZ_DL_FILA_DIR", TIDAL: "TIDAL_DL_FILA_DIR", DEEZER: "DEEZER_DL_FILA_DIR"}
_PASTA_PROGRAMA = {QOBUZ: "qobuz-dl", TIDAL: "tidal-dl", DEEZER: "deezer-dl-ultra"}


class FilaOcupada(RuntimeError):
    """Já existe um consumidor da fila rodando (marca ``ativo`` recente)."""


class LinkInvalido(ValueError):
    """Link que não é do Qobuz, Tidal nem Deezer (não entra na fila)."""


def chave_do_link(link: str) -> tuple[str, str, str] | None:
    """``(programa, tipo, id)`` do link, ou ``None`` se não for aceito.

    Roteia pelo host (Qobuz, Tidal ou Deezer, qualquer porta aceita
    os três; link curto do Deezer entra com tipo ``link``) e também
    aceita o prefixo explícito ``qobuz:<id>``/``tidal:<id>``/
    ``deezer:<id>`` do orquestrador. ISRC e ID pelado não entram por
    aqui: sem host não há dono inequívoco (o ``udl fila adicionar
    --em`` cobre isso).
    """
    texto = str(link).strip()
    achado = _LINK_QOBUZ.match(texto)
    if achado is not None:
        return QOBUZ, achado.group(1).lower(), achado.group(2)
    achado = _LINK_TIDAL.match(texto)
    if achado is not None:
        tipo, ident = achado.group(1).lower(), achado.group(2)
        if tipo not in ("playlist", "mix") and not ident.isdigit():
            return None  # só playlist/mix do Tidal têm id não numérico (UUID)
        return TIDAL, tipo, ident
    achado = _LINK_DEEZER.match(texto)
    if achado is not None:
        return DEEZER, achado.group(1).lower(), achado.group(2)
    achado = _LINK_DEEZER_CURTO.match(texto)
    if achado is not None:
        return DEEZER, "link", f"{achado.group(1).lower()}/{achado.group(2)}"
    prefixo = re.match(r"^(qobuz|tidal|deezer):(.+)$", texto, re.IGNORECASE)
    if prefixo is not None:
        return prefixo.group(1).lower(), "id", prefixo.group(2).strip()
    return None


def programa_do_link(link: str) -> str | None:
    """Programa dono do link pelo host/prefixo, ou ``None``."""
    chave = chave_do_link(link)
    return chave[0] if chave is not None else None


def _chave_dedup(link: str, programa: str = "") -> str:
    """Identidade do link para não duplicar: programa+tipo+id.

    Sem chave de link (ISRC/ID do udl), vale o texto normalizado com
    o programa: o mesmo ISRC em programas diferentes são itens
    diferentes, o mesmo link com grafia diferente é um item só.
    """
    chave = chave_do_link(link)
    if chave is not None:
        # Link curto do Deezer: caminho diferencia caixa, não baixa.
        ident = chave[2] if chave[1] == "link" else chave[2].lower()
        return f"{chave[0]}:{chave[1]}:{ident}"
    return f"{programa}:{str(link).strip().lower()}"


def _identidade_pedido(
    link: str, programa: str, perfil: str, flags: Iterable[str]
) -> tuple[str, str, tuple[str, ...]]:
    """Identidade efetiva de um pedido: catálogo+referência, perfil, flags.

    Mesmo link com outro perfil ou outras flags é OUTRO pedido (outra
    pasta/qualidade/opções): não deduplica, não mescla campos e não
    se associa a pendente/falho incompatível -- senão o retry baixa
    com as opções erradas. Grafia diferente do mesmo link (com/sem
    esquema, slug) continua o mesmo pedido via ``chave_com_dono``.
    """
    referencia = chave_com_dono(link, programa) if programa else _chave_dedup(link)
    return referencia, perfil or "", tuple(flags)


def chave_com_dono(link: str, programa: str) -> str:
    """Chave de dedup com o dono já resolvido (rodada de download).

    Normaliza pelo roteamento antes: URL sem esquema e a mesma URL
    com ``https://`` são o mesmo item, e ID sem dono resolvido para
    um catálogo coincide com o mesmo ID gravado com ``--em`` dele.
    """
    try:
        valor = rotear(link, em=programa).valor
    except Exception:
        valor = link
    return _chave_dedup(valor, programa)


def link_curto(link: str, limite: int = 40) -> str:
    """``play.qobuz.com/album/123`` (sem esquema/query, cortado).

    Query/fragmento podem trazer token/código: nunca vão ao
    resultado do Atalho.
    """
    texto = re.sub(r"^https?://", "", str(link).strip())
    texto = texto.split("?")[0].split("#")[0]
    return texto if len(texto) <= limite else texto[: limite - 1] + "…"


def etiqueta_do_tipo(programa: str, tipo: str) -> str:
    """``[ QOBUZ · ÁLBUM ]``: programa e tipo, como no resumo final."""
    nome_tipo = _TIPOS.get(tipo, tipo).upper()
    return f"[ {programa.upper()} · {nome_tipo} ]" if programa else f"[ {nome_tipo} ]"


def rotulo_do_link(link: str) -> str:
    """``[ QOBUZ · ÁLBUM ] 123``: o que dá para dizer sem consultar a rede."""
    chave = chave_do_link(link)
    if chave is None:
        return link_curto(link)
    return f"{etiqueta_do_tipo(chave[0], chave[1])} {chave[2]}"


def rotulo_com_nome(link: str, nome: str = "", *, programa: str = "", tipo: str = "") -> str:
    """``[ TIDAL · ÁLBUM ] Artista — Título``; sem nome, o id.

    ID/ISRC sem URL/prefixo também usa o nome aprendido (com o
    programa/tipo de quem chama): nome conhecido nunca é descartado
    só porque a referência não tem chave de link.
    """
    limpo = _texto_puro(nome)
    chave = chave_do_link(link)
    if chave is None:
        if limpo:
            if programa or tipo:
                return f"{etiqueta_do_tipo(programa, tipo or 'id')} {limpo}"
            return limpo
        return link_curto(link)
    return f"{etiqueta_do_tipo(chave[0], chave[1])} {limpo or chave[2]}"


def nome_do_slug(link: str) -> str:
    """Plano B sem rede: o trecho do link do Qobuz vira nome legível.

    Só Qobuz tem slug no caminho: ``tidal.com/playlist/111/u`` não
    pode virar nome "111" (é o ID, não nome conhecido da playlist).
    """
    chave = chave_do_link(link)
    if chave is not None and chave[0] != QOBUZ:
        return ""
    achado = _SLUG_QOBUZ.search(str(link))
    if achado is None or len(achado.group(1)) < 3 or achado.group(1).isdigit():
        return ""  # trecho curto/numérico não é nome (é só o caminho/ID)
    return " ".join(parte.capitalize() for parte in achado.group(1).split("-") if parte)


# ----------------------------------------------------------------------------
# Nome legível: cache compartilhado -> módulo leve do dono -> slug -> id
# ----------------------------------------------------------------------------
BUSCA_TIMEOUT_S = 4.0  # por consulta ao dono (deadline de ponta a ponta)
LISTAR_ORCAMENTO_S = 8.0  # tempo total de consulta por comando
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
_CONTROLE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_SEGREDO = re.compile(
    r"(?i)[\"']?\b(user_auth_token|auth_token|access_token|token|app_id|"
    r"api_key|password|senha)\b[\"']?\s*[:=]\s*[\"']?[^\s,;}\]\"']+"
)
_URL = re.compile(r"https?://[^\s]+")
_MODULOS_DONO = {
    QOBUZ: ("qobuz_dl.auxiliares.fila", "qobuz_dl.fila"),
    TIDAL: ("tidal_dl.auxiliares.fila", "tidal_dl.fila"),
    DEEZER: ("deezer_dl.fila",),
}
_NOME_PROGRAMA = {QOBUZ: "Qobuz", TIDAL: "Tidal", DEEZER: "Deezer"}
# Reserva p/ instalação em ambiente separado (pipx): o módulo do dono
# não importa neste interpretador, mas o executável dele responde
# ``fila nome LINK`` em texto puro (mesmo contrato da porta leve).
_COMANDOS_DONO = {QOBUZ: ("qdl", "qobuz-dl"), TIDAL: ("tdl", "tidal-dl"), DEEZER: ("dzdl", "deezer-dl")}
_ENV_CMD_DONO = {QOBUZ: "ULTRA_DL_QOBUZ_CMD", TIDAL: "ULTRA_DL_TIDAL_CMD", DEEZER: "ULTRA_DL_DEEZER_CMD"}
ENV_NOME_DELEGADO = "ULTRA_DL_FILA_NOME_DELEGADO"


def _texto_puro(valor: object, limite: int = 200) -> str:
    """Texto de uma linha p/ Atalho: sem ANSI/controle/quebra."""
    texto = _CONTROLE.sub(" ", _ANSI.sub("", str(valor or "")))
    texto = " ".join(texto.split())
    return texto[:limite].rstrip() if limite > 0 else ""


_MARCAS_ACIONAVEIS = ("pip install", "udl login", "login --em", "udl retry", "udl config set")
_COMANDO_ENTRE_CRASES = re.compile(r"`[^`]+`")


def chave_instrucao(texto: str) -> str:
    """Chave de dedup de instrução: aspas/crases não criam outra cópia.

    Erro legado gravado com o comando duas vezes -- cabeça sem as
    aspas do perfil com espaços (``--perfil Casa Principal``,
    inválido no Windows) e linha de instrução com aspas -- é a
    MESMA instrução: vale a cópia com aspas, a única colável.
    """
    chave = " ".join(re.sub(r"[\"'`]", "", texto).lower().split())
    return re.sub(r"^(rode|execute|use)\s+", "", chave)


def separar_instrucao(linha: str) -> tuple[str, str]:
    """``(diagnóstico, instrução)`` de uma linha com comando acionável.

    O diagnóstico sai SEM o comando embutido e a instrução vai em
    linha própria, com as aspas preservadas: gravar os dois juntos
    duplicava o comando no ``.falhou`` (a cabeça perdia as aspas do
    perfil/caminho com espaços e o retry imprimia as duas cópias).
    Linha sem marca acionável volta inteira como diagnóstico.
    """
    if not any(marca in linha for marca in _MARCAS_ACIONAVEIS):
        return linha, ""
    inicio: int | None = None
    for achado in _COMANDO_ENTRE_CRASES.finditer(linha):
        if any(marca in achado.group(0) for marca in _MARCAS_ACIONAVEIS):
            inicio = achado.start()
            break
    if inicio is None:
        # Comando solto (sem crases): a instrução começa no verbo
        # ("rode udl login...") ou depois do ":" do diagnóstico
        # ("login expirado: udl --perfil \"Casa Principal\" login...").
        # Sem nenhum dos dois a linha é o comando inteiro (ex.:
        # caminho do Python citado + "-m pip install ..."): fica
        # inteira como instrução, sem cortar o prefixo do comando.
        marca_inicio = min(linha.index(marca) for marca in _MARCAS_ACIONAVEIS if marca in linha)
        verbo = re.search(r"\b(rode|execute|use)\s+", linha[:marca_inicio])
        if verbo:
            inicio = verbo.start()
        elif ": " in linha[:marca_inicio]:
            inicio = linha.rindex(": ", 0, marca_inicio) + 2
        else:
            return "", linha
    prefixo = linha[:inicio].rstrip()
    if ": " in prefixo:
        # "login expirado no Tidal: rode `...`": diagnóstico antes
        # do ":", instrução do verbo em diante.
        diagnostico, _, resto = prefixo.rpartition(": ")
        if resto.strip().lower() in ("rode", "execute", "use", "confira com", "reinstale com"):
            return diagnostico.strip(), f"{resto.strip()} {linha[inicio:]}".strip()
        return prefixo, linha[inicio:].strip()
    # Sem ":": o verbo no fim do prefixo ("falhou ao importar,
    # rode `pip install ...`", ou a linha começando "rode `...`")
    # é da instrução, não do diagnóstico -- incluí-lo nela faz a
    # mesma instrução com/sem diagnóstico ter a mesma chave.
    verbo = re.search(r"(?:^|[\s,;])(rode|execute|use)\s*$", prefixo, flags=re.IGNORECASE)
    if verbo:
        diagnostico = prefixo[: verbo.start()].strip(" :;,")
        return diagnostico, f"{verbo.group(1).lower()} {linha[inicio:]}".strip()
    diagnostico = re.sub(r"[\s,;]*com\s*$", "", prefixo, flags=re.IGNORECASE)
    return diagnostico.strip(" :"), linha[inicio:].strip()


def _motivo_curto(valor: object, limite: int = 140) -> str:
    """Motivo de falha curto e seguro: sem query/token/JSON/ANSI.

    Diagnóstico curto SEM comando embutido + instrução acionável
    (reparo/instalação, login, retry) em linha separada, inteira e
    com as aspas do perfil/caminho: cortar em 300 caracteres fazia
    o comando sumir do resumo do Atalho quando a mensagem de
    importação era longa, e repetir o comando na cabeça -- sem as
    aspas -- gravava uma cópia inválida ao lado da colável.
    """
    bruto = _ANSI.sub("", str(valor or ""))[:4000]
    diagnosticos: list[str] = []
    instrucoes: list[str] = []
    for linha in bruto.splitlines():
        limpa = " ".join(linha.split())
        limpa = _URL.sub(lambda achado: link_curto(achado.group(0), 80), limpa)
        limpa = _SEGREDO.sub(r"\1=…", limpa)
        if not limpa:
            continue
        diagnostico, instrucao = separar_instrucao(limpa)
        if diagnostico:
            diagnosticos.append(diagnostico)
        if instrucao:
            chave = chave_instrucao(instrucao)
            posicao = next((i for i, outra in enumerate(instrucoes) if chave_instrucao(outra) == chave), None)
            if posicao is None:
                instrucoes.append(instrucao[:400])
            elif '"' in instrucao and '"' not in instrucoes[posicao]:
                instrucoes[posicao] = instrucao[:400]  # a cópia com aspas é a colável
    texto = _texto_puro(" ".join(diagnosticos), max(500, limite))
    texto = _URL.sub(lambda achado: link_curto(achado.group(0), 80), texto)
    texto = _SEGREDO.sub(r"\1=…", texto)
    texto = " ".join(texto.replace("{", " ").replace("}", " ").replace('"', " ").split())
    curto = texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"
    if not instrucoes:
        return curto
    cabeca = curto[:180].rstrip(" …")
    partes = ([cabeca] if cabeca else []) + instrucoes[:4]
    return "\n".join(partes)[:1200]


def _rede_ligada() -> bool:
    # Qualquer uma das variáveis (nova ou antigas dos três programas)
    # desligando vale p/ a fila única inteira.
    return not any(
        os.environ.get(env, "1").strip().lower() in {"0", "false", "nao", "não"}
        for env in (
            "ULTRA_DL_FILA_REDE",
            "QOBUZ_DL_FILA_REDE",
            "TIDAL_DL_FILA_REDE",
            "DEEZER_DL_FILA_REDE",
        )
    )


# Por que o último nome não veio (p/ adicionar/listar/nome dizerem na tela).
_ultimo_erro: list[str] = []


def ultimo_erro() -> str:
    """Motivo curto da última consulta de nome que falhou ("" se veio)."""
    return _ultimo_erro[-1] if _ultimo_erro else ""


def _registrar_erro(texto: str) -> None:
    _ultimo_erro.append(_motivo_curto(texto))


def _aviso_sem_nome() -> str:
    """Linha final dizendo por que uma consulta de nome falhou (se falhou)."""
    motivo = ultimo_erro()
    return f"\n\nSem o nome: {motivo}" if motivo else ""


def _com_prazo(
    funcao: Callable[[], tuple[str | None, str]],
    prazo: float,
    motivo_timeout: str,
    *,
    graca: float = 0.0,
    iniciado: list[bool] | None = None,
) -> str | None:
    """Roda ``funcao`` com deadline de ponta a ponta p/ quem chama.

    A espera é limitada ao prazo total numa thread daemon -- estourou,
    degrada na hora com motivo curto e o resultado tardio é descartado
    (nada é gravado no cache). Sem thread (ambiente restrito), chama
    direto, ainda com o timeout que o dono recebeu. Nos dois caminhos
    a consulta roda com contexto vazio: orçamento HTTP/captura de
    quem chamou não vaza para ela (no free-threaded a thread nova
    herdaria o contexto do criador).
    """
    resultado: list[tuple[str | None, str]] = []

    def alvo() -> None:
        try:
            resultado.append(funcao())
        except Exception as exc:  # degrada, nunca trava o comando
            resultado.append((None, f"{type(exc).__name__}: {exc}"))

    try:
        fio = thread_isolada(alvo, daemon=True)
        fio.start()
    except Exception:
        isolada(alvo)()
        nome, erro = resultado[0]
        if erro:
            _registrar_erro(erro)
        return nome
    fio.join(prazo)
    if fio.is_alive():
        # Graça só p/ limpar subprocesso realmente iniciado (matar/
        # recolher); nome que chega nela é tardio e é descartado.
        if graca and iniciado and iniciado[0]:
            fio.join(graca)
        _registrar_erro(motivo_timeout)
        return None
    nome, erro = resultado[0]
    if erro:
        _registrar_erro(erro)
    return nome


def _explicito_config(programa: str, perfil: str = "") -> str:
    """``executavel_<programa>`` da config efetiva (perfil inclusive).

    Import tardio: a fila leve só lê a config do orquestrador quando
    a reserva de nome precisa dela. Falha de leitura degrada p/ ""
    (nome é extra, nunca trava a fila).
    """
    try:
        from ultra_core.orquestrador.config import ler_config

        return ler_config(perfil)[f"executavel_{programa}"].strip()
    except Exception:
        return ""


def _nome_pelo_executavel(
    programa: str,
    link: str,
    prazo: float,
    diretorio: str = "",
    iniciado: list[bool] | None = None,
    perfil: str = "",
) -> tuple[str | None, str]:
    """Reserva pipx/clone: ``<dono> fila nome LINK`` capturado, prazo curto.

    Só quando o módulo não importa neste interpretador. Explícito
    (config efetiva/perfil ou ambiente, mesma precedência do
    resolvedor de download) e PATH vencem; sem eles, qualquer dono
    cai no clone validado irmão/casa (módulo leve de fila dele com
    ``PYTHONPATH`` clone+ultra, módulo leve sem importar a CLI
    inteira), igual ao download pela rota clone. A saída é o
    texto puro do contrato (``[ QOBUZ · ÁLBUM ] Artista — Título`` ou
    tipo+id com ``Sem o nome: motivo``); qualquer desvio degrada com
    motivo curto, sem vazar stderr cru. ``ULTRA_DL_FILA_NOME_DELEGADO``
    impede delegação em círculo.
    """
    if os.environ.get(ENV_NOME_DELEGADO):
        return None, f"módulo do {_NOME_PROGRAMA[programa]} indisponível"
    configurado = _explicito_config(programa, perfil) or os.environ.get(_ENV_CMD_DONO[programa], "").strip()
    if configurado:
        try:
            # Regra do sistema alvo: no Windows aspa dupla agrupa e
            # some, caminho com barra invertida sai intacto.
            base = dividir_comando(configurado)
        except ValueError:
            base = []
    else:
        base = []
        for comando in _COMANDOS_DONO[programa]:
            achado = resolver_executavel(comando)
            if achado:
                base = [achado]
                break
    clone = ""
    if not base and not configurado:
        clone = clone_programa(programa)
        if clone:
            base = comando_clone(modulo_fila_clone(programa))
    if not base:
        return None, f"módulo do {_NOME_PROGRAMA[programa]} indisponível"
    # Lançador configurado pelo nome (qdl.cmd no PATH) resolve antes
    # de virar caminho; caminho explícito fica como está.
    resolvido = resolver_executavel(base[0])
    if resolvido:
        base = [resolvido, *base[1:]]
    # Link de terceiro nunca vai cru p/ o CMD: query/fragmento saem
    # (o nome só precisa do caminho/id) e aspa/% viram código, p/ o
    # CMD não interpretar pedaço do link como comando/expansão.
    link_limpo = link.split("?")[0].split("#")[0].replace("%", "%25").replace('"', "%22")
    ambiente = dict(os.environ)
    if clone:
        ambiente.update(ambiente_clone(clone, ambiente))
    ambiente[ENV_NOME_DELEGADO] = "1"
    ambiente["PYTHONIOENCODING"] = "utf-8"
    if diretorio:
        ambiente[ENV_FILA_DIR] = diretorio
    argv: list[str] | str = [*base, "nome", link_limpo] if clone else [*base, "fila", "nome", link_limpo]
    if eh_windows() and base[0].lower().endswith((".bat", ".cmd")):
        # CreateProcess não executa batch direto: via cmd, linha única.
        comando_batch = [os.path.abspath(base[0]), *base[1:], "fila", "nome", link_limpo]
        interpretador = os.environ.get("COMSPEC", "cmd.exe")
        argv = f'{interpretador} /d /s /c "{juntar_comando(comando_batch, windows=True)}"'
    if iniciado is not None:
        iniciado[0] = True
    try:
        resultado = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=prazo,
            check=False,
            env=ambiente,
        )
    except subprocess.TimeoutExpired:
        return None, "tempo esgotado ao consultar o nome"
    except OSError:
        return None, f"módulo do {_NOME_PROGRAMA[programa]} indisponível"
    linhas = [_texto_puro(linha) for linha in (resultado.stdout or "").splitlines()]
    linhas = [linha for linha in linhas if linha]
    motivo = ""
    for linha in linhas:
        if linha.startswith("Sem o nome:"):
            motivo = linha.removeprefix("Sem o nome:").strip()
    if resultado.returncode != 0 or not linhas:
        return None, motivo or f"módulo do {_NOME_PROGRAMA[programa]} indisponível"
    rotulo = linhas[0]
    nome = rotulo.partition("] ")[2] if rotulo.startswith("[") else rotulo
    chave = chave_do_link(link)
    if not nome or (chave is not None and nome == chave[2]):
        return None, motivo or "tempo esgotado ao consultar o nome"
    return nome, ""


def _buscar_nome_do_dono(
    link: str,
    timeout: float,
    buscar: Callable[[str, float], str | None] | None = None,
    *,
    diretorio: str = "",
    reserva: bool = False,
    perfil: str = "",
) -> str | None:
    """Nome legível perguntado ao dono do link (nunca inventado aqui).

    Delega ao módulo leve do dono (``buscar_nome`` do qobuz/tidal/
    deezer, o mesmo contrato da porta ``python3 -m qobuz_dl.fila
    nome LINK``):
    login/credencial/rede são dele. Módulo fora deste interpretador
    (pipx em ambiente separado) cai na reserva ``<dono> fila nome``
    capturada com o mesmo prazo. Sem o programa, ``None``
    com motivo curto em ``ultimo_erro()`` e o rótulo fica tipo+id.
    Deadline curto de ponta a ponta, resposta sempre texto puro de uma
    linha; nome só de dígitos vale (playlist ``2026``), exceto o id.
    """
    if timeout <= 0:
        _registrar_erro("tempo esgotado ao consultar o nome")
        return None
    prazo = min(float(timeout), BUSCA_TIMEOUT_S)
    fim = time.monotonic() + prazo
    iniciado = [False]
    chave = chave_do_link(link)
    ident = chave[2] if chave else ""
    programa = chave[0] if chave else ""

    def restante() -> float:
        # A soma/subtração de floats pode ultrapassar ``prazo`` por
        # alguns ULPs (notavelmente no Windows); nunca repassar mais
        # tempo ao dono do que o orçamento concedido.
        return min(prazo, max(0.0, fim - time.monotonic()))

    def consultar() -> tuple[str | None, str]:
        try:
            if buscar is not None:
                achado = buscar(link, restante())
            elif programa in _MODULOS_DONO:
                achado = None
                for nome_modulo in _MODULOS_DONO[programa]:
                    try:
                        if importlib.util.find_spec(nome_modulo) is None:
                            continue
                    except (ImportError, ValueError):
                        continue
                    modulo = importlib.import_module(nome_modulo)
                    funcao = getattr(modulo, "buscar_nome", None)
                    if callable(funcao):
                        achado = funcao(link, restante())
                        break
                else:
                    if reserva:
                        # Janela de resposta inteira até o deadline
                        # absoluto; matar/recolher o filho pode passar
                        # dele pela graça do _com_prazo (nada órfão).
                        sobra = restante()
                        if sobra <= 0:
                            return None, "tempo esgotado ao consultar o nome"
                        return _nome_pelo_executavel(programa, link, sobra, diretorio, iniciado, perfil)
                    return None, f"módulo do {_NOME_PROGRAMA[programa]} indisponível"
                if not achado:
                    # O dono registra o motivo dele (rede/API/timeout).
                    motivo_dono = getattr(modulo, "ultimo_erro", None)
                    if callable(motivo_dono) and motivo_dono():
                        return None, str(motivo_dono())
            else:
                return None, ""
        except Exception as exc:  # dono ausente/quebrado: degrada, não trava
            if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower():
                return None, "tempo esgotado ao consultar o nome"
            return None, f"{type(exc).__name__}: {exc}"
        limpo = _texto_puro(achado)
        return (limpo if limpo and limpo != ident else None), ""

    return _com_prazo(
        consultar,
        prazo,
        "tempo esgotado ao consultar o nome",
        graca=0.5 if reserva else 0.0,
        iniciado=iniciado,
    )


# ----------------------------------------------------------------------------
# Banner do retry (telas de no máximo 32 caracteres, desenho aprovado)
# ----------------------------------------------------------------------------
TITULO_MAX = 32


def _encurtar_parte(texto: str, limite: int) -> str:
    """Corta uma parte com reticências no fim dela (não do nome todo)."""
    if limite <= 0:
        return ""
    if len(texto) <= limite:
        return texto
    if limite == 1:
        return "…"
    if texto[limite] == " ":
        return texto[:limite]  # cortou numa fronteira de palavra
    return texto[: limite - 1].rstrip() + "…"


def encurtar_nome(nome: str, limite: int = TITULO_MAX) -> str:
    """Nome ``artista — título`` cabendo em ``limite`` sem perder o título.

    O orçamento é dividido entre as duas partes (reticências no meio
    de cada uma quando preciso): artista longo não come o título
    inteiro, como cortava o truncamento só à direita.
    """
    texto = " ".join(str(nome).split())
    if len(texto) <= limite:
        return texto
    if limite <= 0:
        return ""
    artista, separador, titulo = texto.partition(" — ")
    if not separador:
        artista, separador, titulo = texto.partition(" - ")
    if not separador or not artista or not titulo:
        return _encurtar_parte(texto, limite)
    sobra = limite - len(" — ")
    if sobra < 2:
        return _encurtar_parte(texto, limite)
    # Quem é curto fica inteiro; o resto vai para quem é longo. Com
    # os dois longos, o título fica com a maior parte (é o que
    # identifica o lançamento na tela curta) e o artista com o resto.
    limite_titulo = min(len(titulo), max((sobra * 3 + 4) // 5, sobra - len(artista)))
    limite_artista = sobra - limite_titulo
    if limite_artista > len(artista):
        limite_titulo += limite_artista - len(artista)
        limite_artista = len(artista)
    return f"{_encurtar_parte(artista, limite_artista)} — {_encurtar_parte(titulo, limite_titulo)}"


def titulo_retry(indice: int, total: int, nome: str = "") -> str:
    """Tela do banner do retry: ``Retry 1/3 · KATSEYE — WILD`` (≤ 32).

    A posição é entre os falhos da rodada e só entra com mais de 1
    falho (``Retry 1/1 ·`` não informa, como ``Fila 1/1 ·`` no
    desenho de 32); sem nome conhecido, só a posição (nunca o ID
    sozinho ocupando a tela).
    """
    base = f"Retry {indice}/{total}" if total > 1 else "Retry"
    limpo = " ".join(str(nome).split())
    if not limpo:
        return base[:TITULO_MAX]
    prefixo = f"{base} · "
    return prefixo + encurtar_nome(limpo, TITULO_MAX - len(prefixo))


def titulo_direto(indice: int, total: int, nome: str = "") -> str:
    """Tela do banner do download direto: ``Download 1/2 · nome`` (≤ 32).

    Mesma regra do retry/fila: a posição só entra com mais de 1 link
    (``Download 1/1 ·`` não informa) e sem nome conhecido fica só a
    posição/rótulo, nunca o ID sozinho ocupando a tela.
    """
    base = f"Download {indice}/{total}" if total > 1 else "Download"
    limpo = " ".join(str(nome).split())
    if not limpo:
        return base[:TITULO_MAX]
    prefixo = f"{base} · "
    return prefixo + encurtar_nome(limpo, TITULO_MAX - len(prefixo))


def titulo_falta(quantidade: int) -> str:
    """Tela do que falta: ``Retry · falta 1 faixa`` (≤ 32)."""
    if quantidade <= 1:
        return "Retry · falta 1 faixa"
    return f"Retry · faltam {quantidade} faixas"[:TITULO_MAX]


# ----------------------------------------------------------------------------
# Onde a fila mora
# ----------------------------------------------------------------------------
def _eh_ios(ambiente: Mapping[str, str]) -> bool:
    casa = ambiente.get("HOME") or os.path.expanduser("~")
    return sys.platform == "ios" or (
        sys.platform == "darwin"
        and "/Containers/Data/Application/" in casa.replace("\\", "/")
        and os.path.isdir(os.path.join(casa, "Documents"))
    )


def pasta_config_ultra(ambiente: Mapping[str, str] | None = None) -> str:
    """Pasta de config do ultra-dl (a mesma do orquestrador ``udl``)."""
    env = os.environ if ambiente is None else ambiente
    manual = env.get(ENV_CONFIG_DIR, "").strip()
    if manual:
        return os.path.normpath(expandir_caminho(manual, env=env))
    dispositivo = "ios" if _eh_ios(env) else detectar_dispositivo(env)
    return pasta_config_nativa("ultra-dl", env=env, dispositivo=dispositivo)


def diretorio_padrao(ambiente: Mapping[str, str] | None = None) -> str:
    """``<config ultra-dl>/fila``, com os overrides do ambiente.

    ``ULTRA_DL_FILA_DIR`` manda para todos de uma vez. Sem ela, uma
    variável antiga (``QOBUZ_DL_FILA_DIR``/``TIDAL_DL_FILA_DIR``/
    ``DEEZER_DL_FILA_DIR``)
    aponta para o mesmo lugar compartilhado -- o Atalho antigo que
    já define a variável continua enxergando a fila certa.
    """
    env = os.environ if ambiente is None else ambiente
    manual = env.get(ENV_FILA_DIR, "").strip()
    if manual:
        return os.path.normpath(expandir_caminho(manual, env=env))
    antigas = [env.get(nome, "").strip() for nome in _ENVS_ANTIGAS.values()]
    antigas = [valor for valor in antigas if valor]
    if antigas:
        return os.path.normpath(expandir_caminho(antigas[0], env=env))
    return os.path.join(pasta_config_ultra(env), "fila")


def _com_retry_windows(operacao: Callable[[], Any]) -> Any:
    """Repete rename/replace/remove sob WinError 5/32/33 (arquivo em uso).

    No Windows, outro comando lendo a fila segura o arquivo e a
    renomeação falha na hora; no POSIX/iOS a primeira tentativa já
    decide. (Mesmo desenho das filas antigas dos irmãos.)
    """
    tentativa = 0
    while True:
        try:
            return operacao()
        except OSError as exc:
            if os.name != "nt" or getattr(exc, "winerror", None) not in {5, 32, 33} or tentativa == 49:
                raise
            tentativa += 1
            time.sleep(min(0.01 * tentativa, 0.1))


def _gravar_atomico(caminho: str, texto: str) -> None:
    pasta = os.path.dirname(os.path.abspath(caminho))
    os.makedirs(pasta, exist_ok=True)
    temporario = os.path.join(pasta, f".tmp-{uuid.uuid4().hex}")
    with open(temporario, "w", encoding="utf-8", newline="\n") as arquivo:
        arquivo.write(texto)
    _com_retry_windows(lambda: os.replace(temporario, caminho))


@dataclass
class Item:
    """Um link na fila compartilhada (um arquivo na pasta)."""

    nome: str  # nome do arquivo (<instante>-<id>.link etc.)
    caminho: str
    link: str
    programa: str = ""
    perfil: str = ""
    flags: list[str] = field(default_factory=list)
    tentativas: int = 0
    erro: str = ""
    criado_em: float = 0.0
    estado: str = "pendente"  # "pendente" | "andamento" | "falhou"
    dados: dict[str, Any] = field(default_factory=dict)  # JSON completo do arquivo

    @property
    def id(self) -> str:
        return str(self.dados.get("id") or self.nome.rsplit(".", 1)[0])

    @property
    def referencia(self) -> str:
        """Compatibilidade com a fila antiga do udl (``referencia``)."""
        return self.link

    @property
    def nome_aprendido(self) -> str:
        """Nome aprendido durante o download, gravado no item.

        É a 3ª fonte do nome no resumo/listar (JSON do dono >
        ``nomes.json`` > nome gravado no item > ID com motivo):
        quem baixou grava aqui ao marcar ``.falhou``/parcial, para
        o item nunca aparecer só pelo ID depois.
        """
        return _texto(self.dados.get("nome"))

    @property
    def motivo(self) -> str:
        """Compatibilidade com as filas antigas dos irmãos (``motivo``)."""
        return self.erro

    @property
    def chave(self) -> str:
        return _chave_dedup(self.link, self.programa)

    def para_dict(self) -> dict[str, Any]:
        """Dict compatível com a API antiga ``orquestrador.fila.ler``."""
        dados = dict(self.dados)
        dados.update(
            {
                "id": self.id,
                "referencia": self.link,
                "link": self.link,
                "programa": self.programa,
                "perfil": self.perfil,
                "flags": list(self.flags),
                "tentativas": self.tentativas,
                "erro": self.erro,
                "nome": self.nome_aprendido,
                "criado_em": self.criado_em,
                "estado": self.estado,
                "nome_arquivo": self.nome,
            }
        )
        return dados


@dataclass
class Adicao:
    link: str
    programa: str = ""
    resultado: str = "novo"  # "novo" | "repetido" | "andamento" | "invalido"
    posicao: int = 0
    rodando: bool = False


@dataclass
class Resultado:
    """O que o consumidor fez numa rodada da fila compartilhada."""

    links: int = 0
    concluidos: list[Item] = field(default_factory=list)
    falharam: list[Item] = field(default_factory=list)
    codigo: int = 0
    cancelado: bool = False
    # JSON agregado das delegações (--atalho-json dos irmãos), quando houve.
    agregado: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.falharam and self.codigo == 0 and not self.cancelado


def _inteiro(valor: object) -> int:
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else 0


def _numero(valor: object) -> float:
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return float(valor)
    return 0.0


def _texto(valor: object) -> str:
    return valor.strip() if isinstance(valor, str) else ""


# ----------------------------------------------------------------------------
# Detalhe do resultado do programa dono (JSON interno --atalho-json)
# ----------------------------------------------------------------------------
# O dono devolve uma linha JSON mesmo quando sai com código 1 por
# parcial (12/13 prontas): quem consome lê esse JSON e agrega, em vez
# de descartar e mostrar só "saiu com código 1" + ID. As chaves
# aceitas são as do contrato dos irmãos, com sinônimos defensivos
# para versão antiga do dono não quebrar o resumo (valor ausente ou
# vazio nunca apaga o que já se sabia do item).
_CHAVES_NOME = ("nome", "titulo", "title", "album", "álbum")
_CHAVES_ARTISTA = ("artista", "artist")
_CHAVES_NOVAS = ("novas", "baixadas", "novos")
_CHAVES_JA_ESTAVAM = ("ja_estavam", "ja_existiam", "puladas", "existentes", "ja_tinha")
_CHAVES_PRONTAS = ("prontas", "concluidas", "concluídas", "ok_faixas")
_CHAVES_TOTAL = ("total_faixas", "faixas_total", "total", "faixas")
_CHAVES_FALTARAM = ("faltaram", "faixas_que_faltaram", "faixas_faltaram", "falhas_detalhe", "erros_detalhe")
_CHAVES_MOTIVO = ("motivo", "erro", "mensagem", "detalhe")
_CHAVES_TIPO = ("tipo", "type")
_CHAVES_DURACAO = ("duracao_s", "duracao_segundos", "tempo_s")
# Estados por faixa dos irmãos e do pipeline compartilhado
# (pronta/ja_existia/parcial/falha): o mesmo desfecho com outro
# nome não pode sumir da contagem nem do retry.
_ESTADOS_NOVAS = ("baixada", "baixado", "pronta", "pronto", "concluida", "concluída")
_ESTADOS_JA_ESTAVAM = ("existente", "existentes", "ja_existia", "já existia", "existing")
_ESTADOS_FALHA = ("falha", "falhou", "erro", "failed", "error")
_ESTADOS_PARCIAL = ("parcial", "incompleta", "incompleto", "partial")


def _primeiro_inteiro(dados: Mapping[str, Any], chaves: Iterable[str]) -> int:
    for chave in chaves:
        valor = dados.get(chave)
        if isinstance(valor, int) and not isinstance(valor, bool) and valor >= 0:
            return valor
    return 0


def _primeiro_numero(dados: Mapping[str, Any], chaves: Iterable[str]) -> float:
    for chave in chaves:
        valor = dados.get(chave)
        if isinstance(valor, (int, float)) and not isinstance(valor, bool) and valor > 0:
            return float(valor)
    return 0.0


def _texto_seguro(valor: object, limite: int = 200) -> str:
    """Uma linha do JSON do dono, pronta p/ o resumo do Atalho.

    Sem ANSI/controle, sem URL com query e sem segredo ``chave=valor``:
    o JSON é canal interno, mas nome/motivo dele vão para o resultado
    em texto puro e nunca podem vazar token nem quebrar o resumo.
    """
    limpo = _texto_puro(valor, max(limite, 500))
    limpo = _URL.sub(lambda achado: link_curto(achado.group(0), 80), limpo)
    limpo = _SEGREDO.sub(r"\1=…", limpo)
    return limpo[:limite].rstrip() if limite > 0 else ""


def _motivo_seguro(valor: object) -> str:
    """Motivo do dono sanitizado, preservando linhas de instrução.

    Comando de reparo/instalação mora numa linha própria e precisa
    sobreviver inteiro até o resumo; o resto sai sem ANSI/controle,
    sem URL com query e sem segredo.
    """
    bruto = _ANSI.sub("", str(valor or ""))[:4000]
    linhas: list[str] = []
    for linha in bruto.splitlines() or [bruto]:
        limpa = " ".join(_CONTROLE.sub(" ", linha).split())
        limpa = _URL.sub(lambda achado: link_curto(achado.group(0), 80), limpa)
        limpa = _SEGREDO.sub(r"\1=…", limpa)
        if limpa:
            linhas.append(limpa[:400])
    return "\n".join(linhas[:6])[:1200]


def _primeiro_texto(dados: Mapping[str, Any], chaves: Iterable[str]) -> str:
    for chave in chaves:
        texto = _texto_seguro(dados.get(chave))
        if texto:
            return texto
    return ""


def _nome_do_detalhe(dados: Mapping[str, Any]) -> str:
    """``Artista — Título`` sem duplicar o artista que já veio no nome."""
    nome = _primeiro_texto(dados, _CHAVES_NOME)
    artista = _primeiro_texto(dados, _CHAVES_ARTISTA)
    if artista and nome:
        minusculo = nome.lower()
        if " — " in nome or minusculo.startswith(artista.lower()):
            return nome
        return f"{artista} — {nome}"
    return nome or artista


def _rotulo_falta(numero: object, titulo: str) -> str:
    """``07 Hootie Frutti``: número de faixa com dois dígitos."""
    bruto = str(numero).strip() if numero is not None else ""
    if bruto.isdigit():
        bruto = f"{int(bruto):02d}" if int(bruto) > 0 else ""
    return " ".join(parte for parte in (bruto, titulo) if parte)


def _faltaram_do_detalhe(dados: Mapping[str, Any]) -> list[dict[str, str]]:
    """Faixas que faltaram: ``[{nome, rotulo, motivo}]``, sem ID cru.

    ``nome`` e ``rotulo`` carregam o mesmo texto: o resumo do baixar
    lê ``nome`` e o do retry lê ``rotulo`` -- um formato só p/ os
    três programas, sem cada leitor traduzir o JSON do dono.
    """
    bruto: object = None
    for chave in _CHAVES_FALTARAM:
        if isinstance(dados.get(chave), list):
            bruto = dados[chave]
            break
    if bruto is None and isinstance(dados.get("falhas"), list):
        bruto = dados["falhas"]
    faltaram: list[dict[str, str]] = []
    if not isinstance(bruto, list):
        return faltaram
    for entrada in bruto:
        if isinstance(entrada, dict):
            numero = entrada.get("numero", entrada.get("track", entrada.get("posicao", "")))
            titulo = _primeiro_texto(entrada, ("titulo", "nome", "title", "faixa"))
            motivo_bruto = next(
                (entrada[chave] for chave in _CHAVES_MOTIVO if _texto(entrada.get(chave))), ""
            )
            motivo = _texto_seguro(motivo_bruto, 300)
            rotulo = _rotulo_falta(numero, titulo)
            if rotulo or motivo:
                faltaram.append({"nome": rotulo, "rotulo": rotulo, "motivo": motivo})
        elif isinstance(entrada, str) and entrada.strip():
            rotulo = _texto_seguro(entrada, 300)
            if rotulo:
                faltaram.append({"nome": rotulo, "rotulo": rotulo, "motivo": ""})
    return faltaram


_TIPOS_COLECAO = {"playlist", "mix", "artist", "artista", "label", "gravadora"}


def eh_tipo_colecao(tipo: object) -> bool:
    """Playlist/mix/artista/gravadora: o item dentro não é o nome do link."""
    return str(tipo or "").strip().lower() in _TIPOS_COLECAO


def _contagem_presente(fontes: Iterable[Mapping[str, Any]], chaves: Iterable[str]) -> bool:
    """Contagem informada de verdade (0 explícito conta; ausente não)."""
    return any(
        isinstance(fonte.get(chave), int) and not isinstance(fonte.get(chave), bool) and fonte[chave] >= 0
        for fonte in fontes
        for chave in chaves
    )


def _prontas_da_fonte(fonte: Mapping[str, Any]) -> tuple[int, bool]:
    """``(prontas, exata)`` de UMA fonte (raiz ou um item).

    Exata é ``prontas`` explícita ou ``novas`` + ``ja_estavam`` as
    duas na mesma fonte. Só uma das duas (ex.: ``novas`` sem
    ``ja_estavam``) não fecha as prontas -- o resto pode já estar
    no disco -- mas o que foi informado é LIMITE INFERIOR delas:
    12 novas de 13 são pelo menos 12 prontas, nunca zero (zerar
    fazia download parcial com falha aparecer como falha total).
    Limite inferior distingue parcial de falha total, mas sozinho
    não prova falta: quem prova é contagem exata abaixo do total.
    """
    if _contagem_presente([fonte], _CHAVES_PRONTAS):
        return _primeiro_inteiro(fonte, _CHAVES_PRONTAS), True
    novas_informada = _contagem_presente([fonte], _CHAVES_NOVAS)
    ja_informada = _contagem_presente([fonte], _CHAVES_JA_ESTAVAM)
    limite = (_primeiro_inteiro(fonte, _CHAVES_NOVAS) if novas_informada else 0) + (
        _primeiro_inteiro(fonte, _CHAVES_JA_ESTAVAM) if ja_informada else 0
    )
    return limite, novas_informada and ja_informada


def _falta_provada_da_fonte(fonte: Mapping[str, Any]) -> int:
    """Faixas comprovadamente faltando numa fonte (0 = não prova).

    Só contagem EXATA de prontas (explícita ou novas+ja_estavam)
    abaixo de um total informado na MESMA fonte prova falta --
    inclusive dentro de um álbum da playlist, mesmo quando outro
    álbum não informou contagem e a soma parcial não prova nada
    contra o total da raiz.
    """
    prontas, exata = _prontas_da_fonte(fonte)
    if exata and _contagem_presente([fonte], _CHAVES_TOTAL):
        return max(_primeiro_inteiro(fonte, _CHAVES_TOTAL) - prontas, 0)
    return 0


def detalhe_incompleto(detalhe: Mapping[str, Any] | None) -> bool:
    """Faltou algo registrável p/ ``.falhou``/retry (regra única).

    ``ok: false``, ``falhas`` ou ``faltaram`` sempre contam; e
    contagens CONHECIDAS com ``prontas < total`` também -- mesmo com
    código de saída 0 e sem nenhum dos outros sinais (ex.:
    ``{"novas": 12, "prontas": 12, "total": 13}`` é parcial, nunca
    sucesso), inclusive dentro de um item/álbum da playlist quando
    outro item não informou contagem (a soma parcial contra o
    total da raiz não prova, mas a falta certa do álbum prova).
    Quem normaliza marca ``incompleto`` sabendo o que foi
    informado; detalhe legado/manual sem a marca vale pelas chaves
    ``prontas``/``total`` presentes e pelos ``itens`` crus. Baixar
    da fila, download direto e retry decidem por aqui, sem cada um
    ter a sua regra.
    """
    if not isinstance(detalhe, Mapping) or not detalhe:
        return False
    if (
        detalhe.get("ok") is False
        or _inteiro(detalhe.get("falhas"))
        or detalhe.get("faltaram")
        or detalhe.get("parciais")
    ):
        return True
    # Incompleto explícito do dono (todas as faixas presentes, mas
    # tags/capa/letra por completar) é registrável mesmo com
    # prontas == total: sem isto a normalização apagava a marca e
    # fila/Atalho/retry tratavam o incompleto como sucesso.
    if detalhe.get("incompleto") is True or detalhe.get("parcial") is True:
        return True
    itens = detalhe.get("itens")
    if isinstance(itens, list) and any(
        _falta_provada_da_fonte(item)
        or item.get("incompleto") is True
        or item.get("parcial") is True
        or str(item.get("estado") or item.get("status") or "").strip().lower() in _ESTADOS_PARCIAL
        for item in itens
        if isinstance(item, Mapping)
    ):
        return True
    if "incompleto" in detalhe:
        return bool(detalhe["incompleto"])
    if "prontas" in detalhe and "total" in detalhe:
        return _inteiro(detalhe.get("total")) > _inteiro(detalhe.get("prontas"))
    return False


def detalhe_do_resultado(dados: Mapping[str, Any] | None, *, tipo_link: str = "") -> dict[str, Any]:
    """Normaliza o JSON do dono num detalhe único do link.

    Aceita o agregado com ``itens`` (um lançamento por entrada) ou o
    item direto, e é a MESMA normalização do baixar da fila, do
    download direto do Atalho e do retry (``detalhe_do_json`` do
    orquestrador delega para cá). Devolve sempre as mesmas chaves:

    - ``nome``: nome principal p/ o resumo (raiz ou 1º item);
    - ``nomes``: TODOS os nomes ``Artista — Título`` dos itens, na
      ordem, sem duplicata (playlist/mix/artista não perde os demais);
    - ``nome_link``: nome que identifica o LINK -- é o que pode ir
      p/ ``nomes.json``/item. Só entra nome da raiz ou, sem nome na
      raiz, o item único quando tipo/identidade confirmam que ele
      representa o link (álbum/faixa); playlist/mix/artista/gravadora
      (``tipo_link`` de quem chama, ou tipo da raiz) sem nome
      próprio fica vazio, p/ o álbum de dentro -- mesmo sendo um
      item só -- não sobrescrever o nome conhecido da coleção;
    - ``tipo``, ``novas``, ``ja_estavam``, ``falhas``, ``prontas``,
      ``total``, ``duracao_s``: contagens do agregado e dos itens
      combinadas sem dobrar (vale a maior leitura conhecida de cada
      uma; ausente fica 0 = desconhecida, nunca inventada);
    - ``faltaram``: ``[{nome, rotulo, motivo}]`` da raiz e dos
      itens, sem duplicata;
    - ``incompleto``: faltou algo registrável (ver
      :func:`detalhe_incompleto`) -- contagem de prontas COMPLETA
      (raiz informando, ou todos os itens informando) abaixo de um
      total informado conta mesmo sem ``ok: false``/``falhas``/
      ``faltaram``, e ``ok``/``falhas`` acompanham a verdade; falta
      COMPROVADA dentro de um item (prontas exatas dele abaixo do
      total dele) também conta, mesmo com outro item sem contagem;
      soma parcial (item sem contagem valendo zero) nunca prova
      falta -- playlist concluída com um item sem contagem não vira
      falha. ``prontas`` sem contagem completa é limite inferior
      (novas/ja_estavam informadas somam o que se sabe), nunca zero
      fingido, p/ parcial não aparecer como falha total;
    - ``contagem_completa``: as prontas são leitura completa (não
      limite inferior/soma parcial), p/ resumo/motivo não mostrarem
      fração falsa;
    - ``motivo`` sanitizado (instrução acionável preservada),
      ``login_expirado`` e ``ok`` (``True``/``False``/``None`` =
      dono não informou; ``False`` em qualquer item vale).
    """
    detalhe: dict[str, Any] = {
        "nome": "",
        "nomes": [],
        "nome_link": "",
        "tipo": "",
        "novas": 0,
        "ja_estavam": 0,
        "falhas": 0,
        "prontas": 0,
        "total": 0,
        "faltaram": [],
        "parciais": [],
        "motivo": "",
        "login_expirado": False,
        "duracao_s": 0.0,
        "ok": None,
        "incompleto": False,
        "contagem_completa": False,
        "nome_link_origem": "",
    }
    if not isinstance(dados, dict) or not dados:
        return detalhe
    itens = dados.get("itens")
    com_itens = [item for item in itens if isinstance(item, dict)] if isinstance(itens, list) else []
    nome_raiz = _nome_do_detalhe(dados)
    nomes_itens = [nome for item in com_itens if (nome := _nome_do_detalhe(item))]
    nomes: list[str] = []
    for nome in ([nome_raiz] if nome_raiz else []) + nomes_itens:
        if nome not in nomes:
            nomes.append(nome)
    detalhe["nomes"] = nomes
    detalhe["nome"] = nome_raiz or (nomes_itens[0] if nomes_itens else "")
    tipo_raiz = _primeiro_texto(dados, _CHAVES_TIPO)
    # Coleção sem nome na raiz: o item de dentro (mesmo único) é um
    # álbum/faixa da playlist/mix/artista, não o nome dela -- nome_link
    # vazio preserva o nome conhecido no cache/item/resumo.
    colecao = eh_tipo_colecao(tipo_link) or eh_tipo_colecao(tipo_raiz)
    if nome_raiz:
        detalhe["nome_link"] = nome_raiz
        detalhe["nome_link_origem"] = "raiz"
    elif len(nomes_itens) == 1 and len(com_itens) <= 1 and not colecao:
        detalhe["nome_link"] = nomes_itens[0]
        detalhe["nome_link_origem"] = "item"
    detalhe["tipo"] = tipo_raiz or next(
        (tipo for item in com_itens if (tipo := _primeiro_texto(item, _CHAVES_TIPO))), ""
    )
    for fonte in [dados, *com_itens]:
        if not detalhe["motivo"]:
            bruto = next((fonte[chave] for chave in _CHAVES_MOTIVO if _texto(fonte.get(chave))), "")
            detalhe["motivo"] = _motivo_seguro(bruto)
        if fonte.get("login_expirado") is True or fonte.get("sessao_expirada") is True:
            detalhe["login_expirado"] = True
        if fonte.get("ok") is False:
            detalhe["ok"] = False
        elif fonte.get("ok") is True and detalhe["ok"] is None:
            detalhe["ok"] = True
    # Contagens: raiz (agregado) x soma dos itens -- a maior leitura
    # conhecida vale. Somar os dois dobraria quando a raiz já é a
    # soma; pegar só os itens perdia a raiz de dono antigo (só
    # totais) e só a raiz perdia dono que detalha por item.
    for chave, sinonimos in (
        ("novas", _CHAVES_NOVAS),
        ("ja_estavam", _CHAVES_JA_ESTAVAM),
        ("total", _CHAVES_TOTAL),
    ):
        detalhe[chave] = max(
            _primeiro_inteiro(dados, sinonimos),
            sum(_primeiro_inteiro(item, sinonimos) for item in com_itens),
        )
    # Item por faixa com ``estado``/``status`` também conta: baixada/
    # pronta é nova, existente/ja_existia já estava, parcial é falta
    # registrável (áudio presente, completar pendente) -- vale a
    # maior leitura, sem dobrar com a raiz que já somou as faixas.
    estados = [str(item.get("estado") or item.get("status") or "").strip().lower() for item in com_itens]
    novas_estado = sum(estados.count(estado) for estado in _ESTADOS_NOVAS)
    ja_estado = sum(estados.count(estado) for estado in _ESTADOS_JA_ESTAVAM)
    falhas_estado = sum(estados.count(estado) for estado in _ESTADOS_FALHA)
    parciais_estado = sum(estados.count(estado) for estado in _ESTADOS_PARCIAL)
    # Presença provada pelos estados, separada dos agregados: o
    # agregado ``novas``/``ja_estavam`` do dono pode já incluir o
    # áudio parcial, e somar parcial por cima contava a mesma
    # faixa duas vezes (total 2 virava 3/3 -- devin #133).
    presentes_estado = novas_estado + ja_estado + parciais_estado
    detalhe["novas"] = max(detalhe["novas"], novas_estado)
    detalhe["ja_estavam"] = max(detalhe["ja_estavam"], ja_estado)
    incompleto_explicito = any(
        fonte.get("incompleto") is True or fonte.get("parcial") is True for fonte in [dados, *com_itens]
    )
    # Prontas por fonte: exatas são prontas explícitas OU
    # novas+ja_estavam; só novas (ou só ja_estavam) informadas são
    # limite inferior da fonte, mesmo com itens -- 12 novas de 13
    # com falha são pelo menos 12 prontas (parcial), não zero
    # (falha total). Item sem contagem nenhuma entra zero na soma,
    # mas marca a leitura como PARCIAL -- ela é piso conhecido, não
    # o total de prontas, e não pode provar falta contra o total
    # da playlist; falta certa dentro de um item prova (abaixo).
    prontas_raiz, raiz_exata = _prontas_da_fonte(dados)
    prontas_itens = [_prontas_da_fonte(item) for item in com_itens]
    detalhe["prontas"] = max(prontas_raiz, sum(valor for valor, _exata in prontas_itens))
    detalhe["contagem_completa"] = raiz_exata or (
        bool(prontas_itens) and all(exata for _valor, exata in prontas_itens)
    )
    if any(estados):
        # Estado por faixa é contagem real de presença (pronta +
        # já existia + parcial presente), reconciliada com o
        # agregado pela maior leitura -- nunca somando as duas
        # fontes das mesmas faixas. Todos os itens com estado
        # conhecido fecham a contagem.
        detalhe["prontas"] = max(detalhe["prontas"], presentes_estado)
        # Novas e já-estavam reconciliadas são categorias distintas:
        # a soma é piso de presença mesmo quando a lista por estado
        # detalha só parte do álbum (agregado novas=2 + item
        # ja_existia de total 3 = 3 presentes, não falta inventada
        # p/ retry -- devin #133). Parcial fora do piso: o agregado
        # pode já incluí-la.
        detalhe["prontas"] = max(detalhe["prontas"], detalhe["novas"] + detalhe["ja_estavam"])
        if all(
            estado in _ESTADOS_NOVAS + _ESTADOS_JA_ESTAVAM + _ESTADOS_FALHA + _ESTADOS_PARCIAL
            for estado in estados
        ):
            detalhe["contagem_completa"] = True
    # Total também é piso por item: item com prontas conhecidas e
    # sem total próprio tem pelo menos essas faixas -- sem isto
    # álbum 9/10 + álbum 10 prontas sem total somava total 10 e as
    # 19 prontas "passavam" do total, escondendo a falta certa.
    detalhe["total"] = max(
        detalhe["total"],
        sum(
            max(_primeiro_inteiro(item, _CHAVES_TOTAL), valor)
            for item, (valor, _exata) in zip(com_itens, prontas_itens, strict=True)
        ),
    )
    faltaram: list[dict[str, str]] = []
    vistos: set[tuple[str, str]] = set()
    # Dono que detalha por faixa: item ``estado: falha`` com nome/
    # erro é a faixa que faltou, mesmo sem lista ``faltaram``;
    # ``estado: parcial`` é faixa presente por completar -- lista
    # própria (``parciais``), nunca faixa faltando nem falha, p/
    # total/resumo não inflarem nem chamarem o áudio entregue de
    # ausente.
    parciais: list[dict[str, str]] = []
    vistos_parciais: set[tuple[str, str]] = set()
    for item, estado in zip(com_itens, estados, strict=True):
        if estado in _ESTADOS_FALHA or estado in _ESTADOS_PARCIAL:
            rotulo = _nome_do_detalhe(item)
            motivo_item = _texto_seguro(
                next((item[chave] for chave in _CHAVES_MOTIVO if _texto(item.get(chave))), ""), 300
            )
            if not (rotulo or motivo_item):
                continue
            chave_falta = (rotulo, motivo_item)
            if estado in _ESTADOS_PARCIAL:
                if chave_falta not in vistos_parciais:
                    vistos_parciais.add(chave_falta)
                    parciais.append({"nome": rotulo, "rotulo": rotulo, "motivo": motivo_item})
            elif chave_falta not in vistos:
                vistos.add(chave_falta)
                faltaram.append({"nome": rotulo, "rotulo": rotulo, "motivo": motivo_item})
    detalhe["parciais"] = parciais
    for fonte in [*com_itens, dados]:
        for falta in _faltaram_do_detalhe(fonte):
            chave_falta = (falta["rotulo"], falta["motivo"])
            if chave_falta not in vistos:
                vistos.add(chave_falta)
                faltaram.append(falta)
    detalhe["faltaram"] = faltaram
    falhas_raiz = dados.get("falhas")
    detalhe["falhas"] = max(
        falhas_raiz if isinstance(falhas_raiz, int) and not isinstance(falhas_raiz, bool) else 0,
        sum(
            item["falhas"]
            for item in com_itens
            if isinstance(item.get("falhas"), int) and not isinstance(item.get("falhas"), bool)
        ),
        len(faltaram),
    )
    detalhe["duracao_s"] = _primeiro_numero(dados, _CHAVES_DURACAO) or sum(
        _primeiro_numero(item, _CHAVES_DURACAO) for item in com_itens
    )
    # Falta comprovada por fonte: prontas EXATAS abaixo do total
    # informado na mesma fonte -- na raiz, ou dentro de cada
    # item/álbum (soma dos itens; raiz x itens vale a maior
    # leitura, sem dobrar). Playlist código 0/total 20 com um
    # álbum 9/10 e outro só com total 10 tem falta certa de 1:
    # registrável p/ baixar e retry, mesmo com a soma parcial de
    # prontas (9) não provando nada contra os 20. Soma parcial
    # sozinha continua NÃO provando: playlist concluída (ok, sem
    # falhas) com item sem contagem não vira falha.
    falta_provada = max(
        _falta_provada_da_fonte(dados),
        sum(_falta_provada_da_fonte(item) for item in com_itens),
    )
    if parciais_estado and detalhe["total"]:
        # ``prontas`` agregada pode contar só as finalizadas: a
        # diferença p/ o total inclui a parcial PRESENTE, que não
        # é áudio ausente. Ausente provado é no máximo o que sobra
        # do total depois da presença/falha por estado (devin
        # #133: total 2, prontas 1, pronta+parcial = 2/2, sem
        # falha inventada nem total inflado).
        ausente_maximo = max(detalhe["total"] - presentes_estado - falhas_estado, 0)
        falta_provada = min(falta_provada, ausente_maximo)
    if falta_provada:
        detalhe["falhas"] = max(detalhe["falhas"], falta_provada)
        detalhe["ok"] = False
    if detalhe["total"] and detalhe["prontas"] > detalhe["total"]:
        # Prontas não passam do total: a leitura maior é a verdade
        # conhecida (total da raiz pode ser de links, não de faixas).
        detalhe["total"] = detalhe["prontas"]
    # Total cobre prontas + falta certa (provada ou listada em
    # faltaram): são faixas distintas, e sem isto total subestimado
    # igualava prontas e o parcial com prontas virava falha total.
    # Sem total informado em fonte nenhuma, a contagem numérica de
    # falhas também é falta certa: {itens: [{prontas: 12,
    # falhas: 1}]} sem total/faltaram não pode igualar total às
    # prontas (piso por item acima) e virar falha total -- são 12
    # prontas e 1 que faltou, total pelo menos 13. Com total
    # informado, falhas numéricas podem ser de links/álbuns e não
    # somam faixas ao denominador conhecido.
    total_informado = _contagem_presente([dados, *com_itens], _CHAVES_TOTAL)
    falta_certa = max(
        falta_provada,
        len(faltaram),
        0 if total_informado else detalhe["falhas"],
    )
    if falta_certa and detalhe["prontas"]:
        detalhe["total"] = max(detalhe["total"], detalhe["prontas"] + falta_certa)
        if not total_informado:
            # Total estimado (prontas + falhas) é mínimo, não
            # denominador exato: a falha pode ser de um álbum
            # inteiro. Contagem incompleta faz resumo/motivo
            # dizerem "pelo menos", sem fração falsa 12/13.
            detalhe["contagem_completa"] = False
    if not detalhe["total"] and (detalhe["prontas"] or detalhe["falhas"]):
        detalhe["total"] = detalhe["prontas"] + detalhe["falhas"]
    # Incompleto só com contagens completas: prontas COMPLETAS
    # (raiz informando, ou todos os itens informando prontas ou
    # novas+ja_estavam) abaixo de um total informado é falta
    # registrável mesmo sem ok:false/falhas/faltaram e mesmo com
    # saída 0 -- sem isto o parcial sumia e o retry removia o item.
    # Total informado pode ser piso (soma de parte dos itens):
    # prontas completas abaixo dele provam falta do mesmo jeito,
    # com falhas pelo menos a diferença.
    total_conhecido = _contagem_presente([dados, *com_itens], _CHAVES_TOTAL)
    if detalhe["contagem_completa"] and total_conhecido and detalhe["prontas"] < detalhe["total"]:
        detalhe["falhas"] = max(detalhe["falhas"], detalhe["total"] - detalhe["prontas"])
        detalhe["ok"] = False
    if incompleto_explicito or parciais_estado or detalhe["parciais"]:
        # Dono declarou incompleto/parcial: vence até um ``ok: true``
        # contraditório da mesma fonte -- retry completa o que falta
        # em vez de a fila apagar o item como sucesso.
        detalhe["ok"] = False
    detalhe["incompleto"] = bool(
        detalhe["ok"] is False
        or detalhe["falhas"]
        or detalhe["faltaram"]
        or detalhe["parciais"]
        or incompleto_explicito
        or parciais_estado
    )
    motivo_minusculo = str(detalhe["motivo"]).lower()
    if any(
        marca in motivo_minusculo
        for marca in ("login expirado", "sessão expirada", "sessao expirada", "autenticação expirada")
    ):
        detalhe["login_expirado"] = True
    return detalhe


def motivo_do_detalhe(detalhe: Mapping[str, Any], programa_nome: str = "") -> str:
    """Motivo real em pt-BR para gravar no ``.falhou`` (nunca só código).

    Parcial diz quantas prontas e o que faltou; login expirado traz a
    instrução; sem detalhe nenhum, diz isso em palavras -- o código
    de saída sozinho não é motivo para quem lê a fila depois.
    """
    faltaram = detalhe.get("faltaram") if isinstance(detalhe.get("faltaram"), list) else []
    parciais = detalhe.get("parciais") if isinstance(detalhe.get("parciais"), list) else []
    prontas = _inteiro(detalhe.get("prontas"))
    total = _inteiro(detalhe.get("total"))
    motivo = _texto(detalhe.get("motivo"))
    if detalhe.get("login_expirado"):
        if "login --em" in motivo:
            return motivo  # instrução já veio inteira: não duplicar
        base = motivo or "login expirado"
        return f"{base}: entre de novo no programa dono e rode udl retry"
    if faltaram:
        partes = []
        if total and prontas and detalhe.get("contagem_completa") is not False:
            partes.append(f"parcial: {prontas}/{total} faixas prontas")
        elif prontas:
            # Prontas é limite inferior: "pelo menos", sem fração.
            partes.append(f"parcial: pelo menos {prontas} faixa(s) pronta(s)")
        primeira = faltaram[0] if isinstance(faltaram[0], dict) else {}
        rotulo = _texto(primeira.get("rotulo") or primeira.get("nome"))
        motivo_faixa = _texto(primeira.get("motivo")) or motivo
        falta = f"falta {len(faltaram)} faixa" if len(faltaram) == 1 else f"faltam {len(faltaram)} faixas"
        if rotulo:
            falta += f" ({rotulo})"
        if motivo_faixa:
            falta += f": {motivo_faixa}"
        partes.append(falta)
        if parciais:
            partes.append(
                f"falta completar {len(parciais)} faixa"
                if len(parciais) == 1
                else f"faltam completar {len(parciais)} faixas"
            )
        return "; ".join(partes)
    if parciais or (detalhe_incompleto(detalhe) and total and total <= prontas):
        # Todas as faixas presentes, mas incompletas (tags/capa/
        # letra por completar): motivo diz isso, nunca "não baixou".
        partes = []
        if total and prontas and detalhe.get("contagem_completa") is not False:
            partes.append(f"parcial: {prontas}/{total} faixas presentes")
        elif prontas:
            partes.append(f"parcial: pelo menos {prontas} faixa(s) presente(s)")
        if parciais:
            primeira = parciais[0] if isinstance(parciais[0], dict) else {}
            rotulo = _texto(primeira.get("rotulo") or primeira.get("nome"))
            motivo_faixa = _texto(primeira.get("motivo")) or motivo
            completar = (
                f"falta completar {len(parciais)} faixa"
                if len(parciais) == 1
                else f"faltam completar {len(parciais)} faixas"
            )
            if rotulo:
                completar += f" ({rotulo})"
            if motivo_faixa:
                completar += f": {motivo_faixa}"
            partes.append(completar)
        elif motivo:
            partes.append(motivo)
        else:
            partes.append("download incompleto; rode udl retry para completar")
        return "; ".join(partes)
    if detalhe_incompleto(detalhe) and total > prontas:
        # Incompleto só com contagens (sem lista do que faltou): o
        # motivo diz a conta real, nunca "não informou o motivo".
        # Contagem incompleta: prontas é limite inferior e a falta
        # certa é a provada/informada (``falhas``), não total menos
        # soma parcial -- álbum 9/10 + outro sem contagem de uma
        # playlist de 20 falta pelo menos 1, não 11.
        if detalhe.get("contagem_completa") is False:
            falta_qtd = _inteiro(detalhe.get("falhas"))
            partes = []
            if prontas:
                partes.append(f"parcial: pelo menos {prontas} faixa(s) pronta(s)")
            if falta_qtd:
                partes.append(
                    f"{'falta' if falta_qtd == 1 else 'faltam'} pelo menos {falta_qtd} "
                    f"{'faixa' if falta_qtd == 1 else 'faixas'}"
                )
            if partes:
                texto = "; ".join(partes)
                return f"{texto}: {motivo}" if motivo else texto
        else:
            falta_qtd = total - prontas
            texto = (
                f"parcial: {prontas}/{total} faixas prontas; "
                f"{'falta' if falta_qtd == 1 else 'faltam'} {falta_qtd} "
                f"{'faixa' if falta_qtd == 1 else 'faixas'}"
            )
            return f"{texto}: {motivo}" if motivo else texto
    if motivo:
        return motivo
    dono = programa_nome.strip()
    if dono:
        return f"{dono} não baixou e não informou o motivo"
    return "não baixou e o programa dono não informou o motivo"


def _instante_do_nome(nome: str) -> int:
    prefixo, _, _ = nome.partition("-")
    if len(prefixo) == 20 and prefixo.isascii() and prefixo.isdecimal():
        return int(prefixo)
    return 0


def _dados_do_arquivo(texto: str) -> dict[str, Any]:
    """JSON novo ou legado (link na 1ª linha, motivo na 2ª) -> dict."""
    bruto = texto.strip()
    if bruto.startswith("{"):
        try:
            dados = json.loads(bruto)
        except ValueError:
            dados = None
        if isinstance(dados, dict) and (dados.get("link") or dados.get("referencia")):
            return dados
    linhas = [linha.strip() for linha in texto.splitlines()]
    dados_legado: dict[str, Any] = {"link": linhas[0] if linhas else ""}
    if len(linhas) > 1 and linhas[1]:
        dados_legado["erro"] = linhas[1]
    return dados_legado


def _item_de_dados(nome: str, caminho: str, estado: str, dados: dict[str, Any]) -> Item | None:
    link = _texto(dados.get("link") or dados.get("referencia"))
    if not link:
        return None
    programa = _texto(dados.get("programa")).lower()
    if programa not in PROGRAMAS:
        programa = programa_do_link(link) or ""
    flags_brutas = dados.get("flags")
    flags = [str(flag) for flag in flags_brutas] if isinstance(flags_brutas, list) else []
    criado = _numero(dados.get("criado_em"))
    if not criado:
        instante = _instante_do_nome(nome)
        criado = instante / 1_000_000_000 if instante else 0.0
    erro = _texto(dados.get("erro") or dados.get("motivo"))
    return Item(
        nome=nome,
        caminho=caminho,
        link=link,
        programa=programa,
        perfil=_texto(dados.get("perfil")),
        flags=flags,
        tentativas=_inteiro(dados.get("tentativas")),
        erro=erro,
        criado_em=criado,
        estado=estado,
        dados=dict(dados),
    )


class FilaCompartilhada:
    """A fila única: armazenamento, marca de ativo, nomes e migração.

    Sem ``diretorio``, resolve o lugar compartilhado do ambiente e
    migra/importa as filas antigas na primeira operação (só sem
    consumidor ativo). Com ``diretorio`` explícito (testes, quem já
    sabe o lugar), não migra sozinha: ``migrar()`` faz isso à mão.
    """

    def __init__(
        self,
        diretorio: str | None = None,
        relogio: Callable[[], float] = time.time,
        *,
        ambiente: Mapping[str, str] | None = None,
        migrar_automatico: bool | None = None,
    ) -> None:
        self._ambiente = os.environ if ambiente is None else ambiente
        self.dir = diretorio or diretorio_padrao(self._ambiente)
        self._relogio = relogio
        if migrar_automatico is None:
            migrar_automatico = diretorio is None and not _verdadeiro(
                self._ambiente.get(ENV_SEM_MIGRACAO, "")
            )
        self._migrar_automatico = migrar_automatico
        self._migracao_feita = False
        self._token_ativo = uuid.uuid4().hex

    # -- arquivos ----------------------------------------------------------
    def _garantir(self) -> None:
        os.makedirs(self.dir, exist_ok=True)

    def _ler_item(self, nome: str) -> Item | None:
        estado = next(
            (valor for sufixo, valor in _ESTADO_POR_SUFIXO.items() if nome.endswith(sufixo)),
            "",
        )
        if not estado:
            return None
        caminho = os.path.join(self.dir, nome)
        try:
            with open(caminho, encoding="utf-8") as arquivo:
                texto = arquivo.read()
        except OSError:
            return None  # sumiu entre o listdir e a leitura
        return _item_de_dados(nome, caminho, estado, _dados_do_arquivo(texto))

    def _nomes_itens(self, estado: str = "") -> list[str]:
        sufixos = (_SUFIXO_POR_ESTADO[estado],) if estado else tuple(_ESTADO_POR_SUFIXO)
        try:
            return sorted(nome for nome in os.listdir(self.dir) if nome.endswith(sufixos))
        except OSError:
            return []

    def _listar(self, estado: str) -> list[Item]:
        itens = (self._ler_item(nome) for nome in self._nomes_itens(estado))
        return [item for item in itens if item is not None]

    def pendentes(self) -> list[Item]:
        self._garantir_migracao()
        return self._listar("pendente")

    def em_andamento(self) -> list[Item]:
        return self._listar("andamento")

    def falhos(self) -> list[Item]:
        self._garantir_migracao()
        return self._listar("falhou")

    def todos(self) -> list[Item]:
        """Todos os itens na ordem global de chegada (nome do arquivo)."""
        self._garantir_migracao()
        itens = (self._ler_item(nome) for nome in self._nomes_itens())
        return [item for item in itens if item is not None]

    def contar_pendentes(self) -> int:
        return len(self._nomes_itens("pendente"))

    def _gravar_item(self, item: Item) -> None:
        dados = dict(item.dados)
        dados.update(
            {
                "id": item.id,
                "link": item.link,
                "programa": item.programa,
                "perfil": item.perfil,
                "flags": list(item.flags),
                "tentativas": item.tentativas,
                "erro": item.erro,
                "criado_em": item.criado_em,
            }
        )
        if item.nome_aprendido:
            dados["nome"] = item.nome_aprendido
        item.dados = dados
        _gravar_atomico(item.caminho, json.dumps(dados, ensure_ascii=False) + "\n")

    def _base_nova(self, instante_ns: int | None = None) -> str:
        """Nome ordenável estritamente depois dos que já estão na fila.

        ``time.time_ns()`` no Windows tem resolução de ~15 ms: dois
        links em seguida empatam e o UUID desempatava ao acaso. Ficar
        um passo acima do maior instante garante a ordem de chegada
        (inclusive depois de importar item com instante futuro).
        """
        if instante_ns is None:
            instante_ns = max(time.time_ns(), self._maior_instante() + 1)
        return f"{instante_ns:020d}-{uuid.uuid4().hex}"

    def _maior_instante(self) -> int:
        maior = 0
        try:
            nomes = os.listdir(self.dir)
        except OSError:
            nomes = []
        for nome in nomes:
            maior = max(maior, _instante_do_nome(nome))
        return maior

    def _criar_item(
        self,
        link: str,
        programa: str,
        estado: str,
        *,
        perfil: str = "",
        flags: Iterable[str] = (),
        tentativas: int = 0,
        erro: str = "",
        criado_em: float = 0.0,
        dados_extra: Mapping[str, Any] | None = None,
        instante_ns: int | None = None,
    ) -> Item:
        self._garantir()
        base = self._base_nova(instante_ns)
        nome = base + _SUFIXO_POR_ESTADO[estado]
        dados: dict[str, Any] = dict(dados_extra or {})
        item = Item(
            nome=nome,
            caminho=os.path.join(self.dir, nome),
            link=link,
            programa=programa,
            perfil=perfil,
            flags=list(flags),
            tentativas=tentativas,
            erro=erro,
            criado_em=criado_em or self._relogio(),
            estado=estado,
            dados=dados,
        )
        dados.setdefault("id", base.rsplit("-", 1)[-1])
        self._gravar_item(item)
        return item

    # -- quem adiciona -----------------------------------------------------
    def adicionar(
        self,
        link: str,
        *,
        programa: str = "",
        perfil: str = "",
        flags: Iterable[str] = (),
        dados_extra: Mapping[str, Any] | None = None,
    ) -> Adicao:
        """Adiciona um link (Qobuz, Tidal ou Deezer, roteado pelo host).

        O mesmo PEDIDO (catálogo+referência, perfil e flags -- ver
        ``_identidade_pedido``) já pendente não duplica (devolve a
        posição dele); sendo baixado avisa ``andamento``; falho volta
        a pendente na posição original (adicionar de novo é repetir).
        Mesmo link com outro perfil/flags é pedido distinto e entra
        como item próprio, sem mesclar com o existente. Sem host
        inequívoco, ``programa`` explícito decide (ISRC/ID do udl).
        """
        return self.adicionar_varios(
            [link], programa=programa, perfil=perfil, flags=flags, dados_extra=dados_extra
        )[0]

    def adicionar_varios(
        self,
        links: Iterable[str],
        *,
        programa: str = "",
        perfil: str = "",
        flags: Iterable[str] = (),
        dados_extra: Mapping[str, Any] | None = None,
    ) -> list[Adicao]:
        """Adiciona vários links com uma leitura só da fila."""
        self._garantir_migracao()
        rodando = self.esta_ativo()
        todos = self.todos_sem_migrar()
        posicao_de: dict[tuple[str, str, tuple[str, ...]], int] = {}
        estado_de: dict[tuple[str, str, tuple[str, ...]], Item] = {}
        for posicao, item in enumerate(todos, start=1):
            identidade = _identidade_pedido(item.link, item.programa, item.perfil, item.flags)
            posicao_de.setdefault(identidade, posicao)
            estado_de.setdefault(identidade, item)
        total = len(todos)
        flags_lista = list(flags)
        resultado: list[Adicao] = []
        for bruto in links:
            link = str(bruto).strip()
            dono = programa.strip().lower() or (programa_do_link(link) or "")
            if dono not in PROGRAMAS or not link:
                resultado.append(Adicao(link, dono, "invalido", 0, rodando))
                continue
            chave = _identidade_pedido(link, dono, perfil, flags_lista)
            existente = estado_de.get(chave)
            if existente is not None and existente.estado == "pendente":
                resultado.append(Adicao(link, dono, "repetido", posicao_de[chave], rodando))
                continue
            if existente is not None and existente.estado == "andamento":
                resultado.append(Adicao(link, dono, "andamento", 0, rodando))
                continue
            if existente is not None:  # falhou (mesmo pedido): volta a pendente
                existente.erro = ""
                # Perfil/flags já são os do pedido (identidade igual):
                # nada de mesclar campo não vazio de pedido diferente.
                # Grava antes de publicar pendente: reivindicar no
                # meio não pode ler flags velhas nem recriar o arquivo.
                self._gravar_item(existente)
                self._mover(existente, "pendente")
                resultado.append(Adicao(link, dono, "novo", posicao_de[chave], rodando))
                continue
            item = self._criar_item(
                link,
                dono,
                "pendente",
                perfil=perfil,
                flags=flags_lista,
                dados_extra=dados_extra,
            )
            total += 1
            posicao_de[chave] = total
            estado_de[chave] = item
            resultado.append(Adicao(link, dono, "novo", total, rodando))
        return resultado

    def todos_sem_migrar(self) -> list[Item]:
        itens = (self._ler_item(nome) for nome in self._nomes_itens())
        return [item for item in itens if item is not None]

    # -- quem consome ------------------------------------------------------
    def reivindicar(self) -> Item | None:
        """Pega o próximo pendente na ordem global, ou ``None``.

        Renomeia para ``.andamento`` (atômico: outro consumidor mais
        rápido faz o rename falhar e o próximo é tentado). A pasta é
        relida a cada reivindicação -- só os nomes, sem ler conteúdo
        -- então link adicionado durante a rodada entra na mesma
        rodada, na posição global dele.
        """
        for nome in self._nomes_itens("pendente"):
            origem = os.path.join(self.dir, nome)
            destino = origem[: -len(SUFIXO_PENDENTE)] + SUFIXO_ANDAMENTO
            try:
                _com_retry_windows(functools.partial(os.rename, origem, destino))
            except OSError:
                continue  # outro consumidor foi mais rápido / item sumiu
            item = self._ler_item(os.path.basename(destino))
            if item is not None:
                # Origem da reivindicação persistida: se o sistema
                # matar o processo, o órfão volta ao estado certo.
                item.dados["origem_andamento"] = "baixar"
                with contextlib.suppress(OSError):
                    self._gravar_item(item)
            return item
        return None

    def reivindicar_falho(self, item: Item) -> Item | None:
        """Pega um ``.falhou`` específico para o retry (vira andamento).

        Renomeia o arquivo do item (atômico, posição original
        preservada no nome); se ele sumiu ou outra porta já o pegou,
        devolve ``None`` e o retry segue para o próximo falho.
        Pendentes nunca são tocados aqui.
        """
        if item.estado != "falhou":
            return None
        destino = item.caminho[: -len(SUFIXO_FALHOU)] + SUFIXO_ANDAMENTO
        try:
            _com_retry_windows(functools.partial(os.rename, item.caminho, destino))
        except OSError:
            return None
        reivindicado = self._ler_item(os.path.basename(destino))
        if reivindicado is not None:
            # Se o sistema encerrar o retry no meio, o órfão volta a
            # .falhou (não a pendente) e o próximo retry o retoma.
            reivindicado.dados["origem_andamento"] = MODO_RETRY
            with contextlib.suppress(OSError):
                self._gravar_item(reivindicado)
        return reivindicado

    def _mover(self, item: Item, estado: str) -> None:
        raiz, _ = os.path.splitext(item.caminho)
        destino = raiz + _SUFIXO_POR_ESTADO[estado]
        _com_retry_windows(lambda: os.replace(item.caminho, destino))
        item.caminho, item.estado = destino, estado
        item.nome = os.path.basename(destino)

    def concluir(self, item: Item) -> None:
        # Já sumiu (outra porta limpou): nada a concluir.
        with contextlib.suppress(OSError):
            _com_retry_windows(lambda: os.remove(item.caminho))

    def devolver(self, item: Item) -> None:
        """Volta à fila (comando interrompido no meio do link)."""
        item.dados.pop("origem_andamento", None)
        # Já movido/apagado por outra porta: a fila já está certa.
        with contextlib.suppress(OSError):
            self._gravar_item(item)
            self._mover(item, "pendente")

    def devolver_falho(self, item: Item, motivo: str = "") -> None:
        """Volta a ``.falhou`` sem somar tentativa (Ctrl+C no retry).

        O item continua falho na posição original, com o motivo que
        já tinha (vazio nunca apaga) e os demais falhos intocados.
        """
        self.falhar(item, motivo, quantidade=0)

    def falhar(
        self,
        item: Item,
        motivo: str = "",
        *,
        codigo: int | None = None,
        quantidade: int = 1,
        nome: str = "",
    ) -> int:
        """Marca ``.falhou`` com motivo e tentativas; devolve o total.

        ``nome`` é o nome aprendido durante o download (evento de
        lançamento iniciado / JSON do dono): grava no item para o
        resumo e o ``listar`` seguintes nunca mostrarem só o ID.
        Nome vazio nunca apaga o que já estava gravado.
        ``quantidade=0`` devolve a falho sem somar tentativa
        (Ctrl+C no retry: a passada nem terminou).
        """
        item.dados.pop("origem_andamento", None)
        if nome.strip():
            item.dados["nome"] = " ".join(nome.split())[:200]
        item.tentativas += max(0, quantidade)
        if motivo:
            item.erro = _motivo_curto(motivo, 300)
        if codigo is not None:
            item.dados["ultimo_erro"] = codigo
        item.dados["ultima_tentativa"] = int(self._relogio())
        try:
            self._gravar_item(item)
            self._mover(item, "falhou")
        except OSError:
            pass  # o arquivo sumiu: o link já não está na fila
        return item.tentativas

    def registrar_falho(
        self,
        link: str,
        motivo: str = "",
        *,
        programa: str = "",
        perfil: str = "",
        flags: Iterable[str] = (),
        tentativas: int = 1,
        nome: str = "",
        dados_extra: Mapping[str, Any] | None = None,
    ) -> Item | None:
        """Link dado na linha de comando que falhou vira ``.falhou``.

        É o registro do download direto (e do link direto que veio
        junto do @fila): ``udl retry`` baixa depois só o que
        faltou/falhou, com perfil/flags/nome/detalhe do pedido. Um
        PEDIDO, um item -- a identidade é catálogo+referência, perfil
        e flags (``_identidade_pedido``), nunca só o link:

        - já ``.falhou`` do mesmo pedido: atualiza o mesmo item
          (motivo, tentativas somadas, nome/detalhe novos; vazio
          nunca apaga o que já estava gravado);
        - já pendente/andamento do mesmo pedido: o item continua
          como está (o direto não consome nem move pendente de
          ninguém) e só aprende nome/detalhe p/ o resumo/listar;
          quem resolve é o baixar da fila, sem item duplicado;
        - mesmo link com outro perfil/flags (pendente, andamento ou
          falho incompatível): pedido distinto -- cria o ``.falhou``
          próprio com as opções dele, sem mesclar campo nenhum do
          outro nem ficar refém do pendente incompatível (o retry
          dele não pode baixar com as opções erradas);
        - fora da fila: cria o ``.falhou`` na posição de chegada.

        Motivo sai pelo mesmo corte seguro do ``falhar``: instrução
        de instalação/reparo sobrevive inteira, sem query/token.
        """
        dono = programa.strip().lower() or (programa_do_link(link) or "")
        if dono not in PROGRAMAS:
            return None
        limpo = str(link).strip()
        flags_lista = list(flags)
        nome_limpo = " ".join(nome.split())[:200]
        extras = {
            **dict(dados_extra or {}),
            **({"nome": nome_limpo} if nome_limpo else {}),
        }
        try:
            self._garantir_migracao()
            identidade = _identidade_pedido(limpo, dono, perfil, flags_lista)
            existentes = [
                item
                for item in self.todos_sem_migrar()
                if _identidade_pedido(item.link, item.programa or dono, item.perfil, item.flags) == identidade
            ]
            if existentes:
                # Só o mesmo pedido associa: falho compatível é o
                # registro a atualizar; pendente/andamento compatível
                # só é devolvido como está (ver docstring). Perfil/
                # flags já são os do pedido -- nada a mesclar.
                existente = next((item for item in existentes if item.estado == "falhou"), existentes[0])
                for chave_dado, valor in extras.items():
                    if valor not in ("", None, [], {}):
                        existente.dados[chave_dado] = valor
                if existente.estado == "falhou":
                    existente.tentativas += max(1, tentativas)
                    if motivo:
                        existente.erro = _motivo_curto(motivo, 300)
                    existente.dados["ultima_tentativa"] = int(self._relogio())
                self._gravar_item(existente)
                return existente
            return self._criar_item(
                limpo,
                dono,
                "falhou",
                perfil=perfil,
                flags=flags_lista,
                tentativas=max(1, tentativas),
                erro=_motivo_curto(motivo, 300) if motivo else "",
                dados_extra=extras or None,
            )
        except OSError as exc:
            logger.debug("fila: não consegui guardar o link que falhou (%s)", exc)
            return None

    def recuperar_andamento(self) -> int:
        """``.andamento`` órfão de comando morto volta à origem.

        Download normal volta a pendente; retry encerrado pelo
        sistema volta a ``.falhou`` (posição e motivo preservados),
        para o próximo ``retry`` retomar o que faltava.
        """
        total = 0
        for item in self.em_andamento():
            if item.dados.get("origem_andamento") == MODO_RETRY:
                item.dados.pop("origem_andamento", None)
                with contextlib.suppress(OSError):
                    self._gravar_item(item)
                    self._mover(item, "falhou")
            else:
                self.devolver(item)
            total += 1
        return total

    def repetir(self) -> int:
        """``.falhou`` volta a pendente (mantém a posição original)."""
        self._garantir_migracao()
        total = 0
        for item in self._listar("falhou"):
            try:
                item.erro = ""
                item.dados.pop("origem_andamento", None)
                self._gravar_item(item)  # antes de publicar pendente
                self._mover(item, "pendente")
                total += 1
            except OSError:
                pass  # sumiu ou já voltou por outra porta: segue
        return total

    def limpar(self, pendentes: bool = True, falhos: bool = True) -> int:
        """Apaga pendentes e/ou falhos (``.andamento`` nunca é apagado)."""
        self._garantir_migracao()
        total = 0
        estados = []
        if pendentes:
            estados.append("pendente")
        if falhos:
            estados.append("falhou")
        for estado in estados:
            for item in self._listar(estado):
                try:
                    _com_retry_windows(functools.partial(os.remove, item.caminho))
                    total += 1
                except OSError:
                    pass  # já apagado por outra porta: segue
        return total

    def remover(self, indice: int) -> Item:
        """Remove o item de número ``indice`` da listagem global (1-based)."""
        todos = self.todos()
        if not 1 <= indice <= len(todos):
            raise LinkInvalido(f"item {indice} não existe na fila (ela tem {len(todos)})")
        item = todos[indice - 1]
        if item.estado == "andamento":
            raise LinkInvalido(f"item {indice} está sendo baixado agora e não pode ser removido")
        _com_retry_windows(lambda: os.remove(item.caminho))
        return item

    # -- marca "está rodando" ----------------------------------------------
    @property
    def _caminho_ativo(self) -> str:
        return os.path.join(self.dir, ARQUIVO_ATIVO)

    def _ler_ativo(self) -> tuple[float, str] | None:
        """(mtime, token do dono) da marca; token vazio = marca legada."""
        try:
            modificado = os.path.getmtime(self._caminho_ativo)
            with open(self._caminho_ativo, encoding="utf-8") as arquivo:
                linhas = arquivo.read().splitlines()
        except OSError:
            return None
        token = linhas[1].strip() if len(linhas) > 1 else ""
        return modificado, token

    def _sou_dono_ativo(self) -> bool:
        marca = self._ler_ativo()
        return marca is not None and marca[1] == self._token_ativo

    def adquirir_ativo(self) -> None:
        """Reserva a rodada para esta instância, ou levanta FilaOcupada.

        A aquisição é atômica entre processos: criar a marca com
        ``O_EXCL`` quando ela não existe e, se expirou, renomear a
        marca velha (só um processo consegue) antes de criar a nova.
        Sem isso, duas rodadas preparando ao mesmo tempo (migração,
        recuperação de órfãos) baixavam o mesmo link. A marca guarda
        o token do dono: só ele renova e só ele limpa.
        """
        self._garantir()
        for _ in range(10):
            try:
                descritor = os.open(self._caminho_ativo, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                marca = self._ler_ativo()
                if marca is None:
                    continue  # sumiu entre o open e a leitura: tenta de novo
                modificado, token = marca
                if token == self._token_ativo:
                    self.marcar_ativo()
                    return
                if self._relogio() - modificado <= ATIVO_VALIDADE_S:
                    raise FilaOcupada(
                        "Outro download da fila já está rodando "
                        f"(se ele foi encerrado, aguarde {ATIVO_VALIDADE_S:.0f} s)."
                    ) from None
                # Marca expirada: renomear é o desempate atômico.
                lixo = os.path.join(self.dir, f".ativo-expirado-{uuid.uuid4().hex}")
                try:
                    os.rename(self._caminho_ativo, lixo)
                except OSError:
                    continue  # outro processo foi mais rápido
                with contextlib.suppress(OSError):
                    os.remove(lixo)
                continue
            with os.fdopen(descritor, "w", encoding="utf-8", newline="\n") as arquivo:
                arquivo.write(f"{self._relogio():.0f}\n{self._token_ativo}\n")
            return
        raise FilaOcupada(
            "Outro download da fila já está rodando "
            f"(se ele foi encerrado, aguarde {ATIVO_VALIDADE_S:.0f} s)."
        )

    def marcar_ativo(self) -> None:
        """Renova a marca se ela for desta instância (ou estiver livre)."""
        marca = self._ler_ativo()
        if marca is not None:
            modificado, token = marca
            if token and token != self._token_ativo and self._relogio() - modificado <= ATIVO_VALIDADE_S:
                return  # rodada de outro consumidor: não rouba a marca
            if not token and self._relogio() - modificado <= ATIVO_VALIDADE_S:
                return  # marca legada fresca: consumidor antigo rodando
        try:
            self._garantir()
            _gravar_atomico(self._caminho_ativo, f"{self._relogio():.0f}\n{self._token_ativo}\n")
        except OSError as exc:
            logger.debug("fila: não consegui renovar a marca (%s)", exc)

    def limpar_ativo(self) -> None:
        """Remove a marca só se ela for desta instância."""
        marca = self._ler_ativo()
        if marca is not None and marca[1] and marca[1] != self._token_ativo:
            return  # marca de outra rodada ainda em execução
        with contextlib.suppress(OSError):  # a marca já não existe
            _com_retry_windows(lambda: os.remove(self._caminho_ativo))

    def esta_ativo(self) -> bool:
        marca = self._ler_ativo()
        if marca is None:
            return False
        return self._relogio() - marca[0] <= ATIVO_VALIDADE_S

    # -- andamento ao vivo (banner) -----------------------------------------
    def gravar_andamento(
        self, titulo: str, nome: str = "", *, programa: str = "", posicao: str = "", modo: str = ""
    ) -> None:
        try:
            self._garantir()
            # O título é a tela do banner do iOS: nunca passa de 32
            # caracteres. Tela escalonada do dono ([01/10] Nome -
            # Etapa) preserva a etapa inteira e corta só o nome com
            # …; o resto corta no meio (começo e fim sobrevivem).
            from ultra_core.atalho import titulo_andamento

            dados = {
                "titulo": titulo_andamento(titulo),
                "nome": nome,
                "programa": programa,
                "posicao": posicao,
                "modo": modo,
                "ts": self._relogio(),
            }
            _gravar_atomico(
                os.path.join(self.dir, ARQUIVO_ANDAMENTO),
                json.dumps(dados, ensure_ascii=False) + "\n",
            )
        except OSError:
            pass  # é só informação: sem ela o download segue igual

    def ler_andamento(self) -> dict[str, str] | None:
        """O andamento gravado há pouco, ou ``None`` (nada rodando)."""
        try:
            with open(os.path.join(self.dir, ARQUIVO_ANDAMENTO), encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
            if self._relogio() - float(dados.get("ts", 0)) > ANDAMENTO_VALIDADE_S:
                return None
            return {
                "titulo": str(dados.get("titulo", "")),
                "nome": str(dados.get("nome", "")),
                "programa": str(dados.get("programa", "")),
                "posicao": str(dados.get("posicao", "")),
                "modo": str(dados.get("modo", "")),
            }
        except (OSError, ValueError, AttributeError):
            return None

    def limpar_andamento(self) -> None:
        with contextlib.suppress(OSError):
            _com_retry_windows(lambda: os.remove(os.path.join(self.dir, ARQUIVO_ANDAMENTO)))

    # -- nomes em cache ------------------------------------------------------
    def nomes(self) -> dict[str, str]:
        try:
            with open(os.path.join(self.dir, ARQUIVO_NOMES), encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
        except (OSError, ValueError):
            return {}
        if not isinstance(dados, dict):
            return {}
        # Cache compartilhado pode ter sido gravado por versão antiga:
        # só nome de verdade, em texto puro, volta p/ a tela.
        return {str(k): limpo for k, v in dados.items() if (limpo := _texto_puro(v))}

    def guardar_nome(self, chave: str, nome: str) -> None:
        self.guardar_nomes({chave: nome})

    def guardar_nomes(self, novos: Mapping[str, str]) -> None:
        """Guarda nomes no cache compartilhado (uma leitura, uma gravação).

        Nome vazio nunca apaga nome guardado. Quem busca o nome na API
        é o programa dono do link; o núcleo só guarda, com a chave
        ``programa:tipo:id`` para os programas não se atropelarem.
        """
        limpos = {
            str(chave): limpo
            for chave, nome in novos.items()
            if (limpo := _texto_puro(nome)) and limpo != str(chave).rpartition(":")[2]
        }
        if not limpos:
            return
        try:
            self._garantir()
            dados = self.nomes()
            dados.update(limpos)
            _gravar_atomico(
                os.path.join(self.dir, ARQUIVO_NOMES),
                json.dumps(dados, ensure_ascii=False) + "\n",
            )
        except OSError:
            pass  # o nome é só enfeite: sem cache, a próxima consulta refaz

    def _nome_no_cache(self, cache: Mapping[str, str], chave: tuple[str, str, str]) -> str:
        guardado = _texto_puro(cache.get(f"{chave[0]}:{chave[1]}:{chave[2]}", ""))
        if guardado and guardado != chave[2]:
            return guardado
        # Cache antigo do Qobuz (`album:id`, sem programa) continua
        # valendo p/ link do Qobuz; p/ Tidal nunca se inventa dele.
        if chave[0] == QOBUZ:
            antigo = _texto_puro(cache.get(f"{chave[1]}:{chave[2]}", ""))
            return antigo if antigo and antigo != chave[2] else ""
        return ""

    def nome_cache(self, link: str, programa: str = "") -> str:
        """Nome só do ``nomes.json`` compartilhado (sem slug do link).

        É a 2ª fonte do nome (depois do JSON do dono, antes do nome
        gravado no item); quem precisa da ordem completa usa esta,
        e o slug entra só como plano B antes do ID.
        """
        cache = self.nomes()
        chave = chave_do_link(link)
        if chave is None:
            # ID/ISRC sem prefixo: a chave leva o programa dono.
            if programa:
                guardado = _texto_puro(cache.get(f"{programa}:id:{str(link).strip().lower()}", ""))
                return guardado if guardado != str(link).strip() else ""
            return ""
        return self._nome_no_cache(cache, chave)

    def nome_do_item(
        self,
        item: Item,
        *,
        rede: bool = False,
        timeout: float = BUSCA_TIMEOUT_S,
        buscar: Callable[[str, float], str | None] | None = None,
        usar_slug: bool = True,
        reserva: bool = False,
    ) -> str:
        """Nome do item: ``nomes.json`` > gravado > dono (se rede) > slug.

        Sem rede é a leitura rápida de sempre (resumo/listar interno).
        Com rede (adicionar/listar/nome por qualquer porta, item que
        entrou com o cache vazio e link sem trecho legível) pergunta
        ao dono com prazo curto e grava o nome real em ``nomes.json``;
        falha degrada p/ slug/``""`` com motivo em ``ultimo_erro()``.
        Nome igual ao trecho do link (gravado por versão antiga) é só
        exibição: não bloqueia a consulta nem vai p/ o cache.
        """
        chave = chave_do_link(item.link)
        ident = chave[2] if chave else ""
        slug = nome_do_slug(item.link) if chave and chave[0] == QOBUZ else ""
        exibicao = ""
        aprendido = _texto_puro(item.nome_aprendido)
        if aprendido and aprendido != ident:
            if slug and aprendido == slug:
                exibicao = aprendido
            else:
                guardado = self.nome_cache(item.link, item.programa)
                return guardado or aprendido
        if chave is None:
            # ID/ISRC sem prefixo: o nome conhecido mora no cache com
            # o programa do item (sem dono inequívoco p/ consultar).
            return self.nome_cache(item.link, item.programa) or (exibicao if usar_slug else "")
        nome = self.nome_do_link(
            item.link,
            rede=rede,
            timeout=timeout,
            buscar=buscar,
            usar_slug=usar_slug,
            reserva=reserva,
            perfil=item.perfil,
        )
        return nome or (exibicao if usar_slug else "")

    def nome_do_link(
        self,
        link: str,
        *,
        rede: bool = True,
        timeout: float = BUSCA_TIMEOUT_S,
        buscar: Callable[[str, float], str | None] | None = None,
        usar_slug: bool = True,
        reserva: bool = False,
        perfil: str = "",
    ) -> str:
        """Nome legível: cache compartilhado -> dono do link -> slug.

        Sem cache e sem slug (``play.qobuz.com/album/<id>``), pergunta
        ao módulo leve do dono com prazo curto e grava o nome real em
        ``nomes.json`` (slug é só exibição, nunca vai p/ o cache).
        ``ULTRA_DL_FILA_REDE=0`` (ou a variável antiga de um irmão)
        desliga a consulta; falha degrada sem inventar nome.
        """
        _ultimo_erro.clear()
        chave = chave_do_link(link)
        if chave is None:
            return ""
        guardado = self._nome_no_cache(self.nomes(), chave)
        if guardado:
            return guardado
        if rede and _rede_ligada():
            achado = _buscar_nome_do_dono(
                link, timeout, buscar, diretorio=self.dir, reserva=reserva, perfil=perfil
            )
            if achado:
                self.guardar_nome(f"{chave[0]}:{chave[1]}:{chave[2]}", achado)
                return achado
        elif rede:
            _registrar_erro("consulta de nome desligada (ULTRA_DL_FILA_REDE=0)")
        if usar_slug and chave[0] == QOBUZ:
            return nome_do_slug(link)
        return ""

    def nomes_dos_links(
        self,
        links: Iterable[str],
        *,
        rede: bool = True,
        orcamento_s: float | None = LISTAR_ORCAMENTO_S,
        buscar: Callable[[str, float], str | None] | None = None,
        reserva: bool = False,
        perfil: str = "",
    ) -> list[str]:
        """Nomes legíveis de vários links, alinhados com ``links``.

        Cache compartilhado lido uma vez e gravado uma vez no fim;
        link repetido consulta uma vez só. ``orcamento_s`` limita o
        tempo total de consulta ao dono (padrão curto, Atalho);
        estourado, Qobuz cai no trecho do link e Tidal fica sem nome
        (``[ TIDAL · TIPO ] id``) com motivo em ``ultimo_erro()`` --
        nome nunca é inventado: vem do cache ou do dono.
        """
        _ultimo_erro.clear()
        lista = list(links)
        cache = self.nomes()
        resultado: list[str] = [""] * len(lista)
        faltando: dict[str, tuple[str, tuple[str, str, str], list[int]]] = {}
        for posicao, link in enumerate(lista):
            chave = chave_do_link(link)
            if chave is None:
                continue
            guardado = self._nome_no_cache(cache, chave)
            if guardado:
                resultado[posicao] = guardado
                continue
            indice = f"{chave[0]}:{chave[1]}:{chave[2]}"
            if indice in faltando:
                faltando[indice][2].append(posicao)
            else:
                faltando[indice] = (link, chave, [posicao])
        novos: dict[str, str] = {}
        fim = None if orcamento_s is None else time.monotonic() + orcamento_s
        for indice, (link, chave, posicoes) in faltando.items():
            nome = ""
            if rede and _rede_ligada():
                restante = BUSCA_TIMEOUT_S
                if fim is not None:
                    restante = min(restante, fim - time.monotonic())
                if restante > 0:
                    nome = (
                        _buscar_nome_do_dono(
                            link, restante, buscar, diretorio=self.dir, reserva=reserva, perfil=perfil
                        )
                        or ""
                    )
                    if nome:
                        novos[indice] = nome
                else:
                    _registrar_erro("tempo esgotado ao consultar os nomes")
            elif rede:
                _registrar_erro("consulta de nome desligada (ULTRA_DL_FILA_REDE=0)")
            if not nome and chave[0] == QOBUZ:
                nome = nome_do_slug(link)
            for posicao in posicoes:
                resultado[posicao] = nome
        if novos:
            self.guardar_nomes(novos)
        return resultado

    def nomes_dos_itens(
        self,
        itens: Iterable[Item],
        *,
        orcamento_s: float | None = LISTAR_ORCAMENTO_S,
        buscar: Callable[[str, float], str | None] | None = None,
        reserva: bool = False,
        perfil_padrao: str = "",
    ) -> list[str]:
        """Nomes dos itens p/ listar: aprendido real > cache/dono > slug.

        Nome aprendido no item também alimenta o cache compartilhado
        (a próxima porta já encontra em ``nomes.json``), exceto slug
        gravado por versão antiga, que não é nome confirmado.
        """
        lista = list(itens)
        resultado: list[str] = [""] * len(lista)
        consultar: list[int] = []
        aprendidos: dict[str, str] = {}
        for posicao, item in enumerate(lista):
            chave = chave_do_link(item.link)
            ident = chave[2] if chave else ""
            slug = nome_do_slug(item.link) if chave and chave[0] == QOBUZ else ""
            aprendido = _texto_puro(item.nome_aprendido)
            if aprendido and aprendido != ident and aprendido != slug:
                guardado = self.nome_cache(item.link, item.programa)
                resultado[posicao] = guardado or aprendido
                if chave is not None and not guardado:
                    aprendidos[f"{chave[0]}:{chave[1]}:{chave[2]}"] = aprendido
            elif chave is None:
                resultado[posicao] = self.nome_cache(item.link, item.programa)
            else:
                consultar.append(posicao)
        if aprendidos:
            self.guardar_nomes(aprendidos)
        if consultar:
            # Perfil efetivo por item (o gravado, senão o da rodada):
            # o explícito da config que vale p/ baixar é o que vale
            # p/ consultar o nome, grupo a grupo no mesmo orçamento.
            fim = None if orcamento_s is None else time.monotonic() + orcamento_s
            grupos: dict[str, list[int]] = {}
            for posicao in consultar:
                grupos.setdefault(lista[posicao].perfil or perfil_padrao, []).append(posicao)
            for perfil, posicoes in grupos.items():
                restante = None if fim is None else max(0.0, fim - time.monotonic())
                nomes = self.nomes_dos_links(
                    [lista[posicao].link for posicao in posicoes],
                    orcamento_s=restante,
                    buscar=buscar,
                    reserva=reserva,
                    perfil=perfil,
                )
                for posicao, nome in zip(posicoes, nomes, strict=True):
                    resultado[posicao] = nome
        return resultado

    def guardar_detalhe(self, item: Item, detalhe: Mapping[str, Any]) -> None:
        """Grava nome aprendido e parcial no item (vazio nunca apaga).

        É o que faz o resumo/listar seguintes mostrarem nome e o que
        falta, mesmo quando o cache de nomes estava vazio na entrada.
        Só grava o arquivo se algo novo chegou; o nome também entra
        no cache compartilhado para as outras portas.
        """
        mudou = False
        # Nome que identifica o LINK: com vários itens e sem nome na
        # raiz, o 1º álbum não vira nome da playlist no item/cache
        # (``nome_link`` vazio de propósito; detalhe antigo sem a
        # chave continua usando ``nome``). Defesa extra aqui, onde o
        # link é conhecido: coleção (playlist/mix/artista/gravadora) cujo
        # ``nome_link`` é só o nome do único item de dentro (detalhe
        # montado sem o tipo do link) não aprende esse nome -- o
        # conhecido fica. Nome próprio da coleção (raiz, diferente
        # do item ou com vários nomes) aprende normalmente.
        nome = _texto(detalhe.get("nome_link")) if "nome_link" in detalhe else _texto(detalhe.get("nome"))
        chave_link = chave_do_link(item.link)
        if (
            nome
            and chave_link is not None
            and eh_tipo_colecao(chave_link[1])
            and detalhe.get("nome_link_origem") != "raiz"
        ):
            nomes_detalhe = detalhe.get("nomes")
            lista_nomes = (
                [_texto(n) for n in nomes_detalhe if _texto(n)] if isinstance(nomes_detalhe, list) else []
            )
            if lista_nomes == [nome]:
                nome = ""
        if nome and _texto(item.dados.get("nome")) != nome:
            item.dados["nome"] = nome
            mudou = True
            chave = chave_do_link(item.link)
            if chave is not None:
                self.guardar_nome(f"{chave[0]}:{chave[1]}:{chave[2]}", nome)
            elif item.programa:
                self.guardar_nome(f"{item.programa}:id:{item.link.strip().lower()}", nome)
        parcial = {
            chave: detalhe[chave]
            for chave in (
                "nomes",
                "novas",
                "ja_estavam",
                "falhas",
                "prontas",
                "total",
                "faltaram",
                "motivo",
                "tipo",
                "duracao_s",
                "incompleto",
            )
            if detalhe.get(chave)
        }
        if parcial and "contagem_completa" in detalhe:
            # False também grava: parcial relido depois (banner do
            # retry) não pode tratar soma parcial como falta provada.
            parcial["contagem_completa"] = bool(detalhe["contagem_completa"])
        if parcial and item.dados.get("parcial") != parcial:
            item.dados["parcial"] = parcial
            # Mesmo detalhe na chave que o resumo do baixar lê.
            item.dados["detalhe_atalho"] = dict(detalhe)
            mudou = True
        if mudou and item.caminho:
            # Item de link direto ainda sem arquivo: detalhe fica em
            # memória/cache; gravar caminho vazio deixaria .tmp-*.
            with contextlib.suppress(OSError):
                self._gravar_item(item)

    # -- migração ------------------------------------------------------------
    def _garantir_migracao(self) -> None:
        if not self._migrar_automatico or self._migracao_feita:
            return
        if self.esta_ativo() and not self._sou_dono_ativo():
            return  # migração só sem consumidor ativo; tenta na próxima
        self._migracao_feita = True
        try:
            self.migrar()
        except Exception as exc:  # migração nunca derruba o comando
            logger.debug("fila: migração das filas antigas falhou (%s)", exc)

    def migrar(self, fontes: Iterable[Mapping[str, Any]] | None = None) -> dict[str, Any]:
        """Funde as filas antigas nesta (idempotente, sem consumidor ativo)."""
        if self.esta_ativo() and not self._sou_dono_ativo():
            return {"importados": 0, "duplicados": 0, "fontes": [], "ocupada": True}
        lista_fontes: list[Mapping[str, Any]] = (
            list(fontes) if fontes is not None else list(fontes_migracao(self._ambiente))
        )
        return _migrar_para(self, lista_fontes)


# Nome curto, como nas filas antigas dos irmãos (``from ultra_core.fila
# import Fila`` é a porta que qobuz/tidal adotam).
Fila = FilaCompartilhada


def _verdadeiro(valor: str) -> bool:
    return str(valor or "").strip().lower() in {"1", "true", "yes", "on", "sim", "s"}


_PUBLICADO: list[Any] = ["", 0.0, None]  # último texto, quando, Fila usada


def publicar_andamento(
    titulo: str,
    nome: str = "",
    fila: FilaCompartilhada | None = None,
    agora: float | None = None,
    *,
    programa: str = "",
    posicao: str = "",
    modo: str = "",
) -> None:
    """Grava o andamento (no máx. 1x a cada 2 s se o texto não mudou).

    Texto novo grava na hora: cada tela escalonada do dono
    (``[01/10] Nome - Etapa``) é um evento real e nenhuma é
    descartada aqui -- quem ordena é o buffer por item de quem
    emite (etapas completas na ordem total, sem intercalar nem
    descartar Pronta/Falha).
    """
    try:
        instante = time.monotonic() if agora is None else agora
        texto = f"{posicao}\n{programa}\n{modo}\n{nome}\n{titulo}"
        if fila is None:
            if _PUBLICADO[2] is None:
                _PUBLICADO[2] = FilaCompartilhada()
            fila = _PUBLICADO[2]
        if texto == _PUBLICADO[0] and instante - float(_PUBLICADO[1]) < 2.0:
            return
        fila.gravar_andamento(titulo, nome, programa=programa, posicao=posicao, modo=modo)
        _PUBLICADO[0], _PUBLICADO[1] = texto, instante
    except Exception as exc:  # informação de cortesia: nunca atrapalha
        logger.debug("fila: não consegui publicar o andamento: %s", exc)


def encerrar_andamento(fila: FilaCompartilhada | None = None) -> None:
    try:
        (fila or _PUBLICADO[2] or FilaCompartilhada()).limpar_andamento()
        _PUBLICADO[0], _PUBLICADO[1] = "", 0.0
    except Exception as exc:
        logger.debug("fila: não consegui limpar o andamento: %s", exc)


# ----------------------------------------------------------------------------
# Migração das filas antigas (sem importar os irmãos)
# ----------------------------------------------------------------------------
def _bases_config_irmao(programa: str, ambiente: Mapping[str, str]) -> list[str]:
    """Pastas de config do programa irmão, como ele mesmo as resolve.

    Espelha ``get_config_paths`` dos irmãos sem importá-los: variável
    antiga da fila, ``CONFIG_DIR``, ``<PROGRAMA>_DL_IOS_HOME``, iOS
    (``~/Documents/<programa>-dl``), pasta nativa do sistema e o
    legado que cada um ainda reconhece (Qobuz via platformdirs:
    ``%LOCALAPPDATA%`` no Windows; Tidal legado idem e ``~/.config``
    no macOS). Duplicatas saem uma vez só.
    """
    pasta = _PASTA_PROGRAMA[programa]
    bases: list[str] = []

    def juntar(caminho: str) -> None:
        if caminho and os.path.normpath(caminho) not in [os.path.normpath(b) for b in bases]:
            bases.append(caminho)

    if programa == DEEZER:
        # O deezer-dl-ultra resolve a config sozinho (sem CONFIG_DIR
        # genérico): override próprio, iOS em
        # ``Documents/.deezer-dl-ultra`` e fora dele
        # ``~/.config/deezer-dl-ultra`` em qualquer sistema.
        proprio = ambiente.get("DEEZER_DL_ULTRA_CONFIG_DIR", "").strip()
        if proprio:
            juntar(os.path.normpath(expandir_caminho(proprio, env=ambiente)))
            return bases
        casa_deezer = ambiente.get("HOME") or os.path.expanduser("~")
        if _eh_ios(ambiente):
            documentos = ambiente.get("DEEZER_DL_ULTRA_DOCUMENTS", "").strip()
            base_docs = (
                os.path.normpath(expandir_caminho(documentos, env=ambiente))
                if documentos
                else os.path.join(casa_deezer, "Documents")
            )
            juntar(os.path.join(base_docs, ".deezer-dl-ultra"))
        else:
            juntar(os.path.join(casa_deezer, ".config", pasta))
        return bases
    config_dir = ambiente.get("CONFIG_DIR", "").strip()
    ios_home = ambiente.get(f"{programa.upper()}_DL_IOS_HOME", "").strip()
    if config_dir:
        juntar(os.path.join(expandir_caminho(config_dir, env=ambiente), pasta))
        return bases
    if ios_home:
        juntar(os.path.join(expandir_caminho(ios_home, env=ambiente), pasta))
        return bases
    if _eh_ios(ambiente):
        casa = ambiente.get("HOME") or os.path.expanduser("~")
        juntar(os.path.join(casa, "Documents", pasta))
        return bases
    dispositivo = detectar_dispositivo(ambiente)
    casa = ambiente.get("HOME") or os.path.expanduser("~")
    if dispositivo == "windows":
        if programa == TIDAL:
            juntar(pasta_config_nativa(pasta, env=ambiente, dispositivo=dispositivo))
        local = ambiente.get("LOCALAPPDATA", "").strip()
        if local:
            juntar(os.path.join(local, pasta))
        if programa == QOBUZ:
            juntar(pasta_config_nativa(pasta, env=ambiente, dispositivo=dispositivo))
    elif dispositivo == "macos":
        juntar(os.path.join(casa, "Library", "Application Support", pasta))
        if programa == TIDAL:
            juntar(os.path.join(casa, ".config", pasta))
    else:  # linux/termux/outro: XDG ou ~/.config, como os dois irmãos
        xdg = ambiente.get("XDG_CONFIG_HOME", "").strip()
        juntar(os.path.join(xdg or os.path.join(casa, ".config"), pasta))
    return bases


def fontes_migracao(ambiente: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """Fontes antigas a importar: fila.json do udl + pastas dos irmãos.

    Cada fonte é ``{"tipo": "udl"|"pasta", "caminho": ..., "programa":
    ..., "perfil": ...}``. Pastas de perfil (``perfis/<nome>/fila``)
    entram com o perfil gravado no item: a fila única é de todos os
    perfis. Fonte que é a própria fila compartilhada fica de fora.
    """
    env = os.environ if ambiente is None else ambiente
    destino = os.path.abspath(diretorio_padrao(env))
    fontes: list[dict[str, Any]] = []
    vistos: set[str] = set()

    def juntar_fonte(tipo: str, caminho: str, programa: str = "", perfil: str = "") -> None:
        absoluto = os.path.abspath(caminho)
        if absoluto == destino or absoluto in vistos:
            return
        vistos.add(absoluto)
        fontes.append({"tipo": tipo, "caminho": caminho, "programa": programa, "perfil": perfil})

    # udl: fila.json na config ultra-dl e no legado ~/.config/ultra-dl.
    juntar_fonte("udl", os.path.join(pasta_config_ultra(env), "fila.json"))
    casa = env.get("HOME") or os.path.expanduser("~")
    juntar_fonte("udl", os.path.join(casa, ".config", "ultra-dl", "fila.json"))

    for programa in PROGRAMAS:
        antiga = env.get(_ENVS_ANTIGAS[programa], "").strip()
        if antiga:
            juntar_fonte("pasta", os.path.normpath(expandir_caminho(antiga, env=env)), programa)
        for base in _bases_config_irmao(programa, env):
            pasta_perfis = os.path.join(base, "perfis")
            try:
                perfis = sorted(os.listdir(pasta_perfis))
            except OSError:
                perfis = []
            if programa == DEEZER:
                # A fila antiga do Deezer é ``fila.json`` na pasta de
                # config (e por perfil), não pasta ``fila/``: entra
                # pelo mesmo leitor do fila.json do udl, com dono e
                # perfil da fonte. O próprio deezer também migra e
                # renomeia o arquivo; quem chegar depois deduplica.
                # Lotes isolados (.migrando-<uuid>, crash no meio da
                # migração) entram antes do ativo, cada um como
                # fonte própria: lote ilegível não bloqueia o ativo.
                for pasta_base, perfil in [(base, ""), *[(os.path.join(pasta_perfis, p), p) for p in perfis]]:
                    try:
                        lotes = sorted(
                            nome for nome in os.listdir(pasta_base) if nome.startswith("fila.json.migrando")
                        )
                    except OSError:
                        lotes = []
                    for lote in lotes:
                        juntar_fonte("udl", os.path.join(pasta_base, lote), programa, perfil)
                    juntar_fonte("udl", os.path.join(pasta_base, "fila.json"), programa, perfil)
                continue
            juntar_fonte("pasta", os.path.join(base, "fila"), programa)
            for perfil in perfis:
                juntar_fonte("pasta", os.path.join(pasta_perfis, perfil, "fila"), programa, perfil)
    return fontes


def _assinatura_pasta(caminho: str) -> str:
    """Assinatura barata da pasta antiga: nomes dos itens (listdir só)."""
    try:
        nomes = sorted(nome for nome in os.listdir(caminho) if nome.endswith(tuple(_ESTADO_POR_SUFIXO)))
    except OSError:
        return ""
    return hashlib.sha256("\n".join(nomes).encode("utf-8")).hexdigest()


def _ler_marca(caminho_marca: str) -> dict[str, Any]:
    try:
        with open(caminho_marca, encoding="utf-8") as arquivo:
            dados = json.load(arquivo)
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _gravar_marca(caminho_marca: str, marca: Mapping[str, Any], destino: str) -> None:
    """Marca de migrada: JSON p/ a importação posterior + texto visível."""
    try:
        _gravar_atomico(caminho_marca, json.dumps(dict(marca), ensure_ascii=False) + "\n")
        pasta = os.path.dirname(caminho_marca)
        nome_texto = (
            MARCA_MIGRADA
            if os.path.basename(caminho_marca) == ARQUIVO_MIGRACAO
            else (os.path.basename(caminho_marca) + ".txt")
        )
        _gravar_atomico(
            os.path.join(pasta, nome_texto),
            "Esta fila antiga foi migrada para a fila única compartilhada\n"
            f"do udl, do qobuz-dl-ultra, do tidal-dl-ultra e do deezer-dl-ultra em:\n  {destino}\n"
            "Os arquivos daqui ficam como backup; itens novos gravados aqui\n"
            "por uma versão antiga são importados na próxima leitura.\n",
        )
    except OSError as exc:
        logger.debug("fila: não consegui gravar a marca de migração (%s)", exc)


def _candidatos_da_pasta(fonte: Mapping[str, Any]) -> list[dict[str, Any]]:
    caminho = str(fonte["caminho"])
    programa = str(fonte.get("programa") or "")
    perfil = str(fonte.get("perfil") or "")
    candidatos: list[dict[str, Any]] = []
    try:
        nomes = sorted(nome for nome in os.listdir(caminho) if nome.endswith(tuple(_ESTADO_POR_SUFIXO)))
    except OSError:
        return candidatos
    for nome in nomes:
        estado = next(valor for sufixo, valor in _ESTADO_POR_SUFIXO.items() if nome.endswith(sufixo))
        try:
            with open(os.path.join(caminho, nome), encoding="utf-8") as arquivo:
                dados = _dados_do_arquivo(arquivo.read())
        except OSError:
            continue
        item = _item_de_dados(nome, os.path.join(caminho, nome), estado, dados)
        if item is None:
            continue
        if not item.programa:
            item.programa = programa
        if not item.perfil:
            item.perfil = perfil
        candidatos.append(
            {
                "item": item,
                "estado": "pendente" if estado == "andamento" else estado,
                "criado_em": item.criado_em,
                "instante_ns": _instante_do_nome(nome),
                # Identidade da ENTRADA (não da mídia): pedir o mesmo
                # link de novo na fila velha é uma entrada nova.
                "identidade": nome.rsplit(".", 1)[0],
            }
        )
    return candidatos


def _padroes_roteamento_udl(ambiente: Mapping[str, str], perfil: str = "") -> tuple[str, str]:
    """``(isrc_padrao, id_padrao)`` do config do udl, sem importar a CLI.

    O udl antigo aceitava ISRC/ID pelado com esses padrões e só
    gravava ``em`` quando a flag vinha na linha: sem lê-los aqui, a
    migração deixava esses itens para trás no backup.
    """
    import configparser

    caminho = os.path.join(pasta_config_ultra(ambiente), "config.ini")
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(caminho, encoding="utf-8")
    except (OSError, configparser.Error):
        return "", ""
    # Só o perfil GRAVADO no item fixa o dono na migração: perfil
    # ativo de uma leitura (doctor, simulação, listar) não pode
    # decidir o catálogo de um download futuro com outro perfil.
    valores = {"isrc_padrao": "", "id_padrao": ""}
    for secao in ("geral", f"perfil:{perfil}" if perfil else ""):
        if secao and parser.has_section(secao):
            for chave in valores:
                if parser.has_option(secao, chave):
                    valores[chave] = parser.get(secao, chave).strip().lower()
    return valores["isrc_padrao"], valores["id_padrao"]


def _candidatos_do_udl(
    fonte: Mapping[str, Any], ambiente: Mapping[str, str] | None = None
) -> list[dict[str, Any]] | None:
    """Candidatos do fila.json; ``None`` = leitura falhou.

    Falha de leitura/JSON/formato NÃO é fila vazia: quem migra não
    arquiva nem fecha a assinatura, e a próxima leitura tenta de
    novo (corrigir permissão/arquivo volta a importar).
    """
    caminho = str(fonte["caminho"])
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            dados = json.load(arquivo)
        modificado = os.path.getmtime(caminho)
    except (OSError, ValueError):
        return None
    # fila.json do udl é lista; o do Deezer também aceita
    # ``{"itens": [...]}`` e item como texto solto (só o link).
    if isinstance(dados, dict) and isinstance(dados.get("itens"), list):
        dados = dados["itens"]
    if not isinstance(dados, list):
        return None
    programa_fonte = _texto(fonte.get("programa")).lower()
    perfil_fonte = _texto(fonte.get("perfil"))
    candidatos: list[dict[str, Any]] = []
    for posicao, bruto_original in enumerate(dados):
        bruto = {"link": bruto_original} if isinstance(bruto_original, str) else bruto_original
        if not isinstance(bruto, dict) or not (
            bruto.get("referencia") or bruto.get("link") or bruto.get("url")
        ):
            continue
        if _texto(bruto.get("estado")).lower() == "baixado":
            continue  # já concluído na fila antiga não volta como pendência
        link = _texto(bruto.get("referencia") or bruto.get("link") or bruto.get("url"))
        programa = _texto(bruto.get("programa")).lower() or programa_fonte
        if programa not in PROGRAMAS:
            em = _texto(bruto.get("em")).lower()
            if em in PROGRAMAS:
                programa = em
            else:
                programa = programa_do_link(link) or ""
                if not programa:
                    # URL sem esquema: host ainda identifica o dono.
                    try:
                        programa = rotear(link).programa
                    except Exception:
                        programa = ""
                if not programa and (_texto(bruto.get("perfil")) or perfil_fonte):
                    isrc_padrao, id_padrao = _padroes_roteamento_udl(
                        ambiente or os.environ, _texto(bruto.get("perfil")) or perfil_fonte
                    )
                    try:
                        programa = rotear(link, isrc_padrao=isrc_padrao, id_padrao=id_padrao).programa
                    except Exception:
                        programa = ""
        identidade = (
            str(bruto.get("id") or "")
            or hashlib.sha256(
                json.dumps(bruto, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
            ).hexdigest()
        )
        if programa not in PROGRAMAS:
            # ID/ISRC sem --em e sem perfil gravado: migra SEM dono e
            # o consumidor resolve pelo padrão do perfil da rodada,
            # igual ao udl antigo (que só resolvia ao baixar). Leitura
            # nenhuma (doctor/simulação/listar) fixa o catálogo.
            try:
                rotear(link, isrc_padrao="qobuz", id_padrao="qobuz")
                ambiguo = True
            except Exception:
                ambiguo = False
            if ambiguo:
                programa = ""
            else:
                candidatos.append(
                    {
                        "item": None,
                        "estado": "pendente",
                        "criado_em": modificado,
                        "instante_ns": int(modificado * 1_000_000_000) + posicao * 1000,
                        "identidade": identidade,
                        "ignorado": link,
                    }
                )
                continue
        criado = _numero(bruto.get("criado_em")) or modificado
        # Itens do fila.json não têm instante próprio: o mtime do
        # arquivo é a chegada aproximada e a ordem do arquivo desempata
        # (microssegundos por posição, sem embaralhar com os irmãos).
        instante_ns = int(criado * 1_000_000_000) + posicao * 1000
        estado = (
            "falhou"
            if _texto(bruto.get("estado")).lower() in ("falhou", "falha")
            or (_inteiro(bruto.get("tentativas")) and bruto.get("ultimo_erro"))
            else "pendente"
        )
        item = Item(
            nome="",
            caminho="",
            link=link,
            programa=programa,
            perfil=_texto(bruto.get("perfil")) or perfil_fonte,
            flags=[str(f) for f in bruto["flags"]] if isinstance(bruto.get("flags"), list) else [],
            tentativas=_inteiro(bruto.get("tentativas")),
            erro=_texto(bruto.get("erro")),
            criado_em=criado,
            estado=estado,
            dados=dict(bruto),
        )
        candidatos.append(
            {
                "item": item,
                "estado": estado,
                "criado_em": criado,
                "instante_ns": instante_ns,
                "identidade": identidade,
            }
        )
    return candidatos


def _mesclar_nomes_antigos(fila: FilaCompartilhada, fonte: Mapping[str, Any]) -> None:
    """nomes.json da pasta antiga entra com a chave prefixada do programa."""
    if fonte.get("tipo") != "pasta":
        return
    caminho = os.path.join(str(fonte["caminho"]), ARQUIVO_NOMES)
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            dados = json.load(arquivo)
    except (OSError, ValueError):
        return
    if not isinstance(dados, dict):
        return
    programa = str(fonte.get("programa") or "")
    atuais = fila.nomes()
    novos: dict[str, str] = {}
    for chave, nome in dados.items():
        texto_chave, texto_nome = str(chave), str(nome)
        if not texto_nome.strip():
            continue
        prefixada = texto_chave if texto_chave.split(":", 1)[0] in PROGRAMAS else f"{programa}:{texto_chave}"
        if prefixada not in atuais:
            novos[prefixada] = texto_nome
    fila.guardar_nomes(novos)


def _arquivar_fila_antiga_deezer(caminho: str, base: str = "") -> bool:
    """Renomeia o ``fila.json`` antigo do Deezer p/ ``.migrada``.

    Mesmo protocolo do próprio deezer-dl-ultra: quem migrar primeiro
    (núcleo ou cliente) arquiva o arquivo, então o outro não
    reimporta item já baixado e removido da fila única. E um
    ``fila.json`` novo depois disso é geração nova: pedir o mesmo
    link de novo numa versão antiga migra de novo, sem a marca
    bloquear pelo hash do item (a fila antiga do Deezer não tem ID
    de entrada). Backup anterior nunca é apagado: ``.migrada-2``...
    """
    # Sem substituir destino: link falha se ele já existe (duas
    # migrações concorrentes não apagam o backup uma da outra).
    numero = 1
    while True:
        destino = (base or caminho) + ".migrada" + ("" if numero == 1 else f"-{numero}")
        try:
            os.link(caminho, destino)
            break
        except FileExistsError:
            numero += 1
        except OSError:
            # Volume sem hard link (exFAT etc.): renomeia p/ destino
            # único, que nunca existe -- também sem sobrescrever.
            # Sem arquivar, a marca guardaria as identidades e um
            # pedido novo idêntico (sem ID) seria ignorado.
            try:
                os.rename(caminho, f"{base or caminho}.migrada-{uuid.uuid4().hex[:8]}")
            except OSError:
                return False
            return True
    with contextlib.suppress(OSError):
        os.unlink(caminho)
    return True


def _migrar_para(fila: FilaCompartilhada, fontes: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Importa as fontes para a fila: ordem de chegada, sem duplicar.

    Os candidatos das filas antigas são ordenados juntos (chegada
    global), então link repetido entra uma vez só, na posição e com
    o estado do mais antigo. Idempotente e com importação posterior:
    a marca em cada fonte guarda as chaves já importadas, então item
    concluído na fila única não ressuscita do backup, e item novo
    gravado na fila velha por versão antiga entra na próxima leitura.
    Fonte com consumidor antigo ativo (marca ``ativo`` recente) espera.
    """
    relatorio: dict[str, Any] = {"importados": 0, "duplicados": 0, "fontes": []}
    # Dedup pela identidade do PEDIDO (link+perfil+flags), não só
    # pelo link: o mesmo álbum pendente em dois perfis (bibliotecas
    # diferentes) são dois pedidos e os dois migram.
    existentes: dict[tuple[str, str, tuple[str, ...]], Item] = {}
    for existente_inicial in fila.todos_sem_migrar():
        identidade_existente = _identidade_pedido(
            existente_inicial.link,
            existente_inicial.programa,
            existente_inicial.perfil,
            existente_inicial.flags,
        )
        existentes.setdefault(identidade_existente, existente_inicial)

    # 1) Coleta os candidatos de todas as fontes (sem importar ainda).
    pendentes_fontes: list[dict[str, Any]] = []
    candidatos: list[dict[str, Any]] = []
    for fonte in fontes:
        caminho = str(fonte["caminho"])
        tipo = str(fonte.get("tipo") or "pasta")
        if tipo == "pasta":
            if not os.path.isdir(caminho):
                continue
            ativo_antigo = os.path.join(caminho, ARQUIVO_ATIVO)
            try:
                if fila._relogio() - os.path.getmtime(ativo_antigo) <= ATIVO_VALIDADE_S:
                    continue  # consumidor da fila antiga ainda rodando
            except OSError:
                pass
            caminho_marca = os.path.join(caminho, ARQUIVO_MIGRACAO)
            assinatura = _assinatura_pasta(caminho)
        caminho_leitura = caminho
        base_deezer = ""
        reivindicado = False
        eh_deezer = tipo == "udl" and str(fonte.get("programa") or "") == DEEZER
        if tipo != "pasta":
            if not os.path.isfile(caminho):
                continue
            if eh_deezer:
                # Isola a geração ANTES de ler: renomeia o ativo p/
                # um lote .migrando-<uuid> e importa essa cópia.
                # Pedido gravado pelo cliente antigo durante a
                # importação nasce num fila.json novo e migra na
                # próxima leitura -- nunca vai p/ o backup sem
                # importar. Crash no meio deixa o .migrando, que a
                # próxima leitura recupera (fonte própria).
                if os.path.basename(caminho).startswith("fila.json.migrando"):
                    base_deezer = os.path.join(os.path.dirname(caminho), "fila.json")
                    reivindicado = True
                else:
                    base_deezer = caminho
                    # Nome único por lote: duas migrações concorrentes
                    # nunca sobrescrevem o lote uma da outra.
                    lote = f"{caminho}.migrando-{uuid.uuid4().hex}"
                    try:
                        os.rename(caminho, lote)
                        caminho_leitura = lote
                        reivindicado = True
                    except OSError:
                        pass  # sem renomear: lê no lugar, sem arquivar
            caminho_marca = (base_deezer or caminho) + ".migracao.json"
            try:
                estado_arquivo = os.stat(caminho_leitura)
                assinatura = f"{estado_arquivo.st_mtime_ns}:{estado_arquivo.st_size}"
            except OSError:
                continue
        marca = _ler_marca(caminho_marca)
        if marca.get("assinatura") == assinatura and marca.get("destino") == os.path.abspath(fila.dir):
            if eh_deezer and reivindicado and _arquivar_fila_antiga_deezer(caminho_leitura, base_deezer):
                # Geração encerrada: limpa as identidades da marca
                # p/ um fila.json novo importar como geração nova.
                marca["importados"] = []
                _gravar_marca(caminho_marca, marca, fila.dir)
            continue  # nada novo nesta fonte desde a última importação
        gravados = {str(chave) for chave in marca.get("importados", []) if isinstance(chave, str)}
        # Marca v2 guarda a identidade de cada ENTRADA antiga; marca
        # antiga guardava a chave da mídia (pedido novo do mesmo link
        # era ignorado) -- ela vira só dica de dedup, não bloqueio.
        ja_importados = gravados if marca.get("versao") == 2 else set()
        legado_chaves = set() if marca.get("versao") == 2 else gravados
        registro: dict[str, Any] = {
            "fonte": fonte,
            "caminho": caminho,
            "caminho_marca": caminho_marca,
            "assinatura": assinatura,
            "ja_importados": ja_importados,
            "legado_chaves": legado_chaves,
            "importados": 0,
            "incompleto": False,
            "deezer": eh_deezer,
            "caminho_leitura": caminho_leitura,
            "base_deezer": base_deezer,
            "reivindicado": reivindicado,
        }
        pendentes_fontes.append(registro)
        if tipo == "pasta":
            da_fonte: list[dict[str, Any]] | None = _candidatos_da_pasta(fonte)
        else:
            da_fonte = _candidatos_do_udl({**fonte, "caminho": caminho_leitura}, fila._ambiente)
        if da_fonte is None:
            # Leitura falhou: não arquiva nem fecha assinatura.
            registro["incompleto"] = True
            da_fonte = []
        for candidato in da_fonte:
            candidato["registro"] = registro
            candidatos.append(candidato)

    # 2) Importa na ordem global de chegada: o mais antigo vence o dedup.
    candidatos.sort(key=lambda c: (c["criado_em"], c["instante_ns"]))
    for candidato in candidatos:
        registro = candidato["registro"]
        identidade = str(candidato.get("identidade") or "")
        if candidato.get("ignorado"):
            registro["incompleto"] = True
            relatorio["ignorados"] = relatorio.get("ignorados", 0) + 1
            continue
        item: Item = candidato["item"]
        chave = item.chave
        pedido = _identidade_pedido(item.link, item.programa, item.perfil, item.flags)
        if identidade and identidade in registro["ja_importados"]:
            continue
        if chave in registro["legado_chaves"] and pedido in existentes:
            # Marca antiga: entrada já está na fila única, só registra
            # a identidade dela na marca nova.
            if identidade:
                registro["ja_importados"].add(identidade)
            continue
        if identidade:
            registro["ja_importados"].add(identidade)
        existente = existentes.get(pedido)
        if existente is not None:
            relatorio["duplicados"] += 1
            _fundir_duplicado(fila, existente, candidato)
            continue
        novo = fila._criar_item(
            item.link,
            item.programa,
            str(candidato["estado"]),
            perfil=item.perfil,
            flags=item.flags,
            tentativas=item.tentativas,
            erro=item.erro,
            criado_em=float(candidato["criado_em"]),
            dados_extra={k: v for k, v in item.dados.items() if k not in ("link", "referencia")},
            instante_ns=int(candidato["instante_ns"]) or None,
        )
        existentes[pedido] = novo
        registro["importados"] += 1

    # 3) Marca cada fonte como migrada (backup) e mescla os nomes.
    for registro in pendentes_fontes:
        _mesclar_nomes_antigos(fila, registro["fonte"])
        if registro.get("deezer") and registro.get("reivindicado"):
            if not registro["incompleto"] and _arquivar_fila_antiga_deezer(
                registro["caminho_leitura"], registro["base_deezer"]
            ):
                # Arquivo arquivado = geração encerrada (ver
                # _arquivar_fila_antiga_deezer): a marca não guarda
                # hash de item p/ bloquear pedido repetido futuro.
                registro["ja_importados"] = set()
            elif registro["incompleto"]:
                # Leitura falhou: devolve o lote ao nome ativo (sem
                # substituir ativo novo) p/ o cliente antigo
                # continuar vendo os pedidos; se já há ativo, o lote
                # fica isolado e é tentado de novo sem bloquear.
                try:
                    os.link(registro["caminho_leitura"], registro["base_deezer"])
                except OSError:
                    pass
                else:
                    with contextlib.suppress(OSError):
                        os.unlink(registro["caminho_leitura"])
        _gravar_marca(
            registro["caminho_marca"],
            {
                "versao": 2,
                "destino": os.path.abspath(fila.dir),
                # Fonte incompleta (item sem dono) não fecha a
                # assinatura: a próxima leitura tenta de novo.
                "assinatura": "" if registro["incompleto"] else registro["assinatura"],
                "importados": sorted(registro["ja_importados"]),
                "em": fila._relogio(),
            },
            fila.dir,
        )
        relatorio["importados"] += registro["importados"]
        relatorio["fontes"].append({"caminho": registro["caminho"], "importados": registro["importados"]})
    return relatorio


def projetar_migracao(fila: FilaCompartilhada) -> list[Item]:
    """Itens que a migração importaria, sem gravar nada (simulação).

    Mesma descoberta/dedup/ordem de ``_migrar_para``, só leitura:
    simular numera/mostra o que a execução real veria depois de
    migrar, sem arquivar fila antiga nem gravar item/marca.
    """
    existentes = {_identidade_pedido(i.link, i.programa, i.perfil, i.flags) for i in fila.todos_sem_migrar()}
    candidatos: list[dict[str, Any]] = []
    for fonte in fontes_migracao(fila._ambiente):
        caminho = str(fonte["caminho"])
        tipo = str(fonte.get("tipo") or "pasta")
        if tipo == "pasta":
            if not os.path.isdir(caminho):
                continue
            caminho_marca = os.path.join(caminho, ARQUIVO_MIGRACAO)
            assinatura = _assinatura_pasta(caminho)
            da_fonte: list[dict[str, Any]] | None = _candidatos_da_pasta(fonte)
        else:
            if not os.path.isfile(caminho):
                continue
            base = (
                os.path.join(os.path.dirname(caminho), "fila.json")
                if os.path.basename(caminho).startswith("fila.json.migrando")
                else caminho
            )
            caminho_marca = base + ".migracao.json"
            try:
                estado_arquivo = os.stat(caminho)
                assinatura = f"{estado_arquivo.st_mtime_ns}:{estado_arquivo.st_size}"
            except OSError:
                continue
            da_fonte = _candidatos_do_udl(fonte, fila._ambiente)
        marca = _ler_marca(caminho_marca)
        if marca.get("assinatura") == assinatura and marca.get("destino") == os.path.abspath(fila.dir):
            continue
        ja_importados = (
            {str(c) for c in marca.get("importados", []) if isinstance(c, str)}
            if marca.get("versao") == 2
            else set()
        )
        for candidato in da_fonte or []:
            if candidato.get("ignorado") or str(candidato.get("identidade") or "") in ja_importados:
                continue
            candidatos.append(candidato)
    candidatos.sort(key=lambda c: (c["criado_em"], c["instante_ns"]))
    projetados: list[Item] = []
    for candidato in candidatos:
        item: Item = candidato["item"]
        pedido = _identidade_pedido(item.link, item.programa, item.perfil, item.flags)
        if pedido in existentes:
            continue
        existentes.add(pedido)
        item.estado = str(candidato["estado"])
        projetados.append(item)
    return projetados


def _fundir_duplicado(fila: FilaCompartilhada, existente: Item, candidato: Mapping[str, Any]) -> None:
    """Link repetido: vale a posição/estado do candidato mais antigo.

    Se o candidato chegou antes do item que já está na fila única, o
    arquivo existente ganha o instante dele e herda estado, erro,
    tentativas, perfil e flags do mais antigo (sem apagar valor
    existente com vazio). Item sendo baixado agora não é tocado.
    """
    instante = int(candidato["instante_ns"])
    if not instante or instante >= _instante_do_nome(existente.nome):
        return
    item: Item = candidato["item"]
    if item.erro:
        existente.erro = item.erro
    existente.tentativas = max(existente.tentativas, item.tentativas)
    if item.perfil and not existente.perfil:
        existente.perfil = item.perfil
    if item.flags and not existente.flags:
        existente.flags = list(item.flags)
    existente.criado_em = float(candidato["criado_em"]) or existente.criado_em
    # Dados finais gravados antes de qualquer renomeação: publicar
    # estado novo com conteúdo velho (ou regravar depois) duplicava.
    with contextlib.suppress(OSError):
        fila._gravar_item(existente)
    _renomear_para_instante(fila, existente, instante)
    if existente.estado == "andamento":
        return
    estado = str(candidato["estado"])
    if estado != existente.estado:
        with contextlib.suppress(OSError):
            fila._mover(existente, estado)


def _renomear_para_instante(fila: FilaCompartilhada, item: Item, instante_ns: int) -> None:
    """Move o item para a posição do instante antigo (dedup mais antigo)."""
    sufixo = _SUFIXO_POR_ESTADO[item.estado]
    destino = os.path.join(fila.dir, f"{instante_ns:020d}-{uuid.uuid4().hex}{sufixo}")
    try:
        _com_retry_windows(lambda: os.rename(item.caminho, destino))
    except OSError:
        return
    item.caminho, item.nome = destino, os.path.basename(destino)


def migrar_filas_antigas(
    fila: FilaCompartilhada | None = None, ambiente: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """Migra/importa as filas antigas para a compartilhada (relatório)."""
    alvo = fila or FilaCompartilhada(ambiente=ambiente)
    return alvo.migrar()


# ----------------------------------------------------------------------------
# Consumidor: esvazia a fila inteira, um link por vez, na ordem global
# ----------------------------------------------------------------------------
def _preparar_consumo(fila: FilaCompartilhada) -> None:
    # Reserva a rodada ANTES de migrar/recuperar órfãos: preparar sem
    # posse deixava outra rodada entrar no meio e o mesmo link baixar
    # duas vezes (a primeira confundia o item dela com órfão).
    fila.adquirir_ativo()
    fila._garantir_migracao()
    voltaram = fila.recuperar_andamento()
    if voltaram:
        logger.debug("fila: %d link(s) de uma execução anterior voltaram", voltaram)
    fila.marcar_ativo()


def consumir_sincrono(
    baixar: Callable[[Item, int, int], int],
    fila: FilaCompartilhada | None = None,
    *,
    iniciais: Iterable[Item] = (),
    somente_iniciais: bool = False,
    ao_link: Callable[[Item, int, int], None] | None = None,
    eh_cancelamento: Callable[[int], bool] | None = None,
    motivo_falha: Callable[[Item, int], str] | None = None,
) -> Resultado:
    """Esvazia a fila chamando ``baixar(item, indice, total)`` por link.

    ``baixar`` devolve o código de saída do link (0 = baixou) e é
    quem delega ao programa dono quando o link é do outro programa;
    ``indice``/``total`` são a posição ``Fila i/N`` da rodada (o total
    cresce se link novo entrar durante a rodada). Link que falha vai
    para ``.falhou`` com o motivo e a fila segue; Ctrl+C devolve o
    link atual à fila e a rodada termina cancelada (código 130). Um consumidor só: levanta
    ``FilaOcupada`` se outro já estiver rodando. Sem thread nova: a
    marca ``ativo`` é renovada entre links, e quem bloqueia num
    subprocesso longo renova pelo batimento do próprio executor.

    ``somente_iniciais=True`` é o download direto do Atalho
    (``dl --atalho LINK``, sem @fila): baixa SÓ os ``iniciais``, na
    ordem dada, sem reivindicar pendente nenhum da fila (nem os que
    entrarem durante a rodada) e sem contar pendentes no total
    ``i/N``. Sucesso não enfileira nada; falha registra ``.falhou``
    p/ o retry (sem duplicar link que já está na fila -- ver
    ``registrar_falho``). A marca ``ativo`` continua valendo: um
    consumidor por vez, direto inclusive, p/ banner/cache/registro
    não se atropelarem entre portas.
    """
    f = fila or FilaCompartilhada()
    _preparar_consumo(f)
    resultado = Resultado()
    restantes = list(iniciais)
    try:
        while True:
            da_fila = True
            if restantes:
                item = restantes.pop(0)
                da_fila = False
            elif somente_iniciais:
                break  # direto: pendente da fila nunca é reivindicado
            else:
                reivindicado = f.reivindicar()
                if reivindicado is None:
                    break
                item = reivindicado
            resultado.links += 1
            total = resultado.links + len(restantes) + (0 if somente_iniciais else f.contar_pendentes())
            if ao_link is not None:
                ao_link(item, resultado.links, total)
            f.marcar_ativo()
            # Detalhe parcial da rodada anterior não vaza para esta:
            # sem JSON novo, o resumo mostra a falha atual.
            item.dados.pop("detalhe_atalho", None)
            try:
                codigo = baixar(item, resultado.links, total)
            except KeyboardInterrupt:
                if da_fila:
                    f.devolver(item)
                resultado.cancelado = True
                resultado.codigo = 130
                break
            except Exception as exc:  # falha do link não derruba a rodada
                codigo = 1
                item.erro = _motivo_curto(f"{type(exc).__name__}: {exc}", 300)
            f.marcar_ativo()
            if codigo and eh_cancelamento is not None and eh_cancelamento(codigo):
                if da_fila:
                    f.devolver(item)
                resultado.cancelado = True
                resultado.codigo = codigo
                break
            if codigo:
                motivo = motivo_falha(item, codigo) if motivo_falha is not None else item.erro
                if da_fila:
                    f.falhar(item, motivo or f"código de saída {codigo}", codigo=codigo)
                else:
                    registrado = f.registrar_falho(
                        item.link,
                        motivo or f"código de saída {codigo}",
                        programa=item.programa,
                        perfil=item.perfil,
                        flags=item.flags,
                        tentativas=item.tentativas + 1,
                        nome=item.nome_aprendido,
                        dados_extra={
                            chave_dado: valor
                            for chave_dado, valor in item.dados.items()
                            if chave_dado not in ("link", "referencia", "erro", "motivo")
                        },
                    )
                    if registrado is not None:
                        item = registrado
                resultado.falharam.append(item)
                if not resultado.codigo:
                    resultado.codigo = codigo
            else:
                if da_fila:
                    f.concluir(item)
                resultado.concluidos.append(item)
    finally:
        f.limpar_ativo()
        f.limpar_andamento()
    return resultado


async def consumir(
    baixar: Callable[[Item, int, int], Awaitable[int]],
    fila: FilaCompartilhada | None = None,
    *,
    iniciais: Iterable[Item] = (),
    somente_iniciais: bool = False,
    ao_link: Callable[[Item, int, int], None] | None = None,
    problemas: Callable[[], int] | None = None,
    ao_falhar: Callable[[Item], None] | None = None,
    batimento: float = BATIMENTO_S,
) -> Resultado:
    """Versão assíncrona do consumidor, para os programas irmãos.

    ``baixar(item, indice, total)`` baixa o link (nativamente se for
    do próprio programa, delegando se for do outro) e devolve o
    código de saída. ``problemas()`` é um contador que só sobe quando
    algo deu errado dentro do link (faixa falhou, álbum incompleto);
    se subir durante o link, ele conta como não baixado. A marca
    ``ativo`` é renovada por uma task de batimento (sem thread).
    Interrompido no meio, o link volta à fila.
    ``somente_iniciais=True`` é o mesmo download direto do Atalho de
    ``consumir_sincrono``: só os ``iniciais``, pendentes intocados,
    sucesso sem enfileirar e falha registrada ``.falhou`` p/ retry.
    """
    f = fila or FilaCompartilhada()
    _preparar_consumo(f)

    async def _bater() -> None:
        while True:
            await asyncio.sleep(batimento)
            f.marcar_ativo()
            vigia_padrao().tick()

    coracao = asyncio.get_running_loop().create_task(_bater())
    resultado = Resultado()
    restantes = list(iniciais)
    try:
        while True:
            da_fila = True
            if restantes:
                item = restantes.pop(0)
                da_fila = False
            elif somente_iniciais:
                break  # direto: pendente da fila nunca é reivindicado
            else:
                reivindicado = f.reivindicar()
                if reivindicado is None:
                    break
                item = reivindicado
            resultado.links += 1
            total = resultado.links + len(restantes) + (0 if somente_iniciais else f.contar_pendentes())
            if ao_link is not None:
                ao_link(item, resultado.links, total)
            item.dados.pop("detalhe_atalho", None)
            antes = problemas() if problemas is not None else 0
            motivo = ""
            codigo = 0
            try:
                codigo = await baixar(item, resultado.links, total)
            except (asyncio.CancelledError, KeyboardInterrupt):
                if da_fila:
                    f.devolver(item)
                resultado.cancelado = True
                resultado.codigo = 130
                raise
            except Exception as exc:
                codigo = 1
                motivo = _motivo_curto(f"{type(exc).__name__}: {exc}", 300)
                logger.warning("Falha ao baixar %s: %s", link_curto(item.link), exc)
            if not motivo and codigo:
                motivo = f"código de saída {codigo}"
            if not motivo and problemas is not None and problemas() > antes:
                motivo = "faixas com falha ou álbum incompleto"
                codigo = codigo or 1
            if motivo:
                if ao_falhar is not None:
                    ao_falhar(item)
                if da_fila:
                    f.falhar(item, motivo, codigo=codigo)
                else:
                    registrado = f.registrar_falho(
                        item.link,
                        motivo,
                        programa=item.programa,
                        perfil=item.perfil,
                        flags=item.flags,
                        tentativas=item.tentativas + 1,
                        nome=item.nome_aprendido,
                        dados_extra={
                            chave_dado: valor
                            for chave_dado, valor in item.dados.items()
                            if chave_dado not in ("link", "referencia", "erro", "motivo")
                        },
                    )
                    if registrado is not None:
                        item = registrado
                resultado.falharam.append(item)
                if not resultado.codigo:
                    resultado.codigo = codigo
            else:
                if da_fila:
                    f.concluir(item)
                resultado.concluidos.append(item)
    finally:
        coracao.cancel()
        f.limpar_ativo()
        f.limpar_andamento()
    return resultado


def _selecionar_falhos(fila: FilaCompartilhada, somente: int | None) -> tuple[list[tuple[int, Item]], int]:
    """Falhos da passada do retry: ``[(posição entre os falhos, item)]``.

    Fotografia do começo da passada, na ordem original: falho novo
    que aparecer durante a rodada fica para o próximo ``retry``
    (uma passada por item/comando, sem loop infinito) e pendente
    nunca entra. ``somente`` é 1-based entre os falhos.
    """
    falhos = fila.falhos()
    total = len(falhos)
    if somente is None:
        return list(enumerate(falhos, start=1)), total
    if 1 <= somente <= total:
        return [(somente, falhos[somente - 1])], total
    return [], total


def consumir_falhos_sincrono(
    baixar: Callable[[Item, int, int], int],
    fila: FilaCompartilhada | None = None,
    *,
    somente: int | None = None,
    ao_link: Callable[[Item, int, int], None] | None = None,
    eh_cancelamento: Callable[[int], bool] | None = None,
    motivo_falha: Callable[[Item, int], str] | None = None,
) -> Resultado:
    """Retry síncrono: baixa de novo só os ``.falhou``, um por vez.

    Mesma delegação do baixar (quem chama baixa nativo ou delega ao
    dono, com ``ENV_MODO=retry`` e posição entre os falhos no
    banner). Completou, o item sai da fila; faltou/falhou de novo,
    continua ``.falhou`` atualizado com o motivo e tentativas
    incrementadas; Ctrl+C devolve o item atual a falho sem perder
    os demais. Pendentes intocados. Um consumidor só (marca
    ``ativo``): levanta ``FilaOcupada`` se outro já estiver rodando.
    """
    f = fila or FilaCompartilhada()
    _preparar_consumo(f)
    resultado = Resultado()
    try:
        selecionados, total = _selecionar_falhos(f, somente)
        for posicao, original in selecionados:
            item = f.reivindicar_falho(original)
            if item is None:
                continue  # sumiu/foi pego por outra porta: segue
            resultado.links += 1
            if ao_link is not None:
                ao_link(item, posicao, total)
            f.marcar_ativo()
            # Detalhe parcial da rodada anterior não vaza para esta.
            item.dados.pop("detalhe_atalho", None)
            try:
                codigo = baixar(item, posicao, total)
            except KeyboardInterrupt:
                f.devolver_falho(item)
                resultado.cancelado = True
                resultado.codigo = 130
                resultado.falharam.append(item)
                break
            except Exception as exc:  # falha do link não derruba a rodada
                codigo = 1
                item.erro = _motivo_curto(f"{type(exc).__name__}: {exc}", 300)
            f.marcar_ativo()
            if codigo and eh_cancelamento is not None and eh_cancelamento(codigo):
                f.devolver_falho(item)
                resultado.cancelado = True
                resultado.codigo = codigo
                resultado.falharam.append(item)
                break
            if codigo:
                motivo = motivo_falha(item, codigo) if motivo_falha is not None else item.erro
                f.falhar(item, motivo or "não baixou e o programa dono não informou o motivo", codigo=codigo)
                resultado.falharam.append(item)
                if not resultado.codigo:
                    resultado.codigo = codigo
            else:
                f.concluir(item)
                resultado.concluidos.append(item)
    finally:
        f.limpar_ativo()
        f.limpar_andamento()
    return resultado


async def consumir_falhos(
    baixar: Callable[[Item, int, int], Awaitable[int]],
    fila: FilaCompartilhada | None = None,
    *,
    somente: int | None = None,
    ao_link: Callable[[Item, int, int], None] | None = None,
    problemas: Callable[[], int] | None = None,
    ao_falhar: Callable[[Item], None] | None = None,
    batimento: float = BATIMENTO_S,
) -> Resultado:
    """Versão assíncrona do retry, para os programas irmãos.

    Mesmo contrato de :func:`consumir_falhos_sincrono` e de
    :func:`consumir`: ``problemas()`` subindo durante o link conta
    como parcial (continua falho), interrupção devolve o item atual
    a falho e relança, e a marca ``ativo`` é renovada por task de
    batimento (sem thread).
    """
    f = fila or FilaCompartilhada()
    _preparar_consumo(f)

    async def _bater() -> None:
        while True:
            await asyncio.sleep(batimento)
            f.marcar_ativo()
            vigia_padrao().tick()

    coracao = asyncio.get_running_loop().create_task(_bater())
    resultado = Resultado()
    try:
        selecionados, total = _selecionar_falhos(f, somente)
        for posicao, original in selecionados:
            item = f.reivindicar_falho(original)
            if item is None:
                continue
            resultado.links += 1
            if ao_link is not None:
                ao_link(item, posicao, total)
            item.dados.pop("detalhe_atalho", None)
            antes = problemas() if problemas is not None else 0
            motivo = ""
            codigo = 0
            try:
                codigo = await baixar(item, posicao, total)
            except (asyncio.CancelledError, KeyboardInterrupt):
                f.devolver_falho(item)
                resultado.cancelado = True
                resultado.codigo = 130
                resultado.falharam.append(item)
                raise
            except Exception as exc:
                codigo = 1
                motivo = _motivo_curto(f"{type(exc).__name__}: {exc}", 300)
                logger.warning("Retry falhou em %s: %s", link_curto(item.link), exc)
            if not motivo and problemas is not None and problemas() > antes:
                motivo = item.erro or "faixas com falha ou álbum incompleto"
                codigo = codigo or 1
            if not motivo and codigo:
                motivo = item.erro or "não baixou e o programa dono não informou o motivo"
            if motivo:
                if ao_falhar is not None:
                    ao_falhar(item)
                f.falhar(item, motivo, codigo=codigo)
                resultado.falharam.append(item)
                if not resultado.codigo:
                    resultado.codigo = codigo
            else:
                f.concluir(item)
                resultado.concluidos.append(item)
    finally:
        coracao.cancel()
        f.limpar_ativo()
        f.limpar_andamento()
    return resultado


# ----------------------------------------------------------------------------
# Linha de comando leve: python3 -m ultra_core.fila AÇÃO ...
# ----------------------------------------------------------------------------
ACOES = ("adicionar", "add", "listar", "nome", "repetir", "retry", "limpar", "baixar", "rodar", "remover")
LIMPAR_OPCOES = ("tudo", "falhos", "pendentes")


def _texto_adicao(adicao: Adicao, nome: str = "") -> str:
    rotulo = rotulo_com_nome(adicao.link, nome)
    if adicao.resultado == "invalido":
        return (
            "Link não reconhecido: só link do Qobuz ou do Tidal "
            f"(álbum, faixa, playlist, mix do Tidal, artista...).\n{link_curto(adicao.link)}"
        )
    if adicao.resultado == "repetido":
        return f"Já está na fila (posição {adicao.posicao})\n{rotulo}"
    if adicao.resultado == "andamento":
        return f"Já está sendo baixado agora\n{rotulo}"
    if adicao.rodando:
        aviso = "Há um download em andamento: este link entra sozinho."
    else:
        aviso = "Nenhum download rodando: inicie o Long Command."
    return f"Na fila: posição {adicao.posicao}\n{rotulo}\n{aviso}"


def _comando_adicionar(fila: FilaCompartilhada, links: list[str], perfil: str = "") -> int:
    _ultimo_erro.clear()
    adicoes = fila.adicionar_varios(links, perfil=perfil)
    nomes = fila.nomes_dos_links(
        [a.link if a.resultado != "invalido" else "" for a in adicoes],
        orcamento_s=LISTAR_ORCAMENTO_S,
        reserva=True,
        perfil=perfil,
    )
    textos = [_texto_adicao(a, nome) for a, nome in zip(adicoes, nomes, strict=True)]
    print("\n\n".join(textos) + _aviso_sem_nome())
    return 2 if any(a.resultado == "invalido" for a in adicoes) else 0


def _comando_listar(fila: FilaCompartilhada, perfil: str = "") -> int:
    _ultimo_erro.clear()
    todos = fila.todos()
    pendentes = [item for item in todos if item.estado == "pendente"]
    andamento = [item for item in todos if item.estado == "andamento"]
    falhos = [item for item in todos if item.estado == "falhou"]
    partes = [f"{len(pendentes)} esperando"]
    if andamento:
        partes.append(f"{len(andamento)} baixando")
    if falhos:
        partes.append(f"{len(falhos)} {'falhou' if len(falhos) == 1 else 'falharam'}")
    ao_vivo = fila.ler_andamento()
    estado = "Download em andamento." if fila.esta_ativo() or ao_vivo else "Nenhum download rodando."
    linhas = [f"Fila: {' · '.join(partes)}", estado]
    if ao_vivo:
        posicao = ao_vivo.get("posicao") or ""
        total_posicao = posicao.partition("/")[2]
        rotulo_modo = {"retry": "Retry", "direto": "Download"}.get(ao_vivo.get("modo") or "", "Fila")
        prefixo = f"{rotulo_modo} {posicao} · " if posicao and total_posicao not in ("", "1") else ""
        nome_vivo = _texto_puro(ao_vivo["nome"])
        titulo_vivo = _texto_puro(ao_vivo["titulo"])
        linhas.append(f"Agora: {prefixo}{nome_vivo or titulo_vivo}")
        if nome_vivo and titulo_vivo:
            linhas.append(f"       {titulo_vivo}")
    posicao_de = {id(item): posicao for posicao, item in enumerate(todos, start=1)}
    nome_de = dict(
        zip(map(id, todos), fila.nomes_dos_itens(todos, reserva=True, perfil_padrao=perfil), strict=True)
    )
    for titulo, itens in (("Baixando", andamento), ("Esperando", pendentes), ("Falharam", falhos)):
        if not itens:
            continue
        linhas.append("")
        linhas.append(titulo)
        for item in itens:
            extras = []
            if item.perfil:
                extras.append(f"perfil {_texto_puro(item.perfil)}")
            if item.erro:
                extras.append(_motivo_curto(item.erro))
            extra = f" ({'; '.join(extras)})" if extras else ""
            rotulo = rotulo_com_nome(item.link, nome_de[id(item)], programa=item.programa)
            linhas.append(f"{posicao_de[id(item)]}. {rotulo}{extra}")
    print("\n".join(linhas) + _aviso_sem_nome())
    return 0


def _comando_nome(fila: FilaCompartilhada, links: list[str], perfil: str = "") -> int:
    """``[ QOBUZ · ÁLBUM ] Artista — Título`` por link (texto puro).

    Sem cache/slug pergunta ao dono (prazo/orçamento curtos) e grava
    o nome real em ``nomes.json``; falha degrada p/ tipo+id com
    ``Sem o nome: <motivo curto>``, sem travar nem inventar.
    """
    _ultimo_erro.clear()
    nomes = fila.nomes_dos_links(links, orcamento_s=LISTAR_ORCAMENTO_S, reserva=True, perfil=perfil)
    linhas = []
    for link, nome in zip(links, nomes, strict=True):
        if chave_do_link(link) is None:
            linhas.append(f"Link não reconhecido: {link_curto(link)}")
        else:
            linhas.append(rotulo_com_nome(link, nome))
    print("\n".join(linhas) + _aviso_sem_nome())
    return 2 if any(chave_do_link(link) is None for link in links) else 0


def _uso(texto: str) -> int:
    print(texto, file=sys.stderr)
    return 2


def executar(
    acao: str,
    argumentos: Iterable[str] = (),
    fila: FilaCompartilhada | None = None,
    *,
    perfil: str = "",
) -> int:
    """Roda uma ação da fila compartilhada e devolve o código de saída.

    É a porta leve que os programas usam: sem login aqui, nome
    sem cache/slug é perguntado ao módulo leve do dono (prazo curto);
    ``baixar`` importa o consumidor do orquestrador só quando chamado.
    Uso errado devolve 2 e escreve no stderr.
    """
    itens = [str(a) for a in argumentos]
    if acao == "add":  # apelido de adicionar, como no udl
        acao = "adicionar"
    f = fila or FilaCompartilhada()
    if acao in ("adicionar", "nome"):
        if not itens:
            return _uso(f"Uso: python3 -m ultra_core.fila {acao} LINK [LINK ...]")
        if acao == "adicionar":
            return _comando_adicionar(f, itens, perfil)
        return _comando_nome(f, itens, perfil)
    if acao == "limpar":
        o_que = itens[0] if itens else "tudo"
        if len(itens) > 1 or o_que not in LIMPAR_OPCOES:
            return _uso(f"Uso: python3 -m ultra_core.fila limpar [{' | '.join(LIMPAR_OPCOES)}]")
        total = f.limpar(pendentes=o_que in ("tudo", "pendentes"), falhos=o_que in ("tudo", "falhos"))
        print(f"{total} link(s) apagados da fila.")
        return 0
    if acao in ("listar", "repetir"):
        if itens:
            return _uso(f"Uso: python3 -m ultra_core.fila {acao} (sem argumentos)")
        if acao == "listar":
            return _comando_listar(f, perfil)
        print(f"{f.repetir()} link(s) voltaram para a fila.")
        return 0
    if acao == "remover":
        if len(itens) != 1 or not itens[0].isdigit():
            return _uso("Uso: python3 -m ultra_core.fila remover NÚMERO")
        try:
            removido = f.remover(int(itens[0]))
        except LinkInvalido as erro:
            return _uso(str(erro))
        _ultimo_erro.clear()
        rotulo = rotulo_com_nome(
            removido.link, f.nome_do_item(removido, rede=True, reserva=True), programa=removido.programa
        )
        print(f"Removido da fila: {rotulo}" + _aviso_sem_nome())
        return 0
    if acao in ("baixar", "rodar"):
        # Import tardio: o consumidor conhece os programas instalados;
        # adicionar/listar continuam leves, sem esse custo.
        from ultra_core.orquestrador.config import ler_config
        from ultra_core.orquestrador.consumo import baixar_fila

        atalho = "--atalho" in itens
        atalho_json = "--atalho-json" in itens
        sobra = [a for a in itens if a not in ("--atalho", "--atalho-json")]
        if sobra:
            return _uso("Uso: python3 -m ultra_core.fila baixar [--atalho] [--atalho-json]")
        try:
            return baixar_fila(ler_config(perfil), fila=f, atalho=atalho, atalho_json=atalho_json)
        except FilaOcupada as erro:
            print(str(erro))
            return 0
    if acao == "retry":
        # Import tardio, como o baixar: delegar é do orquestrador.
        from ultra_core.orquestrador.config import ler_config
        from ultra_core.orquestrador.retry import retry_fila

        atalho = "--atalho" in itens
        atalho_json = "--atalho-json" in itens
        simular = "--simular" in itens
        sobra = [a for a in itens if a not in ("--atalho", "--atalho-json", "--simular")]
        somente: int | None = None
        if len(sobra) == 1 and sobra[0].isdigit():
            somente = int(sobra[0])
        elif sobra:
            return _uso("Uso: python3 -m ultra_core.fila retry [N] [--atalho] [--simular]")
        try:
            return retry_fila(
                ler_config(perfil),
                fila=f,
                somente=somente,
                atalho=atalho,
                atalho_json=atalho_json,
                simular=simular,
            )
        except FilaOcupada as erro:
            print(str(erro))
            return 0
        except ValueError as erro:  # retry N fora da lista de falhos
            return _uso(str(erro))
    return _uso(f"Ação desconhecida: {acao}. Use: {', '.join(ACOES)}.")


class _ParserAjuda(argparse.ArgumentParser):
    """ArgumentParser com o cabeçalho em pt-BR (``uso:``, não ``usage:``)."""

    def format_usage(self) -> str:
        return super().format_usage().replace("usage:", "uso:", 1)

    def format_help(self) -> str:
        return super().format_help().replace("usage:", "uso:", 1)


def main(argv: list[str] | None = None) -> int:
    # UTF-8 nos fluxos: no Windows o pipe/console cp1252 corromperia
    # (ou derrubaria) ajuda, nomes e símbolos (✓/⚠/—) da porta leve.
    preparar_terminal()
    parser = _ParserAjuda(
        prog="python3 -m ultra_core.fila",
        add_help=False,
        description="Fila única compartilhada (porta leve).",
        epilog='Ex.: python3 -m ultra_core.fila adicionar "LINK"',
    )
    parser.add_argument("-h", "--help", action="help", help="mostra esta ajuda e sai")
    parser.add_argument("--dir", metavar="PASTA", default=None, help="pasta da fila (avançado)")
    parser.add_argument("--perfil", metavar="NOME", default="", help="perfil gravado no item")
    sub = parser.add_subparsers(dest="acao", required=True, metavar="AÇÃO", parser_class=_ParserAjuda)
    # Cada ação ganha o -h em pt-BR no fim (add_help desligado abaixo).
    add = sub.add_parser(
        "adicionar",
        aliases=["add"],
        help="põe links na fila, com nome",
        description="põe links na fila, com nome.",
        add_help=False,
    )
    add.add_argument("LINK", nargs="+", help="link(s) do Qobuz/Tidal/Deezer")
    sub.add_parser(
        "listar", help="mostra fila e andamento", description="mostra fila e andamento.", add_help=False
    )
    nm = sub.add_parser(
        "nome",
        help="programa, tipo e nome do link",
        description="programa, tipo e nome do link.",
        add_help=False,
    )
    nm.add_argument("LINK", nargs="+", help="link(s) p/ nomear")
    sub.add_parser(
        "repetir", help="falhos voltam p/ a fila", description="falhos voltam p/ a fila.", add_help=False
    )
    retry = sub.add_parser(
        "retry",
        help="baixa só o que faltou/falhou",
        description="baixa só o que faltou/falhou.",
        add_help=False,
    )
    retry.add_argument("N", nargs="?", help="só o N-ésimo falho")
    retry.add_argument("--atalho", action="store_true", help="Atalho iOS: texto puro")
    retry.add_argument("--atalho-json", action="store_true", help="com --atalho: + linha JSON")
    retry.add_argument("--simular", action="store_true", help="lista o que tentaria")
    lim = sub.add_parser(
        "limpar", help="apaga links da fila", description="apaga links da fila.", add_help=False
    )
    lim.add_argument(
        "o_que",
        nargs="?",
        choices=LIMPAR_OPCOES,
        default="tudo",
        metavar="tudo|pendentes|falhos",
        help="o que apagar (padrão: tudo)",
    )
    baixar = sub.add_parser(
        "baixar",
        aliases=["rodar"],
        help="esvazia a fila nos donos",
        description="esvazia a fila nos donos.",
        add_help=False,
    )
    baixar.add_argument("--atalho", action="store_true", help="Atalho iOS: texto puro")
    baixar.add_argument("--atalho-json", action="store_true", help="com --atalho: + linha JSON")
    remover = sub.add_parser(
        "remover",
        help="remove pelo número da lista",
        description="remove pelo número da lista.",
        add_help=False,
    )
    remover.add_argument("NUMERO", help="número na listagem")
    # Ajuda em pt-BR também nos títulos do argparse (sem inglês).
    parser._positionals.title = "posicionais"
    parser._optionals.title = "opções"
    for subparser in {id(v): v for v in sub.choices.values()}.values():
        subparser._positionals.title = "posicionais"
        subparser._optionals.title = "opções"
        subparser.add_argument("-h", "--help", action="help", help="mostra esta ajuda e sai")
    args = parser.parse_args(argv)
    fila = FilaCompartilhada(args.dir)
    if args.acao in ("adicionar", "add", "nome"):
        return executar("adicionar" if args.acao == "add" else args.acao, args.LINK, fila, perfil=args.perfil)
    if args.acao == "limpar":
        return executar("limpar", [args.o_que], fila)
    if args.acao in ("baixar", "rodar"):
        extras = (["--atalho"] if args.atalho else []) + (["--atalho-json"] if args.atalho_json else [])
        return executar("baixar", extras, fila, perfil=args.perfil)
    if args.acao == "retry":
        extras = [args.N] if args.N else []
        extras += ["--atalho"] if args.atalho else []
        extras += ["--atalho-json"] if args.atalho_json else []
        extras += ["--simular"] if args.simular else []
        return executar("retry", extras, fila, perfil=args.perfil)
    if args.acao == "remover":
        return executar("remover", [args.NUMERO], fila)
    return executar(args.acao, (), fila)


if __name__ == "__main__":
    sys.exit(main())
