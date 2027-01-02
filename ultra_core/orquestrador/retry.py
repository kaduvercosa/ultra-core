"""Modo retry do ``udl``: baixa de novo só o que faltou/falhou.

Desenho aprovado pelo Eduardo (2026-12-23): ``repetir`` só devolvia
o item falho para pendente e nada baixava até rodar o baixar de
novo; o ``retry`` faz os dois passos num comando só, sobre a fila
única compartilhada:

- só itens ``.falhou`` (parcial e falha total), na ordem original,
  um por vez, delegando ao programa dono do link com o perfil
  gravado no item; pendentes intocados (para eles, ``baixar @fila``);
- as prontas são puladas sem rebaixar pela verificação já-existe do
  dono -- o retry delega o link inteiro e quem sabe o que já está no
  disco é ele; arquivo apagado depois volta a baixar;
- completou, o item sai da fila; faltou/falhou de novo, continua
  ``.falhou`` atualizado com a falta e o motivo real em pt-BR (JSON
  parcial do dono lido mesmo com código 1, nunca só ID nem "saiu com
  código 1") e tentativas incrementadas;
- uma passada por item/comando, sem loop infinito: se ainda faltar,
  o resumo diz para rodar ``udl retry`` de novo depois;
- sem falha nenhuma: ``Nenhuma falha para repetir.`` e código 0;
- login expirado ou programa dono ausente: o item fica falho com a
  instrução e os outros seguem; outro consumidor ativo: avisa e sai
  sem mexer; Ctrl+C devolve o item atual a falho, sem perder os
  demais;
- banner em telas de no máximo 32 caracteres (``Retry 1/3 · nome``,
  ``Retry · falta 1 faixa``) via ``ULTRA_DL_FILA_MODO=retry`` +
  posição entre os falhos para o dono prefixar, e andamento gravado
  no mesmo desenho para o ``listar``; durante a delegação quem
  emite é o dono, com o progresso escalonado dele (``[01/10] Nome
  - Etapa``, etapa inteira, Pronta/Falha sem descarte) -- o núcleo
  não sobrescreve o andamento nem zera o anel cumulativo;
- resultado do Atalho (``--atalho``) é só o resumo total do retry
  em texto puro, sem barra/aviso/log intermediário em stdout/stderr;
  o JSON do dono é canal interno capturado (``--atalho-json`` só
  quando o programa pai pede, como no baixar).

Os irmãos implementam o mesmo contrato nas portas deles
(``qobuz-dl retry``/``tidal-dl retry``/``deezer-dl retry`` sobre a mesma fila, baixando
os próprios nativamente e delegando os dos outros assim), usando o
consumidor de falhos e os títulos de :mod:`ultra_core.fila`.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterable

from ultra_core import _partida
from ultra_core.fila import (
    ATIVO_VALIDADE_S,
    ENV_EXECUTADOS,
    ENV_MODO,
    ENV_POSICAO,
    ENV_SESSAO,
    MODO_RETRY,
    FilaCompartilhada,
    FilaOcupada,
    Item,
    Resultado,
    chave_do_link,
    chave_instrucao,
    consumir_falhos_sincrono,
    detalhe_incompleto,
    eh_tipo_colecao,
    etiqueta_do_tipo,
    motivo_do_detalhe,
    projetar_migracao,
    rotulo_com_nome,
    separar_instrucao,
    titulo_falta,
    titulo_retry,
)
from ultra_core.orquestrador import programas
from ultra_core.orquestrador.config import Config
from ultra_core.orquestrador.consumo import (
    AnelCumulativo,
    agregar_json,
    avisar_antes_resumo,
    comando_do_item,
    comando_login,
    config_do_item,
    detalhe_do_json,
    instrucoes_do_resumo,
    json_da_saida,
    motivo_do_stderr,
    resolver_dono,
)
from ultra_core.orquestrador.exceptions import ProgramaAusente
from ultra_core.plataforma import juntar_comando, notificar

__all__ = ["SEM_FALHA", "resumo_retry_texto", "retry_fila"]

SEM_FALHA = "Nenhuma falha para repetir."


def _nome_conhecido(fila: FilaCompartilhada, item: Item, detalhe: dict[str, object]) -> str:
    """Nome do item: JSON do dono, aprendido/cache/slug; ID é o último.

    Com vários itens e sem nome do link na raiz, o nome conhecido do
    link manda e os nomes dos itens entram como linhas seguintes
    (mesma regra do resumo do baixar/direto).
    """
    nome_link = str(detalhe.get("nome_link") or "")
    if nome_link:
        return nome_link
    nomes = detalhe.get("nomes")
    varios = isinstance(nomes, list) and len([n for n in nomes if str(n).strip()]) > 1
    conhecido = fila.nome_do_item(item)
    chave = chave_do_link(item.link)
    colecao = (chave is not None and eh_tipo_colecao(chave[1])) or eh_tipo_colecao(detalhe.get("tipo"))
    if conhecido and (varios or colecao):
        # Playlist/mix/artista sem nome próprio (mesmo um item só): o
        # conhecido manda, o álbum de dentro vira linha seguinte.
        return conhecido
    return str(detalhe.get("nome") or "") or conhecido


def _rotulo(fila: FilaCompartilhada, item: Item, detalhe: dict[str, object]) -> str:
    """``[ TIDAL · ÁLBUM ] KATSEYE — WILD`` (nome, não ID, quando há)."""
    nome = _nome_conhecido(fila, item, detalhe)
    chave = chave_do_link(item.link)
    if chave is not None and nome:
        return f"{etiqueta_do_tipo(chave[0], chave[1])} {nome}"
    return rotulo_com_nome(item.link, nome)


def _inteiro(detalhe: dict[str, object], chave: str) -> int:
    valor = detalhe.get(chave)
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else 0


def _duracao(segundos: float) -> str:
    total = int(segundos)
    if total < 1:
        return ""
    if total < 60:
        return f"{total} s"
    return f"{total // 60} min {total % 60:02d} s"


def _linha_item(
    fila: FilaCompartilhada,
    item: Item,
    detalhe: dict[str, object],
    *,
    completo: bool,
    duracao: float = 0.0,
) -> list[str]:
    """Bloco de um item no resumo: etiqueta, nome e o que aconteceu."""
    rotulo = _rotulo(fila, item, detalhe)
    novas = _inteiro(detalhe, "novas")
    ja_estavam = _inteiro(detalhe, "ja_estavam")
    prontas = _inteiro(detalhe, "prontas")
    total = _inteiro(detalhe, "total")
    faltaram_bruto = detalhe.get("faltaram")
    faltaram: list[object] = faltaram_bruto if isinstance(faltaram_bruto, list) else []
    parciais_bruto = detalhe.get("parciais")
    parciais: list[object] = parciais_bruto if isinstance(parciais_bruto, list) else []
    chave_item = chave_do_link(item.link)
    instrucoes = (
        []
        if completo
        else instrucoes_do_resumo(detalhe, item, item.programa or (chave_item[0] if chave_item else ""))
    )
    partes: list[str] = []
    if completo:
        if novas:
            partes.append(f"{novas} nova" if novas == 1 else f"{novas} novas")
        if ja_estavam:
            partes.append(f"{ja_estavam} já estava" if ja_estavam == 1 else f"{ja_estavam} já estavam")
        if not partes and total:
            partes.append(f"{total}/{total} faixas")
    else:
        if total and (prontas or detalhe_incompleto(detalhe)):
            # Limite inferior de prontas não é fração do total.
            if detalhe.get("contagem_completa") is False and prontas:
                partes.append(
                    f"pelo menos {prontas} pronta" if prontas == 1 else f"pelo menos {prontas} prontas"
                )
            else:
                partes.append(f"{prontas}/{total} faixas")
        # Incompleto só com contagens também diz quantas faltam,
        # mesmo sem a lista de faixas que faltaram. Contagem
        # parcial: a falta certa é a provada/informada (``falhas``),
        # não total menos soma parcial (playlist de 20 com álbum
        # 9/10 e outro sem contagem falta pelo menos 1, não 11).
        if detalhe.get("contagem_completa") is False:
            falta_contagem = len(faltaram) or _inteiro(detalhe, "falhas")
        else:
            falta_contagem = len(faltaram) or (
                total - prontas if detalhe_incompleto(detalhe) and total > prontas else 0
            )
        if falta_contagem:
            pelo_menos = "pelo menos " if detalhe.get("contagem_completa") is False else ""
            partes.append(
                f"falta {pelo_menos}{falta_contagem} faixa"
                if falta_contagem == 1
                else f"faltam {pelo_menos}{falta_contagem} faixas"
            )
        if parciais:
            partes.append(f"{len(parciais)} por completar")
        if novas:
            partes.append(f"{novas} nova" if novas == 1 else f"{novas} novas")
        if ja_estavam:
            partes.append(f"{ja_estavam} já estava" if ja_estavam == 1 else f"{ja_estavam} já estavam")
        if not faltaram and item.erro:
            # Cabeçalho leva só o diagnóstico da 1ª linha do erro:
            # comando embutido nela já vai na linha indentada da
            # instrução, sem duplicar -- inclusive cópia legada sem
            # as aspas do perfil com espaços, que é a mesma
            # instrução da linha com aspas (vale a colável).
            diagnostico, instrucao_primeira = separar_instrucao(item.erro.splitlines()[0])
            if instrucao_primeira and chave_instrucao(instrucao_primeira) in {
                chave_instrucao(separar_instrucao(linha)[1] or linha) for linha in instrucoes
            }:
                if diagnostico:
                    partes.append(diagnostico)
            elif diagnostico or instrucao_primeira:
                partes.append(item.erro.splitlines()[0])
    tempo = _duracao(duracao)
    if tempo:
        partes.append(tempo)
    sinal = "✓" if completo else "⚠"
    linhas = [f"{rotulo} {sinal}" + (f" · {' · '.join(partes)}" if partes else "")]
    # O desenho põe o sinal depois da etiqueta: "[ TIDAL · ÁLBUM ] ✓ nome".
    etiqueta, _, resto = rotulo.partition("] ")
    if resto:
        linhas[0] = f"{etiqueta}] {sinal} {resto}" + (f" · {' · '.join(partes)}" if partes else "")
    # Todos os nomes dos itens, não só o primeiro (playlist/mix/artista).
    principal = _nome_conhecido(fila, item, detalhe)
    nomes = detalhe.get("nomes")
    extras = []
    if isinstance(nomes, list):
        for bruto in nomes:
            nome = " ".join(str(bruto).split())
            if nome and nome != principal and nome not in extras:
                extras.append(nome)
    linhas.extend(f"    {nome}" for nome in extras[:10])
    if len(extras) > 10:
        linhas.append(f"    … e mais {len(extras) - 10} nome(s)")
    for falta in faltaram[:10]:
        if not isinstance(falta, dict):
            continue
        rotulo_faixa = str(falta.get("rotulo") or falta.get("nome") or "").strip()
        motivo = str(falta.get("motivo") or "").strip()
        texto = "falhou"
        if rotulo_faixa:
            texto += f": {rotulo_faixa}"
        if motivo:
            texto += f" — {motivo}"
        linhas.append(f"  {texto}")
    if len(faltaram) > 10:
        linhas.append(f"  e mais {len(faltaram) - 10} faixa(s) que faltaram")
    for parcial in parciais[:10]:
        if not isinstance(parcial, dict):
            continue
        rotulo_faixa = str(parcial.get("rotulo") or parcial.get("nome") or "").strip()
        motivo = str(parcial.get("motivo") or "").strip()
        texto = "incompleta"
        if rotulo_faixa:
            texto += f": {rotulo_faixa}"
        if motivo:
            texto += f" — {motivo}"
        linhas.append(f"  {texto}")
    if len(parciais) > 10:
        linhas.append(f"  e mais {len(parciais) - 10} faixa(s) por completar")
    if not completo:
        # Comando de reparo/login inteiro, do motivo do JSON E do
        # erro gravado sem duplicar, login antes do retry final.
        linhas.extend(f"    {linha}" for linha in instrucoes)
    return linhas


def resumo_retry_texto(
    resultado: Resultado,
    fila: FilaCompartilhada,
    detalhes: dict[int, dict[str, object]] | None = None,
    duracoes: dict[int, float] | None = None,
) -> str:
    """Resumo final do retry, só texto puro (Atalho e terminal).

    Primeira linha curta com o total real de faixas quando o dono
    informou (``✓ Retry · 13/13 faixas``), um bloco por item com
    programa/tipo/nome e, se ainda faltar, a indicação de rodar
    ``udl retry`` de novo depois.
    """
    detalhes = detalhes or {}
    duracoes = duracoes or {}
    concluidos = resultado.concluidos
    falharam = resultado.falharam
    prontas = sum(_inteiro(detalhes.get(id(item), {}), "prontas") for item in concluidos + falharam)
    total_faixas = sum(_inteiro(detalhes.get(id(item), {}), "total") for item in concluidos + falharam)
    if resultado.cancelado:
        primeira = "⚠ Retry interrompido"
        if concluidos:
            primeira += f": {len(concluidos)} link(s) completos"
    elif not falharam and total_faixas and prontas >= total_faixas:
        primeira = f"✓ Retry · {total_faixas}/{total_faixas} faixas"
    elif not falharam:
        primeira = f"✓ Retry · {len(concluidos)} link(s) completos"
    elif concluidos or prontas:
        primeira = "⚠ Retry parcial"
        if total_faixas and any(
            detalhes.get(id(item), {}).get("contagem_completa") is False for item in concluidos + falharam
        ):
            # Prontas é soma parcial de algum item: sem fração falsa.
            primeira += f": {len(concluidos)} de {resultado.links} link(s) completos"
        elif total_faixas:
            primeira += f" · {prontas}/{total_faixas} faixas"
        else:
            primeira += f": {len(concluidos)} de {resultado.links} link(s) completos"
    else:
        primeira = f"⚠ Retry · 0 de {resultado.links} link(s) completos"
    linhas = [primeira, ""]
    for item in concluidos:
        linhas.extend(
            _linha_item(
                fila,
                item,
                detalhes.get(id(item), {}),
                completo=True,
                duracao=duracoes.get(id(item), 0.0),
            )
        )
    for item in falharam:
        linhas.extend(
            _linha_item(
                fila,
                item,
                detalhes.get(id(item), {}),
                completo=False,
                duracao=duracoes.get(id(item), 0.0),
            )
        )
    if falharam and not resultado.cancelado:
        linhas.append("")
        linhas.append("rode `udl retry` de novo depois para tentar o que faltou.")
    elif resultado.cancelado:
        linhas.append("")
        linhas.append("O item interrompido continua falho: rode `udl retry` para tentar de novo.")
    return "\n".join(linhas)


def _falta_conhecida(item: Item) -> int:
    """Quantas faixas faltavam no parcial gravado (0 = desconhecido).

    Vale a maior falta certa conhecida: lista ``faltaram``, falhas
    provadas/informadas gravadas (álbum 9/10 dentro da playlist
    grava ``falhas`` 1 mesmo com contagem parcial) e, só com
    contagem completa, total menos prontas -- soma parcial de
    prontas não prova quantas faltam.
    """
    parcial = item.dados.get("parcial")
    if not isinstance(parcial, dict):
        return 0
    faltaram = parcial.get("faltaram")
    conhecidas = [len(faltaram) if isinstance(faltaram, list) else 0]
    falhas = parcial.get("falhas")
    if isinstance(falhas, int) and not isinstance(falhas, bool):
        conhecidas.append(falhas)
    total = parcial.get("total")
    prontas = parcial.get("prontas")
    if (
        parcial.get("contagem_completa") is not False
        and isinstance(total, int)
        and isinstance(prontas, int)
        and total > prontas
    ):
        conhecidas.append(total - prontas)
    return max(conhecidas)


def retry_fila(
    config: Config,
    *,
    fila: FilaCompartilhada | None = None,
    somente: int | None = None,
    atalho: bool = False,
    atalho_json: bool = False,
    simular: bool = False,
    flags_extras: Iterable[str] = (),
) -> int:
    """Retry da fila; no Atalho, fatal sem resumo não é vazio."""
    try:
        return _retry_fila_impl(
            config,
            fila=fila,
            somente=somente,
            atalho=atalho,
            atalho_json=atalho_json,
            simular=simular,
            flags_extras=flags_extras,
        )
    except (FilaOcupada, ValueError):
        raise
    except Exception as erro:  # fatal antes do resumo: texto, sem traceback
        if not atalho:
            raise
        motivo = motivo_do_stderr(str(erro)) or "falha sem detalhe do programa"
        print(f"⚠ Retry: não consegui concluir a rodada ({motivo})")
        return 1
    finally:
        if atalho:
            _partida.fechar()  # banner fecha no consumidor, após o resumo


def _retry_fila_impl(
    config: Config,
    *,
    fila: FilaCompartilhada | None = None,
    somente: int | None = None,
    atalho: bool = False,
    atalho_json: bool = False,
    simular: bool = False,
    flags_extras: Iterable[str] = (),
) -> int:
    """Baixa de novo só os falhos da fila, delegando ao dono de cada um.

    Devolve o código da rodada (0 sem falha/tudo completo, o primeiro
    erro se algo continuar falho, 130/143 se interrompido). Levanta
    ``FilaOcupada`` se outro consumidor já estiver rodando e
    ``ValueError`` se ``somente`` não apontar para um falho existente
    -- quem chama avisa em texto e sai, sem mexer na fila.
    """
    f = fila or FilaCompartilhada()
    extras = list(flags_extras)
    # Simular é só leitura: lista mesmo com outro consumidor ativo.
    if not simular and f.esta_ativo() and not f._sou_dono_ativo():
        raise FilaOcupada(
            "Outro download da fila já está rodando "
            f"(se ele foi encerrado, aguarde {ATIVO_VALIDADE_S:.0f} s)."
        )
    if simular:
        # Órfão de retry morto pelo sistema conta como falho na
        # lista, sem mover nada (simular é só leitura). Com outro
        # consumidor ativo, .andamento é download em curso, não
        # órfão: não entra nem muda a numeração.
        orfaos = (
            []
            if f.esta_ativo()
            else [item for item in f.em_andamento() if item.dados.get("origem_andamento") == MODO_RETRY]
        )
        # Simular projeta a migração em memória: a numeração é a
        # mesma do retry real, sem arquivar nem gravar nada.
        falhos_atuais = [i for i in f.todos_sem_migrar() if i.estado == "falhou"]
        projetados = [i for i in projetar_migracao(f) if i.estado == "falhou"]
        falhos = sorted(
            [*falhos_atuais, *projetados, *orfaos],
            key=lambda i: int(i.nome[:20]) if i.nome[:20].isdigit() else int(i.criado_em * 1e9),
        )
    else:
        # Sob posse: órfão de retry encerrado pelo sistema volta a
        # .falhou antes de contar/selecionar (senão o retry diria
        # "nenhuma falha" com o álbum ainda incompleto).
        f.adquirir_ativo()
        try:
            f._garantir_migracao()
            f.recuperar_andamento()
        finally:
            f.limpar_ativo()
        falhos = f.falhos()
    if not falhos:
        print(SEM_FALHA)
        if atalho and atalho_json:
            print(json.dumps({"ok": True, "links": 0, "falhas": 0}, ensure_ascii=False))
        return 0
    if somente is not None and not 1 <= somente <= len(falhos):
        raise ValueError(
            f"retry {somente} não existe: a fila tem {len(falhos)} falha(s) "
            f"(use udl retry 1..{len(falhos)} ou udl retry para todas)"
        )
    selecionados = [(somente, falhos[somente - 1])] if somente is not None else list(enumerate(falhos, 1))
    total = len(falhos)

    if simular:
        for posicao, item in selecionados:
            nome = f.nome_do_item(item)
            titulo = titulo_retry(posicao, total, nome)
            falta = _falta_conhecida(item)
            detalhe_falta = f" · {titulo_falta(falta).removeprefix('Retry · ')}" if falta else ""
            montado = comando_do_item(config, item, atalho=atalho, atalho_json=True, flags_extras=extras)
            if montado is None:
                dono = resolver_dono(config, item)
                if not dono:
                    print(f"{titulo}{detalhe_falta} · sem catálogo (continuaria falho)")
                else:
                    nome_programa = str(programas.info(dono)["nome"])
                    print(f"{titulo}{detalhe_falta} · {nome_programa} não instalado (continuaria falho)")
            elif atalho:
                print(f"{titulo}{detalhe_falta} · simulação")
            else:
                print(f"{titulo}{detalhe_falta} · {juntar_comando(montado[0])}")
        return 0

    agregado: dict[str, object] = {"ok": True}
    motivos: dict[int, str] = {}
    detalhes: dict[int, dict[str, object]] = {}
    duracoes: dict[int, float] = {}
    # Anel cumulativo do retry: nunca zera entre falhos (timeout
    # do Atalho); base ao delegado, fim dele como piso do próximo.
    anel = AnelCumulativo()

    def baixar(item: Item, posicao: int, total_falhos: int) -> int:
        # Perfil efetivo vira parte do pedido: falho sem perfil num
        # retry --perfil casa delega/grava como casa (igual ao baixar).
        if not item.perfil:
            item.perfil = config.perfil
        comeco = time.monotonic()
        nome = f.nome_do_item(item)
        falta = _falta_conhecida(item)
        # Dry-run guardado no item/rodada/config é simulação:
        # sem andamento nem canal de telas, só o resumo.
        dono_inicial = resolver_dono(config, item)
        flags_config_iniciais = config_do_item(config, item).flags(dono_inicial) if dono_inicial else []
        simulando = "--dry-run" in (*extras, *item.flags, *flags_config_iniciais)
        # Banner ≤ 32: posição entre os falhos + nome; o andamento
        # guarda também a tela do que falta, quando conhecida.
        if not simulando:
            f.gravar_andamento(
                titulo_retry(posicao, total_falhos, nome),
                titulo_falta(falta) if falta else nome,
                programa=dono_inicial or item.programa,
                posicao=f"{posicao}/{total_falhos}",
                modo=MODO_RETRY,
            )
        if not atalho:
            print(titulo_retry(posicao, total_falhos, nome))
            if falta:
                print(titulo_falta(falta))
        dono_flags = resolver_dono(config, item)
        # Validação pela config efetiva do item (perfil gravado):
        # flags extras de `casa` valem mesmo no retry sem --perfil.
        efetiva = config_do_item(config, item)
        fontes_flags = (
            ("do item", item.flags),
            ("do comando", extras),
            (f"da configuração (flags_{dono_flags})", efetiva.flags(dono_flags) if dono_flags else []),
        )
        flag_bloqueada = next(
            (
                (flag, fonte)
                for fonte, flags_fonte in fontes_flags
                for flag in flags_fonte
                if flag in ("--help", "-h", "--version", "-V")
            ),
            None,
        )
        if flag_bloqueada is not None:
            flag, fonte = flag_bloqueada
            motivos[id(item)] = f"flag {flag} {fonte} não baixa: remova a flag e rode udl retry de novo"
            avisar_antes_resumo(f"[!] {motivos[id(item)]}", atalho=atalho)
            duracoes[id(item)] = time.monotonic() - comeco
            return 2
        # Flags da rodada viram parte do pedido gravado: se faltar
        # de novo, o próximo retry repete o mesmo pedido.
        if extras and item.flags[-len(extras) :] != extras:
            item.flags = [*item.flags, *extras]
        dono = resolver_dono(config, item)
        montado = comando_do_item(config, item, atalho=atalho, atalho_json=True)
        if montado is None:
            if not dono:
                motivos[id(item)] = (
                    "ID/ISRC sem catálogo: configure id_padrao/isrc_padrao "
                    "(udl config set) ou remova e adicione com --em qobuz|tidal"
                )
            else:
                # Dono ausente: continua falho com a instrução e o
                # retry segue para os demais falhos.
                motivos[id(item)] = programas.motivo_ausente(dono, efetiva)
                avisar_antes_resumo(f"[!] {programas.diagnostico_ausente(dono, efetiva)}", atalho=atalho)
                duracoes[id(item)] = time.monotonic() - comeco
                return 1
            avisar_antes_resumo(f"[!] {motivos[id(item)]}", atalho=atalho)
            duracoes[id(item)] = time.monotonic() - comeco
            return 1
        comando, base, ambiente_resolucao = montado
        ambiente = {
            ENV_SESSAO: "1",
            ENV_POSICAO: f"{posicao}/{total_falhos}",
            # Executados: `retry 1` roda 1 de 1, mesmo com 2 falhos
            # (a POSICAO 1/2 fica só p/ o título `Retry 1/2`).
            ENV_EXECUTADOS: f"{1 if somente is not None else posicao}/{len(selecionados)}",
            ENV_MODO: MODO_RETRY,
            **ambiente_resolucao,
            # Reserva conta os falhos selecionados da rodada.
            **anel.ambiente(posicao if somente is None else 1, len(selecionados)),
        }
        try:
            # Captura sempre: o resumo do retry precisa do JSON do
            # dono (novas/já estavam/falta/motivo), inclusive no
            # terminal e inclusive com código 1 de parcial. No
            # terminal avisos/erros do dono saem no stderr; no Atalho
            # o resultado final é só o resumo do retry.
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
        except ProgramaAusente as erro:
            motivos[id(item)] = str(erro)
            avisar_antes_resumo(f"[!] {erro}", atalho=atalho)
            duracoes[id(item)] = time.monotonic() - comeco
            return 1
        duracoes[id(item)] = time.monotonic() - comeco
        # Atalho: stderr do dono só alimenta o motivo sanitizado.
        avisar_antes_resumo(erro_texto, atalho=atalho)
        dados_dono = json_da_saida(saida)
        agregar_json(agregado, dados_dono)
        chave_link = chave_do_link(item.link)
        detalhe = detalhe_do_json(dados_dono, tipo_link=chave_link[1] if chave_link else "")
        anel.registrar(dados_dono, detalhe)
        detalhes[id(item)] = detalhe
        if detalhe.get("nome") or detalhe.get("faltaram") or detalhe.get("total"):
            f.guardar_detalhe(item, detalhe)
        if codigo == 0 and detalhe_incompleto(detalhe):
            # Saiu 0 mas o JSON diz que faltou (inclusive contagens
            # conhecidas prontas<total, sem falhas/faltaram):
            # continua falho p/ retry, nunca completo fingido nem
            # removido da fila (mesma regra única do baixar/direto).
            codigo = 1
        if codigo and not _cancelado(codigo):
            nome_programa = str(programas.info(dono)["nome"])
            if detalhe.get("login_expirado"):
                motivos[id(item)] = (
                    f"login expirado no {nome_programa}: "
                    f"rode `{comando_login(dono, item.perfil)}` e depois `udl retry`"
                )
            elif detalhe.get("faltaram") or detalhe.get("motivo") or detalhe_incompleto(detalhe):
                motivos[id(item)] = motivo_do_detalhe(detalhe, nome_programa)
            elif motivo_do_stderr(erro_texto):
                motivos[id(item)] = motivo_do_stderr(erro_texto)
            else:
                motivos[id(item)] = motivo_do_detalhe(detalhe, nome_programa)
        return codigo

    resultado = consumir_falhos_sincrono(
        baixar,
        f,
        somente=somente,
        eh_cancelamento=_cancelado,
        motivo_falha=lambda item, _codigo: motivos.get(id(item), item.erro),
    )
    resultado.agregado = agregado
    print(resumo_retry_texto(resultado, f, detalhes, duracoes))
    if atalho and atalho_json:
        final = dict(agregado)
        final["ok"] = bool(agregado.get("ok", True)) and resultado.ok
        final["links"] = resultado.links
        final["concluidos"] = len(resultado.concluidos)
        final["falhas"] = len(resultado.falharam)
        final["falharam"] = [item.link for item in resultado.falharam]
        print(json.dumps(final, ensure_ascii=False))
    if not atalho:
        notificar(
            "ultra-dl: retry concluído",
            f"{len(resultado.concluidos)} item(ns) completos, "
            f"{len(resultado.falharam)} ainda falho(s) na fila.",
            habilitado=config.notificar,
        )
    return resultado.codigo


def _cancelado(codigo: int) -> bool:
    """130/143 só cancelam o retry se o sinal chegou no consumidor."""
    return codigo in (130, 143) and programas.cancelado_por_sinal()
