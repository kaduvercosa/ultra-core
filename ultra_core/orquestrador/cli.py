"""CLI do ``udl``/``ultra-dl``: roteia pela URL e repassa fielmente.

Parsing manual de propósito: flag que o orquestrador não conhece é
do programa irmão e vai repassada sem interpretação. Só três flags
são do orquestrador (``--em``, ``--simular`` e o ``--perfil`` global
antes do comando); depois de ``--`` tudo é do programa.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
import urllib.request

from ultra_core import __version__
from ultra_core.orquestrador import fila as fila_mod
from ultra_core.orquestrador import programas
from ultra_core.orquestrador.config import CHAVES, Config, gravar, ler_config, perfis_disponiveis
from ultra_core.orquestrador.exceptions import ErroUltra, ErroUso, ProgramaAusente
from ultra_core.orquestrador.home import apresentacao, home_texto
from ultra_core.orquestrador.referencia import PROGRAMAS, Referencia, agrupar, rotear

_ALIASES_PROGRAMA = {"qobuz": "qobuz", "qdl": "qobuz", "tidal": "tidal", "tdl": "tidal"}

# Modos que existem nos dois programas: com URL roteia sozinho; sem
# URL pede --em (ou programa_padrao), nunca chuta.
_COMPARTILHADOS = {
    "sync-playlist",
    "import-playlist",
    "export-playlist",
    "artists",
    "watch",
    "retry",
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

_COMANDOS = (
    "dl",
    "search",
    "comparar",
    "rotear",
    "qobuz",
    "tidal",
    "doctor",
    "config",
    "perfil",
    "perfis",
    "fila",
    "completion",
    "update",
    *sorted(_COMPARTILHADOS),
)


def _extrair_orquestrador(args: list[str]) -> tuple[str, bool, list[str]]:
    """Tira ``--em``/``--simular`` (antes de ``--``) e devolve o resto."""
    em, simular, resto = "", False, []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            resto.extend(args[i + 1 :])
            break
        if arg == "--simular":
            simular = True
        elif arg == "--em" and i + 1 < len(args):
            em = args[i + 1]
            i += 1
        elif arg.startswith("--em="):
            em = arg.split("=", 1)[1]
        else:
            resto.append(arg)
        i += 1
    if em and em.lower() not in (*PROGRAMAS, "ambos"):
        raise ErroUso(f"--em inválido: {em!r} (use qobuz, tidal ou ambos)")
    return em.lower(), simular, resto


def _expandir_listas(args: list[str]) -> list[str]:
    saida: list[str] = []
    for arg in args:
        if arg.startswith("@") and len(arg) > 1:
            caminho = os.path.expanduser(arg[1:])
            try:
                with open(caminho, encoding="utf-8") as arquivo:
                    linhas = arquivo.read().splitlines()
            except OSError as erro:
                raise ErroUso(f"não consegui ler a lista {caminho!r}: {erro}") from erro
            saida.extend(
                linha.strip()
                for linha in linhas
                if linha.strip() and not linha.strip().startswith("#")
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
    comando = programas.resolver(programa, config)
    if comando is None and not simular:
        comando = programas.exigir(programa, config)  # levanta com o aviso
    if comando is None:
        # Simular não executa nada: avisa a ausência com o comando de
        # instalação deste dispositivo e mostra o que rodaria.
        print(f"[!] {programas.diagnostico_ausente(programa, config)}", file=sys.stderr)
        comandos = programas.info(programa)["comandos"]
        assert isinstance(comandos, tuple)
        comando = [str(comandos[0])]
    completo = [*comando, *args, *config.flags(programa)]
    if simular:
        print(shlex.join(completo))
        return 0
    return programas.executar(completo, programa, base=comando)


def _baixar(config: Config, args: list[str]) -> int:
    em, simular, resto = _extrair_orquestrador(args)
    if em == "ambos":
        raise ErroUso("--em ambos não vale para baixar: cada URL vai para o seu programa")
    refs_brutas, flags = _separar_refs_flags(_expandir_listas(resto))
    if not refs_brutas:
        raise ErroUso("informe ao menos uma URL do Qobuz ou do Tidal (ex.: udl dl <url>)")
    referencias = [
        rotear(
            ref,
            em=em,
            isrc_padrao=config["isrc_padrao"],
            id_padrao=config["id_padrao"],
        )
        for ref in refs_brutas
    ]
    codigo = 0
    for programa, valores in agrupar(referencias):
        try:
            resultado = _rodar(config, programa, ["dl", *valores, *flags], simular=simular)
        except ProgramaAusente as erro:
            print(f"[!] {erro}", file=sys.stderr)
            resultado = 1
        if resultado == 130:
            return 130
        if resultado and not codigo:
            codigo = resultado
    return codigo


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
                    "3: Ambos",
                ],
            )
        )
    )
    while True:
        try:
            escolha = input("- ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            raise ErroUso("busca cancelada: escolha com --em qobuz, --em tidal ou --em ambos") from None
        if escolha in ("1", "qobuz", "qdl"):
            return ["qobuz"]
        if escolha in ("2", "tidal", "tdl"):
            return ["tidal"]
        if escolha in ("3", "ambos", "os dois"):
            return list(PROGRAMAS)
        print("[!] escolha 1 (Qobuz), 2 (Tidal) ou 3 (Ambos)", file=sys.stderr)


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
        if arg in ("-t", "--type", "-l", "--limit", "--filter-label") and i + 1 < len(resto):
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
    # --filter-label é só do qobuz: fora do repasse ao tidal.
    limpas: list[str] = []
    i = 0
    while i < len(flags):
        if flags[i] == "--filter-label":
            i += 2
            continue
        if flags[i].startswith("--filter-label="):
            i += 1
            continue
        limpas.append(flags[i])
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
        if resultado == 130:
            return 130
        if resultado and not codigo:
            codigo = resultado
    return codigo


def _compartilhado(config: Config, comando: str, args: list[str]) -> int:
    em, simular, resto = _extrair_orquestrador(args)
    if em == "ambos":
        codigo = 0
        for programa in PROGRAMAS:
            try:
                resultado = _rodar(config, programa, [comando, *resto], simular=simular)
            except ProgramaAusente as erro:
                print(f"[!] {erro}", file=sys.stderr)
                resultado = 1
            if resultado == 130:
                return 130
            if resultado and not codigo:
                codigo = resultado
        return codigo
    if em:
        return _rodar(config, em, [comando, *resto], simular=simular)
    # URL entre os argumentos decide sozinha.
    for arg in resto:
        if arg.startswith("-"):
            continue
        try:
            referencia = rotear(arg)
        except ErroUso:
            continue
        if referencia.tipo == "url":
            return _rodar(config, referencia.programa, [comando, *resto], simular=simular)
    padrao = config["programa_padrao"].lower()
    if padrao in PROGRAMAS:
        return _rodar(config, padrao, [comando, *resto], simular=simular)
    raise ErroUso(
        f"`udl {comando}` existe nos dois programas: escolha com "
        f"--em qobuz, --em tidal ou --em ambos "
        "(ou grave programa_padrao no config)"
    )


def _doctor(config: Config, args: list[str]) -> int:
    completo = "--completo" in args
    ap = apresentacao(config)
    dispositivo = programas.detectar_dispositivo()
    pares: list[tuple[str, str]] = [
        ("Orquestrador", f"udl (ultra-core {__version__})"),
        ("Dispositivo", programas.rotulo_dispositivo(dispositivo)),
        ("Config", config.caminho),
    ]
    if config.perfil:
        pares.append(("Perfil", config.perfil))
    faltando = 0
    comandos: dict[str, list[str]] = {}
    ausentes: list[str] = []
    for programa in PROGRAMAS:
        nome = str(programas.info(programa)["nome"])
        comando = programas.resolver(programa, config)
        if comando is None:
            estado = (
                "executável configurado não encontrado"
                if programas.configurado(programa, config)
                else "não instalado neste dispositivo"
            )
            pares.append((nome, estado))
            ausentes.append(programa)
            faltando += 1
        else:
            comandos[programa] = comando
            detalhe = programas.falha_importacao(programa, comando)
            if detalhe:
                pares.append((nome, f"instalado, mas falha ao importar: {detalhe}"))
                faltando += 1
            else:
                versao = programas.versao(comando)
                pares.append((nome, versao or shlex.join(comando)))
    print(ap.juntar(ap.painel("DOCTOR — orquestrador ultra", pares=pares)))
    # Aviso fora do painel: comando de instalação precisa sair numa
    # linha só, copiável, sem a quebra de largura da caixa.
    for programa in ausentes:
        print(f"\n[!] {programas.diagnostico_ausente(programa, config, dispositivo)}")
    codigo = 1 if faltando == len(PROGRAMAS) else 0
    if completo:
        for programa, comando in comandos.items():
            nome = str(programas.info(programa)["nome"])
            print(ap.juntar(ap.painel(f"Doctor do {nome}")))
            try:
                resultado = programas.executar(
                    [*comando, "doctor", *config.flags(programa)], programa, base=comando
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
    if acao in ("perfis", "perfil"):
        nomes = perfis_disponiveis()
        linhas = [f"{nome}: perfil" for nome in nomes] or ["nenhum: crie com config set --perfil"]
        print(ap.juntar(ap.painel("PERFIS — orquestrador ultra", linhas=linhas)))
        return 0
    raise ErroUso(f"ação de config desconhecida: {acao!r} (show, get, set, path, perfis)")


def _fila(config: Config, args: list[str]) -> int:
    acao = args[0] if args else "listar"
    resto = args[1:]
    ap = apresentacao(config)
    if acao in ("adicionar", "add"):
        em, _simular, limpos = _extrair_orquestrador(resto)
        refs, flags = _separar_refs_flags(_expandir_listas(limpos))
        if not refs:
            raise ErroUso("uso: udl fila adicionar <url> [url...] [flags]")
        # Valida o roteamento já na entrada: fila não guarda link órfão.
        referencias = [
            rotear(ref, em=em, isrc_padrao=config["isrc_padrao"], id_padrao=config["id_padrao"])
            for ref in refs
        ]
        # Ausência avisa já na entrada, antes de gravar, sem barrar a
        # fila nem o outro programa: o item espera a instalação.
        ausentes = [
            programa
            for programa in dict.fromkeys(ref.programa for ref in referencias)
            if programas.resolver(programa, config) is None
        ]
        total = fila_mod.adicionar(refs, flags, em=em)
        for programa in ausentes:
            print(f"[!] {programas.diagnostico_ausente(programa, config)}", file=sys.stderr)
        print(f"{len(refs)} item(ns) na fila unificada (total {total})")
        return 0
    if acao in ("listar", "list", "ls"):
        if resto:
            raise ErroUso("uso: udl fila listar (sem argumentos)")
        itens = fila_mod.ler()
        linhas = []
        for i, item in enumerate(itens, 1):
            referencia = rotear(
                str(item["referencia"]),
                em=str(item.get("em") or ""),
                isrc_padrao=config["isrc_padrao"],
                id_padrao=config["id_padrao"],
            )
            brutas = item.get("flags")
            flags = [str(f) for f in brutas] if isinstance(brutas, list) else []
            sufixo = f" {' '.join(flags)}" if flags else ""
            linhas.append(f"[{i:02d}] {referencia.programa}: {item['referencia']}{sufixo}")
        print(
            ap.juntar(
                ap.painel(
                    "FILA UNIFICADA",
                    linhas=linhas or ["vazia: adicione com udl fila adicionar <url>"],
                )
            )
        )
        return 0
    if acao in ("rodar", "run"):
        _em, simular, sobra = _extrair_orquestrador(resto)
        if sobra:
            raise ErroUso("uso: udl fila rodar [--simular] (sem outros argumentos)")
        itens = fila_mod.ler()
        if not itens:
            print("Fila vazia: nada para rodar.")
            return 0
        concluidos: list[dict[str, object]] = []
        codigo = 0
        for item in itens:
            brutas = item.get("flags")
            flags = [str(f) for f in brutas] if isinstance(brutas, list) else []
            em_item = str(item.get("em") or "")
            args_item = [str(item["referencia"]), *flags]
            if em_item:
                args_item = ["--em", em_item, *args_item]
            if simular:
                args_item = ["--simular", *args_item]
            resultado = _baixar(config, args_item)
            if resultado == 130:
                if not simular:
                    fila_mod.concluir(concluidos)
                return 130
            if resultado:
                if not codigo:
                    codigo = resultado
            elif not simular:
                concluidos.append(item)
        if not simular:
            fila_mod.concluir(concluidos)
        return codigo
    if acao in ("remover", "remove", "rm"):
        if len(resto) != 1 or not resto[0].isdigit():
            raise ErroUso("uso: udl fila remover <número>")
        removido = fila_mod.remover(int(resto[0]))
        print(f"Removido da fila: {removido['referencia']}")
        return 0
    if acao in ("limpar", "clear"):
        # Argumento inesperado nunca apaga a fila: --help pede ajuda
        # (tratado na entrada) e qualquer outra sobra é erro de uso.
        if resto:
            raise ErroUso("uso: udl fila limpar (sem argumentos)")
        print(f"Fila limpa ({fila_mod.limpar()} item(ns) removidos).")
        return 0
    raise ErroUso(f"ação de fila desconhecida: {acao!r} (adicionar, listar, rodar, remover, limpar)")


def _completion(shell: str) -> int:
    comandos = " ".join(_COMANDOS)
    if shell == "bash":
        print(f'complete -W "{comandos} --em --simular --perfil --help --version" udl ultra-dl')
    elif shell == "zsh":
        print(f"#compdef udl ultra-dl\n_arguments '1:comando:({comandos})' '*::arg:_files'")
    elif shell == "fish":
        for comando in _COMANDOS:
            print(f"complete -c udl -n __fish_use_subcommand -a {comando}")
            print(f"complete -c ultra-dl -n __fish_use_subcommand -a {comando}")
    else:
        raise ErroUso(f"shell desconhecido: {shell!r} (bash, zsh ou fish)")
    return 0


def _versao_pypi(pacote: str) -> str:
    pedido = urllib.request.Request(
        f"https://pypi.org/pypi/{pacote}/json",
        headers={"User-Agent": f"ultra-core-udl/{__version__}"},
    )
    with urllib.request.urlopen(pedido, timeout=10) as resposta:  # URL fixa do PyPI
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
    print(ap.juntar(ap.painel("UPDATE — pacotes ultra", pares=pares)))
    return 0


def _rotear_mostrar(config: Config, args: list[str]) -> int:
    em, _simular, resto = _extrair_orquestrador(args)
    if len(resto) != 1:
        raise ErroUso("uso: udl rotear <url|qobuz:id|tidal:id|isrc>")
    referencia: Referencia = rotear(
        resto[0],
        em="" if em == "ambos" else em,
        isrc_padrao=config["isrc_padrao"],
        id_padrao=config["id_padrao"],
    )
    ap = apresentacao(config)
    nome = str(programas.info(referencia.programa)["nome"])
    instalado = programas.resolver(referencia.programa, config) is not None
    pares = [
        ("Referência", referencia.original),
        ("Tipo", referencia.tipo),
        ("Programa", nome),
        ("Repassa", referencia.valor),
        (
            "Estado",
            "instalado"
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
    "completion",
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
    if comando in ("fila", "queue") and antes[:1] in (["adicionar"], ["add"]):
        # Opções do orquestrador antes da primeira referência não
        # escondem o pedido: `adicionar --em tidal --help` é ajuda;
        # depois da referência, --help é flag guardada do irmão.
        depois = antes[1:]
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
        estado.append(
            (
                nome,
                "instalado"
                if programas.resolver(programa, config)
                else (
                    "executável configurado não encontrado (udl doctor)"
                    if programas.configurado(programa, config)
                    else "não instalado (udl doctor mostra como baixar)"
                ),
            )
        )
    print(home_texto(config, estado))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    perfil = ""
    while args[:1] == ["--perfil"]:
        if len(args) < 2:
            print("[!] --perfil pede um nome", file=sys.stderr)
            return 2
        perfil, args = args[1], args[2:]
    try:
        config = ler_config(perfil)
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
            return _rodar(config, _ALIASES_PROGRAMA[comando], resto)
        if comando == "doctor":
            return _doctor(config, resto)
        if comando == "config":
            return _config(config, resto)
        if comando in ("perfil", "perfis"):
            return _config(config, ["perfis", *resto])
        if comando in ("fila", "queue"):
            return _fila(config, resto)
        if comando == "completion":
            if len(resto) != 1:
                raise ErroUso("uso: udl completion bash|zsh|fish")
            return _completion(resto[0].lower())
        if comando == "update":
            return _update(config, resto)
        if comando in _COMPARTILHADOS:
            return _compartilhado(config, comando, resto)
        if _parece_referencia(args[0]):
            return _baixar(config, args)
        raise ErroUso(
            f"comando desconhecido: {args[0]!r} (rode `udl` para ver a home, "
            "ou `udl qobuz ...` / `udl tidal ...` para repasse direto)"
        )
    except ErroUltra as erro:
        print(f"[!] {erro}", file=sys.stderr)
        return erro.codigo
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0
