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

import contextlib
import os
import shlex
import sys
import time
from collections.abc import Callable
from typing import Any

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
# Subcomando do dono no repasse direto (`udl deezer dl LINK`).
_SUBCOMANDOS_BAIXA = _COMANDOS_BAIXA | {"sp", "ip", "sf", "search", "interactive", "i", "fun"}


def _eh_referencia(token: str) -> bool:
    return "://" in token or token.startswith(("@", "www."))


def comando_baixa(argv: list[str]) -> bool:
    """O argv do udl é de um comando que baixa? (filtro leve, pré-CLI).

    Opção global com valor antes do comando (`--perfil casa dl ...`)
    não vira comando; `--opt=valor` idem. Ajuda/versão/simulação
    nunca ligam a partida: simulação é só leitura, sem banner nem
    andamento. `fila` só baixa em `baixar`/`rodar`/`run`/`retry`;
    repasse direto só em subcomando que baixa ou link solto.
    """
    if any(a in ("-h", "--help", "--version", "-V") for a in argv):
        return False
    # `--simular` do orquestrador vale antes do `--` (depois é repasse).
    antes = argv[: argv.index("--")] if "--" in argv else argv
    if "--simular" in antes:
        return False
    tokens: list[str] = []
    pula = False
    for token in argv:
        if pula:
            pula = False
            continue
        if token in ("--perfil", "--em"):
            pula = True
            continue
        if token.startswith(("--perfil=", "--em=")):
            continue
        tokens.append(token)
    if not tokens:
        return False
    primeiro = tokens[0].lower()
    if primeiro in ("--atalho", "--atalho-json"):
        # Porta solta do Atalho: só baixa com link/@fila depois.
        return any(_eh_referencia(t) for t in tokens[1:] if not t.startswith("-"))
    if primeiro in _COMANDOS_BAIXA or _eh_referencia(tokens[0]):
        return True
    if primeiro in ("fila", "queue"):
        return len(tokens) > 1 and tokens[1].lower() in ("baixar", "rodar", "run", "retry")
    if primeiro in _PROGRAMAS:
        # Opção global do dono com valor (`udl qobuz --ui compact dl`)
        # não é subcomando: pula o valor antes de decidir.
        com_valor = {
            "--perfil",
            "--profile",
            "--proxy",
            "--ui",
            "--layout",
            "--interactive-layout",
            "--log-level",
            "--limit-rate",
        }
        resto: list[str] = []
        pula = False
        for token in tokens[1:]:
            if pula:
                pula = False
                continue
            if token in com_valor:
                pula = True
                continue
            if token.startswith("-"):
                continue
            resto.append(token)
        if not resto:
            return False
        return resto[0].lower() in _SUBCOMANDOS_BAIXA or _eh_referencia(resto[0])
    return False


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
