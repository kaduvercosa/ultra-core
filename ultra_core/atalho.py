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
  caracteres. Paralelo mostra um evento real por vez, na ordem em
  que acontece, intercalando faixas: sem rotação por relógio nem
  agregado confuso; evento rápido demais coalesce a transição
  intermediária velha da mesma faixa, mas ``Pronta ✓``/``Falha``
  nunca são descartadas. O ``%`` mora só no anel (a tela de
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
  capturado entre programas.

Módulo puro (só biblioteca padrão): os irmãos (qobuz/tidal) emitem
o banner escalonado no ``atalho.py`` deles -- inclusive delegados,
em sessão externa -- e o núcleo, como orquestrador, não emite
banner por cima: passa sessão/posição/modo/base do anel ao dono,
preserva a tela escalonada no andamento compartilhado sem cortar
a etapa e agrega só o resumo final (ver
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
# Intermediária mais velha que isto, com outra mais nova da mesma
# faixa atrás, coalesce (some); terminal nunca coalesce.
ATRASO_COALESCER_S = 8.0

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
    """``Fila 2/5 · `` só quando informa; ``Fila 1/1 · `` sai."""
    if total > 1 and indice >= 1:
        return f"Fila {indice}/{total} · "
    return ""


def prefixo_download(indice: int, total: int) -> str:
    """``Download 1/2 · `` do direto do Atalho, sem dizer que é fila.

    Mesma regra do ``prefixo_fila``: posição só com mais de 1 link
    direto na rodada; link único fica sem prefixo e o nome manda.
    """
    if total > 1 and indice >= 1:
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
    """Sequencial: ``07/13 · Hootie Frutti · 62%`` (o % é dela)."""
    base = f"{numero:02d}/{total}" if total > 0 else f"{numero:02d}"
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
    elif total > 0:
        detalhe = f"{feitas}/{total}"
    else:
        detalhe = ""
    if detalhe and len(base) + 3 + len(detalhe) <= TITULO_MAX:
        return f"{base} · {detalhe}"
    return cortar_meio(base)


def tela_etapa(fase: object = "", **kwargs: object) -> str:
    """Tela de etapa (mapa curto), já no limite do banner."""
    return etapa_curta(fase, **kwargs)  # type: ignore[arg-type]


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
    if tentativa > 0 and tentativas > 0:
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
    if total > 0:
        return cortar_meio(f"{albuns} {rotulo} · {feitas}/{total} faixas")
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
    """``[01/10]`` da tela escalonada (número já formatado passa)."""
    texto = _limpo(numero).strip("[]")
    if not texto:
        return ""
    if "/" in texto or "." in texto:
        return f"[{texto}]"
    if texto.isdigit() and total > 0:
        largura = max(2, len(str(total)))
        return f"[{int(texto):0{largura}d}/{total}]"
    return f"[{texto}]"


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
    prefixo_limpo = _limpo(prefixo)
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
    """Uma tela da fila escalonada: nome da música + etapa inteira."""

    chave: str  # faixa (pasta+id/número) p/ coalescer e deduplicar
    numero: str = ""
    total: int = 0
    nome: str = ""
    etapa: str = ""
    fase: str = ""
    terminal: bool = False  # Pronta/Falha/Já existia: nunca descartar
    criada_em: float = 0.0


@dataclass
class FilaTelasEtapa:
    """Fila escalonada de telas de etapa, na ordem real dos eventos.

    Um evento real por vez (paralelo intercala faixas na ordem em
    que acontecem, sem rotação por relógio): cada tela fica no
    mínimo ``TELA_ETAPA_S`` e o avanço é de uma tela por chamada,
    então ``Pronta ✓``/``Falha`` nunca pulam a exibição mesmo se o
    relógio saltar. Evento rápido demais coalesce a intermediária
    velha da mesma faixa (fica a recente); terminal nunca é
    descartada, nem na troca de link (``limpar_link``). Duplicata
    da mesma faixa/etapa enriquece a tela que já estava na fila em
    vez de repetir.
    """

    _telas: list[TelaEtapa] = field(default_factory=list)
    _atual: TelaEtapa | None = None
    _desde: float = 0.0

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
    ) -> bool:
        """Entra na fila na ordem real; ``False`` se não virou tela.

        Letra com provedor/sincronia vira uma tela só
        (``LRCRED - sincronizada`` via ``etapa_letra``), nunca
        fonte e sync separados.
        """
        if provedor or sincronizada is not None or traducao or sem_letra:
            texto_etapa = etapa_letra(
                provedor, sincronizada=sincronizada, traducao=traducao, sem_letra=sem_letra
            )
        else:
            texto_etapa = etapa_escalonada(fase, etapa)
        if not texto_etapa:
            return False
        tela = TelaEtapa(
            chave=str(chave or ""),
            numero=_limpo(numero),
            total=max(0, int(total or 0)),
            nome=_limpo(nome),
            etapa=texto_etapa,
            fase=_sem_acento(_limpo(fase)).replace(" ", "_").replace("-", "_"),
            terminal=bool(terminal),
            criada_em=float(agora),
        )
        id_tela = tela.chave.rsplit("|", 1)[-1]
        for outra in [self._atual, *self._telas]:
            if outra is None or outra.etapa != tela.etapa:
                continue
            # Mesma faixa/etapa: chave igual ou mesmo id com/sem
            # pasta (faixa avulsa anuncia Download antes e depois).
            if (
                outra.chave == tela.chave and (not tela.nome or not outra.nome or outra.nome == tela.nome)
            ) or (tela.numero and outra.numero and id_tela and outra.chave.rsplit("|", 1)[-1] == id_tela):
                outra.numero = tela.numero or outra.numero
                outra.total = max(outra.total, tela.total)
                outra.nome = tela.nome or outra.nome
                outra.terminal = outra.terminal or tela.terminal
                return True
        self._telas.append(tela)
        self._coalescer(agora)
        return True

    def _coalescer(self, agora: float) -> None:
        """Intermediária velha da mesma faixa sai; terminal fica."""
        ultimas: dict[str, int] = {}
        for indice, tela in enumerate(self._telas):
            if not tela.terminal:
                ultimas[tela.chave] = indice
        self._telas = [
            tela
            for indice, tela in enumerate(self._telas)
            if tela.terminal
            or ultimas.get(tela.chave) == indice
            or agora - tela.criada_em <= ATRASO_COALESCER_S
        ]

    def limpar_link(self) -> None:
        """Troca de link: intermediária velha sai, terminal fica."""
        self._telas = [tela for tela in self._telas if tela.terminal]
        if self._atual is not None and not self._atual.terminal:
            self._atual = None
            self._desde = 0.0

    @property
    def pendentes(self) -> int:
        return len(self._telas) + (1 if self._atual is not None else 0)

    def tela(self, agora: float, *, limite: int = TITULO_MAX, prefixo: str = "") -> str:
        """Tela escalonada atual (avança pelo tempo mínimo), ou ``""``."""
        self._coalescer(agora)
        if self._atual is None and self._telas:
            self._atual = self._telas.pop(0)
            self._desde = agora
        if self._telas and agora - self._desde >= TELA_ETAPA_S:
            # Uma tela por chamada: terminal nunca pula a exibição.
            self._atual = self._telas.pop(0)
            self._desde = agora
        if self._atual is None:
            return ""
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
