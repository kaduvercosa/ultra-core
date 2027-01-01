"""CLI do ``udl``/``ultra-dl``: roteia pela URL e repassa fielmente.

Parsing manual de propósito: flag que o orquestrador não conhece é
do programa irmão e vai repassada sem interpretação. Flags do
orquestrador: ``--em``, ``--simular`` e o ``--perfil`` global antes
do comando (``--perfil NOME`` ou ``--perfil=NOME``; nos modos
compartilhados ele também vai ao programa dono, p/ a sessão/config
ser a do perfil, não a padrão dele). No ``dl``,
``@fila``/``--atalho``/``--atalho-json`` são do consumidor em
qualquer posição (antes, entre ou depois dos links): com @fila
consome a fila; sem @fila, ``--atalho LINK`` é o download direto
do Atalho -- um resumo total único em texto puro, sem consumir
pendentes. Sem ``--atalho`` e sem @fila, o terminal mantém o
repasse rico agrupado por programa. Modo compartilhado que não
baixa (``tags`` e irmãos) não roda no Atalho: sem banner/progress
falso e sem pergunta pendurada no Long Command, é recusa limpa
pedindo o terminal; ajuda sem destino abre a home, nunca erro.
"""

from __future__ import annotations

import json
import os
import platform
import sys
import urllib.request

from ultra_core import __version__, _partida
from ultra_core.configuracao import backup_sem_segredos
from ultra_core.demora import configurar_demora, vigiar
from ultra_core.fila import TOKEN as TOKEN_FILA
from ultra_core.fila import FilaCompartilhada, FilaOcupada, Item, rotulo_com_nome, ultimo_erro
from ultra_core.lixeira import ResultadoLimpezaLixeira, limpar_lixeira_automatica
from ultra_core.orquestrador import programas
from ultra_core.orquestrador.config import CHAVES, Config, gravar, ler_config, perfis_disponiveis
from ultra_core.orquestrador.consumo import baixar_fila
from ultra_core.orquestrador.exceptions import ErroUltra, ErroUso, ProgramaAusente
from ultra_core.orquestrador.home import apresentacao, home_texto
from ultra_core.orquestrador.referencia import DEEZER, PROGRAMAS, Referencia, agrupar, rotear
from ultra_core.orquestrador.retry import retry_fila
from ultra_core.plataforma import (
    estado_terminal,
    exemplos_hooks,
    juntar_comando,
    pasta_cache_nativa,
    pasta_downloads_padrao,
    preparar_terminal,
)
from ultra_core.ui.terminal import format_bytes

_ALIASES_PROGRAMA = {
    "qobuz": "qobuz",
    "qdl": "qobuz",
    "tidal": "tidal",
    "tdl": "tidal",
    "deezer": "deezer",
    "dzdl": "deezer",
}

# Modos compartilhados dos programas: com URL roteia sozinho; sem
# URL pede --em (ou programa_padrao), nunca chuta. O retry NÃO está
# aqui: `udl retry` é o modo da fila compartilhada (baixa de novo só
# o que faltou/falhou, desenho aprovado); o modo antigo do programa
# continua acessível pelo repasse direto (`udl qobuz retry`).
_COMPARTILHADOS = {
    "sync-playlist",
    "import-playlist",
    "export-playlist",
    "artists",
    "watch",
    "tags",
    "lyrics",
    "duplicates",
    "cleanup",
    "organize",
    "library",
    "stats",
    "scan",
    "inspect",
    "sync-db",
    "sync-favorites",
    "login",
    "logout",
    "auth",
    "atalho",
    "lucky",
}

# Compartilhados que baixam: neles o Atalho vale (banner da partida
# + canal de progresso do pai, igual ao dl). Os demais (tags,
# lyrics, organize, login...) são terminal: --atalho/--atalho-json
# neles é recusa limpa antes de delegar -- sem pergunta pendurada
# no Long Command, sem canal aberto sem banner e sem progress
# falso de um modo que não baixa. O modo `atalho` do dono é a
# exceção: ele já é a superfície do Atalho dele, repasse fiel sem
# canal do pai (quem responde em texto puro é o dono).
_COMPARTILHADOS_BAIXA = {
    "sync-playlist",
    "import-playlist",
    "sync-favorites",
    "lucky",
}

_COMANDOS = (
    "dl",
    "download",
    "baixar",
    "search",
    "buscar",
    "comparar",
    "compare",
    "rotear",
    "qobuz",
    "qdl",
    "tidal",
    "tdl",
    "deezer",
    "dzdl",
    "doctor",
    "config",
    "perfil",
    "perfis",
    "fila",
    "queue",
    "adicionar",
    "add",
    "retry",
    "completion",
    "hooks",
    "update",
    "home",
    "ajuda",
    "help",
    "version",
    *sorted(_COMPARTILHADOS),
)

# Flags do orquestrador p/ completion (as do dono vão repassadas).
_FLAGS_COMPLETION = (
    "--em",
    "--simular",
    "--perfil",
    "--atalho",
    "--atalho-json",
    "--help",
    "-h",
    "--version",
    "-V",
)


def _extrair_orquestrador(
    args: list[str], *, preservar_separador: bool = False
) -> tuple[str, bool, list[str]]:
    """Tira ``--em``/``--simular`` (antes de ``--``) e devolve o resto.

    ``--em`` sem valor (fim da linha ou outra flag) é erro de uso
    nomeado, nunca flag solta repassada ao dono nem destino
    chutado. ``preservar_separador`` (modos compartilhados) mantém
    o ``--`` no resto: depois dele tudo é posicional do dono
    (pasta começando com ``-`` inclusive), e o ``--perfil``
    repassado entra antes dele, nunca como posicional.
    """
    em, simular, resto = "", False, []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            if preservar_separador:
                resto.append(arg)
            resto.extend(args[i + 1 :])
            break
        if arg == "--simular":
            simular = True
        elif arg == "--em":
            if i + 1 >= len(args) or args[i + 1] == "--":
                raise ErroUso("--em pede qobuz, tidal, deezer ou ambos (ex.: --em tidal)")
            em = args[i + 1]
            i += 1
        elif arg.startswith("--em="):
            em = arg.split("=", 1)[1]
            if not em.strip():
                raise ErroUso("--em pede qobuz, tidal, deezer ou ambos (ex.: --em tidal)")
        else:
            resto.append(arg)
        i += 1
    if em and em.lower() not in (*PROGRAMAS, "ambos"):
        raise ErroUso(f"--em inválido: {em!r} (use qobuz, tidal, deezer ou ambos)")
    return em.lower(), simular, resto


def _expandir_listas(args: list[str]) -> list[str]:
    saida: list[str] = []
    for arg in args:
        if arg == TOKEN_FILA:
            saida.append(arg)  # @fila é a fila compartilhada, não arquivo
        elif arg.startswith("@") and len(arg) > 1:
            caminho = os.path.expanduser(arg[1:])
            try:
                with open(caminho, encoding="utf-8") as arquivo:
                    linhas = arquivo.read().splitlines()
            except OSError as erro:
                raise ErroUso(f"não consegui ler a lista {caminho!r}: {erro}") from erro
            saida.extend(
                linha.strip() for linha in linhas if linha.strip() and not linha.strip().startswith("#")
            )
        else:
            saida.append(arg)
    return saida


def _separar_refs_flags(args: list[str]) -> tuple[list[str], list[str]]:
    """Referências são os posicionais antes da primeira flag do irmão.

    Depois da primeira flag, tudo é repasse (flag pode ter valor que
    parece URL/ID e não pode virar referência).
    """
    refs: list[str] = []
    for i, arg in enumerate(args):
        if arg.startswith("-") and arg != "-":
            return refs, args[i:]
        refs.append(arg)
    return refs, []


def _rodar(config: Config, programa: str, args: list[str], *, simular: bool = False) -> int:
    resolucao = programas.resolver_detalhado(programa, config)
    if resolucao is None and not simular:
        resolucao = programas.exigir_detalhado(programa, config)  # levanta com o aviso
    ambiente: dict[str, str] = {}
    if resolucao is None:
        # Simular não executa nada: avisa a ausência com o caminho
        # deste dispositivo e mostra o que rodaria.
        print(f"[!] {programas.diagnostico_ausente(programa, config)}", file=sys.stderr)
        comandos = programas.info(programa)["comandos"]
        assert isinstance(comandos, tuple)
        comando = [str(comandos[0])]
    else:
        comando = resolucao.comando
        ambiente = resolucao.ambiente()
    # Flags salvas são opções do dono: entram ANTES do `--`, nunca
    # como posicionais depois dele (pasta começando com `-`).
    if "--" in args:
        corte = args.index("--")
        completo = [*comando, *args[:corte], *config.flags(programa), *args[corte:]]
    else:
        completo = [*comando, *args, *config.flags(programa)]
    if not simular and "--atalho" in completo and _partida.repasse_baixa(args, programa):
        # Repasse direto que baixa no Atalho (`udl deezer dl
        # --atalho LINK`): o banner é do pai (primeira thread); o
        # dono escreve as telas no arquivo de progresso e o pai
        # reemite/fecha. Modo que não baixa (`udl tidal tags pasta
        # --atalho`) não abre canal: a partida não abriu banner
        # p/ ele, e canal sem banner só engoliria as telas do dono
        # e suprimiria o --done dele -- repasse fiel, o dono
        # recusa/responde em texto puro como no direto dele.
        # Dry-run antes do `--` é simulação: sem canal/telas, só o
        # resumo do dono (depois do `--` é termo/posicional dele).
        _partida.fase("delegando")
        antes = completo[: completo.index("--")] if "--" in completo else completo
        ativo = not any(_eh_dry_run(token) for token in antes)
        with programas.arquivo_progresso(programa, ativo=ativo) as progresso:
            codigo = programas.executar(completo, programa, base=comando, ambiente={**ambiente, **progresso})
        _partida.fechar()
        return codigo
    if simular:
        # Rota clone: o PYTHONPATH faz parte do que rodaria.
        prefixo = f"PYTHONPATH={ambiente['PYTHONPATH']} " if ambiente else ""
        print(prefixo + juntar_comando(completo))
        return 0
    return programas.executar(completo, programa, base=comando, ambiente=ambiente)


def _cancelado(resultado: int) -> bool:
    """Cancelamento do lote: 130/143 só param tudo quando o sinal
    chegou no próprio udl; filho morto sozinho por SIGINT/SIGTERM
    entrega o mesmo código, mas é falha dele (lote continua, fila
    repete e registra)."""
    return resultado in (130, 143) and programas.cancelado_por_sinal()


def _config_lixeira(config: Config) -> tuple[bool, int, int]:
    """(ligada, retenção dias, teto MB) do config, com padrão seguro.

    Valor inválido gravado à mão não derruba download nem doctor:
    cai no padrão da tabela comum (true/7/1024).
    """
    ligada = config["trash_auto_clean"].strip().lower() not in ("false", "0", "no", "off", "não", "nao")

    def numero(chave: str, padrao: int, teto: int) -> int:
        # Fora da faixa também é inválido: retenção negativa virar 0
        # apagaria sem prazo de recuperação (devin PR #89).
        try:
            valor = int(config[chave].strip())
        except ValueError:
            return padrao
        return valor if 0 <= valor <= teto else padrao

    return ligada, numero("trash_retention_days", 7, 365), numero("trash_max_size_mb", 1024, 1048576)


def _varrer_lixeira(
    config: Config,
    *,
    humano: bool = True,
    anunciar: bool | None = None,
    forcar: bool = False,
    dry_run: bool = False,
) -> ResultadoLimpezaLixeira:
    """Limpeza automática da lixeira do iOS antes de delegar/no doctor.

    Fora do iOS é no-op silencioso. Linha humana só quando liberou
    algo e a superfície é terminal humano (nunca Atalho/JSON/quiet);
    volume grande avisa antes de apagar, para não atrasar em
    silêncio. Falha da varredura nunca derruba o comando.
    """
    ligada, retencao, teto_mb = _config_lixeira(config)
    ap = apresentacao(config)

    def aviso(itens: int, bytes_total: int) -> None:
        print(
            ap.juntar(
                ap.pares([("Lixeira", f"limpando {format_bytes(bytes_total)} em {itens} item(ns)...")])
            ),
            flush=True,
        )

    try:
        resultado = limpar_lixeira_automatica(
            habilitado=ligada,
            retention_days=retencao,
            max_size_mb=teto_mb,
            forcar=forcar,
            dry_run=dry_run,
            aviso=aviso if humano else None,
        )
    except Exception as erro:  # varredura nunca derruba o comando
        return ResultadoLimpezaLixeira(motivo=f"falha na varredura: {erro}", simulado=dry_run)
    if (humano if anunciar is None else anunciar) and not dry_run and resultado.bytes_liberados > 0:
        print(
            ap.juntar(
                ap.pares(
                    [
                        (
                            "Lixeira",
                            f"liberou {format_bytes(resultado.bytes_liberados)} "
                            f"({resultado.itens_removidos} item(ns)); restam "
                            f"{format_bytes(resultado.bytes_restantes)} em "
                            f"{resultado.itens_restantes} item(ns)",
                        )
                    ]
                )
            )
        )
        print()
    return resultado


def _eh_dry_run(token: str) -> bool:
    """--dry-run exato ou abreviação única dele (qobuz/tidal)."""
    nome = token.split("=", 1)[0]
    return nome == "--dry-run" or ("--dry-run".startswith(nome) and nome.startswith("--dr"))


def _humano(flags: list[str]) -> bool:
    """Superfície de terminal humano (sem Atalho/JSON/quiet)."""
    return not any(flag in ("--atalho", "--atalho-json", "--json", "--quiet", "-q") for flag in flags)


def _pediu_ajuda_flags(flags: list[str]) -> bool:
    """``-h``/``--help`` no repasse: pedir ajuda nunca apaga nada."""
    antes = flags[: flags.index("--")] if "--" in flags else flags
    return any(flag in ("--help", "-h") for flag in antes)


def _dry_run_efetivo(config: Config, flags: list[str], programas_alvo: tuple[str, ...] | None = None) -> bool:
    """Simulação efetiva: flag digitada ou ``--dry-run`` do perfil.

    ``flags_<programa>`` do config entra no repasse ao dono; se o
    comando delegado vai simular, a varredura da lixeira também
    simula -- nunca apaga de verdade numa operação de simulação.
    Sem alvo conhecido (fila/retry), qualquer perfil com
    ``--dry-run`` segura a exclusão (conservador).
    """
    if any(_eh_dry_run(flag) for flag in flags):
        return True
    alvos = PROGRAMAS if programas_alvo is None else programas_alvo
    return any(any(_eh_dry_run(flag) for flag in config.flags(programa)) for programa in alvos)


def _baixar(config: Config, args: list[str]) -> int:
    # --help depois de `--` é repasse ao dono, não ajuda do udl.
    antes_dois_tracos = args[: args.index("--")] if "--" in args else args
    pedido_ajuda = any(arg in ("--help", "-h") for arg in antes_dois_tracos)
    em, simular, resto = _extrair_orquestrador(args)
    if em == "ambos":
        raise ErroUso("--em ambos não vale para baixar: cada URL vai para o seu programa")
    expandido = _expandir_listas(resto)
    # @fila/--atalho/--atalho-json são do consumidor em qualquer
    # posição: --atalho antes, entre ou depois dos links (inclusive
    # misto Qobuz+Tidal+Deezer) é o mesmo download direto do Atalho, com um
    # resumo total único -- nunca refs vazias nem um resumo por
    # programa. Sem @fila e sem --atalho, nada muda no terminal.
    tem_fila = TOKEN_FILA in expandido
    atalho = "--atalho" in expandido
    atalho_json = "--atalho-json" in expandido
    if (tem_fila or atalho or atalho_json) and any(arg in ("--help", "-h") for arg in expandido):
        # Pedido de ajuda nunca consome a fila nem registra falha do
        # direto (delegar --help sairia com código 0 sem baixar).
        return _mostrar_home(config)
    if tem_fila or atalho or atalho_json:
        expandido = [a for a in expandido if a not in ("--atalho", "--atalho-json", TOKEN_FILA)]
    refs_brutas, flags = _separar_refs_flags(expandido)
    if not refs_brutas and not tem_fila:
        if pedido_ajuda:
            # `udl dl --help` sem link é pedido de ajuda, não erro.
            return _mostrar_home(config)
        raise ErroUso("informe ao menos uma URL do Qobuz, Tidal ou Deezer (ex.: udl dl <url>)")
    if tem_fila or atalho or atalho_json:
        # Consumidor: com @fila, links diretos primeiro e depois a
        # fila inteira na ordem global; sem @fila (direto do Atalho),
        # só os links dados, na ordem digitada, pendentes intocados,
        # sucesso sem enfileirar e falha registrada .falhou p/ retry.
        # Roteia tudo antes de baixar: link inválido no lote não
        # baixa os válidos nem mexe na fila.
        iniciais = []
        for ref in refs_brutas:
            referencia = rotear(ref, em=em, isrc_padrao=config["isrc_padrao"], id_padrao=config["id_padrao"])
            iniciais.append(
                Item(
                    nome="",
                    caminho="",
                    link=referencia.valor,
                    programa=referencia.programa,
                    perfil=config.perfil,
                )
            )
        if not simular:
            _varrer_lixeira(
                config,
                humano=_humano(flags) and not atalho and not atalho_json,
                # Direto do Atalho: só os donos dos links contam p/ o
                # dry-run do perfil; com @fila, qualquer dono pode vir.
                dry_run=_dry_run_efetivo(
                    config,
                    flags,
                    None if tem_fila else tuple(dict.fromkeys(item.programa for item in iniciais)),
                ),
            )
        try:
            return baixar_fila(
                config,
                iniciais=iniciais,
                somente_iniciais=not tem_fila,
                atalho=atalho,
                atalho_json=atalho_json,
                simular=simular,
                flags_extras=flags,
            )
        except FilaOcupada as erro:
            print(str(erro))
            if not tem_fila:
                # Direto não entra na fila sozinho: sem esta frase, o
                # Atalho pareceria ter aceito o link.
                print("O link direto não foi baixado nem entrou na fila; rode de novo quando terminar.")
            return 0
    referencias = [
        rotear(
            ref,
            em=em,
            isrc_padrao=config["isrc_padrao"],
            id_padrao=config["id_padrao"],
        )
        for ref in refs_brutas
    ]
    if not simular and not _pediu_ajuda_flags(flags):
        donos = tuple(dict.fromkeys(ref.programa for ref in referencias))
        _varrer_lixeira(config, humano=_humano(flags), dry_run=_dry_run_efetivo(config, flags, donos))
    codigo = 0
    for programa, valores in agrupar(referencias):
        try:
            resultado = _rodar(config, programa, ["dl", *valores, *flags], simular=simular)
        except ProgramaAusente as erro:
            print(f"[!] {erro}", file=sys.stderr)
            resultado = 1
        if _cancelado(resultado):
            return resultado
        if resultado and not codigo:
            codigo = resultado
    return codigo


def _retry(config: Config, args: list[str], *, fila: FilaCompartilhada | None = None) -> int:
    """``udl retry [N] [--atalho] [--simular]``: só o que faltou/falhou.

    Sem ``N``, tenta todos os falhos na ordem original; com ``N``, só
    o N-ésimo falho. ``--atalho`` é o Long Command (texto puro no
    resultado); ``--atalho-json`` é o canal interno do programa pai.
    """
    em, simular, resto = _extrair_orquestrador(args)
    if em:
        raise ErroUso(
            "`udl retry` é da fila compartilhada (sem --em): baixa de novo só o que "
            "faltou/falhou; o modo do programa é `udl qobuz retry`, `udl tidal retry` ou `udl deezer retry`"
        )
    atalho = "--atalho" in resto
    atalho_json = "--atalho-json" in resto
    sobra = [arg for arg in resto if arg not in ("--atalho", "--atalho-json")]
    somente: int | None = None
    if len(sobra) == 1 and sobra[0].isdigit():
        somente = int(sobra[0])
    elif sobra:
        raise ErroUso("uso: udl retry [N] [--atalho] [--simular] (N = só o N-ésimo falho)")
    if not simular:
        _varrer_lixeira(config, humano=not atalho and not atalho_json, dry_run=_dry_run_efetivo(config, []))
    try:
        return retry_fila(
            config,
            fila=fila,
            somente=somente,
            atalho=atalho,
            atalho_json=atalho_json,
            simular=simular,
        )
    except FilaOcupada as erro:
        print(str(erro))
        return 0
    except ValueError as erro:
        raise ErroUso(str(erro)) from None


def _perguntar_plataforma_busca(config: Config, termo: str) -> list[str]:
    """Painel de escolha quando ``search`` vem sem ``--em``."""
    ap = apresentacao(config)
    print(
        ap.juntar(
            ap.painel(
                "Buscar onde?",
                pares=[("Termo", termo)],
                linhas=[
                    "1: Qobuz",
                    "2: Tidal",
                    "3: Deezer",
                    "4: Todos",
                ],
            )
        )
    )
    print()  # um branco depois do painel, prompt não agarrado na borda
    while True:
        try:
            escolha = input("- ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            raise ErroUso(
                "busca cancelada: escolha com --em qobuz, --em tidal, --em deezer ou --em ambos"
            ) from None
        if escolha in ("1", "qobuz", "qdl"):
            return ["qobuz"]
        if escolha in ("2", "tidal", "tdl"):
            return ["tidal"]
        if escolha in ("3", "deezer", "dzdl"):
            return ["deezer"]
        if escolha in ("4", "ambos", "os dois", "todos"):
            return list(PROGRAMAS)
        print("[!] escolha 1 (Qobuz), 2 (Tidal), 3 (Deezer) ou 4 (Todos)", file=sys.stderr)


def _args_busca(programa: str, resto: list[str]) -> tuple[str, list[str]]:
    """Termo e flags no formato que cada programa aceita.

    O tidal aceita ``search [flags] TERMO...``; o qobuz abre a busca
    interativa e **não** aceita termo posicional (só ``-l/-sd/-sq`` e
    ``--filter-label``) -- repassar o termo virava
    ``Argumentos não reconhecidos``. Flags de um que o outro não
    conhece ficam de fora do repasse dele.
    """
    termo: list[str] = []
    flags: list[str] = []
    i = 0
    while i < len(resto):
        arg = resto[i]
        if arg in ("-t", "--type", "--tipo", "-l", "--limit", "--filter-label") and i + 1 < len(resto):
            flags.extend([arg, resto[i + 1]])
            i += 2
            continue
        if arg.startswith("-") and arg != "-":
            flags.append(arg)
        else:
            termo.append(arg)
        i += 1
    if programa == "qobuz":
        aceitas: list[str] = []
        i = 0
        while i < len(flags):
            if flags[i] in ("-l", "--limit", "--filter-label") and i + 1 < len(flags):
                aceitas.extend(flags[i : i + 2])
                i += 2
            elif flags[i] in (
                "-sd",
                "--sort-date",
                "-sq",
                "--skip-quality",
                "-h",
                "--help",
            ) or flags[i].startswith(("--limit=", "--filter-label=")):
                aceitas.append(flags[i])
                i += 1
            else:
                i += 1
        return " ".join(termo), ["search", *aceitas]
    # --filter-label/-sd/-sq são só do qobuz: fora do repasse aos
    # outros. O Deezer chama o tipo de --tipo (não --type) e o limite
    # de -n/--limite/--limit (não -l): traduz, senão o argparse dele
    # rejeita a busca que o udl montou.
    limpas: list[str] = []
    i = 0
    while i < len(flags):
        flag = flags[i]
        if flag == "--filter-label":
            i += 2
            continue
        if flag.startswith("--filter-label=") or flag in ("-sd", "--sort-date", "-sq", "--skip-quality"):
            i += 1
            continue
        if programa == "deezer" and flag == "--type" and i + 1 < len(flags):
            limpas.extend(["--tipo", flags[i + 1]])
            i += 2
            continue
        if programa == "deezer" and flag.startswith("--type="):
            limpas.append("--tipo=" + flag.split("=", 1)[1])
            i += 1
            continue
        # --tipo é alias público do udl: Deezer mantém, Tidal recebe
        # --type; o valor nunca entra no termo nem vaza sem tradução.
        if programa != "deezer" and flag == "--tipo" and i + 1 < len(flags):
            limpas.extend(["--type", flags[i + 1]])
            i += 2
            continue
        if programa != "deezer" and flag.startswith("--tipo="):
            limpas.append("--type=" + flag.split("=", 1)[1])
            i += 1
            continue
        if programa == "deezer" and flag == "-l" and i + 1 < len(flags):
            limpas.extend(["--limit", flags[i + 1]])
            i += 2
            continue
        limpas.append(flag)
        i += 1
    return " ".join(termo), ["search", *limpas, *termo]


def _buscar(config: Config, args: list[str], *, comparar: bool) -> int:
    em, simular, resto = _extrair_orquestrador(args)
    termo, _ = _args_busca("tidal", resto)
    ajuda = any(arg in ("-h", "--help") for arg in resto)
    if not termo and not ajuda:
        raise ErroUso("informe o termo da busca (ex.: udl search artista álbum)")
    if em == "ambos":
        alvos = list(PROGRAMAS)
    elif em:
        alvos = [em]
    elif ajuda:
        # Ajuda sem --em: só quem está instalado (ausente não vira
        # erro se o outro imprimiu a ajuda); nenhum instalado cai no
        # diagnóstico de ausência do laço.
        alvos = [prog for prog in PROGRAMAS if programas.resolver(prog, config)] or list(PROGRAMAS)
    elif comparar or simular or not sys.stdin.isatty():
        alvos = list(PROGRAMAS)
    else:
        alvos = _perguntar_plataforma_busca(config, termo)
    ap = apresentacao(config)
    codigo = 0
    for programa in alvos:
        nome = str(programas.info(programa)["nome"])
        titulo = f"Comparando no {nome}" if comparar else f"Buscando no {nome}"
        pares = [("Termo", termo)]
        if programa == "qobuz":
            pares.append(("Como", "busca interativa: digite o termo na tela do Qobuz"))
        print(ap.juntar(ap.painel(titulo, pares=pares)))
        _, args_programa = _args_busca(programa, resto)
        try:
            resultado = _rodar(config, programa, args_programa, simular=simular)
        except ProgramaAusente as erro:
            print(f"[!] {erro}", file=sys.stderr)
            resultado = 1
        if _cancelado(resultado):
            return resultado
        if resultado and not codigo:
            codigo = resultado
    return codigo


def _compartilhado(config: Config, comando: str, args: list[str]) -> int:
    em, simular, resto = _extrair_orquestrador(args, preservar_separador=True)
    # Antes do `--` é flag; depois é posicional do dono (pasta/link).
    # Opção só se detecta antes; posicional (URL/pasta) vale dos dois
    # lados p/ destino e validação de tags.
    antes = resto[: resto.index("--")] if "--" in resto else resto
    depois = resto[resto.index("--") + 1 :] if "--" in resto else []
    posicionais = [arg for arg in antes if not arg.startswith("-")] + depois
    ajuda = _pediu_ajuda_flags(resto)

    def args_do_dono(programa: str) -> list[str]:
        explicito = any(arg == "--perfil" or arg.startswith("--perfil=") for arg in antes) or any(
            arg == "--perfil" or arg.startswith("--perfil=") for arg in config.flags(programa)
        )
        if config.perfil and not explicito:
            # O --perfil global já escolheu executável/flags do
            # perfil; repassa ao dono em todo modo compartilhado
            # (tags inclusive, não só login) p/ a sessão/config
            # ser a do perfil, não a padrão dele. Perfil explícito
            # digitado ou nas flags do config vence, sem duplicar.
            # No dzdl ele é global: antes do subcomando; nos outros
            # entra antes do `--`, nunca como posicional.
            if programa == DEEZER:
                return ["--perfil", config.perfil, comando, *resto]
            if "--" in resto:
                corte = resto.index("--")
                return [comando, *resto[:corte], "--perfil", config.perfil, *resto[corte:]]
            return [comando, *resto, "--perfil", config.perfil]
        return [comando, *resto]

    # Atalho em modo que não baixa: recusa limpa ANTES de delegar
    # (e antes do destino: a mensagem já diz o caminho certo).
    # Sem isto o canal de progresso abria sem banner da partida,
    # as telas do dono se perdiam e a pergunta do modo (tags/
    # capas/ambos) pendurava no Long Command sem ninguém p/
    # responder. Ajuda vence: pedir ajuda nunca é recusa.
    if (
        not ajuda
        and not simular  # simulação é prévia no terminal, não execução
        and comando not in _COMPARTILHADOS_BAIXA
        and comando != "atalho"
        and any(arg in ("--atalho", "--atalho-json") for arg in antes)
    ):
        raise ErroUso(
            f"`udl {comando}` não roda no Atalho: é modo de terminal "
            f"(pode perguntar e não emite progresso de download); "
            f"rode no terminal, ex.: udl {comando} --em tidal "
            "(--atalho vale p/ dl, fila baixar e retry)"
        )

    # Destino resolvido ANTES de qualquer efeito: cleanup sem
    # destino é erro de uso e não pode apagar a lixeira no caminho.
    if em == "ambos":
        alvos: tuple[str, ...] = PROGRAMAS
    elif em:
        alvos = (em,)
    else:
        alvos = ()
        # URL entre os posicionais decide sozinha (inclusive após `--`).
        for arg in posicionais:
            try:
                referencia = rotear(arg)
            except ErroUso:
                continue
            if referencia.tipo == "url":
                alvos = (referencia.programa,)
                break
        if not alvos:
            padrao = config["programa_padrao"].strip().lower()
            if padrao in PROGRAMAS:
                alvos = (padrao,)
            elif padrao and not ajuda:
                raise ErroUso(
                    f"programa_padrao inválido no config: {padrao!r} "
                    "(use qobuz, tidal ou deezer; ou escolha com --em)"
                )
    if not alvos:
        if ajuda:
            # `udl tags --help` sem destino é pedido de ajuda, não
            # erro de uso: abre a home (que lista o modo), igual
            # `udl dl --help` e os comandos próprios. Com destino,
            # a ajuda é do dono e vai fiel abaixo.
            return _mostrar_home(config)
        raise ErroUso(
            f"`udl {comando}` existe nos programas ultra: escolha com "
            f"--em qobuz, --em tidal, --em deezer ou --em ambos "
            "(ou grave programa_padrao no config)"
        )
    if comando == "tags" and not ajuda:
        # Tags corrige pasta já baixada: URL não é pasta, e
        # repassá-la como posicional só virava erro confuso do
        # dono (ou destino chutado pela URL). Recusa nomeada.
        for arg in posicionais:
            try:
                referencia = rotear(arg)
            except ErroUso:
                continue
            if referencia.tipo == "url":
                raise ErroUso(
                    "`udl tags` corrige pasta já baixada, não link: "
                    "passe a pasta local e o programa, ex.: "
                    "udl tags <pasta> --em tidal"
                )
    if (
        not ajuda
        and not simular
        and comando not in _COMPARTILHADOS_BAIXA
        and comando != "atalho"
        and any(arg in ("--atalho", "--atalho-json") for programa in alvos for arg in config.flags(programa))
    ):
        # --atalho salvo nas flags do dono contornaria a recusa acima:
        # a chamada efetiva é a mesma, a recusa também.
        raise ErroUso(
            f"`udl {comando}` não roda no Atalho: é modo de terminal "
            f"(pode perguntar e não emite progresso de download); "
            f"rode no terminal, ex.: udl {comando} --em tidal "
            "(--atalho vale p/ dl, fila baixar e retry; "
            "remova --atalho das flags salvas do programa)"
        )
    if comando == "cleanup" and not simular and not _pediu_ajuda_flags(resto):
        # cleanup é força explícita da lixeira (ignora o throttle de
        # 24h); --dry-run digitado ou do perfil nunca apaga.
        _varrer_lixeira(
            config,
            humano=_humano(resto),
            forcar=True,
            dry_run=_dry_run_efetivo(config, resto, alvos),
        )
    codigo = 0
    for programa in alvos:
        try:
            resultado = _rodar(config, programa, args_do_dono(programa), simular=simular)
        except ProgramaAusente as erro:
            print(f"[!] {erro}", file=sys.stderr)
            resultado = 1
        if _cancelado(resultado):
            return resultado
        if resultado and not codigo:
            codigo = resultado
    return codigo


def _dados_doctor(
    config: Config, *, forcar_lixeira: bool = False, dry_run: bool = False, humano: bool = True
) -> tuple[dict[str, object], int, list[str]]:
    """Diagnóstico estruturado do doctor (humano e --json, mesma fonte).

    O doctor também varre a lixeira do iOS (automática, com
    throttle; ``--fix`` força; ``--dry-run`` só simula) e o objeto
    ``trash`` carrega o resultado para humano e JSON.
    """
    dispositivo = programas.detectar_dispositivo()
    programas_dados: dict[str, dict[str, object]] = {}
    ausentes: list[str] = []
    faltando = 0
    for programa in PROGRAMAS:
        nome = str(programas.info(programa)["nome"])
        resolucao = programas.resolver_detalhado(programa, config)
        if resolucao is None:
            estado = (
                "executavel_configurado_nao_encontrado"
                if programas.configurado(programa, config)
                else "nao_instalado"
            )
            programas_dados[programa] = {
                "nome": nome,
                "estado": estado,
                "origem": None,
                "clone": None,
                "comando": None,
                "versao": None,
                "falha_importacao": None,
            }
            ausentes.append(programa)
            faltando += 1
        else:
            comando = resolucao.comando
            ambiente = resolucao.ambiente()
            detalhe = programas.falha_importacao(programa, comando, ambiente)
            if detalhe:
                faltando += 1
            programas_dados[programa] = {
                "nome": nome,
                "estado": "quebrado" if detalhe else "instalado",
                # De onde veio: configurado/path/modulo/clone (o
                # clone do Deezer é reconhecido, não "instalado").
                "origem": resolucao.origem,
                "clone": resolucao.clone or None,
                "comando": comando,
                "versao": None if detalhe else (programas.versao(comando, ambiente) or None),
                "falha_importacao": detalhe or None,
            }
    try:
        fila_doctor = FilaCompartilhada()
        todos_fila = fila_doctor.todos()
        dados_fila: dict[str, object] = {
            "itens": len(todos_fila),
            "pendentes": sum(1 for item in todos_fila if item.estado == "pendente"),
            "falhos": sum(1 for item in todos_fila if item.estado == "falhou"),
            "ativo": fila_doctor.esta_ativo(),
            "pasta": fila_doctor.dir,
        }
    except Exception:  # fila ilegível não derruba o doctor
        dados_fila = {"itens": -1}
    ligada, retencao, teto_mb = _config_lixeira(config)
    lixeira = _varrer_lixeira(config, humano=humano, anunciar=False, forcar=forcar_lixeira, dry_run=dry_run)
    dados: dict[str, object] = {
        "orquestrador": {"nome": "udl", "ultra_core": __version__},
        "trash": {
            **lixeira.como_dict(),
            "automatica": ligada,
            "retention_days": retencao,
            "max_size_mb": teto_mb,
        },
        "dispositivo": dispositivo,
        "dispositivo_rotulo": programas.rotulo_dispositivo(dispositivo),
        "sistema": {
            "plataforma": sys.platform,
            "python": platform.python_version(),
            "executavel_python": sys.executable,
            "arquitetura": platform.machine(),
        },
        "config": {
            "caminho": config.caminho,
            "existe": os.path.isfile(config.caminho),
            "perfil": config.perfil or None,
            "notificar": config.notificar,
        },
        "pastas": {
            "cache": pasta_cache_nativa("ultra-dl", dispositivo=dispositivo),
            "downloads_padrao": pasta_downloads_padrao(dispositivo=dispositivo),
        },
        "terminal": estado_terminal(),
        "fila": dados_fila,
        "programas": programas_dados,
        "ok": faltando < len(PROGRAMAS),
    }
    return dados, (1 if faltando == len(PROGRAMAS) else 0), ausentes


def _caminho_curto(caminho: str) -> str:
    """Caminho com ``~`` quando está na casa (painel conciso).

    Compara caminho real dos dois lados (Windows mistura caixa e
    nome curto 8.3 entre ``USERPROFILE`` e o clone resolvido).
    """
    casa = os.path.realpath(os.path.expanduser("~"))
    real = os.path.realpath(caminho)
    if casa and real.casefold().startswith((casa + os.sep).casefold()):
        return "~/" + real[len(casa) + 1 :].replace(os.sep, "/")
    return caminho


def _rotulo_origem(info_prog: dict[str, object]) -> str:
    """Origem legível da resolução p/ o painel do doctor/home."""
    origem = str(info_prog.get("origem") or "")
    if origem == "clone":
        return f"clone em {_caminho_curto(str(info_prog.get('clone') or ''))}"
    return {
        "configurado": "executável configurado",
        "path": "PATH",
        "modulo": "módulo instalado",
    }.get(origem, origem)


def _ambiente_resolucao(programa: str, config: Config) -> dict[str, str]:
    """Ambiente extra da resolução atual (rota clone: PYTHONPATH)."""
    resolucao = programas.resolver_detalhado(programa, config)
    return resolucao.ambiente() if resolucao else {}


def _rotulo_lixeira(trash: dict[str, object]) -> str:
    """Valor do item Lixeira do doctor (tamanho, itens, regra, liberou)."""
    ligada = bool(trash.get("automatica"))
    retencao = trash.get("retention_days")
    teto_mb = trash.get("max_size_mb")
    regra = f"automática {'ligada' if ligada else 'desligada'}, retenção {retencao} dia(s), " + (
        f"teto {teto_mb} MB" if teto_mb else "sem teto"
    )
    if trash.get("motivo") == "fora do iOS/a-Shell":
        return f"não se aplica fora do iOS/a-Shell ({regra})"
    partes = [
        f"{format_bytes(trash.get('bytes_restantes') or 0)} em {trash.get('itens_restantes') or 0} item(ns)",
        regra,
    ]
    bruto = trash.get("bytes_liberados")
    liberados = bruto if isinstance(bruto, int) else 0
    if liberados > 0:
        verbo = "sairiam" if trash.get("simulado") else "liberou"
        partes.append(f"{verbo} {format_bytes(liberados)} ({trash.get('itens_removidos')} item(ns))")
    erros = trash.get("erros")
    if isinstance(erros, list) and erros:
        partes.append(f"{len(erros)} erro(s) na varredura")
    return "; ".join(partes)


def _doctor(config: Config, args: list[str]) -> int:
    permitidas = ("--completo", "--json", "--fix", "--dry-run", "--quiet", "-q")
    desconhecidos = [arg for arg in args if arg not in permitidas]
    if desconhecidos:
        raise ErroUso(
            "uso: udl doctor [--completo] [--json] [--fix] [--dry-run] [--quiet] "
            f"(veio: {' '.join(desconhecidos)})"
        )
    completo = "--completo" in args
    em_json = "--json" in args
    dados, codigo, ausentes = _dados_doctor(
        config,
        forcar_lixeira="--fix" in args,
        dry_run="--dry-run" in args,
        humano=not em_json and "--quiet" not in args and "-q" not in args,
    )
    programas_dados = dados["programas"]
    assert isinstance(programas_dados, dict)
    if em_json:
        if completo:
            for programa, info_prog in programas_dados.items():
                comando = info_prog.get("comando")
                if isinstance(comando, list) and comando:
                    rc, saida, erro = programas.executar_capturado(
                        [*comando, "doctor", *config.flags(programa)],
                        ambiente=_ambiente_resolucao(programa, config),
                    )
                    info_prog["doctor"] = {
                        "codigo": rc,
                        "saida": saida[-4000:],
                        "erro": erro[-2000:],
                    }
                    if rc and not codigo:
                        codigo = rc
                else:
                    info_prog["doctor"] = None
        print(json.dumps(dados, ensure_ascii=False, indent=2))
        return codigo
    ap = apresentacao(config)
    dispositivo = str(dados["dispositivo"])
    sistema = dados["sistema"]
    pastas = dados["pastas"]
    terminal = dados["terminal"]
    assert isinstance(sistema, dict) and isinstance(pastas, dict) and isinstance(terminal, dict)
    pares: list[tuple[str, str]] = [
        ("Orquestrador", f"udl (ultra-core {__version__})"),
        ("Dispositivo", programas.rotulo_dispositivo(dispositivo)),
        ("Python", f"{sistema['python']} ({sistema['arquitetura'] or '?'})"),
        ("Config", config.caminho),
        ("Downloads", str(pastas["downloads_padrao"])),
        ("Cache", str(pastas["cache"])),
        (
            "Terminal",
            f"{terminal['encoding'] or '?'}"
            + (", VT" if terminal["vt"] else ", sem VT")
            + (", NO_COLOR" if terminal["no_color"] else ""),
        ),
    ]
    trash = dados["trash"]
    assert isinstance(trash, dict)
    pares.append(("Lixeira", _rotulo_lixeira(trash)))
    if config.perfil:
        pares.append(("Perfil", config.perfil))
    comandos: dict[str, list[str]] = {}
    for programa in PROGRAMAS:
        info_prog = programas_dados[programa]
        nome = str(info_prog["nome"])
        estado = str(info_prog["estado"])
        if estado == "nao_instalado":
            pares.append((nome, "não instalado neste dispositivo"))
        elif estado == "executavel_configurado_nao_encontrado":
            pares.append((nome, "executável configurado não encontrado"))
        elif estado == "quebrado":
            pares.append(
                (
                    nome,
                    f"{_rotulo_origem(info_prog)}, mas falha ao importar: {info_prog['falha_importacao']}",
                )
            )
            comando = info_prog.get("comando")
            if isinstance(comando, list):
                comandos[programa] = comando
        else:
            comando = info_prog.get("comando")
            if isinstance(comando, list):
                comandos[programa] = comando
            versao = str(info_prog.get("versao") or juntar_comando(comando or []))
            pares.append((nome, f"{versao} ({_rotulo_origem(info_prog)})"))
    print(ap.juntar(ap.painel("DOCTOR — orquestrador ultra", pares=pares)))
    for programa in ausentes:
        print(f"\n[!] {programas.diagnostico_ausente(programa, config, dispositivo)}")
    if completo:
        for programa, comando in comandos.items():
            nome = str(programas.info(programa)["nome"])
            print(ap.juntar(ap.painel(f"Doctor do {nome}")))
            try:
                resultado = programas.executar(
                    [*comando, "doctor", *config.flags(programa)],
                    programa,
                    base=comando,
                    ambiente=_ambiente_resolucao(programa, config),
                )
            except ProgramaAusente as erro:
                print(f"[!] {erro}", file=sys.stderr)
                resultado = 1
            if resultado and not codigo:
                codigo = resultado
    return codigo


def _config(config: Config, args: list[str]) -> int:
    acao = args[0] if args else "show"
    resto = args[1:]
    perfil = config.perfil
    if "--perfil" in resto:
        i = resto.index("--perfil")
        if i + 1 >= len(resto):
            raise ErroUso("--perfil pede um nome")
        perfil = resto[i + 1]
        resto = resto[:i] + resto[i + 2 :]
    ap = apresentacao(config)
    if acao in ("show", "mostrar"):
        alvo = ler_config(perfil) if perfil != config.perfil else config
        pares = [(chave, alvo[chave] or "(vazio)") for chave in CHAVES]
        print(ap.juntar(ap.painel("CONFIG — orquestrador ultra", pares=pares)))
        return 0
    if acao == "path":
        print(config.caminho)
        return 0
    if acao == "get":
        if len(resto) != 1 or resto[0] not in CHAVES:
            raise ErroUso(f"uso: udl config get <chave> (válidas: {', '.join(CHAVES)})")
        alvo = ler_config(perfil) if perfil != config.perfil else config
        print(alvo[resto[0]])
        return 0
    if acao == "set":
        if len(resto) < 2:
            raise ErroUso("uso: udl config set [--perfil NOME] <chave> <valor>")
        caminho = gravar(resto[0], " ".join(resto[1:]), perfil=perfil)
        print(f"{resto[0]} gravado em {caminho}")
        return 0
    if acao == "backup":
        if len(resto) > 1:
            raise ErroUso("uso: udl config backup [destino]")
        try:
            destino = backup_sem_segredos(config.caminho, resto[0] if resto else None)
        except OSError as erro:
            raise ErroUso(f"não consegui gerar o backup: {erro}") from erro
        print(f"Backup sem segredos gravado em {destino}")
        return 0
    if acao in ("perfis", "perfil"):
        nomes = perfis_disponiveis()
        linhas = [f"{nome}: perfil" for nome in nomes] or ["nenhum: crie com config set --perfil"]
        print(ap.juntar(ap.painel("PERFIS — orquestrador ultra", linhas=linhas)))
        return 0
    raise ErroUso(f"ação de config desconhecida: {acao!r} (show, get, set, path, perfis, backup)")


def _fila(config: Config, args: list[str]) -> int:
    """Fila única compartilhada: mesma fila do Qobuz, Tidal e Deezer."""
    acao = args[0] if args else "listar"
    resto = args[1:]
    ap = apresentacao(config)
    fila = FilaCompartilhada()
    if acao in ("adicionar", "add"):
        em, simular, limpos = _extrair_orquestrador(resto)
        refs, flags = _separar_refs_flags(_expandir_listas(limpos))
        if not refs:
            raise ErroUso("uso: udl fila adicionar <url> [url...] [flags]")
        # Valida o roteamento já na entrada: fila não guarda link órfão.
        referencias = [
            rotear(ref, em=em, isrc_padrao=config["isrc_padrao"], id_padrao=config["id_padrao"])
            for ref in refs
        ]
        if simular:
            # Simular não grava nem consulta nome na rede: só mostra
            # o que entraria (cache/slug), fila intacta.
            print(f"Simulação: {len(refs)} item(ns) entrariam na fila (nada foi gravado)")
            normalizadas = [referencia.valor for referencia in referencias]
            for ref, nome in zip(normalizadas, fila.nomes_dos_links(normalizadas, rede=False), strict=True):
                print(rotulo_com_nome(ref, nome))
            return 0
        # Ausência avisa já na entrada, antes de gravar, sem barrar a
        # fila nem os outros programas: o item espera a instalação.
        ausentes = [
            programa
            for programa in dict.fromkeys(ref.programa for ref in referencias)
            if programas.resolver(programa, config) is None
        ]
        for ref, referencia in zip(refs, referencias, strict=True):
            extra = {"em": em} if em else {}
            fila.adicionar(
                ref,
                programa=referencia.programa,
                perfil=config.perfil,
                flags=flags,
                dados_extra=extra,
            )
        for programa in ausentes:
            print(f"[!] {programas.diagnostico_ausente(programa, config)}", file=sys.stderr)
        total = len([item for item in fila.todos_sem_migrar() if item.estado != "andamento"])
        print(f"{len(refs)} item(ns) na fila compartilhada (total {total})")
        # Nome ao adicionar também por esta porta: sem cache/slug,
        # pergunta ao dono (prazo curto) e grava em nomes.json.
        # Link sem esquema entra normalizado: o nome é procurado na
        # referência roteada, não no texto original.
        normalizadas = [referencia.valor for referencia in referencias]
        nomes = fila.nomes_dos_links(normalizadas, reserva=True, perfil=config.perfil)
        for ref, nome in zip(normalizadas, nomes, strict=True):
            print(rotulo_com_nome(ref, nome))
        if ultimo_erro():
            print(f"Sem o nome: {ultimo_erro()}")
        return 0
    if acao in ("listar", "list", "ls"):
        if resto:
            raise ErroUso("uso: udl fila listar (sem argumentos)")
        itens = fila.todos()
        linhas = []
        nomes_itens = fila.nomes_dos_itens(itens, reserva=True, perfil_padrao=config.perfil)
        for i, (item, nome) in enumerate(zip(itens, nomes_itens, strict=True), 1):
            sufixo = ""
            if item.estado == "andamento":
                sufixo += " (baixando agora)"
            elif item.estado == "falhou":
                sufixo += " (falhou"
                if item.erro:
                    sufixo += f": {item.erro}"
                sufixo += ")"
            if item.perfil:
                sufixo += f" (perfil {item.perfil})"
            if item.flags:
                sufixo += f" {' '.join(item.flags)}"
            if item.tentativas:
                sufixo += f" (tentativas: {item.tentativas})"
            # Nome nunca é o link cru: sem nome, o rótulo com o ID.
            rotulo = rotulo_com_nome(item.link, nome, programa=item.programa)
            dono = item.programa or "sem dono (ID/ISRC)"
            linhas.append(f"[{i:02d}] {dono}: {rotulo}{sufixo}")
        print(
            ap.juntar(
                ap.painel(
                    "FILA COMPARTILHADA",
                    linhas=linhas or ["vazia: adicione com udl fila adicionar <url>"],
                )
            )
        )
        if ultimo_erro():
            # Um branco depois do painel, aviso não agarrado na borda.
            print(f"\nSem o nome: {ultimo_erro()}")
        return 0
    if acao == "nome":
        if not resto:
            raise ErroUso("uso: udl fila nome <url> [url...]")
        nomes = fila.nomes_dos_links(resto, reserva=True, perfil=config.perfil)
        for link, nome in zip(resto, nomes, strict=True):
            print(rotulo_com_nome(link, nome))
        if ultimo_erro():
            print(f"Sem o nome: {ultimo_erro()}")
        return 0
    if acao == "repetir":
        if resto:
            raise ErroUso("uso: udl fila repetir (sem argumentos)")
        print(f"{fila.repetir()} link(s) voltaram para a fila.")
        return 0
    if acao == "retry":
        return _retry(config, resto, fila=fila)
    if acao in ("baixar", "rodar", "run"):
        # rodar é o apelido antigo de baixar (mesmo consumidor).
        _em, simular, sobra = _extrair_orquestrador(resto)
        tentativas_max = 1
        espera = 5.0
        atalho = atalho_json = False
        sobra_limpa: list[str] = []
        i = 0
        while i < len(sobra):
            arg = sobra[i]
            if arg in ("--tentativas", "--espera") and i + 1 < len(sobra):
                try:
                    if arg == "--tentativas":
                        tentativas_max = max(1, int(sobra[i + 1]))
                    else:
                        espera = max(0.0, float(sobra[i + 1]))
                except ValueError:
                    raise ErroUso(f"{arg} pede um número (veio {sobra[i + 1]!r})") from None
                i += 2
            elif arg == "--atalho":
                atalho = True
                i += 1
            elif arg == "--atalho-json":
                atalho_json = True
                i += 1
            else:
                sobra_limpa.append(arg)
                i += 1
        if sobra_limpa:
            raise ErroUso(
                "uso: udl fila baixar [--atalho] [--atalho-json] [--simular] "
                "[--tentativas N] [--espera SEGUNDOS]"
            )
        if not simular:
            _varrer_lixeira(
                config, humano=not atalho and not atalho_json, dry_run=_dry_run_efetivo(config, [])
            )
        try:
            return baixar_fila(
                config,
                fila=fila,
                atalho=atalho,
                atalho_json=atalho_json,
                tentativas_max=tentativas_max,
                espera=espera,
                simular=simular,
            )
        except FilaOcupada as erro:
            print(str(erro))
            return 0
    if acao in ("remover", "remove", "rm"):
        if len(resto) != 1 or not resto[0].isdigit():
            raise ErroUso("uso: udl fila remover <número>")
        try:
            removido = fila.remover(int(resto[0]))
        except ValueError as erro:
            raise ErroUso(str(erro)) from None
        rotulo = rotulo_com_nome(
            removido.link, fila.nome_do_item(removido, rede=True, reserva=True), programa=removido.programa
        )
        print(f"Removido da fila: {rotulo}")
        if ultimo_erro():
            print(f"Sem o nome: {ultimo_erro()}")
        return 0
    if acao in ("limpar", "clear"):
        # Argumento inesperado nunca apaga a fila: --help pede ajuda
        # (tratado na entrada) e qualquer outra sobra é erro de uso.
        o_que = resto[0] if resto else "tudo"
        if len(resto) > 1 or o_que not in ("tudo", "pendentes", "falhos"):
            raise ErroUso("uso: udl fila limpar [tudo|pendentes|falhos]")
        total = fila.limpar(pendentes=o_que in ("tudo", "pendentes"), falhos=o_que in ("tudo", "falhos"))
        print(f"Fila limpa ({total} item(ns) removidos).")
        return 0
    raise ErroUso(
        f"ação de fila desconhecida: {acao!r} "
        "(adicionar, listar, nome, repetir, retry, limpar, baixar, remover)"
    )


def _completion(shell: str) -> int:
    comandos = " ".join(_COMANDOS)
    flags = " ".join(_FLAGS_COMPLETION)
    if shell == "bash":
        print(f'complete -W "{comandos} {flags}" udl ultra-dl')
    elif shell == "zsh":
        print(f"#compdef udl ultra-dl\n_arguments '1:comando:({comandos})' '*::arg:_files'")
    elif shell == "fish":
        for comando in _COMANDOS:
            print(f"complete -c udl -n __fish_use_subcommand -a {comando}")
            print(f"complete -c ultra-dl -n __fish_use_subcommand -a {comando}")
    elif shell in ("powershell", "pwsh"):
        lista = ", ".join(f"'{comando}'" for comando in _COMANDOS)
        print(
            "# udl completion powershell -- cole no $PROFILE\n"
            "Register-ArgumentCompleter -Native -CommandName udl, ultra-dl -ScriptBlock {\n"
            "    param($wordToComplete, $commandAst, $cursorPosition)\n"
            f"    @({lista}, {', '.join(repr(flag) for flag in _FLAGS_COMPLETION)}) |\n"
            '        Where-Object { $_ -like "$wordToComplete*" } |\n'
            "        ForEach-Object { [System.Management.Automation.CompletionResult]::new("
            "$_, $_, 'ParameterValue', $_) }\n"
            "}"
        )
    else:
        raise ErroUso(f"shell desconhecido: {shell!r} (bash, zsh, fish ou powershell)")
    return 0


def _hooks(args: list[str]) -> int:
    if args and args != ["exemplos"]:
        raise ErroUso("uso: udl hooks exemplos")
    print(exemplos_hooks())
    return 0


def _versao_pypi(pacote: str) -> str:
    pedido = urllib.request.Request(
        f"https://pypi.org/pypi/{pacote}/json",
        headers={"User-Agent": f"ultra-core-udl/{__version__}"},
    )
    with (
        vigiar("verificando atualização", servico="PyPI", item=pacote, motivo="atualizacao"),
        urllib.request.urlopen(pedido, timeout=10) as resposta,  # URL fixa do PyPI
    ):
        dados = json.load(resposta)
    return str(dados["info"]["version"])


def _update(config: Config, args: list[str]) -> int:
    if args and args != ["--check"]:
        raise ErroUso("uso: udl update --check")
    ap = apresentacao(config)
    pares: list[tuple[str, str]] = []
    for pacote, local in (
        ("ultra-core", __version__),
        ("qobuz-dl-ultra", ""),
        ("tidal-dl-ultra", ""),
    ):
        try:
            remota = _versao_pypi(pacote)
        except Exception:  # rede fora: degrada, nunca traceback
            remota = "não consegui verificar (sem rede?)"
        pares.append((pacote, f"PyPI {remota}" + (f" · local {local}" if local else "")))
    # O Deezer ainda não está no PyPI: consultar lá só daria 404
    # disfarçado de "sem rede". A origem real é o udl doctor.
    pares.append(("deezer-dl-ultra", "sem PyPI (clone/editável; origem no udl doctor)"))
    print(ap.juntar(ap.painel("UPDATE — pacotes ultra", pares=pares)))
    return 0


def _rotear_mostrar(config: Config, args: list[str]) -> int:
    em, _simular, resto = _extrair_orquestrador(args)
    if len(resto) != 1:
        raise ErroUso("uso: udl rotear <url|qobuz:id|tidal:id|deezer:id|isrc>")
    referencia: Referencia = rotear(
        resto[0],
        em="" if em == "ambos" else em,
        isrc_padrao=config["isrc_padrao"],
        id_padrao=config["id_padrao"],
    )
    ap = apresentacao(config)
    nome = str(programas.info(referencia.programa)["nome"])
    resolucao = programas.resolver_detalhado(referencia.programa, config)
    instalado = resolucao is not None
    pares = [
        ("Referência", referencia.original),
        ("Tipo", referencia.tipo),
        ("Programa", nome),
        ("Repassa", referencia.valor),
        (
            "Estado",
            (
                f"clone em {_caminho_curto(resolucao.clone)}"
                if resolucao is not None and resolucao.origem == "clone"
                else "instalado"
            )
            if instalado
            else (
                "executável configurado não encontrado"
                if programas.configurado(referencia.programa, config)
                else "não instalado neste dispositivo"
            ),
        ),
    ]
    print(ap.juntar(ap.painel("ROTEAMENTO", pares=pares)))
    if not instalado:
        # Fora do painel, para o comando sair numa linha só, copiável.
        print(f"\n[!] {programas.diagnostico_ausente(referencia.programa, config)}")
    return 0


def _parece_referencia(arg: str) -> bool:
    if arg.startswith("@"):
        return True
    try:
        rotear(arg)
    except ErroUso:
        return False
    return True


# Comandos próprios do orquestrador (sem repasse ao irmão): neles,
# -h/--help abre a home em vez de executar a ação -- pedir ajuda
# nunca pode apagar a fila nem rodar o doctor. Nos comandos de
# repasse/compartilhados a flag é do programa e vai fiel.
_PROPRIOS = {
    "rotear",
    "doctor",
    "config",
    "perfil",
    "perfis",
    "fila",
    "queue",
    "adicionar",
    "add",
    "retry",
    "completion",
    "hooks",
    "update",
}


def _pediu_ajuda(comando: str, resto: list[str]) -> bool:
    """``-h``/``--help`` é pedido de ajuda, e não dado, neste comando?

    Valor de ``config set`` (ex.: ``flags_tidal --help``, flag padrão
    do irmão) e flag guardada no ``fila adicionar <url> --help`` são
    dado: só é ajuda onde o comando não espera valor -- ``config
    --help``, ``config set --help``, ``fila limpar --help``.
    """
    antes = resto[: resto.index("--")] if "--" in resto else resto
    if not any(arg in ("--help", "-h") for arg in antes):
        return False
    if comando == "config" and antes[:1] == ["set"]:
        depois = antes[1:]
        if depois[:1] == ["--perfil"]:
            depois = depois[2:]
        return depois[:1] in (["--help"], ["-h"])
    if comando in ("adicionar", "add") or (
        comando in ("fila", "queue") and antes[:1] in (["adicionar"], ["add"])
    ):
        # Opções do orquestrador antes da primeira referência não
        # escondem o pedido: `adicionar --em tidal --help` é ajuda;
        # depois da referência, --help é flag guardada do irmão.
        # Na porta solta (`udl adicionar ...`, uso real do Eduardo via
        # `python3 -m ultra_core adicionar "LINK"`), resto já é o
        # depois do comando; em `fila adicionar`, pula a ação.
        depois = antes if comando in ("adicionar", "add") else antes[1:]
        while depois:
            if depois[0] == "--em":
                depois = depois[2:]
            elif depois[0].startswith("--em=") or depois[0] == "--simular":
                depois = depois[1:]
            else:
                break
        return depois[:1] in (["--help"], ["-h"])
    return True


def _mostrar_home(config: Config) -> int:
    estado = []
    for programa in PROGRAMAS:
        nome = str(programas.info(programa)["nome"])
        resolucao = programas.resolver_detalhado(programa, config)
        if resolucao is not None:
            rotulo = (
                f"clone em {_caminho_curto(resolucao.clone)}" if resolucao.origem == "clone" else "instalado"
            )
        elif programas.configurado(programa, config):
            rotulo = "executável configurado não encontrado (udl doctor)"
        else:
            rotulo = "não instalado (udl doctor mostra como baixar)"
        estado.append((nome, rotulo))
    print(home_texto(config, estado))
    return 0


def main(argv: list[str] | None = None) -> int:
    # UTF-8 + VT (Windows): acento/emoji/OSC 8 sem UnicodeEncodeError.
    preparar_terminal()
    args = list(sys.argv[1:] if argv is None else argv)
    perfil = ""
    try:
        # Dentro do try: erro inicial (ex.: --perfil sem nome) depois
        # da partida também fecha o banner no finally abaixo.
        while args and (args[0] == "--perfil" or args[0].startswith("--perfil=")):
            if args[0] == "--perfil":
                if len(args) < 2:
                    print("[!] --perfil pede um nome", file=sys.stderr)
                    return 2
                perfil, args = args[1], args[2:]
            else:
                perfil, args = args[0].split("=", 1)[1], args[1:]
                if not perfil:
                    print("[!] --perfil pede um nome", file=sys.stderr)
                    return 2
        _partida.fase("lendo a configuração")
        config = ler_config(perfil)
        # Superfície do aviso de demora: Atalho/JSON sem linha de texto
        # (heartbeat é o banner de 32), quiet só aos 60 s, accent do config.
        modo_env = os.environ.get("ULTRA_CORE_DEMORA", "").strip().lower()
        configurar_demora(
            accent=config["accent_color"],
            atalho="--atalho" in args or "--atalho-json" in args,
            # Flag ausente não apaga o modo vindo do ambiente.
            json_modo="--json" in args or modo_env == "json",
            quiet=any(a in ("--quiet", "-q") for a in args) or modo_env == "quiet",
            ativo=modo_env not in {"off", "0", "nao", "não", "false"},
        )
        if not args or args[0] in ("home", "ajuda", "--help", "-h", "help"):
            return _mostrar_home(config)
        if args[0] in ("--version", "-V", "version"):
            print(f"udl (ultra-core {__version__})")
            return 0
        comando, resto = args[0].lower(), args[1:]
        if comando in _PROPRIOS and _pediu_ajuda(comando, resto):
            return _mostrar_home(config)
        if comando in ("dl", "download", "baixar"):
            return _baixar(config, resto)
        if comando in ("search", "buscar"):
            return _buscar(config, resto, comparar=False)
        if comando in ("comparar", "compare"):
            return _buscar(config, resto, comparar=True)
        if comando == "rotear":
            return _rotear_mostrar(config, resto)
        if comando in _ALIASES_PROGRAMA:
            if (
                resto
                and resto[0].lower() in ("dl", "download", "baixar", "retry", "cleanup")
                and not _pediu_ajuda_flags(resto[1:])
            ):
                _varrer_lixeira(
                    config,
                    humano=_humano(resto),
                    forcar=resto[0].lower() == "cleanup",
                    dry_run=_dry_run_efetivo(config, resto, (_ALIASES_PROGRAMA[comando],)),
                )
            return _rodar(config, _ALIASES_PROGRAMA[comando], resto)
        if comando == "doctor":
            return _doctor(config, resto)
        if comando == "config":
            return _config(config, resto)
        if comando in ("perfil", "perfis"):
            return _config(config, ["perfis", *resto])
        if comando in ("fila", "queue"):
            return _fila(config, resto)
        if comando in ("adicionar", "add"):
            # Porta solta = `fila adicionar` (mesma fila única, mesmo
            # nome/confirmação, --perfil global e flags guardadas):
            # é o uso real `python3 -m ultra_core adicionar "LINK"`.
            return _fila(config, ["adicionar", *resto])
        if comando == "retry":
            return _retry(config, resto)
        if comando == "completion":
            if len(resto) != 1:
                raise ErroUso("uso: udl completion bash|zsh|fish|powershell")
            return _completion(resto[0].lower())
        if comando == "hooks":
            return _hooks(resto)
        if comando == "update":
            return _update(config, resto)
        if comando in _COMPARTILHADOS:
            return _compartilhado(config, comando, resto)
        if args[0] in ("--atalho", "--atalho-json"):
            # Porta solta do Atalho: `udl --atalho LINK`/`@fila` é o
            # mesmo `udl dl --atalho ...`, sem exigir o dl.
            return _baixar(config, args)
        if _parece_referencia(args[0]):
            return _baixar(config, args)
        raise ErroUso(
            f"comando desconhecido: {args[0]!r} (rode `udl` para ver a home, "
            "ou `udl qobuz ...` / `udl tidal ...` / `udl deezer ...` para repasse direto)"
        )
    except ErroUltra as erro:
        print(f"[!] {erro}", file=sys.stderr)
        return erro.codigo
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0
    finally:
        # Erro inicial (uso/validação/login) depois da partida:
        # fecha o banner em vez de pendurar no Long Command.
        # Idempotente e respeita o dono do banner (delegado com
        # canal herdado não manda --done; quem fecha é o pai).
        _partida.fechar()
