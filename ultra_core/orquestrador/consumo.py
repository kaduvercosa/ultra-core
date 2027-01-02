"""Consumidor da fila compartilhada no udl: delega cada link ao dono.

Quem consome esvazia a fila inteira na ordem global, um link por vez
(anel CUMULATIVO na rodada -- nunca zera entre links, ver
``AnelCumulativo``; ``Fila i/N`` no título só quando a rodada tem
mais de 1 link -- desenho de 32 caracteres aprovado). Link do Qobuz vai ao
qobuz-dl-ultra, link do Tidal ao tidal-dl-ultra e link do Deezer ao
deezer-dl-ultra -- o udl não baixa
nada por conta própria, delega em sessão externa do Atalho:

- ambiente do filho: ``ULTRA_DL_FILA_SESSAO=1``,
  ``ULTRA_DL_FILA_POSICAO=i/N``, ``ULTRA_DL_FILA_PROGRESSO=<arquivo>``
  (telas do dono sobem por arquivo p/ o pai reemitir), a variável
  ``<PROGRAMA>_DL_ATALHO=1`` e, com mais de 1 link na rodada,
  ``ULTRA_DL_FILA_ANEL=feito/total`` (base cumulativa do anel);
- linha de comando: ``<programa> dl LINK [flags do item] [--perfil
  NOME] [--atalho --atalho-json]`` (perfil efetivo: o gravado no
  item, ou o da rodada p/ item sem perfil -- o mesmo que executável/
  flags, dedup da rodada e login recomendado enxergam; flags do
  config do udl continuam anexadas como em toda chamada);
- o dono produz as telas do banner, inclusive o progresso escalonado,
  mas quem emite é o pai: no a-Shell o ``progress`` da thread do
  filho delegado não chega ao banner (ios_system só registra a
  primeira thread), então as telas sobem pelo arquivo de progresso
  e o pai reemite na thread principal, com partida própria desde a
  importação, heartbeat de 2 s sem tela nova e ``--done`` só no fim
  da rodada. Detalhe:
  (``[01/10] Nome - Download/Capa/Letra/LRCRED - sincronizada/Tags/
  Pronta ✓``, nome cortado com ``…``, etapa inteira, ≤ 32,
  buffer ordenado por item na ordem total, 1 s por tela, sem
  intercalar nem descartar etapa): o núcleo não intercala tela
  própria por cima do buffer do dono nem zera o anel cumulativo
  -- só a partida/heartbeat e, entre tentativas, a tela de
  espera do Atalho. Heartbeat/"processando a fila" é só
  do Atalho, nunca do terminal (sem ``--atalho`` o delegado nem
  recebe a flag e a saída rica dele herda o terminal);
- o dono prefixa o banner com ``Fila i/N ·`` (só com mais de 1
  link), suprime o resumo do link e devolve a linha JSON do
  ``--atalho-json``; quem consumiu agrega os JSONs e imprime o
  resumo final único, com o programa em cada item. No modo Atalho
  o JSON é pedido sempre como canal interno capturado (o resultado
  devolvido continua só texto puro) e é lido mesmo com código de
  saída 1: código 1 com itens = parcial (X/Y prontas, faixa que
  faltou e motivo curto), nunca descarte nem ``saiu com código 1``.
  No Atalho, stdout/stderr finais são só esse resumo total da fila,
  qualquer que seja o tipo de conteúdo: barra, aviso, erro e log
  intermediários do dono/consumidor não são repassados (o progresso
  ao vivo continua no banner); erro fatal antes do resumo vira uma
  linha final legível, nunca resultado vazio nem traceback cru.
  O nome nunca é só o ID: JSON do dono > ``nomes.json`` > nome
  aprendido gravado no item > ID com o motivo ao lado. Item parcial
  vai para ``.falhou``: ``udl retry`` baixa só o que faltou
  (``repetir`` continua existindo, mas só devolve para pendente);
- programa dono ausente/quebrado: o item vai para ``.falhou`` com a
  instrução de instalação/reparo e os demais seguem (``udl retry``
  depois de instalar resolve);
- Ctrl+C devolve o link atual à fila; link adicionado durante a
  rodada entra na mesma rodada; um consumidor só (marca ``ativo``).

Download direto do Atalho (``udl dl --atalho LINK``, sem @fila) é a
mesma delegação com ``somente_iniciais=True``: baixa só os links
dados, na ordem digitada (misto Qobuz+Tidal+Deezer inclusive, um por vez),
sem consumir pendente nenhum da fila e devolvendo UM resumo total
único em texto puro com ``Artista — Título`` em sucesso, parcial,
falha e já existia -- nunca um resumo por programa. O filho recebe
``ULTRA_DL_FILA_MODO=direto`` + posição entre os links diretos
(banner ``Download i/N ·`` só com mais de 1 link). Sucesso não
enfileira; falha/parcial registra ``.falhou`` p/ ``udl retry``
(sem duplicar link que já está na fila); programa ausente/quebrado
vira bloco de falha com a instrução no próprio resumo, sem stderr
solto no Atalho; simulação lista sem baixar nem consumir. Sem
``--atalho``, o terminal mantém o repasse rico agrupado por
programa e não passa por aqui.

Os irmãos implementam o mesmo contrato quando consomem (baixam os
próprios nativamente e delegam os do outro assim) e quando são
delegados (sessão externa). O contrato completo está no ``SKILL.md``
e em ``docs/ORQUESTRADOR.md``.
"""

from __future__ import annotations

import json
import math
import re
import sys
import time
from collections.abc import Callable, Iterable
from fractions import Fraction

from ultra_core import _partida
from ultra_core.atalho import motivo_curto, nome_curto, prefixo_download, prefixo_fila
from ultra_core.demora import tela_espera_atalho, vigia_padrao, vigiar
from ultra_core.fila import (
    ATIVO_VALIDADE_S,
    ENV_ANEL,
    ENV_EXECUTADOS,
    ENV_MODO,
    ENV_POSICAO,
    ENV_SESSAO,
    MODO_DIRETO,
    FilaCompartilhada,
    FilaOcupada,
    Item,
    Resultado,
    chave_com_dono,
    chave_do_link,
    chave_instrucao,
    consumir_sincrono,
    detalhe_do_resultado,
    detalhe_incompleto,
    eh_tipo_colecao,
    etiqueta_do_tipo,
    nome_do_slug,
    projetar_migracao,
    rotulo_com_nome,
    separar_instrucao,
)
from ultra_core.orquestrador import programas
from ultra_core.orquestrador.config import Config, ler_config
from ultra_core.orquestrador.exceptions import ErroUso, ProgramaAusente
from ultra_core.orquestrador.referencia import DEEZER, rotear
from ultra_core.plataforma import citar_argumento, juntar_comando, notificar

__all__ = [
    "AnelCumulativo",
    "agregar_json",
    "baixar_fila",
    "comando_do_item",
    "comando_login",
    "config_do_item",
    "detalhe_do_json",
    "eh_parcial",
    "json_da_saida",
    "motivo_do_stderr",
    "resolver_dono",
    "resumo_texto",
]


def perfil_efetivo(config: Config, item: Item) -> str:
    """Perfil que a delegação realmente usa: o do item, ou o da rodada.

    Item sem perfil gravado baixado numa rodada ``--perfil casa``
    roda com executável/flags de ``casa`` (``config_do_item``) --
    então o ``--perfil`` repassado ao dono, a identidade da rodada
    (dedup) e o comando de login recomendado têm que enxergar o
    mesmo ``casa``, senão o primeiro pedido roda no perfil padrão
    do dono e o pedido ``casa`` idêntico some como já baixado sem
    nunca executar no perfil dele.
    """
    return item.perfil or config.perfil


# Unidades finas do anel por faixa (a escala padrão dos donos) e
# reserva de denominador por link ainda não descoberto: o total da
# rodada nasce contando a reserva dos links que faltam, p/ o
# denominador ficar estável e a fração não recuar quando o próximo
# álbum aparece. Álbum maior que a reserva reescala no dono e o
# total final dele é adotado aqui.
ESCALA_ANEL = 1000
RESERVA_LINK_FAIXAS = 20


class AnelCumulativo:
    """Base cumulativa do anel do Atalho ao longo da rodada.

    O a-Shell guarda o maior ``done`` enviado ao ``progress`` e
    rejeita menor: zerar o anel entre links (20000/20000 e depois
    um álbum de 17 faixas mandando 17000) fazia o anel nunca mais
    andar e o iOS dava timeout no álbum pelo Atalho. Quem consome
    (fila/direto/retry) mantém esta base, passa ao delegado em
    ``ULTRA_DL_FILA_ANEL=feito/total`` e adota o total final do
    anel dele (JSON interno ``anel.feito/total``) como piso do
    próximo link. Defesa: ``feito``/``total``/fração nunca recuam
    (piso do já enviado), mesmo se o delegado devolver total
    menor ou fração menor. Ao reservar o próximo link, numerador
    e denominador são calculados juntos: defender a fração não
    pode consumir a reserva dos links pendentes (senão o anel
    fecha 100% com álbum ainda por baixar). Única exceção: já
    anunciado 100% com link pendente -- manter a fração e deixar
    espaço é impossível; aí vencem o ``feito`` monotônico (o
    guard do a-Shell) e a reserva, e a fração recua só nesse
    caso. Delegado antigo sem ``anel`` no JSON avança pelo total
    de faixas do detalhe (ou pela reserva do link, quando nem o
    total é conhecido). Link único não leva base: o anel é só
    dele e fecha no total real.
    """

    def __init__(self) -> None:
        self._feito = 0
        self._total = 0
        self._fracao_max = Fraction(0)
        self._indices_reservados: set[int] = set()

    @property
    def base(self) -> tuple[int, int]:
        return self._feito, self._total

    def ambiente(self, indice: int, total_links: int) -> dict[str, str]:
        """Ambiente do delegado do link ``indice`` de ``total_links``.

        Com mais de 1 link, o denominador conta a reserva dos
        links restantes (atual incluso) e nunca encolhe: estável
        a rodada inteira. Link único sem base acumulada não leva
        a variável.
        """
        if total_links > 1 and indice not in self._indices_reservados:
            # Reserva uma vez por link: nova tentativa do mesmo
            # link recebe o piso atualizado sem recompor a reserva
            # (senão o denominador crescia e a base antiga fazia o
            # a-Shell rejeitar o progresso da tentativa seguinte).
            self._indices_reservados.add(indice)
            restantes = max(total_links - max(indice, 1) + 1, 1)
            reserva = restantes * RESERVA_LINK_FAIXAS * ESCALA_ANEL
            if self._fracao_max >= 1:
                # Já foi anunciado 100% e ainda há link pendente
                # (ex.: link único fechou 45000/45000 e a rodada
                # cresceu): manter a fração e deixar espaço é
                # impossível. Preserva o feito (done monotônico,
                # o que o guard do a-Shell cobra) e a reserva dos
                # restantes; a fração recua só neste caso e o
                # piso passa a ser a fração nova.
                self._total = max(self._total, self._feito + reserva)
                self._fracao_max = Fraction(self._feito, self._total)
            else:
                # Numerador e denominador juntos: o total tem de
                # caber o feito atual + a reserva E, ao defender
                # a fração já exibida subindo o feito, ainda
                # sobrar a reserva inteira (total - feito >=
                # reserva). Álbum anterior maior que a reserva
                # (25000/40000) não recua a fração nem consome o
                # espaço dos pendentes (55+17+17 não fecha 100%
                # no segundo álbum).
                minimo_fracao = math.ceil(reserva / (1 - self._fracao_max)) if self._fracao_max else 0
                self._total = max(self._total, self._feito + reserva, minimo_fracao)
                self._feito = max(self._feito, math.ceil(self._fracao_max * self._total))
                self._fracao_max = max(self._fracao_max, Fraction(self._feito, self._total))
        if not self._total:
            return {}
        return {ENV_ANEL: f"{self._feito}/{self._total}"}

    def registrar(
        self,
        dados_dono: dict[str, object] | None,
        detalhe: dict[str, object] | None = None,
    ) -> None:
        """Adota o fim do link como piso do próximo (nunca recua)."""
        anel = (dados_dono or {}).get("anel")
        if isinstance(anel, dict):
            try:
                final_n = int(anel.get("feito") or 0)
                final_m = int(anel.get("total") or 0)
            except (TypeError, ValueError):
                final_n = final_m = 0
            if final_m > 0 and final_n >= 0:
                self._total = max(self._total, final_m)
                self._feito = max(self._feito, min(final_n, final_m))
                self._defender_fracao()
                return
        # Delegado antigo (sem anel no JSON) ou sem JSON: avança
        # pelo total de faixas conhecido; desconhecido consome a
        # reserva do link, p/ o próximo continuar acima do que o
        # delegado pode ter enviado.
        total_faixas = _inteiro_json((detalhe or {}).get("total"))
        avanco = total_faixas * ESCALA_ANEL if total_faixas > 0 else RESERVA_LINK_FAIXAS * ESCALA_ANEL
        if self._total or total_faixas > 0:
            self._feito += avanco
            self._total = max(self._total, self._feito)
            self._defender_fracao()

    def _defender_fracao(self) -> None:
        """Piso do já enviado: a fração exibida nunca recua."""
        if self._total:
            fracao = Fraction(self._feito, self._total)
            if fracao < self._fracao_max:
                # Denominador cresceu além do feito: sobe o feito
                # até a maior fração já enviada (sem passar do
                # total), em vez de deixar o anel andar p/ trás.
                self._feito = min(self._total, math.ceil(self._fracao_max * self._total))
                fracao = Fraction(self._feito, self._total)
            self._fracao_max = max(self._fracao_max, fracao)


def comando_login(dono: str, perfil: str = "") -> str:
    """Comando de login do perfil efetivo, p/ resumo e ``.falhou``.

    Com perfil, o ``--perfil`` global antes do comando seleciona
    executável/flags daquele perfil (e o CLI repassa o perfil ao
    programa dono): recomendar sem perfil mandava entrar no
    executável padrão, mas o retry voltava ao do perfil -- login
    no lugar errado, sessão do perfil continuava expirada.
    """
    if perfil:
        return f"udl --perfil {citar_argumento(perfil)} login --em {dono}"
    return f"udl login --em {dono}"


def config_do_item(config: Config, item: Item) -> Config:
    """Config efetiva do item: a do perfil gravado nele.

    Direto com ``--perfil casa`` grava ``casa`` no ``.falhou``; o
    ``udl retry`` sem ``--perfil`` (config padrão da rodada) tem que
    delegar/validar/diagnosticar/simular com o executável e as
    flags extras DE ``casa`` -- não só repassar ``--perfil casa`` ao
    dono usando executável/flags do padrão. Perfil gravado que não
    existe mais degrada p/ a config da rodada (o dono avisa do
    perfil ao receber ``--perfil``).
    """
    if not item.perfil or item.perfil == config.perfil:
        return config
    try:
        return ler_config(item.perfil, caminho=config.caminho or None)
    except Exception:
        return config


def resolver_dono(config: Config, item: Item) -> str:
    """Dono do item: o gravado, ou o padrão do perfil para ID/ISRC.

    Item legado migrado sem dono (ID/ISRC sem ``--em``) resolve só
    aqui, na rodada de download, pelo ``id_padrao``/``isrc_padrao``
    do perfil do item (ou do perfil da rodada) -- leitura, doctor e
    simulação nunca fixam o catálogo.
    """
    if item.programa:
        return item.programa
    efetivo = config_do_item(config, item)
    try:
        return rotear(
            item.link,
            isrc_padrao=efetivo["isrc_padrao"],
            id_padrao=efetivo["id_padrao"],
        ).programa
    except ErroUso:
        return ""


def comando_do_item(
    config: Config,
    item: Item,
    *,
    atalho: bool = False,
    atalho_json: bool = False,
    flags_extras: Iterable[str] = (),
) -> tuple[list[str], list[str], dict[str, str]] | None:
    """``(argv completo, base, ambiente extra)`` da delegação, ou ``None``.

    O ambiente extra é o da resolução (rota clone do Deezer: o
    ``PYTHONPATH`` clone+ultra); quem executa funde ele no ambiente
    do filho, na sonda e na delegação.

    Executável e flags extras são os da config efetiva do item
    (perfil gravado nele), não os da rodada: retry sem ``--perfil``
    de item ``casa`` delega como o direto ``--perfil casa`` delegou.
    O ``--perfil`` repassado é o efetivo (item ou rodada): item sem
    perfil numa rodada ``casa`` delega ``--perfil casa``, igual ao
    executável/flags que já eram os de ``casa``.
    """
    programa = resolver_dono(config, item)
    if not programa:
        return None
    efetiva = config_do_item(config, item)
    resolucao = programas.resolver_detalhado(programa, efetiva)
    if resolucao is None:
        return None
    base = resolucao.comando
    # Argumento normalizado pelo roteamento com o dono resolvido:
    # prefixo sai (tidal:123 -> 123), ISRC normaliza e URL sem
    # esquema ganha https://, igual ao download direto do udl.
    try:
        valor = rotear(item.link, em=programa).valor
    except ErroUso:
        valor = item.link
    args = ["dl", valor, *item.flags, *flags_extras]
    perfil = perfil_efetivo(config, item)
    if perfil and programa != DEEZER:
        args.extend(["--perfil", perfil])
    if atalho:
        args.append("--atalho")
    if atalho_json:
        args.append("--atalho-json")
    if perfil and programa == DEEZER:
        # No dzdl o --perfil é do parser principal: vai entre o
        # executável e o subcomando, senão o dl rejeita o pedido.
        return [*base, "--perfil", perfil, *args, *efetiva.flags(programa)], base, resolucao.ambiente()
    return [*base, *args, *efetiva.flags(programa)], base, resolucao.ambiente()


def _json_da_saida(saida: str) -> dict[str, object] | None:
    """Última linha JSON da saída do dono (``--atalho-json``)."""
    for linha in reversed(saida.splitlines()):
        texto = linha.strip()
        if texto.startswith("{") and texto.endswith("}"):
            try:
                dados = json.loads(texto)
            except ValueError:
                continue
            if isinstance(dados, dict):
                return dados
    return None


def json_da_saida(saida: str) -> dict[str, object] | None:
    """Linha JSON interna do dono na saída capturada (ver _json_da_saida)."""
    return _json_da_saida(saida)


_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x1b\][^\x07]*\x07")
_BARRA_PROGRESSO = re.compile(
    r"(\d{1,3}%\s*\|)|(\|[^|]*\|\s*\d+(?:[.,]\d+)?\s*[kKMGT]?B\b)|"
    r"(\b\d+/\d+\s*\[[^\]]*(?:<|it/s|B/s))|([█▉▊▋▌▍▎▏]{3,}.*\d{1,3}%)|"
    r"(\d{1,3}%\s+\d+(?:[.,]\d+)?\s*[kKMGT]?B\b)"
)
_URL_COM_QUERY = re.compile(r"(https?://[^\s?]+)\?[^\s]+")
_SEGREDO = re.compile(r"\b(token|code|codigo|senha|password|secret)=[^\s&]+", re.IGNORECASE)


def _texto_final_seguro(texto: object) -> str:
    """Uma linha legível, sem ANSI/URL com query/segredo/traceback."""
    limpo = " ".join(_ANSI.sub("", str(texto or "")).split()).strip(" [!]")
    limpo = _URL_COM_QUERY.sub(r"\1", limpo)
    return _SEGREDO.sub(r"\1=…", limpo)[:300]


def motivo_do_stderr(erro_texto: str) -> str:
    """Última linha útil do stderr do dono, sem ANSI/traceback/barra.

    Plano B do motivo quando o dono não devolveu JSON: a mensagem
    dele em pt-BR vale mais que o código de saída sozinho. Barra de
    progresso (tqdm escreve com ``\\r`` no stderr), JSON interno,
    traceback e URL com query nunca viram motivo do resumo.
    """
    segmentos = re.split(r"[\r\n]+", erro_texto)
    for linha in reversed(segmentos):
        texto = _texto_final_seguro(linha)
        if not texto or texto.startswith(("Traceback", "File ", "During handling")):
            continue
        if texto.startswith("{") and texto.endswith("}"):
            continue  # JSON interno não é motivo legível
        if _BARRA_PROGRESSO.search(texto):
            continue
        return texto
    return ""


def linhas_instrucao(*motivos: object) -> list[str]:
    """Linhas acionáveis dos motivos (reparo/login/retry), inteiras.

    O motivo curto do resumo corta em 48 caracteres; o comando de
    reparo de um programa quebrado é longo e não pode sumir nem
    perder as aspas do caminho do Python. Extrai de TODAS as fontes
    dadas (motivo do JSON do dono E erro gravado no item: o
    ``login expirado`` curto do JSON não pode descartar o
    ``udl login --em tidal`` guardado no ``.falhou``), sem duplicar
    linha repetida entre fontes, com login antes de retry solto.
    Cópia legada do mesmo comando sem as aspas do perfil com
    espaços (``--perfil Casa Principal``, inválida no Windows) é a
    mesma instrução da cópia com aspas: vale só a com aspas. Só as
    linhas com marca acionável voltam, sanitizadas sem truncar o
    comando.
    """
    linhas: list[str] = []
    for motivo in motivos:
        for linha in str(motivo or "").splitlines():
            limpa = _texto_final_seguro(linha.strip())
            if not limpa or not any(
                marca in limpa
                for marca in ("pip install", "udl login", "login --em", "udl retry", "udl config set")
            ):
                continue
            # Dedup pela parte do comando: cabeça legada com
            # diagnóstico + comando sem aspas é a mesma instrução
            # da linha separada com aspas.
            chave = chave_instrucao(separar_instrucao(limpa)[1] or limpa)
            posicao = next(
                (
                    i
                    for i, outra in enumerate(linhas)
                    if chave_instrucao(separar_instrucao(outra)[1] or outra) == chave
                ),
                None,
            )
            if posicao is None:
                linhas.append(limpa[:400])
            elif '"' in limpa and '"' not in linhas[posicao]:
                linhas[posicao] = limpa[:400]  # a cópia com aspas é a colável

    def prioridade(linha: str) -> int:
        if "login --em" in linha:
            return 0  # entrar de novo vem antes de tentar de novo
        if "udl retry" in linha and "pip install" not in linha and "udl config set" not in linha:
            return 2
        return 1

    return sorted(linhas, key=prioridade)[:4]


def instrucoes_do_resumo(detalhe: dict[str, object], item: Item, programa: str = "") -> list[str]:
    """Instruções do bloco do resumo: motivo do JSON + erro gravado.

    Login expirado sem comando em nenhuma fonte ganha a instrução
    com o programa dono -- recomendar só ``udl retry`` sem mandar
    entrar de novo não resolve nada. Com perfil no item, o comando
    é o do perfil efetivo: linha de login sem o perfil (ex.: a que
    o dono mandou no motivo) sai e entra a certa, sem duplicar --
    login no executável padrão não renova a sessão do perfil.
    """
    linhas = linhas_instrucao(detalhe.get("motivo"), item.erro)
    dono = programa or item.programa
    if detalhe.get("login_expirado") and dono:
        comando = comando_login(dono, item.perfil)
        if item.perfil:
            linhas = [linha for linha in linhas if "login --em" not in linha or comando in linha]
        # Sem perfil no item, login já gravado (mesmo com perfil de
        # uma rodada anterior) é mais específico: fica, sem duplicar.
        if not any(comando in linha or (not item.perfil and "login --em" in linha) for linha in linhas):
            linhas.insert(0, f"login expirado: rode `{comando}` e depois `udl retry`")
    return linhas


def avisar_antes_resumo(texto: str, *, atalho: bool) -> None:
    """Aviso intermediário: terminal vê; Atalho só recebe o resumo."""
    if not atalho and texto.strip():
        print(texto.rstrip("\n"), file=sys.stderr)


def agregar_json(agregado: dict[str, object], parcial: dict[str, object] | None) -> None:
    """Soma o JSON interno de um dono no agregado da rodada."""
    if not parcial:
        return
    for chave, valor in parcial.items():
        if chave == "ok":
            agregado["ok"] = bool(agregado.get("ok", True)) and bool(valor)
        elif chave == "itens" and isinstance(valor, list):
            atuais = agregado.get("itens")
            agregado["itens"] = (atuais if isinstance(atuais, list) else []) + [
                item for item in valor if isinstance(item, dict)
            ]
        elif isinstance(valor, int) and not isinstance(valor, bool):
            atual = agregado.get(chave)
            agregado[chave] = (atual if isinstance(atual, int) else 0) + valor


def _inteiro_json(valor: object) -> int:
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else 0


def _numero_json(valor: object) -> float:
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return float(valor)
    return 0.0


def _texto_json(valor: object) -> str:
    return " ".join(valor.split()) if isinstance(valor, str) else ""


def detalhe_do_json(dados: dict[str, object] | None, *, tipo_link: str = "") -> dict[str, object]:
    """Resumo de um link a partir do JSON do dono (mesmo código 1).

    Delega p/ ``ultra_core.fila.detalhe_do_resultado``: UMA
    normalização só p/ baixar da fila, download direto do Atalho e
    retry, nas três portas. Todos os nomes dos ``itens`` sobrevivem
    (``nomes``, ``Artista — Título`` sem duplicar artista), contagens
    da raiz e dos itens combinam sem dobrar, faltaram sai com
    ``nome``/``rotulo``/motivo sanitizados e contagem não informada
    fica 0 (desconhecida), nunca inventada. ``tipo_link`` é o tipo
    do link baixado: playlist/mix/artista sem nome na raiz não elege o
    álbum de dentro como ``nome_link``.
    """
    return detalhe_do_resultado(dados, tipo_link=tipo_link)


def eh_parcial(detalhe: dict[str, object]) -> bool:
    """Parcial: algo pronto e algo faltando (não é falha total).

    A falta é a regra única de ``detalhe_incompleto``: contagens
    conhecidas ``prontas < total`` contam mesmo sem ``falhas``/
    ``faltaram``, inclusive falta comprovada dentro de um álbum da
    playlist; prontas como limite inferior (só novas informadas)
    com falha conhecida é parcial, não falha total -- mas limite
    inferior sozinho, sem falta conhecida, não prova parcial.
    """
    prontas = _inteiro_json(detalhe.get("prontas"))
    # Todas presentes mas incompletas (tags/capa/letra por
    # completar) também é parcial: prontas == total não apaga a
    # falta registrável de ``detalhe_incompleto``.
    return prontas > 0 and detalhe_incompleto(detalhe)


def _nome_resolvido(item: Item, fila: FilaCompartilhada, detalhe: dict[str, object] | None) -> str:
    """Nome na ordem aprovada: JSON > nomes.json > item > slug > ID.

    Com vários itens e sem nome do link na raiz (playlist/mix/artista),
    o nome do link conhecido (cache/item/slug) manda no bloco e os
    nomes dos itens entram como linhas seguintes -- o 1º álbum não
    finge ser o nome da playlist.
    """
    dados = detalhe or {}
    nome_link = _texto_json(dados.get("nome_link"))
    if nome_link:
        return nome_link
    nomes = dados.get("nomes")
    varios = isinstance(nomes, list) and len([n for n in nomes if _texto_json(n)]) > 1
    conhecido = fila.nome_cache(item.link, item.programa) or item.nome_aprendido or nome_do_slug(item.link)
    chave = chave_do_link(item.link)
    colecao = (chave is not None and eh_tipo_colecao(chave[1])) or eh_tipo_colecao(dados.get("tipo"))
    if conhecido and (varios or colecao):
        # Playlist/mix/artista sem nome próprio no JSON (mesmo com um
        # item só): o nome conhecido manda no bloco e o álbum de
        # dentro entra como linha seguinte, sem sobrescrever.
        return conhecido
    return _texto_json(dados.get("nome")) or conhecido


def _nomes_extras(detalhe: dict[str, object], principal: str) -> list[str]:
    """Demais nomes dos itens, sem repetir o principal (cap. 10)."""
    brutos = detalhe.get("nomes")
    if not isinstance(brutos, list):
        return []
    extras: list[str] = []
    for bruto in brutos:
        nome = _texto_json(bruto)
        if nome and nome != principal and nome not in extras:
            extras.append(nome)
    return extras


def _linhas_nomes_extras(detalhe: dict[str, object], principal: str) -> list[str]:
    extras = _nomes_extras(detalhe, principal)
    linhas = [f"    {nome}" for nome in extras[:10]]
    if len(extras) > 10:
        linhas.append(f"    … e mais {len(extras) - 10} nome(s)")
    return linhas


def _detalhe_do_item(item: Item, detalhes: dict[int, dict[str, object]]) -> dict[str, object]:
    """Detalhe do JSON pelo objeto ou pelo gravado no item.

    Link direto (inicial) que falha ganha um objeto novo ao ser
    registrado na fila; o detalhe estruturado viaja nos dados do
    item para o resumo não perder o bloco parcial.
    """
    detalhe = detalhes.get(id(item))
    if detalhe:
        return detalhe
    gravado = item.dados.get("detalhe_atalho")
    return gravado if isinstance(gravado, dict) else {}


def _duracao_curta(segundos: float) -> str:
    total = int(segundos)
    if total <= 0:
        return ""
    minutos, resto = divmod(total, 60)
    horas, minutos = divmod(minutos, 60)
    if horas:
        return f"{horas} h {minutos:02d} min"
    if minutos:
        return f"{minutos} min {resto:02d} s"
    return f"{resto} s"


def _partes_contagem(detalhe: dict[str, object]) -> list[str]:
    """``13/13 prontas · 2 novas · 11 já estavam · 42 s`` do bloco.

    Só entra o que o dono informou (ou o que se deriva sem inventar):
    já existia aparece como ``já estavam`` com 0 novas, e duração é
    a do JSON ou a medida por quem consumiu.
    """
    partes: list[str] = []
    prontas = _inteiro_json(detalhe.get("prontas"))
    total = _inteiro_json(detalhe.get("total"))
    novas = _inteiro_json(detalhe.get("novas"))
    ja_estavam = _inteiro_json(detalhe.get("ja_estavam"))
    falhas = _inteiro_json(detalhe.get("falhas"))
    if total and detalhe.get("contagem_completa") is False and not detalhe_incompleto(detalhe):
        # Soma parcial (item sem contagem) não é fração do total:
        # mostra o total conhecido, sem fingir prontas exatas.
        partes.append(f"{total} {'faixa' if total == 1 else 'faixas'}")
    elif detalhe.get("contagem_completa") is False and prontas:
        # Prontas é limite inferior (só novas informadas, ou item
        # sem contagem): "pelo menos X prontas", nunca fração falsa
        # do total (9/20 quando o outro álbum pode ter as 10 dele).
        partes.append(f"pelo menos {prontas} {'pronta' if prontas == 1 else 'prontas'}")
    elif total:
        partes.append(f"{prontas}/{total} prontas")
    elif prontas:
        partes.append(f"{prontas} {'pronta' if prontas == 1 else 'prontas'}")
    if novas:
        partes.append(f"{novas} {'nova' if novas == 1 else 'novas'}")
    if ja_estavam:
        partes.append(f"{ja_estavam} {'já estava' if ja_estavam == 1 else 'já estavam'}")
    if falhas:
        partes.append(f"{falhas} {'falha' if falhas == 1 else 'falhas'}")
    tempo = _duracao_curta(_numero_json(detalhe.get("duracao_s")))
    if tempo:
        partes.append(tempo)
    return partes


def resumo_texto(
    resultado: Resultado,
    fila: FilaCompartilhada,
    detalhes: dict[int, dict[str, object]] | None = None,
    *,
    direto: bool = False,
) -> str:
    """Resumo final único de quem consumiu (texto puro, modo Atalho).

    Primeira linha curta com status e totais (é o que a notificação
    mostra): parcial vira ``⚠ Parcial · 12/13 faixas``, nunca
    ``saiu com código 1``. Depois um bloco por link com programa,
    tipo e ``Artista — Título`` (todos os nomes dos itens, não só o
    primeiro): concluído mostra prontas/total, novas, já estavam e
    duração; parcial mostra X/Y, a faixa que faltou e o motivo
    curto; link inteiro falho fica em ``[ LINKS QUE FALHARAM ]``
    com nome (JSON > ``nomes.json`` > nome gravado no item > ID),
    motivo e instrução acionável inteira. Item parcial/falho está
    em ``.falhou``: ``udl retry`` baixa só o que faltou e as prontas
    são puladas; link que já estava pendente na fila continua
    pendente e o próximo passo dele é baixar a fila, não o retry.

    ``direto=True`` é o download direto do Atalho (sem @fila): a
    primeira linha diz ``Download``, não ``Fila``, porque pendente
    nenhum foi consumido.
    """
    detalhes = detalhes or {}
    total = resultado.links
    ok = len(resultado.concluidos)
    falhas = len(resultado.falharam)
    parciais = [item for item in resultado.falharam if eh_parcial(_detalhe_do_item(item, detalhes))]
    rotulo_rodada = "Download" if direto else "Fila"
    if resultado.cancelado:
        primeira = f"⚠ {rotulo_rodada} interrompida: {ok} de {total} link(s) baixados"
        if direto:
            primeira = f"⚠ Download interrompido: {ok} de {total} link(s) baixados"
    elif parciais and len(parciais) == falhas and not ok:
        prontas = sum(_inteiro_json(_detalhe_do_item(item, detalhes).get("prontas")) for item in parciais)
        total_faixas = sum(_inteiro_json(_detalhe_do_item(item, detalhes).get("total")) for item in parciais)
        if any(_detalhe_do_item(item, detalhes).get("contagem_completa") is False for item in parciais):
            # Prontas de algum parcial é limite inferior: sem fração
            # falsa na primeira linha (o bloco diz "pelo menos X").
            rotulo_prontas = "faixa pronta" if prontas == 1 else "faixas prontas"
            primeira = f"⚠ Parcial · pelo menos {prontas} {rotulo_prontas}"
        else:
            primeira = f"⚠ Parcial · {prontas}/{total_faixas} faixas"
    elif falhas:
        primeira = f"⚠ {rotulo_rodada}: {ok} de {total} link(s) baixados, {falhas} falharam"
    elif total:
        primeira = f"✓ {rotulo_rodada}: {total} link(s) baixados"
    elif direto:
        primeira = "✓ Download: nada para baixar"
    else:
        primeira = "✓ Fila vazia: nada para baixar"
    linhas = [primeira]
    for item in resultado.concluidos:
        detalhe = _detalhe_do_item(item, detalhes)
        nome = _nome_resolvido(item, fila, detalhe)
        rotulo = rotulo_com_nome(
            item.link, nome, programa=item.programa, tipo=_texto_json(detalhe.get("tipo"))
        )
        partes = _partes_contagem(detalhe)
        if detalhe.get("repetido_na_rodada") is True:
            partes = ["já baixado nesta rodada", *partes]
        linhas.append(f"✓ {rotulo}" + (f" · {' · '.join(partes)}" if partes else ""))
        linhas.extend(_linhas_nomes_extras(detalhe, nome))
    for item in parciais:
        detalhe = _detalhe_do_item(item, detalhes)
        nome = _nome_resolvido(item, fila, detalhe)
        chave = chave_do_link(item.link)
        tipo = _texto_json(detalhe.get("tipo")) or (chave[1] if chave else "Álbum")
        programa = item.programa or (chave[0] if chave else "")
        linhas.append("")
        # Etiqueta do LINK (playlist continua playlist), não do item.
        etiqueta_tipo = chave[1] if chave else tipo
        linhas.append(etiqueta_do_tipo(programa, etiqueta_tipo))
        rotulo = rotulo_com_nome(item.link, nome, programa=programa, tipo=tipo)
        linhas.append(f"⚠ {nome if nome else rotulo}")
        linhas.extend(_linhas_nomes_extras(detalhe, nome))
        linhas.append("  " + " · ".join(_partes_contagem(detalhe)))
        faltaram = detalhe.get("faltaram")
        lista_faltaram = faltaram if isinstance(faltaram, list) else []
        # Motivo repetido agrega: mesma causa em várias faixas sai
        # uma vez só, nomes na ordem (resumo conciso, sem eco).
        motivos_vistos: set[str] = set()
        for falta in lista_faltaram[:5]:
            if isinstance(falta, dict) and (falta.get("nome") or falta.get("rotulo")):
                linhas.append(f"    falhou: {falta.get('nome') or falta.get('rotulo')}")
                motivo_faixa = motivo_curto(falta.get("motivo") or detalhe.get("motivo"))
                if motivo_faixa not in motivos_vistos:
                    motivos_vistos.add(motivo_faixa)
                    linhas.append(f"    motivo: {motivo_faixa}")
        if len(lista_faltaram) > 5:
            linhas.append(f"    … e mais {len(lista_faltaram) - 5}")
        parciais_detalhe = detalhe.get("parciais")
        lista_parciais = parciais_detalhe if isinstance(parciais_detalhe, list) else []
        for parcial in lista_parciais[:5]:
            if isinstance(parcial, dict) and (parcial.get("nome") or parcial.get("rotulo")):
                linhas.append(f"    incompleta: {parcial.get('nome') or parcial.get('rotulo')}")
                motivo_faixa = motivo_curto(parcial.get("motivo") or detalhe.get("motivo"))
                if motivo_faixa not in motivos_vistos:
                    motivos_vistos.add(motivo_faixa)
                    linhas.append(f"    motivo: {motivo_faixa}")
        if len(lista_parciais) > 5:
            linhas.append(f"    … e mais {len(lista_parciais) - 5} incompleta(s)")
        if not lista_faltaram and not lista_parciais:
            linhas.append(f"    motivo: {motivo_curto(detalhe.get('motivo'))}")
        # Instrução acionável (login/reparo) do motivo E do erro
        # gravado, login antes do retry do fim do resumo.
        linhas.extend(f"    {linha}" for linha in instrucoes_do_resumo(detalhe, item, programa))
    inteiros = [item for item in resultado.falharam if item not in parciais]
    if inteiros:
        linhas.append("[ LINKS QUE FALHARAM ]")
        for item in inteiros:
            detalhe = _detalhe_do_item(item, detalhes)
            nome = _nome_resolvido(item, fila, detalhe)
            motivo_bruto = _texto_final_seguro(detalhe.get("motivo") or item.erro)
            motivo = motivo_curto(motivo_bruto)
            rotulo = rotulo_com_nome(
                item.link, nome, programa=item.programa, tipo=_texto_json(detalhe.get("tipo"))
            )
            partes = _partes_contagem(detalhe)
            sufixo = f" · {' · '.join(partes)}" if partes else ""
            # Instrução acionável não pode sumir no corte do motivo
            # nem aparecer duas vezes: motivo de uma linha que já é a
            # instrução inteira (programa ausente) vai só na linha
            # indentada, sem o corte entre parênteses repetindo.
            # Motivo do JSON E erro gravado: o "login expirado"
            # curto do JSON não descarta o comando guardado no item.
            chave_item = chave_do_link(item.link)
            instrucoes = instrucoes_do_resumo(
                detalhe, item, item.programa or (chave_item[0] if chave_item else "")
            )
            if instrucoes and motivo_bruto in instrucoes:
                linhas.append(f"⚠ {rotulo}{sufixo}")
            else:
                linhas.append(f"⚠ {rotulo} ({motivo}){sufixo}")
            linhas.extend(_linhas_nomes_extras(detalhe, nome))
            linhas.extend(f"    {linha}" for linha in instrucoes)
    if resultado.falharam:
        # O próximo passo é o retry (baixa só o que faltou/falhou),
        # não o repetir (que só devolve para pendente, sem baixar).
        # Link que já estava pendente/andamento na fila não virou
        # .falhou (sem duplicata): o passo dele é baixar a fila.
        ja_na_fila = [
            item for item in resultado.falharam if item.estado in ("pendente", "andamento") and item.caminho
        ]
        linhas.append("")
        if len(ja_na_fila) < len(resultado.falharam):
            linhas.append("Para baixar só o que faltou/falhou, rode `udl retry`.")
        if ja_na_fila:
            linhas.append(
                "O link que já estava na fila continua pendente: "
                "rode `udl dl --atalho @fila` para baixar a fila."
            )
    return "\n".join(linhas)


def baixar_fila(
    config: Config,
    *,
    fila: FilaCompartilhada | None = None,
    iniciais: Iterable[Item] = (),
    somente_iniciais: bool = False,
    atalho: bool = False,
    atalho_json: bool = False,
    tentativas_max: int = 1,
    espera: float = 5.0,
    simular: bool = False,
    flags_extras: Iterable[str] = (),
    dormir: Callable[[float], None] | None = None,
) -> int:
    """Consumidor da fila/direto; no Atalho, fatal sem resumo não é vazio.

    ``somente_iniciais=True`` é o download direto do Atalho: só os
    ``iniciais``, pendentes intocados, um resumo total único.
    """
    try:
        return _baixar_fila_impl(
            config,
            fila=fila,
            iniciais=iniciais,
            somente_iniciais=somente_iniciais,
            atalho=atalho,
            atalho_json=atalho_json,
            tentativas_max=tentativas_max,
            espera=espera,
            simular=simular,
            flags_extras=flags_extras,
            dormir=dormir,
        )
    except FilaOcupada:
        raise
    except Exception as erro:  # fatal antes do resumo: texto, sem traceback
        if not atalho:
            raise
        motivo = motivo_do_stderr(str(erro)) or "falha sem detalhe do programa"
        rodada = (
            "Download: não consegui concluir o download"
            if somente_iniciais
            else "Fila: não consegui concluir a rodada"
        )
        print(f"⚠ {rodada} ({motivo_curto(motivo)})")
        return 1
    finally:
        if atalho:
            # Quem fecha o banner é o consumidor, depois do resumo
            # total: o `--done` do dono do link é ignorado no
            # encaminhamento (rodada com vários links não fecha no 1º).
            _partida.fechar()


def _baixar_fila_impl(
    config: Config,
    *,
    fila: FilaCompartilhada | None = None,
    iniciais: Iterable[Item] = (),
    somente_iniciais: bool = False,
    atalho: bool = False,
    atalho_json: bool = False,
    tentativas_max: int = 1,
    espera: float = 5.0,
    simular: bool = False,
    flags_extras: Iterable[str] = (),
    dormir: Callable[[float], None] | None = None,
) -> int:
    """Esvazia a fila (ou só os diretos) delegando cada link ao dono.

    Devolve o código de saída da rodada (0, o primeiro erro, ou
    130/143 se cancelada). Levanta ``FilaOcupada`` se outro consumidor
    já estiver rodando -- quem chama avisa e sai, sem baixar nada.
    Com ``somente_iniciais``, pendente nenhum é consumido nem contado:
    é o ``udl dl --atalho LINK`` direto, com resumo total único.
    """
    f = fila or FilaCompartilhada()
    extras = list(flags_extras)
    lista_iniciais = list(iniciais)
    for item_inicial in lista_iniciais:
        # Link direto sem perfil gravado é pedido do perfil da
        # rodada: identidade/registro/config efetiva enxergam o
        # mesmo perfil (item da fila mantém o perfil dele).
        if not item_inicial.perfil:
            item_inicial.perfil = config.perfil

    if simular:
        # Simular é só leitura: não baixa, não consome, não registra
        # falha nem mexe na fila. No direto, só os links dados entram
        # na lista -- pendente da fila nem aparece.
        if somente_iniciais:
            itens = lista_iniciais
        else:
            orfaos = [] if f.esta_ativo() else f.em_andamento()
            # Simular projeta a migração em memória (mesma ordem/
            # dedup da execução), sem arquivar nem gravar nada.
            atuais = [i for i in f.todos_sem_migrar() if i.estado == "pendente"]
            projetados = [i for i in projetar_migracao(f) if i.estado == "pendente"]
            pendentes = sorted(
                [*atuais, *projetados],
                key=lambda i: int(i.nome[:20]) if i.nome[:20].isdigit() else int(i.criado_em * 1e9),
            )
            itens = lista_iniciais + orfaos + pendentes
        rotulo = "Download" if somente_iniciais else "Fila"
        if not itens:
            if atalho:
                print(resumo_texto(Resultado(), f, direto=somente_iniciais))
            else:
                print("Download: nada para rodar." if somente_iniciais else "Fila vazia: nada para rodar.")
            return 0
        if atalho:
            print(f"✓ Simulação: {len(itens)} link(s) (nada foi baixado)")
        for indice, item in enumerate(itens, start=1):
            montado = comando_do_item(
                config, item, atalho=atalho, atalho_json=atalho_json, flags_extras=extras
            )
            # Nome conhecido sem rede (cache/item/slug): simulação
            # também mostra Artista — Título, nunca só o ID se há nome.
            nome_conhecido = f.nome_do_item(item)
            rotulo_item = rotulo_com_nome(item.link, nome_conhecido, programa=item.programa)
            if montado is None:
                dono = resolver_dono(config, item)
                if not dono:
                    alvo = rotulo_item if atalho else item.link
                    print(f"{rotulo} {indice}/{len(itens)} · {alvo} sem catálogo (seria marcado como falho)")
                elif atalho:
                    # Ausente na simulação do Atalho: bloco de falha
                    # com a instrução, sem stderr solto.
                    print(f"{rotulo} {indice}/{len(itens)} · ⚠ {rotulo_item} (simulação)")
                    print(f"    {programas.motivo_ausente(dono, config_do_item(config, item))}")
                else:
                    nome = str(programas.info(dono)["nome"])
                    print(f"{rotulo} {indice}/{len(itens)} · {nome} não instalado (seria marcado como falho)")
            elif atalho:
                # Simulação no Atalho também é resultado em texto:
                # nome/tipo, nunca comando nem link com query.
                print(f"{rotulo} {indice}/{len(itens)} · {rotulo_item} (simulação)")
            else:
                print(f"{rotulo} {indice}/{len(itens)} · {juntar_comando(montado[0])}")
        return 0

    if f.esta_ativo() and not f._sou_dono_ativo():
        raise FilaOcupada(
            "Outro download da fila já está rodando "
            f"(se ele foi encerrado, aguarde {ATIVO_VALIDADE_S:.0f} s)."
        )
    # .andamento órfão (comando morto no último link) não é fila
    # vazia: o consumidor recupera e baixa. No direto, pendente/
    # andamento da fila não entra na conta: sem link direto, nada.
    if not lista_iniciais and (somente_iniciais or (not f.pendentes() and not f.em_andamento())):
        # Sem nada para baixar, nem marca ativo nem resumo de rodada:
        # no Atalho, uma linha só dizendo que está vazio.
        if atalho:
            print(resumo_texto(Resultado(), f, direto=somente_iniciais))
            if atalho_json:
                print(json.dumps({"ok": True, "links": 0, "falhas": 0}, ensure_ascii=False))
        else:
            print("Download: nada para baixar." if somente_iniciais else "Fila vazia: nada para baixar.")
        return 0

    agregado: dict[str, object] = {"ok": True}
    motivos: dict[int, str] = {}
    detalhes: dict[int, dict[str, object]] = {}
    concluidas: set[tuple[str, str, tuple[str, ...]]] = set()
    # Anel cumulativo da rodada: nunca zera entre links (timeout
    # do Atalho); a base vai ao delegado e o fim dele vira piso.
    anel = AnelCumulativo()

    def baixar(item: Item, indice: int, total: int) -> int:
        # Perfil efetivo vira parte do pedido executado: item sem
        # perfil numa rodada --perfil casa baixa como casa (comando,
        # dedup da rodada e .falhou/retry enxergam o mesmo perfil);
        # sem isto ele rodava no padrão do dono e o pedido casa
        # idêntico era removido como já baixado sem executar.
        if not item.perfil:
            item.perfil = config.perfil
        posicao = f"{indice}/{total}"
        nome_conhecido = f.nome_do_item(item)
        dono_inicial = resolver_dono(config, item)
        flags_config_iniciais = config_do_item(config, item).flags(dono_inicial) if dono_inicial else []
        # Dry-run (rodada, item ou config do dono) é simulação:
        # sem andamento nem canal de telas, só o resumo total.
        simulando = "--dry-run" in (*extras, *item.flags, *flags_config_iniciais)
        # Direto não diz "Fila" no banner/andamento: é Download i/N.
        prefixo = prefixo_download(indice, total) if somente_iniciais else prefixo_fila(indice, total)
        corpo = (
            nome_curto(nome_conhecido, 32 - len(prefixo)) if nome_conhecido else rotulo_com_nome(item.link)
        )
        if not simulando:
            f.gravar_andamento(
                prefixo + corpo,
                nome_conhecido,
                programa=dono_inicial or item.programa,
                posicao=posicao,
                modo=MODO_DIRETO if somente_iniciais else "",
            )
        # Flags digitadas na rodada viram parte do pedido: o comando
        # leva uma vez só e o .falhou guarda p/ o retry repetir o
        # mesmo pedido (perfil já viaja no item).
        if extras and item.flags[-len(extras) :] != extras:
            item.flags = [*item.flags, *extras]
        dono = resolver_dono(config, item)
        flags_config = config_do_item(config, item).flags(dono) if dono else []
        if any(flag in ("--help", "-h", "--version", "-V") for flag in [*item.flags, *flags_config]):
            # Ajuda/versão saem com código 0 sem baixar nada: delegar
            # concluiria o item e o link sumia da fila sem download.
            # Vale p/ flag do item e da config efetiva (perfil dele).
            motivos[id(item)] = "flag --help/--version não baixa: remova o item ou a flag"
            avisar_antes_resumo(f"[!] {motivos[id(item)]}: {item.link}", atalho=atalho)
            return 2
        # Destino efetivo completo: catálogo+referência, perfil
        # efetivo da delegação e opções efetivas. Mesmo link com
        # outro perfil ou outras flags é outro pedido, não duplicata.
        destino = (
            chave_com_dono(item.link, dono) if dono else "",
            perfil_efetivo(config, item),
            tuple(item.flags),
        )
        if dono and destino in concluidas:
            # Mesmo destino efetivo já baixado nesta rodada (ex.: ID
            # legado sem --em resolvido p/ o catálogo do --em dele):
            # conclui sem delegar de novo, e o resumo diz isso em vez
            # de fingir um segundo download.
            detalhes[id(item)] = {
                "nome": nome_conhecido,
                "nomes": [nome_conhecido] if nome_conhecido else [],
                "repetido_na_rodada": True,
            }
            if not atalho:
                rotulo = "Download" if somente_iniciais else "Fila"
                print(f"{rotulo} {posicao} · já baixado nesta rodada: {item.link}")
            return 0
        # No Atalho o JSON do dono é canal interno capturado: pedido
        # sempre (mesmo sem --atalho-json do pai) para o resumo ter
        # nome/parcial/motivo; o resultado devolvido é só texto puro.
        montado = comando_do_item(config, item, atalho=atalho, atalho_json=atalho_json or atalho)
        if montado is None:
            if not resolver_dono(config, item):
                motivos[id(item)] = (
                    "ID/ISRC sem catálogo: configure id_padrao/isrc_padrao "
                    "(udl config set) ou remova e adicione com --em qobuz|tidal"
                )
                avisar_antes_resumo(f"[!] {motivos[id(item)]}: {item.link}", atalho=atalho)
                return 1
            # Dono ausente: falhou com a instrução de instalação e a
            # rodada segue para os demais links.
            motivos[id(item)] = programas.motivo_ausente(dono, config_do_item(config, item))
            avisar_antes_resumo(
                f"[!] {programas.diagnostico_ausente(dono, config_do_item(config, item))}",
                atalho=atalho,
            )
            return 1
        comando, base, ambiente_resolucao = montado
        ambiente = {
            ENV_SESSAO: "1",
            ENV_POSICAO: posicao,
            ENV_EXECUTADOS: posicao,
            **anel.ambiente(indice, total),
            **ambiente_resolucao,
        }
        if somente_iniciais:
            ambiente[ENV_MODO] = MODO_DIRETO
        codigo = 1
        motivo_stderr = ""
        for tentativa in range(1, max(1, tentativas_max) + 1):
            # Base atualizada a cada tentativa: o piso da anterior
            # (progresso já exibido) vai ao delegado, nunca a base
            # antiga que o a-Shell rejeitaria.
            ambiente.update(anel.ambiente(indice, total))
            try:
                if atalho or atalho_json:
                    # Captura para agregar o JSON e suprimir o resumo
                    # do link: o resumo final é de quem consumiu.
                    # Avisos/erros do dono continuam saindo no stderr.
                    # Banner é do pai (primeira thread): o dono escreve
                    # as telas no arquivo de progresso e o pai reemite;
                    # a fase cobre sonda/importação do dono até a 1ª tela.
                    _partida.fase("delegando")
                    with programas.arquivo_progresso(dono, ativo=not simulando) as progresso:
                        codigo, saida, erro_texto = programas.executar_capturado(
                            comando,
                            timeout=None,
                            programa=dono,
                            base=base,
                            ambiente={**ambiente, **progresso},
                            batimento=f.marcar_ativo,
                        )
                    # Atalho: stderr do dono é só fonte do motivo
                    # sanitizado; repassar cru vazaria barra/log.
                    avisar_antes_resumo(erro_texto, atalho=atalho)
                    dados_dono = _json_da_saida(saida)
                    agregar_json(agregado, dados_dono)
                    # Fim do anel do delegado vira piso do próximo
                    # link (registrado abaixo, com o detalhe).
                    motivo_stderr = motivo_do_stderr(erro_texto)
                    chave_link = chave_do_link(item.link)
                    detalhe = detalhe_do_json(dados_dono, tipo_link=chave_link[1] if chave_link else "")
                    if dados_dono:
                        detalhes[id(item)] = detalhe
                        # Viaja no item: link direto que falha ganha
                        # objeto novo ao registrar e o resumo lê daqui.
                        item.dados["detalhe_atalho"] = detalhe
                    # Só o nome do LINK aprende item/cache: com vários
                    # itens, o 1º álbum não vira nome da playlist.
                    nome_aprendido = _texto_json(detalhe.get("nome_link")) or (
                        _texto_json(detalhe.get("nome")) if "nome_link" not in detalhe else ""
                    )
                    if nome_aprendido:
                        # Nome aprendido grava no item (sobrevive ao
                        # .falhou) e no nomes.json compartilhado.
                        item.dados["nome"] = nome_aprendido
                        chave = chave_do_link(item.link)
                        if chave is not None:
                            f.guardar_nome(f"{chave[0]}:{chave[1]}:{chave[2]}", nome_aprendido)
                        elif dono:
                            f.guardar_nome(f"{dono}:id:{item.link.strip().lower()}", nome_aprendido)
                    anel.registrar(dados_dono, detalhe)
                    if dados_dono:
                        # Parcial gravado no item: o retry/simular
                        # seguinte sabe o que falta sem baixar nada.
                        f.guardar_detalhe(item, detalhe)
                    if codigo == 0 and detalhe_incompleto(detalhe):
                        # Dono saiu 0 mas o JSON diz que faltou (ok
                        # false, falhas, faltaram OU contagens
                        # conhecidas prontas<total): vale o conteúdo,
                        # não o código -- vira parcial/falha registrada
                        # p/ retry, nunca sucesso fingido no resumo.
                        codigo = 1
                else:
                    codigo = programas.executar(
                        comando,
                        dono,
                        base=base,
                        ambiente=ambiente,
                        batimento=f.marcar_ativo,
                    )
                    # Terminal sem JSON capturado: o link consome a
                    # reserva do anel p/ o próximo continuar acima.
                    anel.registrar(None, None)
            except ProgramaAusente as erro:
                # Quebrado (dessincronia) ou sumiu no meio: o item
                # falha com o aviso completo e a rodada segue.
                motivos[id(item)] = str(erro)
                avisar_antes_resumo(f"[!] {erro}", atalho=atalho)
                return 1
            if codigo == 0 or _cancelado(codigo) or tentativa >= tentativas_max:
                if codigo and not _cancelado(codigo):
                    # Tentativas reais da rodada: o consumidor soma a
                    # última ao marcar .falhou; as anteriores entram aqui.
                    item.tentativas += tentativa - 1
                break
            # Espera em pedaços renovando a marca: backoff maior que
            # a validade (30 s) não libera a fila no meio da rodada.
            restante = min(espera * (2 ** (tentativa - 1)), 300.0)
            with vigiar(
                "aguardando nova tentativa",
                motivo="pausa",
                tentativa=tentativa + 1,
                total_tentativas=tentativas_max,
                espera_conhecida=restante,
            ) as espera_demora:
                while restante > 0:
                    if (atalho or atalho_json) and not simulando:
                        # Banner do Atalho com regressiva (<= 32, texto
                        # puro): sem isto ele congela e some aos 30 s.
                        f.gravar_andamento(
                            tela_espera_atalho(
                                proxima_em=restante,
                                tentativa=tentativa + 1,
                                total_tentativas=tentativas_max,
                            ),
                            nome_conhecido,
                            programa=dono,
                            posicao=posicao,
                            modo=MODO_DIRETO if somente_iniciais else "",
                        )
                    if atalho:
                        _partida.fase("aguardando")
                    passo = min(1.0 if atalho else 5.0, restante)
                    (dormir or time.sleep)(passo)
                    restante -= passo
                    espera_demora.atualizar(proxima_em=restante)
                    vigia_padrao().tick()
                    _partida.renovar()
                    f.marcar_ativo()
        if codigo == 0 and dono:
            concluidas.add(destino)
        if codigo and id(item) not in motivos:
            detalhe = detalhes.get(id(item), {})
            if detalhe.get("login_expirado"):
                # Login antes do parcial: o comando guardado no
                # .falhou é o próximo passo, retry sozinho não entra.
                nome_programa = str(programas.info(dono)["nome"])
                motivos[id(item)] = (
                    f"login expirado no {nome_programa}: "
                    f"rode `{comando_login(dono, perfil_efetivo(config, item))}` e depois `udl retry`"
                )
            elif eh_parcial(detalhe) or (
                detalhe_incompleto(detalhe)
                and _inteiro_json(detalhe.get("total")) > _inteiro_json(detalhe.get("prontas"))
            ):
                faltaram = detalhe.get("faltaram")
                nomes_faltaram = [
                    str(falta["nome"])
                    for falta in (faltaram if isinstance(faltaram, list) else [])
                    if isinstance(falta, dict) and falta.get("nome")
                ]
                motivo_faixa = ""
                for falta in faltaram if isinstance(faltaram, list) else []:
                    if isinstance(falta, dict) and falta.get("motivo"):
                        motivo_faixa = str(falta["motivo"])
                        break
                motivo = motivo_curto(detalhe.get("motivo") or motivo_faixa)
                prontas = _inteiro_json(detalhe.get("prontas"))
                total_faixas = _inteiro_json(detalhe.get("total"))
                # Limite inferior de prontas não vira fração do total.
                conta = (
                    f"pelo menos {prontas} faixa(s) pronta(s)"
                    if detalhe.get("contagem_completa") is False
                    else f"{prontas}/{total_faixas} faixas prontas"
                )
                falta_texto = ""
                if nomes_faltaram:
                    falta_texto = f"; faltou {', '.join(nomes_faltaram[:5])}"
                elif falhas_detalhe := _inteiro_json(detalhe.get("falhas")):
                    # Falta provada/informada sem lista: diz quantas
                    # (pelo menos, se a contagem é parcial), em vez
                    # de só "(motivo não informado)".
                    pelo_menos = "pelo menos " if detalhe.get("contagem_completa") is False else ""
                    falta_texto = (
                        f"; {'falta' if falhas_detalhe == 1 else 'faltam'} {pelo_menos}"
                        f"{falhas_detalhe} {'faixa' if falhas_detalhe == 1 else 'faixas'}"
                    )
                motivos[id(item)] = f"parcial: {conta}{falta_texto}" + (
                    f" ({motivo})" if detalhe.get("motivo") or motivo_faixa or not falta_texto else ""
                )
            elif detalhe.get("motivo"):
                motivos[id(item)] = motivo_curto(detalhe.get("motivo"), codigo=codigo)
            elif motivo_stderr:
                motivos[id(item)] = motivo_stderr
            else:
                motivos[id(item)] = motivo_curto(codigo=codigo)
        return codigo

    def baixar_com_duracao(item: Item, indice: int, total: int) -> int:
        # Duração do bloco: a do JSON do dono quando ele informa;
        # senão a medida aqui (delegação inteira, tentativas incl.).
        comeco = time.monotonic()
        codigo = baixar(item, indice, total)
        detalhe = detalhes.get(id(item))
        if detalhe is None:
            detalhe = {"nome": f.nome_do_item(item)}
            detalhes[id(item)] = detalhe
            item.dados.setdefault("detalhe_atalho", detalhe)
        if not _numero_json(detalhe.get("duracao_s")):
            detalhe["duracao_s"] = time.monotonic() - comeco
        return codigo

    resultado = consumir_sincrono(
        baixar_com_duracao,
        f,
        iniciais=lista_iniciais,
        somente_iniciais=somente_iniciais,
        eh_cancelamento=_cancelado,
        motivo_falha=lambda item, _codigo: motivos.get(id(item), item.erro),
    )
    resultado.agregado = agregado
    if atalho:
        print(resumo_texto(resultado, f, detalhes, direto=somente_iniciais))
        if atalho_json:
            final = dict(agregado)
            final["ok"] = bool(agregado.get("ok", True)) and resultado.ok
            final["links"] = resultado.links
            final["concluidos"] = len(resultado.concluidos)
            final["falhas"] = len(resultado.falharam)
            final["falharam"] = [item.link for item in resultado.falharam]
            print(json.dumps(final, ensure_ascii=False))
    elif somente_iniciais:
        # Direto sem --atalho (ex.: só --atalho-json interno): linha
        # única do download, sem contar pendente que não foi tocado.
        print(f"Download: {len(resultado.concluidos)} link(s) baixados, {len(resultado.falharam)} falharam.")
        if resultado.falharam:
            print("Para baixar só o que faltou/falhou, rode `udl retry`.")
        notificar(
            "ultra-dl: download concluído",
            f"{len(resultado.concluidos)} item(ns) baixados, {len(resultado.falharam)} falharam.",
            habilitado=config.notificar,
        )
    else:
        restantes = len(f.pendentes()) + len(f.falhos())
        print(
            f"Fila: {len(resultado.concluidos)} link(s) baixados, "
            f"{len(resultado.falharam)} falharam, {restantes} restante(s) na fila."
        )
        if resultado.falharam:
            print("Para baixar só o que faltou/falhou, rode `udl retry`.")
        notificar(
            "ultra-dl: fila concluída",
            f"{len(resultado.concluidos)} item(ns) baixados, {restantes} restante(s) na fila.",
            habilitado=config.notificar,
        )
    return resultado.codigo


def _cancelado(codigo: int) -> bool:
    """130/143 só cancelam a rodada se o sinal chegou no consumidor."""
    return codigo in (130, 143) and programas.cancelado_por_sinal()
