"""Consumidor da fila compartilhada no udl: delega cada link ao dono.

Quem consome esvazia a fila inteira na ordem global, um link por vez
(anel por link, ``Fila i/N`` no título). Link do Qobuz vai ao
qobuz-dl-ultra, link do Tidal ao tidal-dl-ultra -- o udl não baixa
nada por conta própria, delega em sessão externa do Atalho:

- ambiente do filho: ``ULTRA_DL_FILA_SESSAO=1`` e
  ``ULTRA_DL_FILA_POSICAO=i/N``;
- linha de comando: ``<programa> dl LINK [flags do item] [--perfil
  NOME] [--atalho --atalho-json]`` (perfil gravado no item; flags do
  config do udl continuam anexadas como em toda chamada);
- o dono prefixa o banner com ``Fila i/N ·``, suprime o resumo do
  link e devolve a linha JSON do ``--atalho-json``; quem consumiu
  agrega os JSONs e imprime o resumo final único, com o programa em
  cada item;
- programa dono ausente/quebrado: o item vai para ``.falhou`` com a
  instrução de instalação/reparo e os demais seguem (``repetir``
  depois de instalar resolve);
- Ctrl+C devolve o link atual à fila; link adicionado durante a
  rodada entra na mesma rodada; um consumidor só (marca ``ativo``).

Os irmãos implementam o mesmo contrato quando consomem (baixam os
próprios nativamente e delegam os do outro assim) e quando são
delegados (sessão externa). O contrato completo está no ``SKILL.md``
e em ``docs/ORQUESTRADOR.md``.
"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable, Iterable

from ultra_core.fila import (
    ATIVO_VALIDADE_S,
    ENV_POSICAO,
    ENV_SESSAO,
    FilaCompartilhada,
    FilaOcupada,
    Item,
    Resultado,
    chave_com_dono,
    consumir_sincrono,
    rotulo_com_nome,
)
from ultra_core.orquestrador import programas
from ultra_core.orquestrador.config import Config, ler_config
from ultra_core.orquestrador.exceptions import ErroUso, ProgramaAusente
from ultra_core.orquestrador.referencia import rotear
from ultra_core.plataforma import juntar_comando, notificar

__all__ = ["baixar_fila", "comando_do_item", "resumo_texto"]


def resolver_dono(config: Config, item: Item) -> str:
    """Dono do item: o gravado, ou o padrão do perfil para ID/ISRC.

    Item legado migrado sem dono (ID/ISRC sem ``--em``) resolve só
    aqui, na rodada de download, pelo ``id_padrao``/``isrc_padrao``
    do perfil do item (ou do perfil da rodada) -- leitura, doctor e
    simulação nunca fixam o catálogo.
    """
    if item.programa:
        return item.programa
    efetivo = config
    if item.perfil and item.perfil != config.perfil:
        try:
            efetivo = ler_config(item.perfil)
        except Exception:
            efetivo = config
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
) -> tuple[list[str], list[str]] | None:
    """``(argv completo, base)`` da delegação, ou ``None`` se ausente."""
    programa = resolver_dono(config, item)
    if not programa:
        return None
    base = programas.resolver(programa, config)
    if base is None:
        return None
    # Argumento normalizado pelo roteamento com o dono resolvido:
    # prefixo sai (tidal:123 -> 123), ISRC normaliza e URL sem
    # esquema ganha https://, igual ao download direto do udl.
    try:
        valor = rotear(item.link, em=programa).valor
    except ErroUso:
        valor = item.link
    args = ["dl", valor, *item.flags, *flags_extras]
    if item.perfil:
        args.extend(["--perfil", item.perfil])
    if atalho:
        args.append("--atalho")
    if atalho_json:
        args.append("--atalho-json")
    return [*base, *args, *config.flags(programa)], base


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


def _agregar(agregado: dict[str, object], parcial: dict[str, object] | None) -> None:
    if not parcial:
        return
    for chave, valor in parcial.items():
        if chave == "ok":
            agregado["ok"] = bool(agregado.get("ok", True)) and bool(valor)
        elif isinstance(valor, int) and not isinstance(valor, bool):
            atual = agregado.get(chave)
            agregado[chave] = (atual if isinstance(atual, int) else 0) + valor


def resumo_texto(resultado: Resultado, fila: FilaCompartilhada) -> str:
    """Resumo final único de quem consumiu (texto puro, modo Atalho).

    Primeira linha com status e totais (é o que a notificação
    mostra), depois um bloco por item com o programa e o tipo, e o
    bloco dos links que falharam com o motivo de cada um.
    """
    total = resultado.links
    ok = len(resultado.concluidos)
    falhas = len(resultado.falharam)
    if resultado.cancelado:
        primeira = f"⚠ Fila interrompida: {ok} de {total} link(s) baixados"
    elif falhas:
        primeira = f"⚠ Fila: {ok} de {total} link(s) baixados, {falhas} falharam"
    elif total:
        primeira = f"✓ Fila: {total} link(s) baixados"
    else:
        primeira = "✓ Fila vazia: nada para baixar"
    linhas = [primeira]
    nomes = fila.nomes_dos_links([item.link for item in resultado.concluidos + resultado.falharam])
    nome_de = {
        id(item): nome for item, nome in zip(resultado.concluidos + resultado.falharam, nomes, strict=True)
    }
    for item in resultado.concluidos:
        linhas.append(f"✓ {rotulo_com_nome(item.link, nome_de[id(item)])}")
    if resultado.falharam:
        linhas.append("[ LINKS QUE FALHARAM ]")
        for item in resultado.falharam:
            motivo = f" ({item.erro})" if item.erro else ""
            linhas.append(f"⚠ {rotulo_com_nome(item.link, nome_de[id(item)])}{motivo}")
    return "\n".join(linhas)


def baixar_fila(
    config: Config,
    *,
    fila: FilaCompartilhada | None = None,
    iniciais: Iterable[Item] = (),
    atalho: bool = False,
    atalho_json: bool = False,
    tentativas_max: int = 1,
    espera: float = 5.0,
    simular: bool = False,
    flags_extras: Iterable[str] = (),
    dormir: Callable[[float], None] | None = None,
) -> int:
    """Esvazia a fila compartilhada delegando cada link ao dono.

    Devolve o código de saída da rodada (0, o primeiro erro, ou
    130/143 se cancelada). Levanta ``FilaOcupada`` se outro consumidor
    já estiver rodando -- quem chama avisa e sai, sem baixar nada.
    """
    f = fila or FilaCompartilhada()
    extras = list(flags_extras)
    lista_iniciais = list(iniciais)

    if simular:
        orfaos = [] if f.esta_ativo() else f.em_andamento()
        itens = lista_iniciais + orfaos + f.pendentes()
        if not itens:
            print("Fila vazia: nada para rodar.")
            return 0
        for indice, item in enumerate(itens, start=1):
            montado = comando_do_item(
                config, item, atalho=atalho, atalho_json=atalho_json, flags_extras=extras
            )
            if montado is None:
                dono = resolver_dono(config, item)
                if not dono:
                    print(f"Fila {indice}/{len(itens)} · {item.link} sem catálogo (seria marcado como falho)")
                else:
                    nome = str(programas.info(dono)["nome"])
                    print(f"Fila {indice}/{len(itens)} · {nome} não instalado (seria marcado como falho)")
            else:
                print(f"Fila {indice}/{len(itens)} · {juntar_comando(montado[0])}")
        return 0

    if f.esta_ativo() and not f._sou_dono_ativo():
        raise FilaOcupada(
            "Outro download da fila já está rodando "
            f"(se ele foi encerrado, aguarde {ATIVO_VALIDADE_S:.0f} s)."
        )
    # .andamento órfão (comando morto no último link) não é fila
    # vazia: o consumidor recupera e baixa.
    if not lista_iniciais and not f.pendentes() and not f.em_andamento():
        # Sem nada para baixar, nem marca ativo nem resumo de rodada:
        # no Atalho, uma linha só dizendo que a fila está vazia.
        if atalho:
            print(resumo_texto(Resultado(), f))
            if atalho_json:
                print(json.dumps({"ok": True, "links": 0, "falhas": 0}, ensure_ascii=False))
        else:
            print("Fila vazia: nada para baixar.")
        return 0

    agregado: dict[str, object] = {"ok": True}
    motivos: dict[int, str] = {}
    concluidas: set[tuple[str, str, tuple[str, ...]]] = set()

    def baixar(item: Item, indice: int, total: int) -> int:
        posicao = f"{indice}/{total}"
        f.gravar_andamento(
            f"Fila {posicao} · {rotulo_com_nome(item.link)}",
            f.nome_do_link(item.link),
            programa=resolver_dono(config, item) or item.programa,
            posicao=posicao,
        )
        if any(flag in ("--help", "-h", "--version", "-V") for flag in (*item.flags, *extras)):
            # Ajuda/versão saem com código 0 sem baixar nada: delegar
            # concluiria o item e o link sumia da fila sem download.
            motivos[id(item)] = "flag --help/--version não baixa: remova o item ou a flag"
            print(f"[!] {motivos[id(item)]}: {item.link}", file=sys.stderr)
            return 2
        dono = resolver_dono(config, item)
        # Destino efetivo completo: catálogo+referência, perfil
        # efetivo da delegação e opções efetivas. Mesmo link com
        # outro perfil ou outras flags é outro pedido, não duplicata.
        destino = (
            chave_com_dono(item.link, dono) if dono else "",
            item.perfil or config.perfil,
            (*item.flags, *extras),
        )
        if dono and destino in concluidas:
            # Mesmo destino efetivo já baixado nesta rodada (ex.: ID
            # legado sem --em resolvido p/ o catálogo do --em dele):
            # conclui sem delegar de novo.
            print(f"Fila {posicao} · já baixado nesta rodada: {item.link}")
            return 0
        montado = comando_do_item(config, item, atalho=atalho, atalho_json=atalho_json, flags_extras=extras)
        if montado is None:
            if not resolver_dono(config, item):
                motivos[id(item)] = (
                    "ID/ISRC sem catálogo: configure id_padrao/isrc_padrao "
                    "(udl config set) ou remova e adicione com --em qobuz|tidal"
                )
                print(f"[!] {motivos[id(item)]}: {item.link}", file=sys.stderr)
                return 1
            # Dono ausente: falhou com a instrução de instalação e a
            # rodada segue para os demais links.
            motivos[id(item)] = programas.diagnostico_ausente(dono, config)
            print(f"[!] {motivos[id(item)]}", file=sys.stderr)
            return 1
        comando, base = montado
        ambiente = {ENV_SESSAO: "1", ENV_POSICAO: posicao}
        codigo = 1
        for tentativa in range(1, max(1, tentativas_max) + 1):
            try:
                if atalho or atalho_json:
                    # Captura para agregar o JSON e suprimir o resumo
                    # do link: o resumo final é de quem consumiu.
                    # Avisos/erros do dono continuam saindo no stderr.
                    codigo, saida, erro_texto = programas.executar_capturado(
                        comando,
                        timeout=None,
                        programa=dono,
                        base=base,
                        ambiente=ambiente,
                        batimento=f.marcar_ativo,
                    )
                    if erro_texto.strip():
                        print(erro_texto.rstrip("\n"), file=sys.stderr)
                    _agregar(agregado, _json_da_saida(saida))
                else:
                    codigo = programas.executar(
                        comando,
                        dono,
                        base=base,
                        ambiente=ambiente,
                        batimento=f.marcar_ativo,
                    )
            except ProgramaAusente as erro:
                # Quebrado (dessincronia) ou sumiu no meio: o item
                # falha com o aviso completo e a rodada segue.
                motivos[id(item)] = str(erro)
                print(f"[!] {erro}", file=sys.stderr)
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
            while restante > 0:
                passo = min(5.0, restante)
                (dormir or time.sleep)(passo)
                restante -= passo
                f.marcar_ativo()
        if codigo == 0 and dono:
            concluidas.add(destino)
        if codigo and id(item) not in motivos:
            motivos[id(item)] = f"{programas.info(dono)['nome']} saiu com código {codigo}"
        return codigo

    resultado = consumir_sincrono(
        baixar,
        f,
        iniciais=lista_iniciais,
        eh_cancelamento=_cancelado,
        motivo_falha=lambda item, _codigo: motivos.get(id(item), item.erro),
    )
    resultado.agregado = agregado
    if atalho:
        print(resumo_texto(resultado, f))
        if atalho_json:
            final = dict(agregado)
            final["ok"] = bool(agregado.get("ok", True)) and resultado.ok
            final["links"] = resultado.links
            final["concluidos"] = len(resultado.concluidos)
            final["falhas"] = len(resultado.falharam)
            final["falharam"] = [item.link for item in resultado.falharam]
            print(json.dumps(final, ensure_ascii=False))
    else:
        restantes = len(f.pendentes()) + len(f.falhos())
        print(
            f"Fila: {len(resultado.concluidos)} link(s) baixados, "
            f"{len(resultado.falharam)} falharam, {restantes} restante(s) na fila."
        )
        notificar(
            "ultra-dl: fila concluída",
            f"{len(resultado.concluidos)} item(ns) baixados, {restantes} restante(s) na fila.",
            habilitado=config.notificar,
        )
    return resultado.codigo


def _cancelado(codigo: int) -> bool:
    """130/143 só cancelam a rodada se o sinal chegou no consumidor."""
    return codigo in (130, 143) and programas.cancelado_por_sinal()
