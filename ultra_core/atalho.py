"""Telas do banner do Atalho iOS em 32 caracteres (desenho aprovado).

O banner do iOS (Long Command do a-Shell, comando ``progress``) tem
uma linha de título: toda tela daqui tem no máximo ``TITULO_MAX``
(32) caracteres Unicode, conferida por teste de propriedade com
nomes longos/Unicode -- não é truncamento na marra no fim.

Regras do desenho (Eduardo, 2026-12-23):

- prioridade fixa: posição na fila (só quando há mais de 1 link) >
  progresso > falha/espera > nome > etapa detalhada; ``Fila 1/1 ·``
  e ``Álbum 1/1`` saem, liberando espaço para nome/progresso;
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
  nome e o ``%`` dela. Paralelo: não há "a atual" -- agregado,
  contagem em voo por fase, última pronta rotulada como pronta e
  falhas na tela de progresso. Com 1 em voo vale o sequencial mesmo
  se a configuração permitir mais;
- o resultado devolvido ao Atalho continua só texto puro; o JSON do
  programa dono é canal interno capturado entre programas.

Módulo puro (só biblioteca padrão): os irmãos (qobuz/tidal) usam
estas telas no ``atalho.py`` espelhado deles e o consumidor da fila
do núcleo usa o mesmo desenho no andamento/resumo.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

__all__ = [
    "AVISO_S",
    "ETAPA_MAX",
    "ROTACAO_S",
    "TITULO_MAX",
    "EstadoBanner",
    "cortar_meio",
    "etapa_curta",
    "motivo_curto",
    "nome_curto",
    "nomes_estaveis",
    "prefixo_download",
    "prefixo_fila",
    "tela_do_ciclo",
    "tela_em_voo",
    "tela_espera",
    "tela_etapa",
    "tela_faixa_atual",
    "tela_falha",
    "tela_nome",
    "tela_progresso",
    "tela_ultima_pronta",
    "tela_varios_albuns",
    "telas_banner",
]

TITULO_MAX = 32  # o banner do iOS corta em ~32 caracteres
ETAPA_MAX = 32
ROTACAO_S = 2.5  # tempo de cada tela (antes 3 s)
AVISO_S = 8.0  # quanto tempo uma falha fica parada no banner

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
