# ==============================================================================
# MÓDULO: _partida.py (ULTRA-CORE / udl)
# DESCRIÇÃO: Primeiros avisos do modo Atalho do iOS no orquestrador, ANTES de
#            ele terminar de carregar, ler a fila e delegar ao programa dono.
#
# Por quê (foto do Eduardo, 2026-12-31: `python3 -m ultra_core dl --atalho
# LINK` do Deezer em 0% "0 of 1", timeout, nenhum passo)
#   Os irmãos já tinham partida (primeiro `progress` na importação do
#   pacote), mas o ultra-core não: importar o orquestrador, varrer a
#   lixeira, ler a fila e sondar o programa dono (`--version`, que importa
#   o dono inteiro) rodavam em silêncio total. E o `progress` do filho
#   delegado não chega ao banner: no a-Shell cada comando roda numa thread
#   do mesmo processo e o ios_system só registra a primeira (a do pai);
#   o filho é outra thread, então título/anel/--done dele se perdem --
#   igual ao emissor em thread separada que o deezer corrigiu no direto.
#
# Como
#   * `ligar()` manda o primeiro `progress` assim que o pacote é importado
#     pela porta do udl (`ultra_core/__init__.py`, só com `--atalho`/
#     `--atalho-json` na linha de comando ou `ULTRA_DL_ATALHO=1`); em
#     `python3 -m ultra_core` quem liga é o `__main__.py` antes da CLI
#     (na importação do pacote o `argv[0]` ainda é `-m`). Importar o
#     núcleo como biblioteca de um irmão nunca liga nada.
#   * Quem consome cria um arquivo de progresso e passa o caminho ao dono
#     em `ULTRA_DL_FILA_PROGRESSO`: partida e emissor do dono anexam cada
#     comando `progress ...` nesse arquivo (flush por linha) em vez de
#     chamar o comando nativo da thread errada. O pai, na thread
#     principal, lê o arquivo enquanto espera o filho e reemite cada tela
#     na ordem, com piso de anel (o a-Shell rejeita `done` menor).
#   * Sem tela nova por 2 s, `renovar()` repete a última tela (ou a fase
#     da partida com os segundos) -- heartbeat só no banner, nunca no
#     terminal nem no texto final. Dono antigo, sem arquivo, degrada para
#     esse heartbeat: sem timeout, só sem as telas escalonadas dele.
#   * `fechar()` manda o `progress --done` no fim da rodada: em sessão
#     delegada quem fecha é o consumidor, nunca o dono do link.
#   * Se o próprio udl foi delegado (arquivo herdado no ambiente), ele
#     escreve no arquivo do pai em vez de chamar o comando nativo.
#
# Nada de threads nem subprocesso aqui: os avisos saem da thread principal
# pelo `os.system`, que é como o comando nativo `progress` do a-Shell
# existe. Sem dependências além da stdlib: importado antes de qualquer
# outro módulo do pacote.
# ==============================================================================

from __future__ import annotations

import configparser
import contextlib
import os
import re
import shlex
import sys
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

_relogio: Callable[[], float] = time.monotonic  # trocável nos testes
T0 = _relogio()  # início do processo, para contar os segundos da partida
INTERVALO_S = 2.0  # de quanto em quanto tempo o título é renovado
TITULO_MAX = 32
ENV_PROGRESSO = "ULTRA_DL_FILA_PROGRESSO"
FASE_INICIAL = "carregando"
# Etapas da partida do pai, na ordem. No iPad o banner só mostra o anel;
# por isso cada etapa também avança o anel, que nunca fecha aqui: as
# telas do dono assumem depois (com piso corrigido no encaminhamento).
ETAPAS = (
    FASE_INICIAL,
    "lendo a configuração",
    "preparando",
    "delegando",
)

_estado: dict[str, Any] = {
    "executar": None,
    "ligado": False,
    "delegado": False,  # arquivo herdado: escreve p/ o pai, não chama o nativo
    "arquivo": "",
    "fase": FASE_INICIAL,
    "ultimo_titulo": "",
    "ultima_fracao": None,
    "tela_externa": "",  # última tela do dono já encaminhada
    "dono_assumiu": False,  # dono já mandou tela: fração da partida não volta
    "fase_exibida": False,  # título é a fase do pai (entre links), não a tela do dono
    "funcionou": False,  # algum `progress` já deu certo (falha é passageira)
    "piso_anel": 0,
    "passo": 1,  # último passo conhecido (fase nova não encolhe o anel)
    "ultimo_envio": 0.0,
}


def _executar_padrao(comando: str) -> int:
    return int(os.system(f"{comando} >/dev/null 2>&1") or 0)


def _escrever_arquivo(comando: str) -> int:
    """Anexa o comando ao arquivo do consumidor, com flush por linha."""
    caminho = str(_estado["arquivo"] or "")
    if not caminho:
        return 1
    try:
        with open(caminho, "a", encoding="utf-8") as arquivo:
            arquivo.write(comando + "\n")
            arquivo.flush()
    except OSError:
        return 1
    return 0


def segundos(agora: float | None = None) -> int:
    """Segundos desde o início do processo, de 2 em 2 (o título muda a cada 2 s)."""
    total = int((_relogio() if agora is None else agora) - T0)
    return total - total % 2


def titulo(agora: float | None = None) -> str:
    # Tela do banner em até 32 caracteres, segundos sempre inteiros.
    sufixo = f" · {segundos(agora)} s"
    base = f"Ultra · {_estado['fase']}"
    if len(base) + len(sufixo) > TITULO_MAX:
        base = base[: TITULO_MAX - len(sufixo) - 1].rstrip() + "…"
    return base + sufixo


def fracao() -> tuple[int, int]:
    """(etapa atual, total) do anel da partida; nunca fecha."""
    fase_atual = str(_estado["fase"])
    if fase_atual in ETAPAS:
        _estado["passo"] = ETAPAS.index(fase_atual) + 1
    return int(_estado.get("passo") or 1), len(ETAPAS) + 1


def ligado() -> bool:
    return bool(_estado["ligado"])


def dono_banner() -> bool:
    """``True`` se este processo é quem reemite no banner (não delegado)."""
    return bool(_estado["ligado"]) and not _estado["delegado"]


def ultimo_anel() -> tuple[int, int]:
    fracao_atual = _estado.get("ultima_fracao")
    if isinstance(fracao_atual, tuple) and len(fracao_atual) == 2:
        return int(fracao_atual[0]), int(fracao_atual[1])
    return (0, 0)


def eh_ios(plataforma: str | None = None, casa: str | None = None) -> bool:
    """iOS/a-Shell pelo critério leve, compartilhado com o detector.

    ``sys.platform`` é ``ios`` nos builds novos, mas no a-Shell também
    aparece ``darwin`` com o ``HOME`` dentro do container do app
    (``/var/mobile/Containers/Data/Application/<uuid>``) -- é o mesmo
    sinal de ``plataforma.detectar_dispositivo`` (que usa esta função,
    sem a partida importar o módulo pesado). macOS comum (``darwin``
    com casa fora do container) não é iOS.
    """
    sistema = sys.platform if plataforma is None else plataforma
    if sistema == "ios":
        return True
    if sistema != "darwin":
        return False
    lar = (os.path.expanduser("~") if casa is None else casa).replace("\\", "/")
    return "/Containers/Data/Application/" in lar


# Comandos do udl que baixam (filtro leve, pré-CLI, igual aos irmãos):
# só neles a importação liga a partida. Consulta (`fila listar`,
# `doctor`, `config`) ou simulação (`--simular`) com `--atalho`/ambiente
# herdado não emite banner enganoso nem grava andamento falso.
_COMANDOS_BAIXA = frozenset(
    {
        "dl",
        "download",
        "baixar",
        "search",
        "buscar",
        "retry",
        "lucky",
        "sync-playlist",
        "import-playlist",
        "sync-favorites",
    }
)
_PROGRAMAS = frozenset({"qobuz", "qdl", "tidal", "tdl", "deezer", "dzdl"})
# Subcomando do dono no repasse direto (`udl deezer dl LINK`): só os
# que o parser do dono aceita (sem os aliases do udl `download`/
# `baixar`/`buscar` e sem referência pelada -- `udl deezer LINK`
# é erro de uso do dono, igual `dzdl LINK`).
_SUBCOMANDOS_BAIXA = frozenset(
    {
        "dl",
        "search",
        "interactive",
        "i",
        "fun",
        "lucky",
        "sync-playlist",
        "sp",
        "import-playlist",
        "ip",
        "sync-favorites",
        "sf",
        "retry",
    }
)
# Ajuda/versão/simulação: veto conforme o parser de cada porta.
_VETO = frozenset({"-h", "--help", "--version", "-V", "--simular", "--dry-run"})


def _vetado(tokens: list[str], *, qualquer_posicao: bool = False) -> bool:
    """Ajuda/simulação é flag (não dado) nestes tokens?

    No repasse/search o `--` encerra as flags do dono: depois dele
    `--help`/`--dry-run` é termo/posicional (`deezer search
    --atalho -- --dry-run termo` baixa). No `dl`/`fila`/`retry`
    do udl o `_extrair_orquestrador` tira o `--` e o resto volta
    a ser lido como flag (`dl LINK -- --dry-run` simula no dono,
    `fila retry -- --simular` é erro de uso): veto em qualquer
    posição.
    """
    if not qualquer_posicao and "--" in tokens:
        tokens = tokens[: tokens.index("--")]
    return any(token in _VETO for token in tokens)


# Referências válidas do roteador (`orquestrador/referencia.py`),
# espelhadas aqui sem importar o orquestrador na partida: host com ou
# sem esquema (www/open/play/listen/link e demais subdomínios), link
# curto do Deezer, link do app (`tidal://`/`deezer://`), prefixo
# `qobuz:`/`tidal:`/`deezer:<id>` e, com dono definido (`--em` ou
# `isrc_padrao`/`id_padrao` do config), `isrc:<ISRC>`, ISRC e ID
# pelados. Manter em sincronia com o roteador: referência que ele
# recusa não pode abrir banner (o erro sairia com o banner pendurado).
_HOSTS_REFERENCIA = (
    "qobuz.com",
    "tidal.com",
    "deezer.com",
    "deezer.page.link",
    "dzr.page.link",
)
_PROGRAMA_DO_HOST = {
    "qobuz.com": "qobuz",
    "tidal.com": "tidal",
    "deezer.com": "deezer",
    "deezer.page.link": "deezer",
    "dzr.page.link": "deezer",
}
_PREFIXO_REFERENCIA = re.compile(r"^(qobuz|tidal|deezer|isrc):(.+)$", re.IGNORECASE)
_APP_TIDAL = re.compile(
    r"^tidal://(?:browse/)?(?:album/\d+/)?(?:album|track|playlist|mix|artist|video)/[0-9A-Za-z-]+",
    re.IGNORECASE,
)
_APP_DEEZER = re.compile(r"^deezer://(?:[a-z]{2}/)?(?:album|track|playlist|artist)/\d+", re.IGNORECASE)
_ISRC = re.compile(r"^[A-Za-z]{2}-?[A-Za-z0-9]{3}-?\d{2}-?\d{5}$")
_ID_PELADO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,63}$")


def _programa_do_host(host: str) -> str:
    host = host.lower().rstrip(".")
    for dominio in _HOSTS_REFERENCIA:
        if host == dominio or host.endswith("." + dominio):
            return _PROGRAMA_DO_HOST[dominio]
    return ""


def _eh_referencia(token: str, em: str = "", isrc_padrao: str = "", id_padrao: str = "") -> bool:
    """O token é referência que o roteador aceita (com o dono dado)?"""
    bruto = token.strip()
    if bruto == "@fila" or (bruto.startswith("@") and len(bruto) > 1):
        return True  # @fila ou @arquivo de lista
    forcado = em.strip().lower()
    if forcado and forcado not in ("qobuz", "tidal", "deezer"):
        return False
    if _APP_TIDAL.match(bruto):
        return forcado in ("", "tidal")
    if _APP_DEEZER.match(bruto):
        return forcado in ("", "deezer")
    prefixo = _PREFIXO_REFERENCIA.match(bruto)
    if prefixo:
        nome, resto = prefixo.group(1).lower(), prefixo.group(2).strip()
        if nome == "isrc":
            dono = forcado or isrc_padrao.strip().lower()
            return bool(_ISRC.match(resto)) and dono in ("qobuz", "tidal", "deezer")
        return bool(resto)
    if "://" in bruto or _programa_do_host(bruto.split("/", 1)[0].split(":")[0]):
        url = bruto if "://" in bruto else "https://" + bruto
        do_host = _programa_do_host(urlparse(url).hostname or "")
        return bool(do_host) and forcado in ("", do_host)
    if _ISRC.match(bruto):
        dono = forcado or isrc_padrao.strip().lower()
        return dono in ("qobuz", "tidal", "deezer")
    if _ID_PELADO.match(bruto):
        dono = forcado or id_padrao.strip().lower()
        return dono in ("qobuz", "tidal", "deezer")
    return False


def _precisa_padrao(token: str) -> bool:
    """ISRC/ID pelado (ou `isrc:`): só roteia com `--em`/config."""
    bruto = token.strip()
    if _ISRC.match(bruto) or _ID_PELADO.match(bruto):
        return not _PREFIXO_REFERENCIA.match(bruto)
    prefixo = _PREFIXO_REFERENCIA.match(bruto)
    return bool(prefixo and prefixo.group(1).lower() == "isrc")


def _padroes_config(perfil: str) -> tuple[str, str]:
    """``(isrc_padrao, id_padrao)`` do config do udl, leitura leve.

    Só é lido quando a forma sem `dl` traz ISRC/ID pelado sem
    `--em`: sem o padrão gravado o roteador recusa e o banner não
    pode abrir. Qualquer falha de leitura vale como sem padrão.
    """
    manual = os.environ.get("ULTRA_DL_CONFIG_DIR", "").strip()
    if manual:
        pasta = os.path.expanduser(os.path.expandvars(manual))
    elif eh_ios():
        pasta = os.path.join(os.path.expanduser("~"), "Documents", ".ultra-dl")
    elif sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
        pasta = os.path.join(base, "ultra-dl")
    elif sys.platform == "darwin":
        pasta = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "ultra-dl")
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
        pasta = os.path.join(xdg or os.path.join(os.path.expanduser("~"), ".config"), "ultra-dl")
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(os.path.join(pasta, "config.ini"), encoding="utf-8")
    except (OSError, configparser.Error):
        return "", ""
    valores = {"isrc_padrao": "", "id_padrao": ""}
    for secao in ("geral", f"perfil:{perfil}" if perfil else ""):
        if secao and parser.has_section(secao):
            for chave in valores:
                if parser.has_option(secao, chave):
                    valores[chave] = parser.get(secao, chave).strip().lower()
    return valores["isrc_padrao"], valores["id_padrao"]


def _extrair_em(tokens: list[str]) -> str:
    """Valor do `--em` antes do `--` (o último, igual à CLI)."""
    em = ""
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token == "--":
            break
        if token == "--em" and i + 1 < len(tokens):
            em = tokens[i + 1]
            i += 1
        elif token.startswith("--em="):
            em = token.split("=", 1)[1]
        i += 1
    return em.strip().lower()


def _refs_antes_das_flags(tokens: list[str]) -> list[str]:
    """Referências posicionais antes da primeira flag do irmão.

    `--atalho`/`--atalho-json`/`--em` são do orquestrador e não
    cortam a lista (igual `_baixar`); o `--` também não corta
    (`--atalho -- LINK`), mas `--em` depois dele não é mais do
    orquestrador. Depois da primeira flag do dono, tudo é repasse
    e valor de flag não vira referência.
    """
    refs: list[str] = []
    pula = False
    depois_separador = False
    for token in tokens:
        if pula:
            pula = False
            continue
        if token == "--" and not depois_separador:
            # `_extrair_orquestrador` tira o separador: `--atalho --
            # LINK` e `LINK -- --atalho` são o mesmo download.
            depois_separador = True
            continue
        if token in ("--atalho", "--atalho-json"):
            continue  # do consumidor em qualquer posição (igual `_baixar`)
        if not depois_separador and token.startswith("--em="):
            continue
        if not depois_separador and token == "--em":
            pula = True
            continue
        if token.startswith("-") and token != "-":
            break
        refs.append(token)
    return refs


def _refs_validas(refs: list[str], em: str, perfil: str) -> bool:
    if not refs:
        return False
    isrc_padrao = id_padrao = ""
    if not em and any(_precisa_padrao(ref) for ref in refs):
        isrc_padrao, id_padrao = _padroes_config(perfil)
    return all(_eh_referencia(ref, em, isrc_padrao, id_padrao) for ref in refs)


def _fila_baixa(resto: list[str]) -> bool:
    """`fila` do udl: ação é o primeiro token (parser manual).

    Opção antes da ação (`fila --atalho baixar`, `fila -- retry`)
    é erro de uso na CLI e não abre banner; depois da ação só
    valem as opções dela, com o `--` tirado pelo
    `_extrair_orquestrador` (`fila retry -- 1 --atalho`,
    `fila baixar -- --atalho` baixam; `--simular`/`--dry-run`/
    ajuda depois do `--` voltam a ser flag e vetam, igual `dl`):
    baixar/rodar/run aceita `--atalho`/`--atalho-json`/`--em`/
    `--tentativas N`/`--espera SEGUNDOS`, retry aceita `[N]` e
    `--atalho`/`--atalho-json` (sem `--em`).
    """
    if not resto or _vetado(resto, qualquer_posicao=True):
        return False
    acao = resto[0].lower()
    if acao in ("baixar", "rodar", "run"):
        # `--em`/`--simular` só antes do `--` (extrair); o resto
        # das opções vale em qualquer posição (loop da CLI).
        em = _extrair_em(resto[1:])
        if em and em not in ("qobuz", "tidal", "deezer", "ambos"):
            return False
        pula = ""
        depois_separador = False
        for token in resto[1:]:
            if pula:
                if pula == "--tentativas" and not token.isdigit():
                    return False
                if pula == "--espera":
                    try:
                        float(token)
                    except ValueError:
                        return False
                pula = ""
                continue
            if token == "--" and not depois_separador:
                depois_separador = True
                continue
            if not depois_separador and token == "--em":
                pula = "--em"
                continue
            if not depois_separador and token.startswith("--em="):
                continue
            if token in ("--tentativas", "--espera"):
                pula = token
                continue
            if token in ("--atalho", "--atalho-json"):
                continue
            return False
        return not pula
    if acao == "retry":
        if _extrair_em(resto[1:]):
            return False  # retry da fila não aceita --em
        sobra = [t for t in resto[1:] if t not in ("--atalho", "--atalho-json", "--")]
        return len(sobra) <= 1 and all(token.isdigit() for token in sobra)
    return False


def _repasse_baixa(resto: list[str]) -> bool:
    """Repasse direto (`udl deezer ...`): subcomando que baixa?

    Opção global do dono com valor (`udl qobuz --ui compact dl`)
    não é subcomando: pula o valor antes de decidir. `-v`/`-vv`/
    `-vvv` são o verbose repetido do dono; combinado com ação
    global (`-vr` reset, `-vp` purge, `-sc`) não baixa. `--`
    antes do subcomando e referência pelada (`udl deezer LINK`)
    são erro de uso do parser do dono. `fila` só em
    baixar/retry (ação é o primeiro posicional depois dela,
    pulando opção válida antes da ação nos donos de parser
    plano; no deezer opção antes da ação é erro, mas o banner
    fecha no erro inicial).
    """
    com_valor = {
        "--perfil",
        "--profile",
        "--proxy",
        "--ui",
        "--layout",
        "--interactive-layout",
        "--log-level",
    }
    acao_global = {
        "-r",
        "--reset",
        "-p",
        "--purge",
        "-sc",
        "--show-config",
        "--sync-db",
        "--find-duplicates",
        "--watch",
    }
    sub: list[str] = []
    pula = False
    for token in resto:
        if pula:
            pula = False
            continue
        if sub:
            sub.append(token)
            continue
        if token == "--":
            return False
        if token in com_valor:
            pula = True
            continue
        if token.startswith("-") and token != "-":
            nome = token.split("=", 1)[0]
            if nome in acao_global or re.fullmatch(r"-v*[rp]", nome):
                return False
            if (
                nome not in com_valor
                and nome
                not in (
                    "-v",
                    "--verbose",
                    "--quiet",
                    "--no-color",
                )
                and not re.fullmatch(r"-v+", nome)
            ):
                return False  # opção global desconhecida: erro de uso
            continue
        sub.append(token)
    if pula or not sub:
        return False
    comando = sub[0].lower()
    if comando in _SUBCOMANDOS_BAIXA:
        return not _vetado(sub[1:])
    if comando == "fila":
        if _vetado(sub[1:]):
            return False
        # Ação = primeiro posicional depois de `fila` (opção com
        # valor antes dela pula o valor; `--` antes da ação só
        # vale nos donos de parser plano e a ação continua sendo
        # o posicional seguinte).
        com_valor_fila = com_valor | {
            "--max-workers",
            "--concurrency",
            "--segment-workers",
            "--download-parts",
            "--limit-rate",
        }
        pula = False
        for token in sub[1:]:
            if pula:
                pula = False
                continue
            if token == "--":
                continue
            if token.startswith("-") and token != "-":
                pula = token.split("=", 1)[0] in com_valor_fila and "=" not in token
                continue
            return token.lower() in ("baixar", "retry")
        return False
    return False


def comando_baixa(argv: list[str]) -> bool:
    """O argv do udl é de um comando que baixa? (filtro leve, pré-CLI).

    `--perfil casa` antes do comando não vira comando (é o único
    global que a CLI tira da frente). Ajuda/versão/simulação
    (`--simular`/`--dry-run`) nunca ligam a partida -- no
    `dl`/`fila`/`retry`/forma sem `dl` em qualquer posição (o
    `--` é tirado e o resto volta a ser flag), no
    repasse só antes do `--` (depois é termo/posicional
    do dono). Forma sem `dl` (`udl LINK`, `udl --atalho LINK`,
    `udl --atalho -- LINK`) reconhece toda referência válida do
    roteador -- host sem esquema, app link, prefixo
    `programa:<id>`, `@fila`/`@lista` e ISRC/ID com `--em` ou
    padrão do config -- e só ela: consulta ou referência que o
    roteador recusa não abre banner. `fila` só baixa em
    `baixar`/`rodar`/`run`/`retry` com as opções da ação;
    repasse direto só em subcomando que baixa do dono.
    """
    tokens = list(argv)
    perfil = os.environ.get("ULTRA_DL_PERFIL", "").strip()
    while tokens[:1] == ["--perfil"]:
        if len(tokens) < 2:
            return False
        perfil, tokens = tokens[1], tokens[2:]
    if not tokens:
        return False
    primeiro = tokens[0].lower()
    if primeiro in ("--atalho", "--atalho-json") or primeiro in (
        "dl",
        "download",
        "baixar",
        "retry",
    ):
        if _vetado(tokens, qualquer_posicao=True):
            return False
        if primeiro == "retry":
            # Mesmo parser do `fila retry` (sem --em, [N] opcional).
            return _fila_baixa(["retry", *tokens[1:]])
        if primeiro in ("dl", "download", "baixar"):
            return True
        # Porta solta do Atalho: `udl --atalho LINK`/`@fila` é o
        # mesmo `udl dl --atalho ...`, com `--em`/config valendo
        # p/ ISRC/ID pelado.
        refs = _refs_antes_das_flags(tokens[1:])
        if "@fila" in tokens and all(
            _eh_referencia(ref, _extrair_em(tokens)) or ref == "@fila" for ref in refs
        ):
            return True
        return _refs_validas(refs, _extrair_em(tokens), perfil)
    if primeiro in ("search", "buscar", "comparar", "compare"):
        # Parser manual: ajuda é procurada no resto inteiro
        # (depois do `--` continua ajuda, não termo).
        return not _vetado(tokens[1:], qualquer_posicao=True)
    if primeiro in _COMANDOS_BAIXA:  # lucky/sync-*/import-playlist
        return not _vetado(tokens[1:])
    if primeiro in ("fila", "queue"):
        return _fila_baixa(tokens[1:])
    if primeiro in _PROGRAMAS:
        return _repasse_baixa(tokens[1:])
    # Forma sem `dl`: a CLI só entra se a primeira referência roteia
    # sozinha (sem `--em`/config); as seguintes valem com o `--em`
    # da linha e os padrões do config, igual `_baixar`.
    if _vetado(tokens, qualquer_posicao=True):
        return False
    if not _eh_referencia(tokens[0]):
        return False
    refs = _refs_antes_das_flags(tokens)
    if "@fila" in tokens and all(_eh_referencia(ref, _extrair_em(tokens)) or ref == "@fila" for ref in refs):
        return True
    return _refs_validas(refs, _extrair_em(tokens), perfil)


def ligar(
    executar: Callable[[str], int] | None = None,
    plataforma: str | None = None,
    casa: str | None = None,
) -> bool:
    """Começa a avisar o iOS. Só age no iOS, com arquivo herdado ou injetado."""
    if _estado["ligado"]:
        return True
    arquivo = os.environ.get(ENV_PROGRESSO, "").strip()
    if executar is None and arquivo:
        # Delegado por outro consumidor: o banner é do pai; aqui só
        # escreve as telas no arquivo dele, em qualquer plataforma.
        _estado["delegado"] = True
        _estado["arquivo"] = arquivo
        executar = _escrever_arquivo
    elif executar is None:
        if not eh_ios(plataforma, casa):
            return False
        executar = _executar_padrao
    _estado["executar"] = executar
    _estado["ligado"] = True
    _estado["ultimo_titulo"] = ""
    _estado["ultima_fracao"] = None
    _estado["tela_externa"] = ""
    _estado["dono_assumiu"] = False
    _estado["fase_exibida"] = False
    _estado["passo"] = 1
    _estado["piso_anel"] = 0
    _enviar(titulo(), fracao())
    return True


def _enviar(texto: str, anel: tuple[int, int] | None, *, forcar: bool = False) -> bool:
    executar = _estado["executar"]
    if not _estado["ligado"] or executar is None:
        return False
    comandos = []
    if texto and (forcar or texto != _estado["ultimo_titulo"]):
        comandos.append(f"progress --title {shlex.quote(texto[:TITULO_MAX])}")
    if anel is not None and anel[1] > 0:
        feito, total = anel
        # Piso: nunca mandar `done` menor que o maior já enviado (o
        # a-Shell rejeita e o anel congela); desloca o anel inteiro.
        piso = int(_estado.get("piso_anel") or 0)
        if feito < piso:
            feito, total = piso + 1, total + piso + 1 - feito
        anel = (feito, total)
        if forcar or anel != _estado["ultima_fracao"]:
            comandos.append(f"progress {feito}/{total}")
    if not comandos:
        return True
    try:
        for comando in comandos:
            if executar(comando) != 0:
                # Sem `progress` nenhum (nunca funcionou): desiste, sem
                # barulho. Se já funcionou, a falha é passageira e o
                # próximo aviso tenta de novo.
                if not _estado["funcionou"]:
                    _estado["ligado"] = False
                return False
            _estado["funcionou"] = True
    except Exception:
        if not _estado["funcionou"]:
            _estado["ligado"] = False
        return False
    if texto:
        _estado["ultimo_titulo"] = texto[:TITULO_MAX]
    if anel is not None and anel[1] > 0:
        _estado["ultima_fracao"] = anel
        _estado["piso_anel"] = max(int(_estado.get("piso_anel") or 0), anel[0])
    _estado["ultimo_envio"] = _relogio()
    return True


def fase(nome: str) -> None:
    """Troca a etapa mostrada no título (ex.: `delegando`).

    A fração da partida (``4/5``) só vale ANTES da primeira tela do
    dono: entre links, reaplicá-la sobre o anel cumulativo do dono
    (ex.: ``900/1000``) deslocava o piso p/ ``901/902`` -- anel quase
    fechado de repente -- e cada heartbeat avançava mais um. Depois
    que o dono assumiu, a fase troca só o título e preserva a fração
    dele até a próxima tela chegar.
    """
    _estado["fase"] = nome
    if _estado["dono_assumiu"]:
        _estado["fase_exibida"] = True
        _enviar(titulo(), ultimo_anel() or None)
        return
    _estado["tela_externa"] = ""
    _enviar(titulo(), fracao())


def renovar(*, forcar: bool = False) -> None:
    """Heartbeat: sem tela nova há ``INTERVALO_S``, repete a última.

    Chamado dos laços de espera do pai (sonda e filho delegado), sempre
    na thread principal. Com tela do dono já exibida, repete ela e o
    anel; antes disso, a fase da partida com os segundos corridos.
    """
    if not _estado["ligado"]:
        return
    if not forcar and _relogio() - float(_estado.get("ultimo_envio") or 0.0) < INTERVALO_S:
        return
    if _estado["fase_exibida"]:
        # Entre links: renova a fase do pai com a fração do dono
        # preservada (nunca a da partida, que avançaria o piso).
        _enviar(titulo(), ultimo_anel() or None, forcar=True)
        return
    tela = str(_estado.get("tela_externa") or "")
    if tela:
        _enviar(tela, ultimo_anel() or None, forcar=True)
    else:
        _enviar(titulo(), fracao(), forcar=True)


def encaminhar(comando: str) -> bool:
    """Reemite uma tela do dono (linha do arquivo de progresso).

    Só comandos ``progress`` conhecidos valem: ``--title`` (≤ 32),
    ``feito/total`` (piso corrigido) e ``--indeterminate``. O
    ``--done`` do dono é ignorado -- quem fecha o banner é o
    consumidor, no fim da rodada inteira.
    """
    if not dono_banner():
        return False
    try:
        partes = shlex.split(comando.strip())
    except ValueError:
        return False
    if len(partes) < 2 or partes[0] != "progress":
        return False
    argumento = partes[1]
    if argumento == "--title" and len(partes) >= 3:
        tela = " ".join(partes[2].split())[:TITULO_MAX]
        if not tela:
            return False
        _estado["tela_externa"] = tela
        _estado["dono_assumiu"] = True
        _estado["fase_exibida"] = False
        return _enviar(tela, None)
    if argumento == "--indeterminate":
        executar = _estado["executar"]
        if executar is None:
            return False
        try:
            if executar("progress --indeterminate") != 0:
                return False
        except Exception:
            return False
        _estado["funcionou"] = True
        _estado["dono_assumiu"] = True
        _estado["fase_exibida"] = False
        _estado["ultimo_envio"] = _relogio()
        return True
    feito, barra, total = argumento.partition("/")
    if barra and feito.isdigit() and total.isdigit() and int(total) > 0:
        _estado["dono_assumiu"] = True
        _estado["fase_exibida"] = False
        return _enviar("", (int(feito), int(total)))
    return False


def fechar() -> None:
    """Fecha o banner no fim da rodada (só o dono do banner fecha)."""
    if dono_banner() and _estado["executar"] is not None:
        with contextlib.suppress(Exception):
            _estado["executar"]("progress --done")
    parar()


def parar() -> None:
    """Encerra os avisos da partida."""
    _estado["ligado"] = False


def reiniciar() -> None:
    """Zera o estado (testes e comando seguinte no mesmo processo)."""
    _estado.update(
        executar=None,
        ligado=False,
        delegado=False,
        arquivo="",
        fase=FASE_INICIAL,
        ultimo_titulo="",
        ultima_fracao=None,
        tela_externa="",
        dono_assumiu=False,
        fase_exibida=False,
        funcionou=False,
        piso_anel=0,
        passo=1,
        ultimo_envio=0.0,
    )
