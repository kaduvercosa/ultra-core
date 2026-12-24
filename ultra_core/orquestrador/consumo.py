"""Consumidor da fila compartilhada no udl: delega cada link ao dono.

Quem consome esvazia a fila inteira na ordem global, um link por vez
(anel por link; ``Fila i/N`` no título só quando a rodada tem mais
de 1 link -- desenho de 32 caracteres aprovado). Link do Qobuz vai ao
qobuz-dl-ultra, link do Tidal ao tidal-dl-ultra -- o udl não baixa
nada por conta própria, delega em sessão externa do Atalho:

- ambiente do filho: ``ULTRA_DL_FILA_SESSAO=1`` e
  ``ULTRA_DL_FILA_POSICAO=i/N``;
- linha de comando: ``<programa> dl LINK [flags do item] [--perfil
  NOME] [--atalho --atalho-json]`` (perfil gravado no item; flags do
  config do udl continuam anexadas como em toda chamada);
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

Os irmãos implementam o mesmo contrato quando consomem (baixam os
próprios nativamente e delegam os do outro assim) e quando são
delegados (sessão externa). O contrato completo está no ``SKILL.md``
e em ``docs/ORQUESTRADOR.md``.
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections.abc import Callable, Iterable

from ultra_core.atalho import motivo_curto, nome_curto, prefixo_fila
from ultra_core.demora import tela_espera_atalho, vigia_padrao, vigiar
from ultra_core.fila import (
    ATIVO_VALIDADE_S,
    ENV_POSICAO,
    ENV_SESSAO,
    FilaCompartilhada,
    FilaOcupada,
    Item,
    Resultado,
    chave_com_dono,
    chave_do_link,
    consumir_sincrono,
    etiqueta_do_tipo,
    nome_do_slug,
    rotulo_com_nome,
)
from ultra_core.orquestrador import programas
from ultra_core.orquestrador.config import Config, ler_config
from ultra_core.orquestrador.exceptions import ErroUso, ProgramaAusente
from ultra_core.orquestrador.referencia import rotear
from ultra_core.plataforma import juntar_comando, notificar

__all__ = [
    "agregar_json",
    "baixar_fila",
    "comando_do_item",
    "detalhe_do_json",
    "eh_parcial",
    "json_da_saida",
    "motivo_do_stderr",
    "resolver_dono",
    "resumo_texto",
]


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


def linhas_instrucao(motivo: object) -> list[str]:
    """Linhas acionáveis do motivo (reparo/login/retry), inteiras.

    O motivo curto do resumo corta em 48 caracteres; o comando de
    reparo de um programa quebrado é longo e não pode sumir nem
    perder as aspas do caminho do Python. Só as linhas com marca
    acionável voltam, sanitizadas sem truncar o comando.
    """
    linhas: list[str] = []
    for linha in str(motivo or "").splitlines():
        limpa = _texto_final_seguro(linha.strip())
        if limpa and any(
            marca in limpa for marca in ("pip install", "udl login", "udl retry", "udl config set")
        ):
            linhas.append(limpa[:400])
    return linhas[:4]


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


def detalhe_do_json(dados: dict[str, object] | None) -> dict[str, object]:
    """Resumo de um link a partir do JSON do dono (mesmo código 1).

    Lê os ``itens`` do dono (nome, novas, já estavam, falhas,
    total/prontas, faixas que faltaram com motivo, login expirado)
    tolerando o formato antigo (só nome/novas/falhas/ok) e o novo
    do desenho de 32 caracteres/retry (``total``/``prontas``/
    ``faltaram``/``motivo``/``ja_estavam``). Sem ``itens``, usa os
    totais da raiz. Parcial = prontas > 0 e faltou algo. Contagem
    não informada fica 0 (desconhecida), nunca inventada.
    """
    detalhe: dict[str, object] = {
        "nome": "",
        "tipo": "",
        "novas": 0,
        "ja_estavam": 0,
        "falhas": 0,
        "prontas": 0,
        "total": 0,
        "faltaram": [],
        "motivo": "",
        "login_expirado": False,
        "duracao_s": 0.0,
    }
    if not dados:
        return detalhe
    itens = dados.get("itens")
    lista = [item for item in itens if isinstance(item, dict)] if isinstance(itens, list) else []
    if not lista:
        lista = [dados]
    faltaram: list[dict[str, str]] = []
    for item in lista:
        if not detalhe["nome"]:
            nome_item = _texto_json(item.get("nome") or item.get("titulo"))
            artista = _texto_json(item.get("artista"))
            if artista and nome_item and " — " not in nome_item:
                nome_item = f"{artista} — {nome_item}"
            detalhe["nome"] = nome_item or artista
        if not detalhe["tipo"]:
            detalhe["tipo"] = _texto_json(item.get("tipo"))
        detalhe["novas"] = _inteiro_json(detalhe["novas"]) + _inteiro_json(
            item.get("novas") or item.get("baixadas")
        )
        detalhe["ja_estavam"] = _inteiro_json(detalhe["ja_estavam"]) + _inteiro_json(
            item.get("ja_estavam") or item.get("ja_existiam") or item.get("puladas")
        )
        if item.get("login_expirado") is True or item.get("sessao_expirada") is True:
            detalhe["login_expirado"] = True
        detalhe["falhas"] = _inteiro_json(detalhe["falhas"]) + _inteiro_json(item.get("falhas"))
        prontas = _inteiro_json(item.get("prontas")) or _inteiro_json(item.get("concluidas"))
        total_item = _inteiro_json(item.get("total")) or _inteiro_json(item.get("faixas"))
        detalhe["prontas"] = _inteiro_json(detalhe["prontas"]) + prontas
        detalhe["total"] = _inteiro_json(detalhe["total"]) + total_item
        if not detalhe["motivo"]:
            detalhe["motivo"] = _texto_json(item.get("motivo") or item.get("erro"))
        brutos = item.get("faltaram") or item.get("falhas_detalhe") or item.get("faixas_faltaram")
        if isinstance(brutos, list):
            for bruto in brutos:
                if isinstance(bruto, dict):
                    numero_bruto = bruto.get("numero")
                    numero = (
                        str(numero_bruto)
                        if isinstance(numero_bruto, int) and not isinstance(numero_bruto, bool)
                        else _texto_json(numero_bruto)
                    )
                    titulo = _texto_json(bruto.get("titulo") or bruto.get("nome"))
                    nome_faixa = f"{numero.zfill(2)} {titulo}".strip() if numero else titulo
                    faltaram.append(
                        {"nome": nome_faixa, "motivo": _texto_json(bruto.get("motivo") or bruto.get("erro"))}
                    )
                elif isinstance(bruto, str) and bruto.strip():
                    faltaram.append({"nome": " ".join(bruto.split()), "motivo": ""})
    detalhe["faltaram"] = faltaram
    if not detalhe["motivo"]:
        detalhe["motivo"] = _texto_json(dados.get("motivo") or dados.get("erro"))
    if dados.get("login_expirado") is True or dados.get("sessao_expirada") is True:
        detalhe["login_expirado"] = True
    motivo_minusculo = str(detalhe["motivo"]).lower()
    if any(
        marca in motivo_minusculo
        for marca in ("login expirado", "sessão expirada", "sessao expirada", "autenticação expirada")
    ):
        detalhe["login_expirado"] = True
    if not detalhe["prontas"] and (detalhe["novas"] or detalhe["ja_estavam"]):
        detalhe["prontas"] = _inteiro_json(detalhe["novas"]) + _inteiro_json(detalhe["ja_estavam"])
    duracao = dados.get("duracao_s")
    if isinstance(duracao, (int, float)) and not isinstance(duracao, bool):
        detalhe["duracao_s"] = float(duracao)
    # Sem total explícito, prontas+falhas é o que se sabe.
    if not detalhe["total"] and (detalhe["prontas"] or detalhe["falhas"]):
        detalhe["total"] = _inteiro_json(detalhe["prontas"]) + _inteiro_json(detalhe["falhas"])
    return detalhe


def eh_parcial(detalhe: dict[str, object]) -> bool:
    """Parcial: algo pronto e algo faltando (não é falha total)."""
    prontas = _inteiro_json(detalhe.get("prontas"))
    total = _inteiro_json(detalhe.get("total"))
    return prontas > 0 and total > prontas


def _nome_resolvido(item: Item, fila: FilaCompartilhada, detalhe: dict[str, object] | None) -> str:
    """Nome na ordem aprovada: JSON > nomes.json > item > slug > ID."""
    do_json = _texto_json((detalhe or {}).get("nome"))
    return (
        do_json or fila.nome_cache(item.link, item.programa) or item.nome_aprendido or nome_do_slug(item.link)
    )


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


def resumo_texto(
    resultado: Resultado,
    fila: FilaCompartilhada,
    detalhes: dict[int, dict[str, object]] | None = None,
) -> str:
    """Resumo final único de quem consumiu (texto puro, modo Atalho).

    Primeira linha curta com status e totais (é o que a notificação
    mostra): parcial vira ``⚠ Parcial · 12/13 faixas``, nunca
    ``saiu com código 1``. Depois um bloco por item com programa e
    tipo; parcial mostra X/Y, a faixa que faltou e o motivo curto,
    e link inteiro falho fica em ``[ LINKS QUE FALHARAM ]`` com
    nome (JSON > ``nomes.json`` > nome gravado no item > ID) e
    motivo. Item parcial está em ``.falhou``: ``udl retry`` baixa só
    o que faltou e as prontas são puladas.
    """
    detalhes = detalhes or {}
    total = resultado.links
    ok = len(resultado.concluidos)
    falhas = len(resultado.falharam)
    parciais = [item for item in resultado.falharam if eh_parcial(_detalhe_do_item(item, detalhes))]
    if resultado.cancelado:
        primeira = f"⚠ Fila interrompida: {ok} de {total} link(s) baixados"
    elif parciais and len(parciais) == falhas and not ok:
        prontas = sum(_inteiro_json(_detalhe_do_item(item, detalhes)["prontas"]) for item in parciais)
        total_faixas = sum(_inteiro_json(_detalhe_do_item(item, detalhes)["total"]) for item in parciais)
        primeira = f"⚠ Parcial · {prontas}/{total_faixas} faixas"
    elif falhas:
        primeira = f"⚠ Fila: {ok} de {total} link(s) baixados, {falhas} falharam"
    elif total:
        primeira = f"✓ Fila: {total} link(s) baixados"
    else:
        primeira = "✓ Fila vazia: nada para baixar"
    linhas = [primeira]
    for item in resultado.concluidos:
        detalhe = _detalhe_do_item(item, detalhes)
        nome = _nome_resolvido(item, fila, detalhe)
        rotulo = rotulo_com_nome(
            item.link, nome, programa=item.programa, tipo=_texto_json(detalhe.get("tipo"))
        )
        linhas.append(f"✓ {rotulo}")
    for item in parciais:
        detalhe = _detalhe_do_item(item, detalhes)
        nome = _nome_resolvido(item, fila, detalhe)
        chave = chave_do_link(item.link)
        tipo = _texto_json(detalhe.get("tipo")) or (chave[1] if chave else "Álbum")
        programa = item.programa or (chave[0] if chave else "")
        linhas.append("")
        linhas.append(etiqueta_do_tipo(programa, tipo))
        rotulo = rotulo_com_nome(item.link, nome, programa=programa, tipo=tipo)
        linhas.append(f"⚠ {nome_curto(nome, 40) if nome else rotulo}")
        novas, n_falhas = _inteiro_json(detalhe["novas"]), _inteiro_json(detalhe["falhas"])
        partes = [f"{_inteiro_json(detalhe['prontas'])}/{_inteiro_json(detalhe['total'])} prontas"]
        if novas:
            partes.append(f"{novas} {'nova' if novas == 1 else 'novas'}")
        if n_falhas:
            partes.append(f"{n_falhas} {'falha' if n_falhas == 1 else 'falhas'}")
        tempo = _duracao_curta(_numero_json(detalhe.get("duracao_s")))
        if tempo:
            partes.append(tempo)
        linhas.append("  " + " · ".join(partes))
        faltaram = detalhe.get("faltaram")
        lista_faltaram = faltaram if isinstance(faltaram, list) else []
        for falta in lista_faltaram[:5]:
            if isinstance(falta, dict) and falta.get("nome"):
                linhas.append(f"    falhou: {falta['nome']}")
                motivo_faixa = motivo_curto(falta.get("motivo") or detalhe.get("motivo"))
                linhas.append(f"    motivo: {motivo_faixa}")
        if len(lista_faltaram) > 5:
            linhas.append(f"    … e mais {len(lista_faltaram) - 5}")
        if not lista_faltaram:
            linhas.append(f"    motivo: {motivo_curto(detalhe.get('motivo'))}")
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
            linhas.append(f"⚠ {rotulo} ({motivo})")
            # Instrução acionável não pode sumir no corte do motivo.
            linhas.extend(f"    {linha}" for linha in linhas_instrucao(detalhe.get("motivo") or item.erro))
    if resultado.falharam:
        # O próximo passo é o retry (baixa só o que faltou/falhou),
        # não o repetir (que só devolve para pendente, sem baixar).
        linhas.append("")
        linhas.append("Para baixar só o que faltou/falhou, rode `udl retry`.")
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
    """Consumidor da fila; no Atalho, fatal sem resumo não é vazio."""
    try:
        return _baixar_fila_impl(
            config,
            fila=fila,
            iniciais=iniciais,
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
        print(f"⚠ Fila: não consegui concluir a rodada ({motivo_curto(motivo)})")
        return 1


def _baixar_fila_impl(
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
            print(resumo_texto(Resultado(), f) if atalho else "Fila vazia: nada para rodar.")
            return 0
        for indice, item in enumerate(itens, start=1):
            montado = comando_do_item(
                config, item, atalho=atalho, atalho_json=atalho_json, flags_extras=extras
            )
            if montado is None:
                dono = resolver_dono(config, item)
                if not dono:
                    alvo = rotulo_com_nome(item.link) if atalho else item.link
                    print(f"Fila {indice}/{len(itens)} · {alvo} sem catálogo (seria marcado como falho)")
                else:
                    nome = str(programas.info(dono)["nome"])
                    print(f"Fila {indice}/{len(itens)} · {nome} não instalado (seria marcado como falho)")
            elif atalho:
                # Simulação no Atalho também é resultado em texto:
                # nome/tipo, nunca comando nem link com query.
                print(f"Fila {indice}/{len(itens)} · {rotulo_com_nome(item.link)} (simulação)")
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
    detalhes: dict[int, dict[str, object]] = {}
    concluidas: set[tuple[str, str, tuple[str, ...]]] = set()

    def baixar(item: Item, indice: int, total: int) -> int:
        posicao = f"{indice}/{total}"
        nome_conhecido = f.nome_do_item(item)
        prefixo = prefixo_fila(indice, total)
        corpo = (
            nome_curto(nome_conhecido, 32 - len(prefixo)) if nome_conhecido else rotulo_com_nome(item.link)
        )
        f.gravar_andamento(
            prefixo + corpo,
            nome_conhecido,
            programa=resolver_dono(config, item) or item.programa,
            posicao=posicao,
        )
        if any(flag in ("--help", "-h", "--version", "-V") for flag in (*item.flags, *extras)):
            # Ajuda/versão saem com código 0 sem baixar nada: delegar
            # concluiria o item e o link sumia da fila sem download.
            motivos[id(item)] = "flag --help/--version não baixa: remova o item ou a flag"
            avisar_antes_resumo(f"[!] {motivos[id(item)]}: {item.link}", atalho=atalho)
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
            if not atalho:
                print(f"Fila {posicao} · já baixado nesta rodada: {item.link}")
            return 0
        # No Atalho o JSON do dono é canal interno capturado: pedido
        # sempre (mesmo sem --atalho-json do pai) para o resumo ter
        # nome/parcial/motivo; o resultado devolvido é só texto puro.
        montado = comando_do_item(
            config, item, atalho=atalho, atalho_json=atalho_json or atalho, flags_extras=extras
        )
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
            motivos[id(item)] = programas.motivo_ausente(dono, config)
            avisar_antes_resumo(f"[!] {programas.diagnostico_ausente(dono, config)}", atalho=atalho)
            return 1
        comando, base = montado
        ambiente = {ENV_SESSAO: "1", ENV_POSICAO: posicao}
        codigo = 1
        motivo_stderr = ""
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
                    # Atalho: stderr do dono é só fonte do motivo
                    # sanitizado; repassar cru vazaria barra/log.
                    avisar_antes_resumo(erro_texto, atalho=atalho)
                    dados_dono = _json_da_saida(saida)
                    agregar_json(agregado, dados_dono)
                    motivo_stderr = motivo_do_stderr(erro_texto)
                    detalhe = detalhe_do_json(dados_dono)
                    if dados_dono:
                        detalhes[id(item)] = detalhe
                        # Viaja no item: link direto que falha ganha
                        # objeto novo ao registrar e o resumo lê daqui.
                        item.dados["detalhe_atalho"] = detalhe
                    nome_aprendido = _texto_json(detalhe.get("nome"))
                    if nome_aprendido:
                        # Nome aprendido grava no item (sobrevive ao
                        # .falhou) e no nomes.json compartilhado.
                        item.dados["nome"] = nome_aprendido
                        chave = chave_do_link(item.link)
                        if chave is not None:
                            f.guardar_nome(f"{chave[0]}:{chave[1]}:{chave[2]}", nome_aprendido)
                        elif dono:
                            f.guardar_nome(f"{dono}:id:{item.link.strip().lower()}", nome_aprendido)
                    if dados_dono:
                        # Parcial gravado no item: o retry/simular
                        # seguinte sabe o que falta sem baixar nada.
                        f.guardar_detalhe(item, detalhe)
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
                    if atalho or atalho_json:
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
                        )
                    passo = min(5.0, restante)
                    (dormir or time.sleep)(passo)
                    restante -= passo
                    espera_demora.atualizar(proxima_em=restante)
                    vigia_padrao().tick()
                    f.marcar_ativo()
        if codigo == 0 and dono:
            concluidas.add(destino)
        if codigo and id(item) not in motivos:
            detalhe = detalhes.get(id(item), {})
            if eh_parcial(detalhe):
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
                prontas = _inteiro_json(detalhe["prontas"])
                total_faixas = _inteiro_json(detalhe["total"])
                motivos[id(item)] = (
                    f"parcial: {prontas}/{total_faixas} faixas prontas"
                    + (f"; faltou {', '.join(nomes_faltaram[:5])}" if nomes_faltaram else "")
                    + f" ({motivo})"
                )
            elif detalhe.get("login_expirado"):
                nome_programa = str(programas.info(dono)["nome"])
                motivos[id(item)] = (
                    f"login expirado no {nome_programa}: rode `udl login --em {dono}` e depois `udl retry`"
                )
            elif detalhe.get("motivo"):
                motivos[id(item)] = motivo_curto(detalhe.get("motivo"), codigo=codigo)
            elif motivo_stderr:
                motivos[id(item)] = motivo_stderr
            else:
                motivos[id(item)] = motivo_curto(codigo=codigo)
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
        print(resumo_texto(resultado, f, detalhes))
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
