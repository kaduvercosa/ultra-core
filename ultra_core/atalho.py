"""Telas do banner do Atalho iOS em 32 caracteres (desenho aprovado).

O banner do iOS (Long Command do a-Shell, comando ``progress``) tem
uma linha de título: toda tela daqui tem no máximo ``TITULO_MAX``
(32) caracteres Unicode, conferida por teste de propriedade com
nomes longos/Unicode -- não é truncamento na marra no fim.

Regras do desenho (Eduardo, 2026-12-23; progresso escalonado
aprovado em 2026-12-25):

- com evento real de etapa, o banner é ESCALONADO, igual ao
  terminal: ``[01/10] Blue Moon - Download`` e depois ``Capa``,
  ``Letra``, provedor + sincronia numa tela só
  (``LRCRED - sincronizada``, nunca fonte e sync em telas
  separadas), ``Tags``, ``Pronta ✓`` -- nome da música no lugar
  de ``Faixa 01``, nome longo cortado com ``…`` e etapa sempre
  inteira, tudo em até 32
  caracteres. Paralelo usa buffer ordenado por item: as etapas
  completas de uma faixa/vídeo antes das do próximo, na ordem
  total do álbum/playlist/fila (numeração geral no misto), 1 s
  por tela, sem intercalar e sem descartar/coalescer etapa --
  ``Pronta ✓``/``Falha`` na ordem do item, e o download não
  espera o banner. O ``%`` mora só no anel (a tela de
  Download da faixa ativa pode levá-lo quando quem emite sabe);
  nome do álbum só no início/resumo, quando aplicável;
- sem evento de etapa, vale o desenho anterior: prioridade fixa
  posição na fila (só com mais de 1 link) > progresso >
  falha/espera > nome > etapa detalhada; ``Fila 1/1 ·`` e
  ``Álbum 1/1`` saem, liberando espaço para nome/progresso;
- nome ``artista — título`` com orçamento dividido entre as partes
  e reticências no meio de cada parte quando preciso (artista longo
  nunca come o título inteiro);
- etapa sai de um mapa curto conhecido (fases canônicas em pt-BR),
  nunca da linha crua do terminal truncada; mensagem desconhecida
  cai na fase genérica;
- rotação em ordem fixa, ``ROTACAO_S`` (2,5 s) por tela, com o
  progresso como tela-casa (metade do tempo): progresso -> nome ->
  progresso -> etapa. Falha (parada ``AVISO_S`` = 8 s), espera/retry
  com contagem e travamento preemptam a rotação na hora;
- sequencial (1 em voo): existe a faixa atual, mostrada com número,
  nome e o ``%`` dela. Paralelo sem evento escalonado: agregado,
  contagem em voo por fase, última pronta rotulada como pronta e
  falhas na tela de progresso. Com 1 em voo vale o sequencial mesmo
  se a configuração permitir mais;
- heartbeat/"processando a fila" é só do Atalho (banner), nunca do
  terminal; o resultado devolvido ao Atalho continua só o resumo
  total em texto puro e o JSON do programa dono é canal interno
  capturado entre programas;
- atual nunca maior que total na tela: posição no álbum e
  posição/total do lote/fila são contagens separadas, e par
  inconsistente (ex.: faixa 8 do álbum com total 1 da fila/link
  único, ``08/01``) perde o total/prefixo inconsistente em vez de
  clampar o atual -- a tela mostra ``[08]``/``08``, nunca ``08/01``.

Módulo puro (só biblioteca padrão): os irmãos (qobuz/tidal/deezer) emitem
o banner escalonado no ``atalho.py`` deles -- inclusive delegados,
em sessão externa -- e o núcleo, como orquestrador, não emite
banner por cima: passa sessão/posição/modo/base do anel ao dono,
preserva a tela escalonada no andamento compartilhado sem cortar
a etapa (sem intercalar por cima do buffer ordenado do dono) e
agrega só o resumo final (ver
``ultra_core.orquestrador.consumo``). As primitivas escalonadas
daqui (``tela_etapa_escalonada``/``FilaTelasEtapa``) são o desenho
compartilhado desse formato.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

__all__ = [
    "AVISO_S",
    "ETAPAS_ESCALONADAS",
    "ETAPA_MAX",
    "ROTACAO_S",
    "TELA_ETAPA_S",
    "TITULO_MAX",
    "EstadoBanner",
    "FilaTelasEtapa",
    "TelaEtapa",
    "cortar_meio",
    "etapa_curta",
    "etapa_escalonada",
    "etapa_letra",
    "motivo_curto",
    "nome_curto",
    "nomes_estaveis",
    "prefixo_download",
    "prefixo_fila",
    "tela_do_ciclo",
    "tela_em_voo",
    "tela_espera",
    "tela_etapa",
    "tela_etapa_escalonada",
    "tela_faixa_atual",
    "tela_falha",
    "tela_nome",
    "tela_progresso",
    "tela_ultima_pronta",
    "tela_varios_albuns",
    "telas_banner",
    "titulo_andamento",
]

TITULO_MAX = 32  # o banner do iOS corta em ~32 caracteres
ETAPA_MAX = 32
ROTACAO_S = 2.5  # tempo de cada tela da rotação (antes 3 s)
AVISO_S = 8.0  # quanto tempo uma falha fica parada no banner
TELA_ETAPA_S = 1.0  # tempo mínimo de cada tela da fila escalonada

_SEPARADOR = " — "


def _limpo(texto: object) -> str:
    """Texto de uma linha só, sem controle/ANSI, espaços colapsados."""
    bruto = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", str(texto or ""))
    bruto = re.sub(r"[\x00-\x1f\x7f]", " ", bruto)
    return " ".join(bruto.split())


def cortar_meio(texto: object, limite: int = TITULO_MAX) -> str:
    """Corta no meio com ``…``, preservando começo e fim.

    ``Tyler, The Creator — Chromakopia`` em 27 vira
    ``Tyler, The C… — Chromakopia``-like: o fim (título) sobrevive.
    Limite menor que 1 devolve vazio; o resultado nunca passa do
    limite em caracteres Unicode.
    """
    limpo = _limpo(texto)
    if limite <= 0:
        return ""
    if len(limpo) <= limite:
        return limpo
    if limite == 1:
        return "…"
    sobra = limite - 1  # espaço para as reticências
    inicio = (sobra + 1) // 2
    fim = sobra - inicio
    esquerda = limpo[:inicio].rstrip()
    direita = limpo[len(limpo) - fim :].lstrip() if fim else ""
    return f"{esquerda}…{direita}"[:limite]


def _cortar_fim(texto: str, limite: int) -> str:
    if limite <= 0:
        return ""
    if len(texto) <= limite:
        return texto
    if limite == 1:
        return "…"
    return texto[: limite - 1].rstrip() + "…"


def nome_curto(nome: object, limite: int = TITULO_MAX, *, artista: str = "", titulo: str = "") -> str:
    """``artista — título`` cabendo no limite, orçamento dividido.

    Com as duas partes, cada uma ganha metade do orçamento (a sobra
    de quem não usa vai para a outra) e corta no meio; artista longo
    não come o título. Sem separador, corta no meio do nome inteiro.
    """
    if artista or titulo:
        partes = [_limpo(artista), _limpo(titulo)]
    else:
        texto = _limpo(nome)
        if _SEPARADOR.strip() in texto:
            esquerda, _, direita = texto.partition(_SEPARADOR.strip())
            partes = [esquerda.strip(), direita.strip()]
        else:
            partes = [texto, ""]
    partes = [parte for parte in partes if parte]
    if not partes:
        return ""
    if len(partes) == 1:
        return cortar_meio(partes[0], limite)
    disponivel = limite - len(_SEPARADOR)
    if disponivel < 3:  # sem espaço para as duas: o título manda
        return cortar_meio(partes[1], limite)
    metade = disponivel // 2
    orcamentos = [disponivel - metade, metade]
    # Quem não usa a metade devolve a sobra para a outra parte.
    for indice in (0, 1):
        sobra = orcamentos[indice] - len(partes[indice])
        if sobra > 0:
            orcamentos[1 - indice] += sobra
            orcamentos[indice] -= sobra
    # Dentro de cada parte o corte é no fim dela (``Tyler, The C…``):
    # o corte "no meio" é o do nome inteiro, que preserva o título.
    resultado = _SEPARADOR.join(
        _cortar_fim(parte, orcamento) for parte, orcamento in zip(partes, orcamentos, strict=True)
    )
    return resultado[:limite]


def prefixo_fila(indice: int, total: int) -> str:
    """``Fila 2/5 · `` só quando informa; ``Fila 1/1 · `` sai.

    Índice maior que o total é contagem misturada (faixa do álbum
    contra total da fila): o prefixo sai em vez de mostrar ``8/1``.
    """
    if total > 1 and 1 <= indice <= total:
        return f"Fila {indice}/{total} · "
    return ""


def prefixo_download(indice: int, total: int) -> str:
    """``Download 1/2 · `` do direto do Atalho, sem dizer que é fila.

    Mesma regra do ``prefixo_fila``: posição só com mais de 1 link
    direto na rodada; link único fica sem prefixo e o nome manda.
    Índice maior que o total também sai (contagem misturada).
    """
    if total > 1 and 1 <= indice <= total:
        return f"Download {indice}/{total} · "
    return ""


def _com_prefixo(prefixo: str, corpo: str, limite: int = TITULO_MAX) -> str:
    if not prefixo:
        return cortar_meio(corpo, limite)
    return prefixo + cortar_meio(corpo, limite - len(prefixo))


def tela_progresso(
    *,
    feitas: int = 0,
    total: int = 0,
    nome: str = "",
    tipo: str = "Álbum",
    indice_fila: int = 0,
    total_fila: int = 0,
    falhas: int = 0,
    paralelo: bool = False,
) -> str:
    """Tela-casa: progresso agregado (e falha, que não some da tela).

    Sequencial com nome: ``Álbum 12/13 · KATSEYE``. Paralelo:
    ``Fila 2/5 · 12/13 prontas`` / ``12/13 prontas · ⚠ 1 falha``.
    Sem total conhecido, o nome (ou o tipo) segura a tela.
    """
    prefixo = prefixo_fila(indice_fila, total_fila)
    if total > 0 and feitas > total:
        # Feitas além do total: o total não é deste lote (ex.: total
        # 1 da fila contra faixas do álbum). Mostra as feitas sem o
        # total inconsistente, nunca "8/1 prontas" nem clamp.
        if paralelo or falhas:
            corpo = f"{feitas} prontas"
            if falhas:
                corpo += f" · ⚠ {falhas} {'falha' if falhas == 1 else 'falhas'}"
            return _com_prefixo(prefixo, corpo)
        rotulo = _limpo(tipo) or "Álbum"
        base = f"{rotulo} {feitas}"
        if nome:
            artista = _limpo(nome).partition(_SEPARADOR.strip())[0].strip()
            disponivel = TITULO_MAX - len(prefixo) - len(base) - 3
            if disponivel >= 4 and artista:
                return f"{prefixo}{base} · {cortar_meio(artista, disponivel)}"
        return _com_prefixo(prefixo, base)
    if total == 1 and not falhas:
        # Álbum/faixa única: "Álbum 1/1" não informa; o nome manda.
        if nome:
            return prefixo + nome_curto(nome, TITULO_MAX - len(prefixo))
        return _com_prefixo(prefixo, f"{_limpo(tipo) or 'Álbum'} · baixando")
    if total > 0:
        if paralelo or falhas:
            corpo = f"{feitas}/{total} prontas"
            if falhas:
                corpo += f" · ⚠ {falhas} {'falha' if falhas == 1 else 'falhas'}"
            return _com_prefixo(prefixo, corpo)
        rotulo = _limpo(tipo) or "Álbum"
        base = f"{rotulo} {feitas}/{total}"
        if nome:
            artista = _limpo(nome).partition(_SEPARADOR.strip())[0].strip()
            disponivel = TITULO_MAX - len(prefixo) - len(base) - 3
            if disponivel >= 4 and artista:
                return f"{prefixo}{base} · {cortar_meio(artista, disponivel)}"
        return _com_prefixo(prefixo, base)
    if nome:
        return prefixo + nome_curto(nome, TITULO_MAX - len(prefixo))
    return _com_prefixo(prefixo, f"{_limpo(tipo) or 'Álbum'} · lendo o link")


def tela_nome(nome: str, *, indice_fila: int = 0, total_fila: int = 0) -> str:
    """Tela de nome: ``KATSEYE — WILD``, corte no meio por parte."""
    prefixo = prefixo_fila(indice_fila, total_fila)
    return prefixo + nome_curto(nome, TITULO_MAX - len(prefixo))


def tela_faixa_atual(numero: int, total: int, nome: str = "", percentual: int | None = None) -> str:
    """Sequencial: ``07/13 · Hootie Frutti · 62%`` (o % é dela).

    Número maior que o total (faixa 8 do álbum, total 1 da fila):
    o total inconsistente sai e fica ``08 · nome`` -- nunca ``08/1``.
    """
    base = f"{numero:02d}/{total}" if 0 < total >= numero else f"{numero:02d}"
    sufixo = ""
    if percentual is not None:
        sufixo = f" · {max(0, min(100, int(percentual)))}%"
    if nome:
        disponivel = TITULO_MAX - len(base) - len(sufixo) - 3
        if disponivel >= 4:
            return f"{base} · {nome_curto(nome, disponivel)}{sufixo}"
    return cortar_meio(base + sufixo)


# Mapa curto de fases canônicas: chave -> texto do banner. A etapa
# nunca é a linha crua do terminal; o que não casa cai na genérica.
_FASES: dict[str, str] = {
    "lendo_link": "Lendo o link",
    "lendo": "Lendo o link",
    "consultando": "Consultando o catálogo",
    "apple": "Consultando Apple · capa",
    "capa": "Buscando capa",
    "letra": "Buscando letra",
    "tags": "Gravando tags",
    "baixando": "Baixando",
    "convertendo": "Convertendo",
    "replaygain": "Medindo volume",
    "login": "Conferindo login",
    "esperando": "Esperando a rede",
    "generica": "Baixando",
}

# Palavras que reconhecem a fase numa mensagem qualquer (pt/en).
_PISTAS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("apple", ("apple",)),
    ("letra", ("letra", "lyric", "lrclib", "musixmatch", "genius")),
    ("capa", ("capa", "cover", "artwork")),
    ("tags", ("tag", "metadado", "metadata")),
    ("replaygain", ("replaygain", "volume")),
    ("convertendo", ("convert", "ffmpeg", "flac", "mp3", "m4a")),
    ("login", ("login", "sessao", "sessão", "autentic")),
    ("consultando", ("consult", "buscando album", "buscando álbum", "catalogo", "catálogo")),
    ("lendo_link", ("lendo o link", "lendo link", "resolvendo")),
    ("esperando", ("esperando", "aguardando", "retry", "tentativa")),
    ("baixando", ("baixando", "download", "bytes")),
)


def _sem_acento(texto: str) -> str:
    return "".join(
        caractere
        for caractere in unicodedata.normalize("NFKD", texto.lower())
        if not unicodedata.combining(caractere)
    )


def etapa_curta(
    fase: object = "",
    *,
    faixa: int = 0,
    feitas: int = 0,
    total: int = 0,
    programa: str = "",
) -> str:
    """Etapa do mapa curto: ``Buscando letra · faixa 07``.

    ``fase`` é a chave canônica ou uma mensagem qualquer (reconhecida
    pelas pistas); desconhecida vira a fase genérica, sem truncar
    texto cru. ``programa`` nomeia a espera (``Tidal lento``).
    """
    bruto = _limpo(fase)
    chave = _sem_acento(bruto).replace(" ", "_").replace("-", "_")
    if chave not in _FASES:
        texto = _sem_acento(bruto)
        chave = "generica"
        for candidata, pistas in _PISTAS:
            if any(pista in texto for pista in pistas):
                chave = candidata
                break
    base = _FASES[chave]
    if chave == "esperando" and programa:
        base = f"⚠ {_limpo(programa).capitalize()} lento"
    if faixa > 0:
        detalhe = f"faixa {faixa:02d}"
    elif 0 < total >= feitas:
        detalhe = f"{feitas}/{total}"
    else:
        detalhe = ""
    if detalhe and len(base) + 3 + len(detalhe) <= TITULO_MAX:
        return f"{base} · {detalhe}"
    return cortar_meio(base)


def tela_etapa(
    fase: object = "",
    *,
    faixa: int = 0,
    feitas: int = 0,
    total: int = 0,
    programa: str = "",
) -> str:
    """Tela de etapa (mapa curto), já no limite do banner."""
    return etapa_curta(fase, faixa=faixa, feitas=feitas, total=total, programa=programa)


def tela_espera(
    *,
    programa: str = "",
    tentativa: int = 0,
    tentativas: int = 0,
    segundos: int = 0,
) -> str:
    """Espera/retry preempta: ``⚠ Tidal lento · tenta 2/5``."""
    if segundos > 0:
        return cortar_meio(f"Nova tentativa em {segundos} s")
    nome = _limpo(programa).capitalize() or "Rede"
    if 0 < tentativa <= tentativas:
        return cortar_meio(f"⚠ {nome} lento · tenta {tentativa}/{tentativas}")
    return cortar_meio(f"⚠ {nome} lento · esperando")


def tela_falha(numero: int = 0, *, proxima: int = 0, nome: str = "") -> str:
    """Falha parada 8 s: ``⚠ 07 falhou · segue p/ 08``."""
    if numero > 0:
        base = f"⚠ {numero:02d} falhou"
        if proxima > 0:
            base += f" · segue p/ {proxima:02d}"
        return cortar_meio(base)
    if nome:
        return "⚠ " + nome_curto(nome, TITULO_MAX - 2)
    return "⚠ Falha · segue"


_FASES_VOO: tuple[tuple[str, str], ...] = (
    ("baixando", "baixando"),
    ("letra", "na letra"),
    ("capa", "na capa"),
    ("tags", "nas tags"),
    ("esperando", "esperando"),
    ("convertendo", "convertendo"),
)


def tela_em_voo(fases: Mapping[str, int]) -> str:
    """Paralelo: ``4 baixando · 1 na letra`` (fase com 0 não aparece)."""
    partes = [
        f"{int(fases.get(chave, 0))} {rotulo}"
        for chave, rotulo in _FASES_VOO
        if int(fases.get(chave, 0) or 0) > 0
    ]
    # Fases fora do mapa conhecido entram pelo nome curto delas.
    conhecidas = {chave for chave, _ in _FASES_VOO}
    for chave, quantidade in fases.items():
        if chave not in conhecidas and int(quantidade or 0) > 0:
            partes.append(f"{int(quantidade)} {_limpo(chave)}")
    if not partes:
        return "Baixando"
    texto = " · ".join(partes)
    while len(texto) > TITULO_MAX and len(partes) > 1:
        partes.pop()  # degrada pela última fase, sem cortar no meio
        texto = " · ".join(partes)
    return cortar_meio(texto)


def tela_ultima_pronta(numero: int, nome: str = "", *, faltam: int = 0) -> str:
    """Paralelo: última pronta rotulada -- ``✓ 07 Hootie · falta 1``."""
    base = f"✓ {numero:02d}" if numero > 0 else "✓ Pronta"
    sufixo = ""
    if faltam > 0:
        sufixo = f" · falta {faltam}" if faltam == 1 else f" · faltam {faltam}"
    if nome:
        disponivel = TITULO_MAX - len(base) - len(sufixo) - 1
        if disponivel >= 4:
            return f"{base} {nome_curto(nome, disponivel)}{sufixo}"
    return cortar_meio(base + sufixo)


def tela_varios_albuns(albuns: int, feitas: int, total: int, *, tipo: str = "álbuns") -> str:
    """Playlist/vários ativos: ``2 álbuns · 31/48 faixas``."""
    rotulo = _limpo(tipo) or "álbuns"
    if 0 < total >= feitas:
        return cortar_meio(f"{albuns} {rotulo} · {feitas}/{total} faixas")
    if feitas > 0:
        return cortar_meio(f"{albuns} {rotulo} · {feitas} faixas")
    return cortar_meio(f"{albuns} {rotulo} · baixando")


# -- progresso escalonado (nome da música + etapa inteira) ------------------
# Fase interna -> etapa curta e INTEIRA da tela escalonada. A letra
# entra como provedor + sincronia numa tela só (``etapa_letra``:
# ``LRCRED - sincronizada``), nunca fonte e sync separados; o
# desfecho (Pronta ✓/Falha/Já existia) entra como etapa livre.
ETAPAS_ESCALONADAS: dict[str, str] = {
    "baixando": "Download",
    "download": "Download",
    "capa": "Capa",
    "letra": "Letra",
    "letra_sync": "Letra - sincronizada",
    "sync": "Letra - sincronizada",
    "letra_sem_sync": "Letra - não sincronizada",
    "sem_sync": "Letra - não sincronizada",
    "sem_letra": "Sem letra",
    "traducao": "Tradução",
    "tags": "Tags",
    "convertendo": "Convertendo",
    "replaygain": "ReplayGain",
    "verificando": "Verificando",
    "pos": "Finalizando",
    "consultando": "Consultando",
    "lendo": "Lendo o link",
    "pronta": "Pronta ✓",
    "pronto": "Pronta ✓",
    "falha": "Falha",
    "ja_existia": "Já existia",
}


def etapa_escalonada(fase: object = "", etapa: object = "") -> str:
    """Etapa inteira da tela escalonada, do mapa ou da etapa livre.

    ``etapa`` livre (``LRCRED - sincronizada``, ``Pronta ✓``) manda
    quando vem; senão a fase canônica traduz pelo mapa; fase
    desconhecida sem etapa livre devolve vazio (sem evento, vale a
    rotação).
    """
    livre = _limpo(etapa)
    if livre:
        return livre
    chave = _sem_acento(_limpo(fase)).replace(" ", "_").replace("-", "_")
    return ETAPAS_ESCALONADAS.get(chave, "")


def etapa_letra(
    provedor: object = "",
    *,
    sincronizada: bool | None = None,
    traducao: bool = False,
    sem_letra: bool = False,
) -> str:
    """Etapa da letra: provedor + sincronia numa tela só.

    Correção de Eduardo (2026-12-25): nada de tela da fonte e
    outra do sync -- é ``LRCRED - sincronizada`` (ou ``Musixmatch
    - não sincronizada``), com ``+ tradução`` quando a letra vem
    traduzida e ``Sem letra`` quando não há letra. Provedor sai
    como quem emite nomeia (``LrcRed``, ``Musixmatch``...), sem o
    detalhe entre parênteses. Sincronia desconhecida não inventa:
    só o provedor (ou ``Letra``/``Tradução`` sem provedor).
    """
    if sem_letra:
        return "Sem letra"
    nome_provedor = _limpo(provedor).split(" (")[0].strip()
    base = nome_provedor or ("Tradução" if traducao else "Letra")
    if sincronizada is True:
        etapa = f"{base} - sincronizada"
    elif sincronizada is False:
        etapa = f"{base} - não sincronizada"
    else:
        etapa = base
    if traducao and nome_provedor:
        etapa = f"{etapa} + tradução" if sincronizada is not None else f"{base} - tradução"
    if len(etapa) > 27:
        # Etapa longa demais p/ identificar a faixa em 32 (nome
        # abreviado ou [01] curto): abrevia sincronia e, se ainda
        # passar, tradução -- provedor continua inteiro.
        etapa = etapa.replace("não sincronizada", "sem sync").replace("sincronizada", "sync")
        if len(etapa) > 27:
            etapa = etapa.replace("+ tradução", "+ trad.")
    return etapa


def _cabeca_escalonada(numero: object, total: int) -> str:
    """``[01/10]`` da tela escalonada (número já formatado passa).

    Par inconsistente perde o total: ``08/01`` (faixa do álbum
    contra total da fila/link único) e número 8 com total 1 viram
    ``[08]`` -- atual nunca maior que total na tela, sem clamp.
    Multidisco (``02.01``) não é par atual/total e passa como está.
    """
    texto = _limpo(numero).strip("[]")
    if not texto:
        return ""
    par = re.fullmatch(r"(\d+)/(\d+)", texto)
    if par:
        atual, total_texto = int(par.group(1)), int(par.group(2))
        if atual > total_texto:
            return f"[{atual:02d}]"
        return f"[{texto}]"
    if "." in texto:
        return f"[{texto}]"
    if texto.isdigit() and total > 0:
        if int(texto) > total:
            return f"[{int(texto):02d}]"
        largura = max(2, len(str(total)))
        return f"[{int(texto):0{largura}d}/{total}]"
    return f"[{texto}]"


_PREFIXO_POSICAO_RE = re.compile(r"^(?:Fila|Download|Retry) (\d+)/(\d+)(?: ·)?$")


def _prefixo_consistente(prefixo: str) -> str:
    """Prefixo de posição só com par consistente (``Fila 2/5``).

    ``Fila 8/1``/``Download 1/1``/``Retry 3/2`` são contagem
    misturada ou que não informa: o prefixo inteiro sai.
    """
    casamento = _PREFIXO_POSICAO_RE.match(prefixo.strip())
    if casamento:
        atual, total = int(casamento.group(1)), int(casamento.group(2))
        if total <= 1 or atual < 1 or atual > total:
            return ""
    return prefixo


def tela_etapa_escalonada(
    numero: object = "",
    total: int = 0,
    nome: object = "",
    etapa: object = "",
    *,
    fase: object = "",
    limite: int = TITULO_MAX,
    prefixo: str = "",
    percentual: int | None = None,
) -> str:
    """``[01/10] Blue Moon - Download`` em até ``limite`` caracteres.

    Nome longo corta com ``…`` (no meio, começo e fim sobrevivem) e
    a etapa sai sempre inteira. Prefixo de fila/download/retry não
    pode comer a identificação da faixa: se ele não deixa nem uma
    abreviação do nome, degrada para só a posição (``1/2 ·``) e,
    se ainda assim não couber, sai -- nome + etapa mandam. Sem nome
    conhecido, ``Faixa NN`` só como último recurso -- o desenho
    pede o nome da música. Etapa vazia devolve vazio: quem chama
    cai na rotação de sempre.
    """
    texto_etapa = etapa_escalonada(fase, etapa)
    if not texto_etapa:
        return ""
    if percentual is not None:
        texto_etapa = f"{texto_etapa} {max(0, min(100, int(percentual)))}%"
    limite = max(8, int(limite))
    prefixo_limpo = _prefixo_consistente(_limpo(prefixo))
    if prefixo_limpo and not prefixo_limpo.endswith("·"):
        prefixo_limpo += " ·"
    cabeca = _cabeca_escalonada(numero, total)
    nome_limpo = _limpo(nome)
    if not nome_limpo and cabeca:
        nome_limpo = f"Faixa {_limpo(numero).strip('[]').split('/')[0]}"
    # Orçamento: prefixo + cabeçalho + nome + " - " + etapa inteira.
    # Degradação antes de perder o nome: prefixo inteiro, só a
    # posição (1/2 ·), sem prefixo e, com etapa longa (provedor +
    # sincronizada), sem o cabeçalho [01/10] -- nome cortado com …
    # e etapa inteira mandam, a faixa continua identificada.
    posicao = re.search(r"\d+/\d+", prefixo_limpo)
    prefixos = [prefixo_limpo]
    if posicao:
        prefixos.append(f"{posicao.group(0)} ·")
    prefixos.append("")
    tentativas = [(prefixo_tentativa, cabeca) for prefixo_tentativa in dict.fromkeys(prefixos)]
    tentativas.append(("", ""))
    for prefixo_tentativa, cabeca_tentativa in tentativas:
        fixo = len(texto_etapa) + 3
        if prefixo_tentativa:
            fixo += len(prefixo_tentativa) + 1
        if cabeca_tentativa:
            fixo += len(cabeca_tentativa) + 1
        disponivel = limite - fixo
        if nome_limpo and disponivel >= 4:
            partes = [
                parte
                for parte in (prefixo_tentativa, cabeca_tentativa, cortar_meio(nome_limpo, disponivel))
                if parte
            ]
            return " ".join(partes) + f" - {texto_etapa}"
    partes = [parte for parte in (prefixo_limpo, cabeca) if parte]
    if partes and len(" ".join(partes)) + 3 + len(texto_etapa) <= limite:
        return " ".join(partes) + f" - {texto_etapa}"
    # Etapa longa sem espaço p/ nome (BetterLyrics sincronizada):
    # número curto identifica a faixa no paralelo (multidisco
    # preserva disco.faixa), etapa inteira; se nem assim couber,
    # abrevia só a sincronia/tradução, nunca o identificador.
    numero_curto = _limpo(numero).strip("[]").split("/")[0]
    partes_numero = numero_curto.split(".")
    if numero_curto and all(parte.isdigit() for parte in partes_numero):
        curta = "[" + ".".join(f"{int(parte):02d}" for parte in partes_numero) + "]"
        if len(curta) + 1 + len(texto_etapa) <= limite:
            return f"{curta} {texto_etapa}"
        etapa_curta = (
            texto_etapa.replace("não sincronizada", "sem sync")
            .replace("sincronizada", "sync")
            .replace("+ tradução", "+ trad.")
        )
        if len(curta) + 1 + len(etapa_curta) <= limite:
            return f"{curta} {etapa_curta}"
    if cabeca and len(cabeca) + 3 + len(texto_etapa) <= limite:
        return f"{cabeca} - {texto_etapa}"
    if len(texto_etapa) <= limite:
        return texto_etapa
    return cortar_meio(texto_etapa, limite)


@dataclass
class TelaEtapa:
    """Uma tela do buffer ordenado: nome da música + etapa inteira."""

    chave: str  # item (lançamento|id/posição) p/ ordenar e deduplicar
    numero: str = ""
    total: int = 0
    nome: str = ""
    etapa: str = ""
    fase: str = ""
    terminal: bool = False  # Pronta/Falha/Já existia: fecha o item
    criada_em: float = 0.0
    ordem: tuple[int, int, int, int] = (0, 0, 0, 0)  # ordem total do item
    seq: int = 0  # ordem do evento dentro do item


def _posicao_numero(numero: object) -> int:
    """Posição numérica do item: ``26/27``→26, ``01.01``→1001, ``7``→7."""
    texto = _limpo(numero).strip("[]")
    atual = texto.partition("/")[0]
    if atual.isdigit():
        return int(atual)
    disco, ponto, faixa = atual.partition(".")
    if ponto and disco.isdigit() and faixa.isdigit():
        return int(disco) * 1000 + int(faixa)
    return 0


@dataclass
class FilaTelasEtapa:
    """Buffer de telas escalonadas ordenado por item, na ordem total.

    Desenho de Eduardo (2026-12-25, substitui intercalar/coalescer):
    no paralelo os eventos chegam intercalados, mas o banner mostra
    as etapas completas de um item antes das do próximo, na ordem
    total do álbum/playlist/fila (numeração geral no misto, ex.:
    faixa 22 e vídeo 26 de 27), 1 s por tela, sem intercalar e sem
    descartar/coalescer etapa nenhuma -- o download não espera o
    banner, o buffer segura as telas do item posterior enquanto o
    anterior não termina e drena (``Pronta ✓``/``Falha`` na ordem
    do item). Repetição consecutiva da mesma etapa no mesmo item
    não duplica (enriquece a tela já enfileirada com nome/número);
    etapa repetida depois de outra volta a aparecer. Item que
    começou (ou foi registrado com ``registrar_item`` antes do
    pool, ainda preparando) e não tem terminal segura o banner na
    última etapa dele; ``limpar_link``/``liberar_itens`` solta essa
    barreira sem descartar tela (lançamento concluído/cancelado:
    o que já está no buffer drena na ordem). O avanço é de uma
    tela por chamada, então relógio que salta não pula etapa.
    """

    _telas: list[TelaEtapa] = field(default_factory=list)
    _atual: TelaEtapa | None = None
    _desde: float = 0.0
    _seq: int = 0
    _seq_lanc: int = 0
    _ordem_lancs: dict[str, int] = field(default_factory=dict)
    _ordem_itens: dict[str, tuple[int, int, int, int]] = field(default_factory=dict)
    _incompletos: dict[str, tuple[int, int, int, int]] = field(default_factory=dict)
    _seq_itens: dict[str, int] = field(default_factory=dict)
    _instancia_link: int = 0  # avança na troca de link (limpar_link)
    _encerrados: set[str] = field(default_factory=set)
    _ultima_etapa: dict[str, str] = field(default_factory=dict)
    _apelidos: dict[str, str] = field(default_factory=dict)

    # -- identidade e ordem -------------------------------------------------
    def _canonica(self, chave: str) -> str:
        """Chave canônica do item: ``1`` e ``album|1`` são o mesmo.

        Faixa avulsa anuncia sem pasta e depois com pasta (ou o
        contrário): sem unificar, o mesmo item viraria dois blocos
        e a barreira do incompleto travaria no fantasma.
        """
        if chave in self._apelidos:
            return self._apelidos[chave]
        if chave in self._ordem_itens:
            return chave
        id_item = chave.rsplit("|", 1)[-1]
        candidatas = [
            conhecida
            for conhecida in self._ordem_itens
            if conhecida.rsplit("|", 1)[-1] == id_item and ("|" not in chave or "|" not in conhecida)
        ]
        if len(candidatas) == 1:
            canonica = candidatas[0] if "|" in candidatas[0] else chave
            self._apelidos[chave] = canonica
            self._apelidos[candidatas[0]] = canonica
            if canonica != candidatas[0]:
                self._migrar(candidatas[0], canonica)
            return canonica
        return chave

    def _migrar(self, antiga: str, nova: str) -> None:
        """Move ordem/barreira/telas da chave sem pasta p/ a com pasta."""
        if antiga in self._ordem_itens:
            self._ordem_itens[nova] = self._ordem_itens.pop(antiga)
        if antiga in self._seq_itens:
            # Desempate estável acompanha a chave que ganhou pasta.
            self._seq_itens[nova] = self._seq_itens.pop(antiga)
        if antiga in self._incompletos:
            self._incompletos[nova] = self._incompletos.pop(antiga)
        if antiga in self._ultima_etapa:
            self._ultima_etapa[nova] = self._ultima_etapa.pop(antiga)
        if antiga in self._encerrados:
            self._encerrados.discard(antiga)
            self._encerrados.add(nova)
        # Instância registrada do item (não a global): fechar outro
        # lançamento por prefixo avança a global sem aposentar este.
        instancia_item = self._ordem_itens.get(nova, (self._instancia_link,))[0]
        for tela in [self._atual, *self._telas]:
            if tela is not None and tela.chave == antiga and tela.ordem[0] == instancia_item:
                tela.chave = nova

    def _ordem_item(
        self, chave: str, numero: object = "", ordem: int | str | tuple[int, ...] | list[int] | None = None
    ) -> tuple[int, int, int, int]:
        """Ordem total do item: instância do link, lançamento, posição.

        A instância do link vem primeiro: faixa do link seguinte
        (mesmo álbum, número menor) nunca passa na frente das
        telas pendentes do link anterior. ``ordem`` explícita
        (int = posição geral, ou tupla lançamento/posição) manda
        sobre a derivada do número; posição conhecida depois
        (número que chega tarde) corrige a ordem do item e das
        telas dele já no buffer. O último elemento é a sequência
        estável de registro do item: empate de ordem explícita
        entre itens diferentes não intercala as etapas deles.
        """
        if chave not in self._seq_itens:
            self._seq_itens[chave] = self._proximo_seq()
        seq_item = self._seq_itens[chave]
        conhecida = self._ordem_itens.get(chave)
        if ordem is not None:
            # Item já conhecido mantém a instância dele: fechar
            # outro lançamento (limpar_link com prefixo) não move
            # as telas pendentes deste p/ a instância nova.
            instancia = conhecida[0] if conhecida is not None else self._instancia_link
            if isinstance(ordem, (tuple, list)):
                partes = [int(parte) for parte in ordem[:2]]
                partes += [0] * (2 - len(partes))
                nova = (instancia, partes[0], partes[1], seq_item)
            else:
                nova = (instancia, 0, int(ordem), seq_item)
        elif conhecida is not None:
            posicao = _posicao_numero(numero)
            if posicao and conhecida[2] >= 10**9:
                nova = (conhecida[0], conhecida[1], posicao, seq_item)
            else:
                return conhecida
        else:
            lancamento = chave.rsplit("|", 1)[0] if "|" in chave else ""
            if lancamento not in self._ordem_lancs:
                self._seq_lanc += 1
                self._ordem_lancs[lancamento] = self._seq_lanc
            posicao = _posicao_numero(numero)
            nova = (self._instancia_link, self._ordem_lancs[lancamento], posicao or 10**9, seq_item)
        if conhecida is not None and nova != conhecida:
            for tela in [self._atual, *self._telas]:
                # Mesma chave em link anterior é outro item: a
                # correção não reordena as telas pendentes dele.
                if tela is not None and tela.chave == chave and tela.ordem[0] == conhecida[0]:
                    tela.ordem = nova
            if chave in self._incompletos:
                self._incompletos[chave] = nova
            self._telas.sort(key=lambda tela: (tela.ordem, tela.seq))
        self._ordem_itens[chave] = nova
        return nova

    def _proximo_seq(self) -> int:
        self._seq += 1
        return self._seq

    # -- entrada -------------------------------------------------------------
    def registrar_item(
        self, chave: str, *, numero: object = "", ordem: int | str | tuple[int, ...] | list[int] | None = None
    ) -> None:
        """Registra o item antes da 1ª etapa (pool/preparação).

        Item anterior ainda sem etapa já segura o banner: vídeo
        seguinte não aparece antes da faixa anterior terminar.
        Item já encerrado não volta a segurar (registro tardio).
        """
        canonica = self._canonica(str(chave or ""))
        ordem_item = self._ordem_item(canonica, numero, ordem)
        if canonica not in self._encerrados:
            self._incompletos.setdefault(canonica, ordem_item)

    def registrar_itens(self, itens: Iterable[object]) -> None:
        """Registra vários itens: tuplas ``(chave, numero)`` ou dicts."""
        for item in itens:
            if isinstance(item, Mapping):
                self.registrar_item(
                    str(item.get("chave") or item.get("id") or ""),
                    numero=item.get("numero") or item.get("posicao_geral") or "",
                    ordem=item.get("ordem"),
                )
            elif isinstance(item, (tuple, list)) and item:
                self.registrar_item(str(item[0]), numero=item[1] if len(item) > 1 else "")
            elif item:
                self.registrar_item(str(item))

    def enfileirar(
        self,
        chave: str,
        *,
        numero: object = "",
        total: int = 0,
        nome: object = "",
        etapa: object = "",
        fase: object = "",
        terminal: bool = False,
        agora: float = 0.0,
        provedor: object = "",
        sincronizada: bool | None = None,
        traducao: bool = False,
        sem_letra: bool = False,
        ordem: int | str | tuple[int, ...] | list[int] | None = None,
    ) -> bool:
        """Entra uma etapa no buffer ordenado; ``False`` se não virou tela.

        Letra com provedor/sincronia vira uma tela só
        (``LRCRED - sincronizada`` via ``etapa_letra``), nunca
        fonte e sync separados. ``numero`` é a numeração geral
        quando ela existe (``26/27`` no misto); ``ordem`` explícita
        desempata o que o número não diz.
        """
        if provedor or sincronizada is not None or traducao or sem_letra:
            texto_etapa = etapa_letra(
                provedor, sincronizada=sincronizada, traducao=traducao, sem_letra=sem_letra
            )
        else:
            texto_etapa = etapa_escalonada(fase, etapa)
        if not texto_etapa:
            return False
        canonica = self._canonica(str(chave or ""))
        ordem_item = self._ordem_item(canonica, numero, ordem)
        if terminal:
            self._incompletos.pop(canonica, None)
            self._encerrados.add(canonica)
        else:
            self._encerrados.discard(canonica)
            self._incompletos.setdefault(canonica, ordem_item)
        # Repetição consecutiva da mesma etapa: enriquece a tela que
        # já está no buffer/atual em vez de repetir a exibição.
        if self._ultima_etapa.get(canonica) == texto_etapa:
            for outra in reversed([self._atual, *self._telas]):
                if (
                    outra is not None
                    and outra.chave == canonica
                    and outra.etapa == texto_etapa
                    and outra.ordem[0] == ordem_item[0]
                ):
                    outra.numero = _limpo(numero) or outra.numero
                    outra.total = max(outra.total, max(0, int(total or 0)))
                    outra.nome = _limpo(nome) or outra.nome
                    outra.terminal = outra.terminal or bool(terminal)
                    return True
        self._ultima_etapa[canonica] = texto_etapa
        self._telas.append(
            TelaEtapa(
                chave=canonica,
                numero=_limpo(numero),
                total=max(0, int(total or 0)),
                nome=_limpo(nome),
                etapa=texto_etapa,
                fase=_sem_acento(_limpo(fase)).replace(" ", "_").replace("-", "_"),
                terminal=bool(terminal),
                criada_em=float(agora),
                ordem=ordem_item,
                seq=self._proximo_seq(),
            )
        )
        # Buffer ordenado: item anterior (e, dentro dele, evento
        # anterior) sempre na frente, tenha chegado quando for.
        self._telas.sort(key=lambda tela: (tela.ordem, tela.seq))
        return True

    def liberar_itens(self, prefixo: str = "") -> None:
        """Solta a barreira dos incompletos sem descartar tela.

        Lançamento concluído (ou troca de link/cancelamento)
        encerra os itens dele que nunca tiveram terminal: as
        telas que já estão no buffer drenam na ordem e o item
        seguinte entra. ``prefixo`` limita ao lançamento dele.
        """
        if prefixo:
            self._incompletos = {
                chave: ordem
                for chave, ordem in self._incompletos.items()
                if chave != prefixo and not chave.startswith(prefixo + "|")
            }
        else:
            self._incompletos = {}

    def limpar_link(self, prefixo: str = "") -> None:
        """Troca de link: libera a barreira, telas drenam na ordem.

        As identidades do link que acabou são aposentadas (sem
        retirar as telas já enfileiradas): a próxima faixa avulsa
        com a mesma chave inicial sem pasta é item novo, não
        reabre o anterior, e a instância do link avança p/ tela
        do link seguinte nunca passar na frente das pendentes
        deste, mesmo sendo do mesmo álbum com número menor.
        """
        self.liberar_itens(prefixo)
        aposentadas = {
            chave
            for chave in self._ordem_itens
            if not prefixo or chave == prefixo or chave.startswith(prefixo + "|")
        }
        for chave in aposentadas:
            self._ordem_itens.pop(chave, None)
            self._seq_itens.pop(chave, None)
            self._encerrados.discard(chave)
            self._ultima_etapa.pop(chave, None)
        self._apelidos = {
            apelido: canonica
            for apelido, canonica in self._apelidos.items()
            if apelido not in aposentadas and canonica not in aposentadas
        }
        if prefixo:
            self._ordem_lancs.pop(prefixo, None)
        else:
            self._ordem_lancs = {}
        self._instancia_link += 1

    @property
    def pendentes(self) -> int:
        return len(self._telas) + (1 if self._atual is not None else 0)

    @property
    def bloqueada(self) -> bool:
        """Há tela de item posterior esperando o anterior terminar."""
        if not self._telas or not self._incompletos:
            return False
        return self._telas[0].ordem > min(self._incompletos.values())

    def tela(self, agora: float, *, limite: int = TITULO_MAX, prefixo: str = "") -> str:
        """Tela atual do buffer ordenado (1 s por tela), ou ``""``.

        A próxima tela só sai se for do item incompleto mais antigo
        (ou de item anterior já encerrado, drenando); tela de item
        posterior fica no buffer e o banner fica na última etapa do
        item atual -- sem tela liberada, ``""`` (quem chama cai no
        desenho de espera, sem anunciar item posterior).
        """
        if self._atual is not None and agora - self._desde < TELA_ETAPA_S:
            return self._formatar(limite, prefixo)
        if self.bloqueada:
            mais_antigo = min(self._incompletos.values())
            if self._atual is not None and self._atual.ordem <= mais_antigo:
                return self._formatar(limite, prefixo)
            return ""
        if self._telas:
            self._atual = self._telas.pop(0)
            self._desde = agora
        if self._atual is None:
            return ""
        return self._formatar(limite, prefixo)

    def _formatar(self, limite: int, prefixo: str) -> str:
        assert self._atual is not None
        return tela_etapa_escalonada(
            self._atual.numero,
            self._atual.total,
            self._atual.nome,
            self._atual.etapa,
            limite=limite,
            prefixo=prefixo,
        )


_TITULO_ESCALONADO = re.compile(
    r"^(?P<prefixo>(?:Fila|Download|Retry) \d+/\d+ · )?"
    r"\[(?P<numero>\d+(?:[./]\d+)?)\] (?P<nome>.+?) - "
    r"(?P<etapa>[^-]+ - (?:(?:não )?sincronizada|sem sync|sync)(?: \+ (?:tradução|trad\.))?"
    r"|[^-]+ - tradução|[^-]+)$"
)
_TITULO_LETRA = re.compile(
    r"^(?P<prefixo>(?:Fila|Download|Retry) \d+/\d+ · )?"
    r"(?P<nome>.+?) - "
    r"(?P<etapa>[^-]+ - (?:(?:não )?sincronizada|sem sync|sync)(?: \+ (?:tradução|trad\.))?"
    r"|[^-]+ - tradução)$"
)


def titulo_andamento(titulo: object, limite: int = TITULO_MAX) -> str:
    """Título do andamento compartilhado em até ``limite`` caracteres.

    Tela escalonada (``[01/10] Nome - Etapa``, com prefixo de
    fila/download/retry quando houver) é reformatada com o nome
    cortado com ``…`` e a etapa inteira -- o corte no meio genérico
    mutilaria a etapa (``Pronta ✓`` virando resto de palavra) justo
    no canal que o ``listar`` mostra. ``Fila 1/1 ·``/``Download 1/1
    ·``/``Álbum 1/1 ·`` saem, como no banner. O resto corta no meio,
    preservando começo e fim.
    """
    texto = _limpo(titulo)
    texto = re.sub(r"^(?:Fila|Download|Álbum) \d+/1 · ", "", texto)
    # Par inconsistente já gravado (faixa 8 do álbum, total 1 da
    # fila): prefixo sai e [08/01] vira [08], mesmo cabendo no limite.
    prefixo_titulo = re.match(r"^(?:Fila|Download|Retry) (\d+)/(\d+) · ", texto)
    if prefixo_titulo and int(prefixo_titulo.group(1)) > int(prefixo_titulo.group(2)):
        texto = texto[prefixo_titulo.end() :]
    cabeca_titulo = re.match(r"^\[(\d+)/(\d+)\] ", texto)
    if cabeca_titulo and int(cabeca_titulo.group(1)) > int(cabeca_titulo.group(2)):
        texto = f"[{int(cabeca_titulo.group(1)):02d}] " + texto[cabeca_titulo.end() :]
    if len(texto) <= limite:
        return texto
    achado = _TITULO_ESCALONADO.match(texto)
    if not achado:
        # Sem cabeçalho [01/10] (etapa longa da letra já degradou):
        # nome - provedor - sincronizada também preserva a etapa.
        achado_letra = _TITULO_LETRA.match(texto)
        if achado_letra:
            return tela_etapa_escalonada(
                "",
                0,
                achado_letra.group("nome"),
                achado_letra.group("etapa").strip(),
                limite=limite,
                prefixo=(achado_letra.group("prefixo") or "").removesuffix(" · "),
            )
    if achado:
        numero = achado.group("numero")
        # "[01/10]" já traz o total; "[01]" solto idem.
        return tela_etapa_escalonada(
            numero,
            0,
            achado.group("nome"),
            achado.group("etapa").strip(),
            limite=limite,
            prefixo=(achado.group("prefixo") or "").removesuffix(" · "),
        )
    return cortar_meio(texto, limite)


# Motivo curto em pt-BR: o resumo nunca mostra "saiu com código 1".
_MOTIVOS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("429", "rate limit", "muitas requisicoes", "muitas requisições"), "limite de requisições (429)"),
    (("timeout", "timed out", "tempo esgotado", "demorou"), "tempo esgotado (rede)"),
    (("regiao", "região", "region", "not available in", "indisponivel na"), "indisponível na região"),
    (("login", "sessao expirada", "sessão expirada", "unauthorized", "401", "403"), "login expirado"),
    (("indisponivel", "indisponível", "not found", "404", "removido"), "indisponível no catálogo"),
    (("conexao", "conexão", "connection", "rede", "dns", "ssl", "eof"), "falha de rede"),
    (("espaco", "espaço", "disk full", "no space"), "sem espaço no aparelho"),
    (("permissao", "permissão", "permission", "acesso negado"), "sem permissão de escrita"),
)


def motivo_curto(motivo: object = "", *, codigo: int = 0) -> str:
    """Motivo curto e legível; nunca ``saiu com código N``.

    Motivo já curto e legível passa como está (cortado no meio se
    passar de 48); erro cru conhecido vira a forma curta do mapa;
    sem detalhe nenhum, diz isso em vez de inventar causa.
    """
    bruto = _limpo(motivo)
    texto = _sem_acento(bruto)
    if "saiu com codigo" in texto or "codigo de saida" in texto:
        bruto = ""
        texto = ""
    if bruto:
        for pistas, curto in _MOTIVOS:
            if any(_sem_acento(pista) in texto for pista in pistas):
                return curto
        if len(bruto) <= 48:
            return bruto
        return cortar_meio(bruto, 48)
    if codigo:
        return "falha sem detalhe do programa"
    return "motivo não informado"


@dataclass
class EstadoBanner:
    """Estado que os irmãos alimentam; as telas saem daqui.

    ``em_voo`` é a contagem observada: 1 (ou menos) é sequencial
    mesmo se a configuração permitir mais; acima disso, paralelo.
    ``nomes_ativos`` cicla em ordem estável no paralelo (não salta
    para o último evento).
    """

    feitas: int = 0
    total: int = 0
    falhas: int = 0
    nome: str = ""
    tipo: str = "Álbum"
    indice_fila: int = 0
    total_fila: int = 0
    em_voo: int = 1
    fases: dict[str, int] = field(default_factory=dict)
    faixa_atual: int = 0
    nome_faixa: str = ""
    percentual_faixa: int | None = None
    fase: str = ""
    ultima_pronta: tuple[int, str] = (0, "")
    albuns_ativos: int = 0
    nomes_ativos: list[str] = field(default_factory=list)
    aviso: str = ""  # falha/espera/travamento: preempta a rotação
    programa: str = ""

    @property
    def paralelo(self) -> bool:
        return self.em_voo > 1


def telas_banner(estado: EstadoBanner, *, ciclo: int = 0) -> list[str]:
    """Telas da rotação na ordem fixa (progresso é a casa, metade).

    Devolve ``[progresso, nome/faixa, progresso, etapa/em-voo]`` --
    cada uma por ``ROTACAO_S`` -- ou só ``[aviso]`` quando falha,
    espera ou travamento preemptam. ``ciclo`` avança o nome entre os
    lançamentos ativos no paralelo, em ordem estável.
    """
    if estado.aviso:
        return [cortar_meio(estado.aviso)]
    progresso = tela_progresso(
        feitas=estado.feitas,
        total=estado.total,
        nome=estado.nome,
        tipo=estado.tipo,
        indice_fila=estado.indice_fila,
        total_fila=estado.total_fila,
        falhas=estado.falhas,
        paralelo=estado.paralelo,
    )
    if estado.albuns_ativos > 1:
        progresso = tela_varios_albuns(estado.albuns_ativos, estado.feitas, estado.total)
        if estado.falhas:
            progresso = tela_progresso(
                feitas=estado.feitas,
                total=estado.total,
                falhas=estado.falhas,
                paralelo=True,
                indice_fila=estado.indice_fila,
                total_fila=estado.total_fila,
            )
    if estado.paralelo:
        nomes = [nome for nome in estado.nomes_ativos if _limpo(nome)] or (
            [estado.nome] if estado.nome else []
        )
        nome = nomes[ciclo % len(nomes)] if nomes else ""
        segunda = (
            tela_nome(nome, indice_fila=estado.indice_fila, total_fila=estado.total_fila)
            if nome
            else progresso
        )
        numero, nome_pronta = estado.ultima_pronta
        if numero or nome_pronta:
            faltam = max(0, estado.total - estado.feitas) if estado.total else 0
            quarta = tela_ultima_pronta(numero, nome_pronta, faltam=faltam)
        elif estado.fases:
            quarta = tela_em_voo(estado.fases)
        else:
            quarta = etapa_curta(estado.fase, programa=estado.programa)
        # Em voo e última pronta dividem o espaço da etapa: o
        # em-voo entra no lugar do nome a cada outro ciclo.
        if estado.fases and (numero or nome_pronta) and ciclo % 2 == 1:
            segunda = tela_em_voo(estado.fases)
    else:
        if estado.faixa_atual > 0:
            segunda = tela_faixa_atual(
                estado.faixa_atual, estado.total, estado.nome_faixa, estado.percentual_faixa
            )
        elif estado.nome:
            segunda = tela_nome(estado.nome, indice_fila=estado.indice_fila, total_fila=estado.total_fila)
        else:
            segunda = progresso
        quarta = etapa_curta(
            estado.fase,
            faixa=estado.faixa_atual,
            feitas=estado.feitas,
            total=estado.total,
            programa=estado.programa,
        )
    telas = [progresso, segunda, progresso, quarta]
    return [cortar_meio(tela) for tela in telas]


def nomes_estaveis(nomes: Iterable[str]) -> list[str]:
    """Nomes ativos sem duplicata, na ordem em que apareceram."""
    vistos: list[str] = []
    for nome in nomes:
        limpo = _limpo(nome)
        if limpo and limpo not in vistos:
            vistos.append(limpo)
    return vistos


def tela_do_ciclo(telas: Sequence[str], decorrido_s: float) -> str:
    """Tela da rotação no instante dado (2,5 s por tela)."""
    if not telas:
        return ""
    indice = int(max(0.0, decorrido_s) // ROTACAO_S) % len(telas)
    return telas[indice]
