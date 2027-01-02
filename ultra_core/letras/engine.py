# ============================================================================
# lyrics_engine.py -- busca, normalizacao, fallback e gravacao de letras.
# Fluxo principal: LyricsEngine.fetch_and_inject() percorre as FONTES listadas
# em LyricsEngine.PROVIDERS e grava
# a primeira letra SINCRONIZADA encontrada. Letra plana (sem timestamps) e'
# sempre descartada: nenhuma fonte a devolve e as rotinas de persistencia
# (_save_lrc_file() e _inject_metadata()) se recusam a grava-la. E' o
# contrato absoluto: so sincronizada, em qualquer hipotese
# (`only_synced_lyrics=false` antigo nao reabre, nem a plana nativa).
#
# COMO ADICIONAR UMA FONTE NOVA
#   1. Escreva um metodo `_provider_<nome>(self, query)` que devolva um
#      LyricsCandidate sincronizado (ou None se nao achou nada, se a fonte
#      so tem letra plana ou se ela nao serve).
#   2. Inclua o nome do metodo em LyricsEngine.PROVIDERS; a posicao na tupla
#      e a prioridade. Pronto: pausas instrumentais, gravacao, mensagens e
#      tratamento de erro sao feitos por fetch_and_inject().
# ============================================================================
import contextlib
import copy
import functools
import importlib
import inspect
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, ClassVar, TypedDict

from mutagen.flac import FLAC
from mutagen.id3 import COMM, ID3, TXXX, USLT, ID3NoHeaderError
from mutagen.mp4 import MP4, AtomDataType, MP4FreeForm
from tqdm import tqdm

from ultra_core import __version__
from ultra_core.diario_erros import DiarioErros, chave_segura
from ultra_core.http_cliente import make_sync_client
from ultra_core.http_resiliente import (
    HttpBudgetExceeded,
    http_budget,
    request_sync,
    tempo_restante_requisicao,
)
from ultra_core.letras import binilyrics, mxm_traducao
from ultra_core.letras import comentario as lyrics_comment
from ultra_core.letras import terminal as _ui_padrao
from ultra_core.letras.idiomas import base_do_uslt, uslt_lang
from ultra_core.letras.provedores import DestinosLetra, OpcoesLetra, destinos_letra
from ultra_core.letras.provedores_extra import ExtraLyricsProviders
from ultra_core.letras.traducao_automatica import (
    normalizar_idioma_destino,
    traduzir_lrc_automatico,
)
from ultra_core.letras.ttml import (
    LetraEstruturada,
    LinhaLetra,
    aplicar_derivados_letra,
    campo_eh_traducao_exata_da_principal,
    candidata_campo_alternativo,
    com_traducao,
    derivar_de_principal,
    eh_campo_traducao,
    gravar_sidecar_ttml,
    letra_de_lrcs,
    letra_de_ttml,
    pares_sincronizados_lrc,
    reconciliar_idioma_estruturada,
    reconciliar_idiomas_ttml,
    remover_sincronizacao_palavra_lrc,
    renderizar_ttml,
    sem_sincronizacao_palavra,
    separar_principal_intercalada,
    texto_principal_lrc,
    ttml_sem_sincronizacao_palavra,
)

logger = logging.getLogger(__name__)

# Identificação HTTP padrão da pilha de letras. Quem chama pode injetar a
# sua (user_agent=...) para se apresentar com o próprio nome e versão.
USER_AGENT_PADRAO = f"ultra-core/{__version__} (https://github.com/kaduvercosa/ultra-core)"

# Orcamento de espera por fonte de letra durante o DOWNLOAD (ver `network_budget`
# em fetch_and_inject): ate' quanto uma fonte pode esperar cooldown/retries antes
# de ser pulada, e a maior pausa de cooldown (429) que vale a pena esperar.
LYRICS_NETWORK_BUDGET = 15.0
# `ULTRA_CORE_MXM_TRADUCAO=off` (o nome antigo `QOBUZ_DL_MXM_TRADUCAO`
# continua aceito) desliga a traducao do Musixmatch (a letra sincronizada
# dele continua valendo, so' sem a traducao).
ENV_MXM_TRADUCAO = "ULTRA_CORE_MXM_TRADUCAO"
ENV_MXM_TRADUCAO_LEGADO = "QOBUZ_DL_MXM_TRADUCAO"
# `ULTRA_CORE_MXM_ISRC=off` (ou o nome antigo `QOBUZ_DL_MXM_ISRC`) nao envia
# o ISRC ao Musixmatch (so nome, album e duracao).
ENV_MXM_ISRC = "ULTRA_CORE_MXM_ISRC"
ENV_MXM_ISRC_LEGADO = "QOBUZ_DL_MXM_ISRC"
LYRICS_MAX_COOLDOWN_WAIT = 5.0
# Uma pausa explícita do Qobuz só vira símbolo visível se o intervalo real
# entre o fim de um verso e o início do próximo tiver ao menos 3 s. O símbolo
# entra no instante em que o verso termina (o "end" dele) e fica na tela
# durante todo o silêncio; abaixo de 3 s o player só o piscaria. Para mudar a
# sensibilidade, ajuste só esta constante (em milissegundos).
MIN_PAUSE_DURATION_MS = 3000

# Marca de tempo LRC ([mm:ss.xx] / [mm:ss.mmm]). Sem ao menos uma, o texto e'
# letra plana e nunca pode ser salvo nem injetado.
_LRC_TIMESTAMP_RE = re.compile(r"\[\d{2,}:\d{2}(?:\.\d+)?\]")


def has_lrc_timestamps(text: Any) -> bool:
    """True se `text` tem pelo menos uma marca de tempo LRC."""
    return bool(text) and bool(_LRC_TIMESTAMP_RE.search(text))


# ---------------------------------------------------------------------------
# Prioridade das letras (1 = melhor). Vale no download e no comando `lyrics`.
# So letra SINCRONIZADA e' aceita, em qualquer posicao.
#   1. Qobuz bilingue (original + traducao sincronizadas)
#   2. Qobuz sincronizada
#   3. Provedores TTML sincronizados (ou Musixmatch bilingue, com tradução verificada)
#   4. Musixmatch sincronizada
#   5. LRCLIB e fontes sincronizadas de reserva
# Bilíngue com tradução AUTOMÁTICA (Google opt-in ou TTML marcado como
# automático) não ganha o impulso da humana: vale o rank da letra sem
# tradução, para o retroativo poder trocá-la por uma humana depois -- nunca
# o contrário.
# ---------------------------------------------------------------------------
RANK_QOBUZ_BILINGUAL = 1
RANK_QOBUZ_SYNCED = 2
RANK_BINILYRICS = 3
RANK_MUSIXMATCH = 4
RANK_LRCLIB = 5
RANK_PLAIN = 99  # letra sem marcas de tempo: pior que qualquer sincronizada


def lyrics_source_rank(
    source: Any,
    bilingual: bool = False,
    translation_kind: Any = "",
) -> Any:
    """Prioridade (1 a 5) de uma letra sincronizada, pelo nome da fonte.

    None quando a fonte e' desconhecida/nao registrada (arquivos antigos).
    ``translation_kind="automatica"`` não ganha o impulso de bilíngue
    humana (Musixmatch automática continua 4, Unison 5, Qobuz 2): assim o
    retroativo troca automática por humana, nunca o contrário.
    """
    nome = str(source or "").strip().lower()
    if not nome:
        return None
    automatica = str(translation_kind or "").strip().lower() in {
        "automatica",
        "automática",
        "automatic",
    }
    bilingue_humana = bool(bilingual) and not automatica
    if any(servico in nome for servico in ("qobuz", "tidal", "deezer")):
        return RANK_QOBUZ_BILINGUAL if bilingue_humana else RANK_QOBUZ_SYNCED
    if "binilyrics" in nome:
        return RANK_BINILYRICS
    if any(provider in nome for provider in ("lrcred", "lrc.red", "betterlyrics")):
        return RANK_BINILYRICS
    if "unison" in nome:
        return RANK_BINILYRICS if bilingue_humana else RANK_LRCLIB
    if any(provider in nome for provider in ("lyricsplus", "simpmusic")):
        return RANK_BINILYRICS
    if "musixmatch" in nome or "musicmatch" in nome:
        # Musixmatch COM traducao verificada vale como o BiniLyrics: assim o
        # `lyrics` nao troca uma letra bilingue dele por uma sem traducao.
        return RANK_BINILYRICS if bilingue_humana else RANK_MUSIXMATCH
    if "lrclib" in nome:
        return RANK_LRCLIB
    if any(provider in nome for provider in ("kugou", "megalobiz")):
        return RANK_LRCLIB
    return None


# Hierarquia de idioma da tradução (alvo padrão pt-BR): a classe manda
# antes do rank da fonte, na cascata, no retroativo e no --force.
#   0. já no alvo: original no alvo ou tradução HUMANA no alvo
#   1. tradução AUTOMÁTICA no alvo (opt-in; monolíngue fora do alvo
#      conta aqui só como assumida, quando a automática está ligada)
#   2. tradução humana FORA do alvo (EN/outra): reserva, nunca encerra
#      a cascata nem bloqueia upgrade p/ o alvo
#   3. monolíngue fora do alvo / automática fora do alvo
# Sem alvo pedido ("" explícito), vale o tipo: humana < automática <
# nenhuma, como antes. Idioma desconhecido não prova alvo.
CLASSE_ALVO_HUMANA = 0
CLASSE_ALVO_AUTOMATICA = 1
CLASSE_FORA_ALVO_HUMANA = 2
CLASSE_MONOLINGUE = 3
IDIOMA_ALVO_PADRAO = "pt-BR"


def _partes_idioma(language: Any) -> tuple[str, str]:
    partes = [parte.strip().lower().replace("_", "-") for parte in str(language or "").split("+")]
    while len(partes) < 2:
        partes.append("")
    return partes[0], partes[1]


def classe_traducao(
    language: Any = "",
    bilingual: bool = False,
    translation_kind: Any = "",
    *,
    idioma_alvo: Any = IDIOMA_ALVO_PADRAO,
    traducao_automatica: bool = False,
    assumida: bool = False,
) -> int:
    """Classe (0 a 3) da letra na hierarquia do idioma alvo.

    ``assumida=True`` conta a monolíngue fora do alvo -- e a bilíngue
    provada fora do alvo (ex.: es+en humana), cujo original a entrega
    traduziria -- como automática do alvo quando o opt-in está
    ligado (é o que a entrega faria); sem assumir, monolíngue é
    classe 3, bilíngue fora do alvo é 2/3 e a confirmação é na
    entrega. Bilíngue com lado desconhecido não é presumida: pode
    já estar no alvo e a automática não a apaga.
    É a classe REAL (pior caso provado): automática no alvo é 1
    mesmo sem opt-in -- quem decide promoção usa
    `_intervalo_classe(..., promover_automatica=...)`, e bilíngue com
    tradução desconhecida (``en+unknown``) sai 2 aqui, mas a classe
    dela não está comprovada (pode ser PT humana, classe 0): o
    intervalo é quem manda na substituição conservadora.
    """
    tipo = str(translation_kind or "").strip().lower()
    tipo = {"automática": "automatica", "automatic": "automatica"}.get(tipo, tipo)
    if bilingual and tipo not in {"humana", "automatica"}:
        tipo = "humana"
    alvo = mxm_traducao.lang_base(idioma_alvo) if str(idioma_alvo or "").strip() else ""
    original, traducao = _partes_idioma(language)
    base_original = mxm_traducao.lang_base(original)
    base_traducao = mxm_traducao.lang_base(traducao)
    if not alvo:
        if bilingual:
            return CLASSE_ALVO_AUTOMATICA if tipo == "automatica" else CLASSE_ALVO_HUMANA
        return CLASSE_FORA_ALVO_HUMANA
    if base_original == alvo:
        return CLASSE_ALVO_HUMANA  # a música já está no idioma alvo
    if bilingual and base_traducao == alvo:
        return CLASSE_ALVO_AUTOMATICA if tipo == "automatica" else CLASSE_ALVO_HUMANA
    if (
        bilingual
        and assumida
        and traducao_automatica
        and base_original not in _IDIOMAS_DESCONHECIDOS
        and base_traducao not in _IDIOMAS_DESCONHECIDOS
    ):
        # Elegível p/ automática opt-in na entrega (traduz o
        # original): a seleção presume a classe da entrega, senão o
        # empate com a existente es+en descartava a candidata antes
        # de traduzir. Se o Google falhar, a classe real (2/3) volta
        # a mandar na entrega e nada piora.
        return CLASSE_ALVO_AUTOMATICA
    if bilingual and tipo == "humana":
        return CLASSE_FORA_ALVO_HUMANA
    if not bilingual and assumida and traducao_automatica:
        return CLASSE_ALVO_AUTOMATICA
    return CLASSE_MONOLINGUE


_IDIOMAS_DESCONHECIDOS = {"", "unknown", "translated", "und", "unk", "zxx"}


def _intervalo_classe(
    language: Any = "",
    bilingual: bool = False,
    translation_kind: Any = "",
    *,
    idioma_alvo: Any = IDIOMA_ALVO_PADRAO,
    traducao_automatica: bool = False,
    assumida: bool = False,
    promover_automatica: bool = True,
) -> tuple[int, int]:
    """Intervalo (melhor, pior) de classes possíveis da letra.

    Bilíngue com um lado desconhecido (``en+unknown`` humana) pode
    já estar no alvo: intervalo (0, 2), classe NÃO comprovada --
    automática PT opt-in (1) não apaga humana possivelmente PT, e
    humana fora do alvo (2) também não. Só classe provada
    estritamente melhor substitui sem olhar rank.

    ``promover_automatica=False`` avalia a candidata automática no
    alvo sem opt-in pelo original (classe 3): ela não é promovida
    sobre humana fora do alvo, só entra como último recurso. A
    existente automática continua classe 1 e protegida -- a
    demissão é só da promoção de candidata nova.
    """
    tipo = str(translation_kind or "").strip().lower()
    tipo = {"automática": "automatica", "automatic": "automatica"}.get(tipo, tipo)
    if bilingual and tipo not in {"humana", "automatica"}:
        tipo = "humana"
    alvo = mxm_traducao.lang_base(idioma_alvo) if str(idioma_alvo or "").strip() else ""
    original, traducao = _partes_idioma(language)
    base_original = mxm_traducao.lang_base(original)
    base_traducao = mxm_traducao.lang_base(traducao)
    if alvo and bilingual and base_original != alvo and base_traducao == alvo and tipo == "automatica":
        if not promover_automatica:
            return (CLASSE_MONOLINGUE, CLASSE_MONOLINGUE)
        return (CLASSE_ALVO_AUTOMATICA, CLASSE_ALVO_AUTOMATICA)
    if (
        alvo
        and bilingual
        and base_original != alvo
        and base_traducao != alvo
        and (base_original in _IDIOMAS_DESCONHECIDOS or base_traducao in _IDIOMAS_DESCONHECIDOS)
    ):
        # Um lado pode ser o alvo: humana (0, 2), automática (1, 3).
        if tipo == "automatica":
            return (CLASSE_ALVO_AUTOMATICA, CLASSE_MONOLINGUE)
        return (CLASSE_ALVO_HUMANA, CLASSE_FORA_ALVO_HUMANA)
    if (
        alvo
        and bilingual
        and assumida
        and traducao_automatica
        and promover_automatica
        and base_original != alvo
        and base_traducao != alvo
        and base_original not in _IDIOMAS_DESCONHECIDOS
        and base_traducao not in _IDIOMAS_DESCONHECIDOS
    ):
        # Bilíngue provada fora do alvo elegível p/ automática
        # opt-in: seleção presume a classe da entrega (1, 1), igual
        # à monolíngue assumida -- empate com existente es+en não
        # descarta antes de traduzir; falha do Google devolve a
        # classe real na entrega e não piora a gravada.
        return (CLASSE_ALVO_AUTOMATICA, CLASSE_ALVO_AUTOMATICA)
    classe = classe_traducao(
        language,
        bilingual=bilingual,
        translation_kind=tipo,
        idioma_alvo=idioma_alvo,
        traducao_automatica=traducao_automatica,
        assumida=assumida,
    )
    return (classe, classe)


# Separadores de artistas (so servem para achar o artista principal).
_ARTIST_SPLIT_RE = re.compile(
    r"\s*(?:,|;|&|\bfeat\.?|\bft\.?|\bfeaturing\b|\bwith\b)\s+",
    re.IGNORECASE,
)
# "(feat. X)", "[with Y]" no titulo.
_TITLE_FEAT_RE = re.compile(
    r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring|with)\b[^\)\]]*[\)\]]",
    re.IGNORECASE,
)
# "- Remastered 2011", "- 2009 Remaster", "- Mono", "- Bonus Track"...
_TITLE_VERSION_RE = re.compile(
    r"\s+[-\u2013]\s+(?:\d{4}\s+)?(?:remaster(?:ed)?|mono|stereo|deluxe|bonus track"
    r"|single version|album version)\b.*$",
    re.IGNORECASE,
)
_TITLE_VERSION_PAREN_RE = re.compile(
    r"\s*[\(\[]\s*(?:\d{4}\s+)?(?:remaster(?:ed)?|mono|stereo|deluxe|bonus track"
    r"|single version|album version)\b[^\)\]]*[\)\]]",
    re.IGNORECASE,
)
_LRC_TS_CAPTURE_RE = re.compile(r"[\[<](\d{1,}):(\d{2})(?:[.:](\d+))?[\]>]")
# Folga entre o ultimo verso e a duracao da faixa (arredondamentos, silencio).
_LAST_LINE_SLACK_S = 5
MAX_QUERY_VARIANTS = 5  # as 4 de sempre + a variante "A & B" (so' p/ listas com virgula)


def artist_variants(artist: Any) -> list[str]:
    """Artista exato primeiro; depois o artista principal (sem feat./lista)."""
    artist = (artist or "").strip()
    out = [artist] if artist else []
    if artist:
        main = _ARTIST_SPLIT_RE.split(artist, maxsplit=1)[0].strip()
        if main and main.casefold() not in {a.casefold() for a in out}:
            out.append(main)
    return out


def title_variants(track: Any) -> list[str]:
    """Titulo exato primeiro; depois sem (feat. ...) e sem sufixo de remaster."""
    track = (track or "").strip()
    out = [track] if track else []
    if not track:
        return out
    no_feat = _TITLE_FEAT_RE.sub("", track).strip()
    no_version = _TITLE_VERSION_PAREN_RE.sub("", _TITLE_VERSION_RE.sub("", track))
    clean = _TITLE_VERSION_PAREN_RE.sub("", _TITLE_VERSION_RE.sub("", no_feat)).strip()
    for cand in (no_feat, no_version.strip(), clean):
        if cand and cand.casefold() not in {t.casefold() for t in out}:
            out.append(cand)
    return out


def query_variants(artist: Any, track: Any) -> Any:
    """Pares (artista, titulo) a tentar, do mais exato ao mais tolerante."""
    pairs = []
    for t in title_variants(track):
        for a in artist_variants(artist):
            if (a, t) not in pairs:
                pairs.append((a, t))
    # "A, B" -> "A & B": e' como o Musixmatch costuma cadastrar faixas com convidado
    # (ex.: "Kendrick Lamar & SZA"); com virgula ele nao acha. Entra logo depois da
    # tentativa exata e so' com o titulo exato; as demais variantes seguem como antes.
    e_comercial = _artist_with_ampersand(artist)
    if e_comercial and pairs:
        par = (e_comercial, pairs[0][1])
        if par not in pairs:
            pairs.insert(1, par)
    # Ordem: exato, "A & B", so artista limpo, so titulo limpo, ambos.
    return pairs[:MAX_QUERY_VARIANTS]


def _artist_with_ampersand(artist: Any) -> str:
    """ "A, B" -> "A & B" e "A, B, C" -> "A, B & C"; '' se nao for lista com virgula."""
    artist = (artist or "").strip()
    partes = [p.strip() for p in artist.split(",")]
    if len(partes) < 2 or not all(partes) or re.search(r"[;&]", artist):
        return ""
    return ", ".join(partes[:-1]) + " & " + partes[-1]


def lrc_fits_duration(text: Any, duration: Any) -> bool:
    """False se o ultimo verso/palavra comeca DEPOIS do fim da faixa.

    Versão errada: conta também as marcas de palavra do LRC
    estendido (``<mm:ss.xx>``), com a mesma folga de 5 s. Sem
    duracao conhecida ou sem timestamps, nao ha o que checar: True.
    """
    try:
        duration = float(duration)
    except (TypeError, ValueError):
        return True
    if duration <= 0:
        return True
    last = None
    for m in _LRC_TS_CAPTURE_RE.finditer(text or ""):
        frac = (m.group(3) or "0").ljust(3, "0")[:3]
        secs = int(m.group(1)) * 60 + int(m.group(2)) + int(frac) / 1000
        last = secs if last is None else max(last, secs)
    return last is None or last <= duration + _LAST_LINE_SLACK_S


def letra_sincronizada_valida(texto: Any, duracao: Any = None) -> bool:
    """Sincronizada de verdade: marca de tempo, verso e duração cabível.

    Timestamp solto sem verso (``[00:01.000]`` vazio) não é letra e
    nunca sobrescreve a existente; verso além da faixa + folga é
    versão errada e também não serve.
    """
    texto = str(texto or "")
    if not has_lrc_timestamps(texto):
        return False

    def _verso(linha: str) -> str:
        resto = _LRC_TIMESTAMP_RE.sub("", linha)
        resto = re.sub(r"<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>", "", resto)
        return resto.replace(PAUSE_SYMBOL, "").strip()

    tem_verso = any(_LRC_TIMESTAMP_RE.search(linha) and _verso(linha) for linha in texto.splitlines())
    return tem_verso and lrc_fits_duration(texto, duracao)


def _texto_e_rank_letra(valor: Any, rank: Any, tipo: Any) -> tuple[str, Any, str]:
    texto = str(getattr(valor, "text", valor) or "")
    if rank is None and getattr(valor, "source", None):
        rank = lyrics_source_rank(
            valor.source,
            bilingual=bool(getattr(valor, "bilingual", False)),
            translation_kind=getattr(valor, "translation_kind", ""),
        )
    if not tipo:
        tipo = getattr(valor, "translation_kind", "") or ""
        if getattr(valor, "bilingual", False) and not tipo:
            tipo = "humana"
    tipo = str(tipo or "").strip().lower()
    tipo = {"automática": "automatica", "automatic": "automatica"}.get(tipo, tipo)
    if tipo not in {"humana", "automatica"}:
        tipo = "nenhuma" if texto.strip() else ""
    return texto, rank, tipo


def decidir_substituicao_letra(
    existente: Any,
    candidata: Any,
    *,
    forcar: bool = False,
    rank_existente: Any = None,
    rank_candidata: Any = None,
    tipo_existente: Any = "",
    tipo_candidata: Any = "",
    duracao: Any = None,
    only_synced_lyrics: bool = True,
    idioma_existente: Any = "",
    idioma_candidata: Any = "",
    idioma_alvo: Any = IDIOMA_ALVO_PADRAO,
    traducao_automatica: bool = False,
) -> bool:
    """Regra compartilhada de troca de letra (``--force`` inclusive).

    - Candidata vazia nunca apaga nada; plana nunca entra, em
      nenhuma hipótese (``only_synced_lyrics=False`` antigo é aceito
      por compatibilidade e não reabre a plana).
    - Existente sem sincronia (ou vazia) é sobrescrita por
      sincronizada válida -- é o ``--force`` corrigindo incompleto.
    - Existente sincronizada boa nunca é rebaixada: sem ``forcar``
      só entra candidata estritamente melhor; com ``forcar`` o
      empate também renova, mas pior continua fora. A comparação é
      classe de idioma (alvo humana > alvo automática opt-in >
      fora do alvo humana > monolíngue), depois rank, depois tipo:
      existente es+en sobe p/ PT humana/automática, e PT gravada
      nunca cai p/ fora do alvo nem no ``--force``. Rank existente
      desconhecido conta como boa, salvo classe estritamente melhor
      provada pelo idioma: sem provar, a existente fica.
    - Classe não comprovada é conservadora: existente bilíngue com
      tradução desconhecida (``en+unknown`` humana) pode já ser PT
      humana, então automática PT opt-in e humana fora do alvo não
      a apagam; só PT humana provada disputa por rank/tipo.
      Candidata automática no alvo sem opt-in
      (``traducao_automatica=False``) é avaliada pelo original e
      não promove sobre humana fora do alvo; existente automática
      no alvo continua protegida de humana fora do alvo.
    - Sem candidata que sirva, a existente é mantida como está.
    """
    del only_synced_lyrics  # regra absoluta: parâmetro legado não libera plana
    texto_atual, rank_atual, tipo_atual = _texto_e_rank_letra(existente, rank_existente, tipo_existente)
    texto_novo, rank_novo, tipo_novo = _texto_e_rank_letra(candidata, rank_candidata, tipo_candidata)
    if not texto_novo.strip():
        return False
    atual_sinc = letra_sincronizada_valida(texto_atual, duracao)
    nova_sinc = letra_sincronizada_valida(texto_novo, duracao)
    if not nova_sinc:
        return False
    if not atual_sinc:
        return True
    idioma_atual = idioma_existente or getattr(existente, "language", "") or ""
    idioma_novo = idioma_candidata or getattr(candidata, "language", "") or ""
    intervalo_atual = _intervalo_classe(
        idioma_atual,
        bilingual="+" in str(idioma_atual) or tipo_atual in {"humana", "automatica"},
        translation_kind=tipo_atual,
        idioma_alvo=idioma_alvo,
    )
    intervalo_novo = _intervalo_classe(
        idioma_novo,
        bilingual="+" in str(idioma_novo) or tipo_novo in {"humana", "automatica"},
        translation_kind=tipo_novo,
        idioma_alvo=idioma_alvo,
        traducao_automatica=traducao_automatica,
        assumida=True,
        # Sem opt-in, automática no alvo não promove sobre humana:
        # avaliada pelo original. Com opt-in, classe 1 de verdade.
        promover_automatica=bool(traducao_automatica),
    )
    if intervalo_novo[1] < intervalo_atual[0]:
        return True  # provada estritamente melhor, em qualquer rank
    if intervalo_novo[0] > intervalo_atual[1]:
        return False  # provada pior: existente (automática incl.) fica
    if intervalo_novo[0] > intervalo_atual[0] or intervalo_novo[1] > intervalo_atual[1]:
        # Intervalos se cruzam sem dominância: a existente pode ser
        # melhor do que a candidata prova ser (en+unknown humana x
        # automática PT opt-in/humana fora do alvo). Conservador.
        return False
    # Bilíngue fora do alvo elegível p/ automática opt-in: seleção
    # presume tipo/rank da entrega automática, não o impulso humano.
    _orig_novo, _trad_novo = _partes_idioma(idioma_novo)
    _alvo_base = mxm_traducao.lang_base(idioma_alvo) if str(idioma_alvo or "").strip() else ""
    if (
        traducao_automatica
        and _alvo_base
        and tipo_novo in {"humana", "automatica"}
        and mxm_traducao.lang_base(_orig_novo) not in _IDIOMAS_DESCONHECIDOS | {_alvo_base}
        and mxm_traducao.lang_base(_trad_novo) not in _IDIOMAS_DESCONHECIDOS | {_alvo_base}
    ):
        tipo_novo = "automatica"
        rank_automatica = lyrics_source_rank(
            getattr(candidata, "source", ""), bilingual=True, translation_kind="automatica"
        )
        if rank_automatica is not None:
            rank_novo = rank_automatica
    if rank_atual is None:
        return False
    if rank_novo is None:
        rank_novo = RANK_PLAIN
    penalidade = {"humana": 0, "automatica": 1, "nenhuma": 2, "": 2}
    atual = (rank_atual, penalidade.get(tipo_atual, 2))
    nova = (rank_novo, penalidade.get(tipo_novo, 2))
    if intervalo_atual[0] == CLASSE_ALVO_HUMANA and tipo_atual == "humana" and tipo_novo != "humana":
        return False
    return nova <= atual if forcar else nova < atual


def _classe_conhecida(language: Any, bilingual: bool, translation_kind: Any, idioma_alvo: Any) -> int | None:
    """Classe protetora da existente; sem idioma nenhum = None.

    Existente sem idioma declarado não é "fora do alvo" provada: vale
    a comparação histórica por rank/tipo e fonte pior nem é
    consultada. es+en conhecido é classe 2 e aceita upgrade.
    Bilíngue com um lado desconhecido (``en+unknown`` humana) tem
    classe não comprovada: protege pelo melhor caso possível (0),
    então automática PT opt-in e humana fora do alvo não a apagam e
    só PT humana provada disputa por rank/tipo.
    """
    original, traducao = _partes_idioma(language)
    bases = {mxm_traducao.lang_base(original), mxm_traducao.lang_base(traducao)}
    if not bilingual and not bases - _IDIOMAS_DESCONHECIDOS:
        return None
    return _intervalo_classe(
        language, bilingual=bilingual, translation_kind=translation_kind, idioma_alvo=idioma_alvo
    )[0]


def pendencia_traducao_letra(
    file_path: Any,
    *,
    idioma_alvo: Any = IDIOMA_ALVO_PADRAO,
    traducao_automatica: bool = False,
    duracao: Any = None,
    destinos: Any = None,
) -> dict[str, Any]:
    """Pendência de tradução da letra gravada, p/ o modo ``tags`` sinalizar.

    Só leitura, sem rede: lê e compara os quatro destinos (LRC
    embutida/arquivo, TTML embutido/arquivo -- inclusive versões do
    TTML multivalor e campo separado alternativo pareado, ex.:
    principal es+en + ``LYRICS-PT``) e classifica a melhor pela
    hierarquia do alvo. ``destinos`` restringe a comparação aos
    destinos pedidos (o ``fetch`` classifica o destino dele: TTML PT
    pedido não é ausência só porque não há LRC). ``pendente=True``
    quando não há letra sincronizada em nenhum destino comparado, ou
    a melhor está fora do alvo (humana EN/outra, monolíngue fora do
    alvo) e um retroativo pode subir p/ PT humana/automática opt-in.
    Já no alvo (original ou tradução humana/automática) em qualquer
    destino comparado não é pendência. O ``motivo`` é texto curto
    pronto p/ a linha do ``tags``; ``destino`` nomeia onde a melhor
    letra comparada está.
    """
    alvo = str(idioma_alvo or "").strip()
    nomes = (
        set(destinos)
        if destinos is not None
        else {"lrc_embutida", "lrc_arquivo", "ttml_embutida", "ttml_arquivo"}
    )
    por_destino = LyricsEngine._letras_existentes(file_path, nomes, duracao)
    candidatas: list[tuple[str, dict[str, Any]]] = []
    for nome_destino, gravada in por_destino.items():
        versoes = (gravada or {}).get("versoes") or ([gravada] if gravada else [])
        for versao in versoes:
            if versao and versao["texto"].strip():
                candidatas.append((nome_destino, versao))
        if nome_destino == "lrc_embutida":
            candidatas.extend(
                (nome_destino, candidata) for candidata in LyricsEngine._candidatas_campo_alternativo(gravada)
            )
    sincronizadas = [
        (nome_destino, versao)
        for nome_destino, versao in candidatas
        if LyricsEngine._existente_protegida(versao, duracao)
    ]
    if not sincronizadas:
        return {
            "pendente": True,
            "motivo": "sem letra sincronizada",
            "language": "",
            "classe": CLASSE_MONOLINGUE,
            "source": "",
            "translation_kind": "",
            "bilingual": False,
            "destino": "",
        }
    destino_melhor, existente = min(
        sincronizadas,
        key=lambda item: LyricsEngine._chave_letra_existente(item[1], duracao, alvo),
    )
    tipo = existente["tipo"] or ("humana" if existente["bilingual"] else "nenhuma")
    classe = classe_traducao(
        existente.get("language", ""),
        bilingual=bool(existente["bilingual"]),
        translation_kind=tipo,
        idioma_alvo=alvo,
    )
    # Bilíngue com tradução desconhecida pode já ser PT: classe não
    # comprovada não sinaliza pendência nem autoriza apagar.
    classe_protetora = _intervalo_classe(
        existente.get("language", ""),
        bilingual=bool(existente["bilingual"]),
        translation_kind=tipo,
        idioma_alvo=alvo,
    )[0]
    if not alvo or classe_protetora <= CLASSE_ALVO_AUTOMATICA:
        motivo = ""
        pendente = False
    elif classe == CLASSE_FORA_ALVO_HUMANA:
        motivo = f"tradução fora do alvo ({existente.get('language') or 'idioma desconhecido'}), falta {alvo}"
        pendente = True
    else:
        motivo = f"letra sem tradução {alvo}"
        pendente = True
    return {
        "pendente": pendente,
        "motivo": motivo,
        "language": existente.get("language", ""),
        "classe": classe,
        "source": existente.get("source", ""),
        "translation_kind": tipo,
        "bilingual": bool(existente["bilingual"]),
        "traducao_automatica": bool(traducao_automatica),
        "destino": destino_melhor,
    }


# lyricsgenius é opcional e não é dependência do núcleo (quem tem
# token instala à parte); import dinâmico porque não há tipos nem
# garantia de presença -- ausente, a fonte Genius simplesmente não
# entra, como sempre.
try:
    lyricsgenius: Any = importlib.import_module("lyricsgenius")
except ImportError:
    lyricsgenius = None


# Símbolo gravado nas pausas instrumentais e leitura dos tempos dele numa letra.
PAUSE_SYMBOL = "♪ ♪ ♪"
_PAUSE_LINE_RE = re.compile(r"\[(\d{1,}):(\d{2})\.(\d{1,3})\]\s*" + re.escape(PAUSE_SYMBOL))


def _fim_confiavel(start: Any, end: Any) -> Any:
    """Devolve o `end` de uma linha do Qobuz, ou None se não dá para confiar.

    Ausente ou não maior que o `start` (verso de duração zero ou negativa) não
    diz onde a voz parou, então não serve para medir uma pausa.
    """
    if end is not None and start is not None and end > start:
        return end
    return None


def pause_marks(lrc_text: Any) -> list[int]:
    """Tempos (ms, em ordem) das linhas `♪ ♪ ♪` de uma letra LRC.

    Serve para comparar as pausas de uma letra já gravada com as que a regra
    atual geraria (`lyrics --refazer-pausas`). Texto vazio devolve lista vazia.
    """
    marks: list[int] = []
    for m in _PAUSE_LINE_RE.finditer(str(lrc_text or "")):
        minutos, segundos, fracao = m.groups()
        marks.append(int(minutos) * 60000 + int(segundos) * 1000 + int(fracao.ljust(3, "0")[:3]))
    return sorted(marks)


@dataclass
class LyricsQuery:
    """O que uma fonte precisa saber para procurar a letra de uma faixa."""

    artist: str
    track: str
    album: str
    qobuz_lyrics_response: object = None
    qobuz_translation_response: object = None
    isrc: str | None = None
    duration: int | None = None  # segundos
    upc: str | None = None  # codigo de barras do album (BiniLyrics: ISRC ou UPC)
    video_id: str | None = None  # ID do YouTube, apenas para SimpMusic
    track_id: str | None = None  # ID da faixa no servico (dedup da busca)


@dataclass
class LyricsCandidate:
    """Letra encontrada por uma fonte, pronta para ser gravada.

    ``translation_kind`` é ``""`` sem tradução, ``"humana"`` quando a
    tradução veio da fonte (Qobuz/Musixmatch/TTML não automático) e
    ``"automatica"`` quando foi gerada (Google opt-in ou TTML marcado
    como automático). Bilíngue sem tipo informado conta como humana, o
    comportamento histórico das fontes; sem bilíngue, o tipo é limpo.
    """

    text: str
    source: str
    synchronized: bool
    language: str = "unknown"
    bilingual: bool = False
    translation_kind: str = ""
    # Modelo estruturado (original/tradução/tempos/palavras) para o
    # campo LYRICS-<LANG> e o sidecar TTML opt-in. A principal `text`
    # continua o LRC intercalado de sempre; sem estruturada, a entrega
    # deriva do texto só quando inequívoco.
    estruturada: LetraEstruturada | None = None
    # Identidade da gravação que a fonte declarou (quando declara):
    # prova local contra letra de outra faixa/álbum/edição. Vazio =
    # a fonte não disse; a barreira da cascata só rejeita divergência
    # conhecida, nunca inventa campo que o provedor não aceita.
    isrc: str = ""
    upc: str = ""
    duration: float | None = None
    track: str = ""
    artist: str = ""
    album: str = ""

    def __post_init__(self) -> None:
        if self.estruturada is not None and self.estruturada.bilingue:
            self.bilingual = True
            if not self.translation_kind:
                self.translation_kind = self.estruturada.tipo_traducao
        tipo = str(self.translation_kind or "").strip().lower()
        if not self.bilingual:
            self.translation_kind = ""
        elif tipo in {"automatica", "automática", "automatic"}:
            self.translation_kind = "automatica"
        else:
            self.translation_kind = "humana"


class LyricsResult(TypedDict):
    """Status devolvido por ``LyricsEngine.fetch_and_save`` ao chamador."""

    success: bool
    source: str | None
    language: str | None
    synchronized: bool
    bilingual: bool
    translation_kind: str
    embedded: bool
    saved_external: bool
    saved_ttml: bool
    embedded_lrc: bool
    embedded_ttml: bool
    lyrics_format: str
    lyrics_location: str
    lyrics_separate_translation: bool
    translation_field: str | None
    error: str | None
    # True só quando o prazo total opcional (`total_budget`) cortou a
    # consulta de fontes: reserva sincronizada entregue ou sem letra.
    deadline_exceeded: bool
    # True quando nada que servisse foi achado e a letra já gravada
    # ficou como estava (nunca apagada/rebaixada): não é erro.
    kept_existing: bool
    # Pendência de tradução p/ o modo `tags` sinalizar: True quando a
    # letra entregue/gravada ficou fora do idioma alvo (humana EN/outra
    # ou monolíngue) e um retroativo ainda pode subir p/ o alvo.
    translation_pending: bool
    translation_pending_reason: str
    # Erro de entrega/busca NÃO é conclusão: incompleto/parcial
    # mandam resumo/retry/marcador tratarem como por completar
    # (nunca "Concluído" limpo com erro de letras na tela).
    incompleto: bool
    parcial: bool
    # Layout pedido (separadas) que o override legado não aceita:
    # entregue em juntas, pendente de completar no layout certo --
    # o layout não some em silêncio.
    layout_pendente: bool
    layout_pendente_reason: str


@dataclass(frozen=True)
class _DestinosExatos(DestinosLetra):
    """Destinos legados exatos (matriz não ortogonal do contrato antigo)."""

    _lrc_embutida: bool = True
    _lrc_arquivo: bool = False
    _ttml_embutida: bool = False
    _ttml_arquivo: bool = False

    @property
    def lrc_embutida(self) -> bool:
        return self._lrc_embutida

    @property
    def lrc_arquivo(self) -> bool:
        return self._lrc_arquivo

    @property
    def ttml_embutida(self) -> bool:
        return self._ttml_embutida

    @property
    def ttml_arquivo(self) -> bool:
        return self._ttml_arquivo


class LyricsEngine:
    """
    Responsavel por transformar letras da API em LRC/texto e grava-las
    em arquivos auxiliares e metadados FLAC/MP3.
    """

    # Fontes em ordem de prioridade. Cada nome e um metodo
    # `_provider_*(query) -> LyricsCandidate | None` desta classe.
    PROVIDERS: tuple[str, ...] = (
        "_provider_qobuz",
        "_provider_lrcred",
        "_provider_betterlyrics",
        "_provider_binilyrics",
        "_provider_musixmatch",
        "_provider_unison",
        "_provider_lyricsplus",
        "_provider_simpmusic",
        "_provider_lrclib",
        "_provider_kugou",
        "_provider_megalobiz",
    )
    # Prioridade de cada fonte (a mesma ordem de PROVIDERS). Fonte nova sem
    # entrada aqui conta como a pior e fica de fora quando `better_than` e' usado.
    PROVIDER_RANKS: ClassVar[dict[str, int]] = {
        "_provider_qobuz": RANK_QOBUZ_SYNCED,
        "_provider_lrcred": RANK_BINILYRICS,
        "_provider_betterlyrics": RANK_BINILYRICS,
        "_provider_binilyrics": RANK_BINILYRICS,
        "_provider_lyricsplus": RANK_BINILYRICS,
        "_provider_simpmusic": RANK_BINILYRICS,
        "_provider_musixmatch": RANK_MUSIXMATCH,
        "_provider_lrclib": RANK_LRCLIB,
        # Pode vir bilíngue (TTML) ou apenas sincronizado (LRC); o ranking
        # definitivo é conferido na candidata, depois da consulta.
        "_provider_unison": RANK_BINILYRICS,
        "_provider_kugou": RANK_LRCLIB,
        "_provider_megalobiz": RANK_LRCLIB,
    }
    # Varias faixas buscam letra ao mesmo tempo (modo paralelo): sem este lock,
    # cada thread pediria o seu proprio token ao Musixmatch de uma so' vez. Fica
    # na classe (e nao em __init__) para valer tambem em instancias criadas sem
    # __init__; so' serializa a obtencao do token, que acontece uma vez.
    _mxm_lock = threading.Lock()
    # Dados da ULTIMA consulta de letra do Musixmatch FEITA POR ESTA THREAD (id da
    # faixa e status das traducoes). Por thread porque varias faixas buscam
    # letra ao mesmo tempo; `_fetch_musixmatch_lyrics` continua devolvendo so' o
    # texto da letra.
    _mxm_local = threading.local()

    # Fontes que podem devolver letra BILINGUE e as que, ao devolver letra sem
    # traducao, deixam a busca continuar nelas (so' quando o usuario pediu
    # traducao): a letra sem traducao fica de reserva ate' ver se uma fonte
    # seguinte tem a bilingue. Ver `_fetch_and_inject`.
    TRANSLATING_PROVIDERS: tuple[str, ...] = (
        "_provider_qobuz",
        "_provider_lrcred",
        "_provider_betterlyrics",
        "_provider_binilyrics",
        "_provider_musixmatch",
        "_provider_unison",
        # TTML bilíngue no alvo também: mono delas é reserva e elas
        # não são puladas por reserva fora do alvo.
        "_provider_lyricsplus",
        "_provider_simpmusic",
    )
    TRANSLATION_SEEKERS: tuple[str, ...] = (
        "_provider_qobuz",
        "_provider_lrcred",
        "_provider_betterlyrics",
        "_provider_binilyrics",
        "_provider_musixmatch",
        "_provider_unison",
    )

    # Nome mostrado ao usuario quando uma fonte e' pulada por limite de requisicoes.
    PROVIDER_LABELS: ClassVar[dict[str, str]] = {
        "_provider_qobuz": "Qobuz",
        "_provider_lrcred": "LrcRed",
        "_provider_betterlyrics": "BetterLyrics",
        "_provider_binilyrics": "BiniLyrics",
        "_provider_lyricsplus": "LyricsPlus",
        "_provider_simpmusic": "SimpMusic",
        "_provider_musixmatch": "Musixmatch",
        "_provider_lrclib": "LRCLIB",
        "_provider_unison": "Unison",
        "_provider_kugou": "KuGou",
        "_provider_megalobiz": "Megalobiz",
    }

    # Contrato com os clones editáveis dos irmãos: parâmetro novo em
    # hook que um programa sobrescreve (`classe_atual` na hierarquia
    # PT, `lyrics_separate_translation`/`forcar` na entrega) NÃO pode
    # derrubar clone antigo com TypeError -- foi o erro real do qobuz
    # (override com 4-5 argumentos, núcleo chamando com 6) e o mesmo
    # furo existia no `_deliver` do tidal. Override legado é adaptado
    # na definição da subclasse: ganha a assinatura nova, a classe PT
    # decide antes dele (upgrade p/ o alvo não se perde, rebaixamento
    # não entra) e ele só recebe os argumentos que declara. Override
    # novo, que já declara o parâmetro, não é tocado e decide sozinho.
    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for nome in (
            "_provedor_pode_melhorar",
            "_candidata_melhor",
            "_candidata_final_melhor",
            "_deliver",
        ):
            # Override pode vir de mixin/intermediária entre o clone e
            # o núcleo (não só do __dict__ da classe final) e pode
            # estar embrulhado em staticmethod/classmethod: procura
            # no MRO até o núcleo, desembrulha e adapta na classe
            # final. Sem isto o _deliver legado do tidal via mixin
            # recebia lyrics_separate_translation e derrubava.
            original = None
            for base in cls.__mro__:
                if base is LyricsEngine:
                    break
                if nome in base.__dict__:
                    original = base.__dict__[nome]
                    break
            descritor = original if isinstance(original, (staticmethod, classmethod)) else None
            if descritor is not None:
                original = descritor.__func__
            if not inspect.isfunction(original) or getattr(original, "_ultra_hook_legado", False):
                continue
            try:
                parametros = inspect.signature(original).parameters
            except (TypeError, ValueError):
                continue
            if not parametros:
                continue
            absorve_kwargs = any(
                parametro.kind is inspect.Parameter.VAR_KEYWORD for parametro in parametros.values()
            )
            if nome == "_deliver":
                novos = {"save_ttml", "destinos", "lyrics_separate_translation", "forcar"}
                if novos <= parametros.keys() or absorve_kwargs:
                    continue
            elif "classe_atual" in parametros and ("forcar" in parametros or absorve_kwargs):
                continue
            setattr(cls, nome, LyricsEngine._adaptar_hook_legado(nome, original, parametros, descritor))

    @staticmethod
    def _chamar_hook_legado(
        original: Any, parametros: Any, instancia: Any, valores: dict, descritor: Any = None
    ) -> Any:
        """Chama o override legado só com o que ele declara.

        Parâmetro posicional recebe pelo lugar no contrato (nome pode
        diferir, ex.: `_dry_run` no tidal); `*args` recebe a cauda,
        parâmetro só-palavra-chave e `**kwargs` recebem pelo nome.
        Parâmetro novo que o legado não declara simplesmente não vai.
        """
        itens = list(valores.items())
        args: list[Any] = []
        kwargs: dict[str, Any] = {}
        consumidos: set[str] = set()
        # Descritor preservado até a chamada: estático não recebe
        # instância, de classe recebe a classe efetiva; função comum
        # recebe a instância (devin #134).
        if descritor is not None:
            vinculado = descritor.__get__(instancia, type(instancia))
            lista = list(parametros.values())
            if isinstance(descritor, classmethod):
                lista = lista[1:]
        else:
            vinculado = None
            lista = list(parametros.values())[1:]  # o primeiro é o self
        for parametro in lista:
            if parametro.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            ):
                if parametro.name in valores:
                    # Nome do contrato manda: legado com `forcar` sem
                    # `lyrics_separate_translation` recebe o forcar
                    # certo, não o layout deslocado p/ o lugar dele.
                    args.append(valores[parametro.name])
                    consumidos.add(parametro.name)
                else:
                    # Nome renomeado (_dry_run): próximo valor do
                    # contrato ainda não consumido, na ordem.
                    proximo = next(((n, v) for n, v in itens if n not in consumidos), None)
                    if proximo is not None:
                        args.append(proximo[1])
                        consumidos.add(proximo[0])
            elif parametro.kind is inspect.Parameter.VAR_POSITIONAL:
                args.extend(valor for nome_valor, valor in itens if nome_valor not in consumidos)
                consumidos.update(nome_valor for nome_valor, _valor in itens)
            elif parametro.kind is inspect.Parameter.KEYWORD_ONLY:
                if parametro.name in valores:
                    kwargs[parametro.name] = valores[parametro.name]
                    consumidos.add(parametro.name)
            elif parametro.kind is inspect.Parameter.VAR_KEYWORD:
                for nome_valor, valor in itens:
                    if nome_valor not in consumidos:
                        kwargs.setdefault(nome_valor, valor)
        if vinculado is not None:
            return vinculado(*args, **kwargs)
        return original(instancia, *args, **kwargs)

    @staticmethod
    def _adaptar_hook_legado(nome: str, original: Any, parametros: Any, descritor: Any = None) -> Any:
        aceita_classe = "classe_atual" in parametros

        def chamar(orig: Any, params: Any, instancia: Any, valores: dict) -> Any:
            return LyricsEngine._chamar_hook_legado(orig, params, instancia, valores, descritor)

        def decisao_classe(instancia: Any, candidate: Any, classe_atual: Any, assumida: bool) -> Any:
            # None = quem decide é o legado (mesma classe, sem classe
            # ou legado novo que já recebe a classe). Classe melhor
            # vence o rank legado, classe pior nunca rebaixa a
            # gravada; plana nunca vence, nem com classe melhor.
            if classe_atual is None or aceita_classe:
                return None
            try:
                classe_nova = instancia._classe_candidata(candidate, assumida=assumida)
                if classe_nova == classe_atual:
                    return None
                if classe_nova > classe_atual:
                    return False
            except TypeError:
                return None
            if not getattr(candidate, "synchronized", True) or not has_lrc_timestamps(
                str(getattr(candidate, "text", "") or "")
            ):
                return None
            return True

        # Cada variante tem assinatura própria (a do contrato do
        # hook); nome próprio por variante e `adaptado` dinâmico no
        # fim, sem redefinição condicional de assinaturas distintas.
        if nome == "_provedor_pode_melhorar":

            def adaptado_provedor(
                self: Any,
                provider_name: str,
                better_than: Any,
                tipo_atual: str,
                forcar: bool = False,
                classe_atual: Any = None,
            ) -> bool:
                # Gravada fora do alvo/monolíngue: qualquer fonte pode
                # trazer a classe do alvo (regra da base); o legado,
                # que não conhece a classe, não pode pular a fonte.
                try:
                    fora_do_alvo = classe_atual is not None and classe_atual > CLASSE_ALVO_HUMANA
                except TypeError:
                    fora_do_alvo = False
                if fora_do_alvo and not aceita_classe and self._idioma_alvo():
                    return True
                valores = {
                    "provider_name": provider_name,
                    "better_than": better_than,
                    "tipo_atual": tipo_atual,
                    "forcar": forcar,
                }
                if aceita_classe:
                    valores["classe_atual"] = classe_atual
                return bool(chamar(original, parametros, self, valores))

            adaptado: Any = adaptado_provedor
        elif nome == "_candidata_melhor":

            def adaptado_candidata(
                self: Any,
                candidate: Any,
                provider_name: str,
                better_than: Any,
                tipo_atual: str,
                forcar: bool = False,
                classe_atual: Any = None,
            ) -> bool:
                decisao = decisao_classe(self, candidate, classe_atual, assumida=True)
                if decisao is not None:
                    return bool(decisao)
                valores = {
                    "candidate": candidate,
                    "provider_name": provider_name,
                    "better_than": better_than,
                    "tipo_atual": tipo_atual,
                    "forcar": forcar,
                }
                if aceita_classe:
                    valores["classe_atual"] = classe_atual
                return bool(chamar(original, parametros, self, valores))

            adaptado = adaptado_candidata
        elif nome == "_candidata_final_melhor":

            def adaptado_final(
                self: Any,
                candidate: Any,
                better_than: Any,
                tipo_atual: str,
                forcar: bool = False,
                classe_atual: Any = None,
            ) -> bool:
                decisao = decisao_classe(self, candidate, classe_atual, assumida=False)
                if decisao is not None:
                    return bool(decisao)
                valores = {
                    "candidate": candidate,
                    "better_than": better_than,
                    "tipo_atual": tipo_atual,
                    "forcar": forcar,
                }
                if aceita_classe:
                    valores["classe_atual"] = classe_atual
                return bool(chamar(original, parametros, self, valores))

            adaptado = adaptado_final
        else:  # _deliver

            def adaptado_entrega(
                self: Any,
                file_path: Any,
                candidate: Any,
                result: Any,
                embed_lyrics: Any = True,
                save_lrc: Any = False,
                dry_run: bool = False,
                save_ttml: Any = False,
                destinos: Any = None,
                lyrics_separate_translation: Any = None,
                forcar: bool = False,
            ) -> Any:
                # Layout/forcar que o legado não declara não somem:
                # entrega no padrão dele, mas pendente/incompleto p/
                # resumo/retry/marcador não fecharem como concluído.
                absorve = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parametros.values())
                # Separadas só mudam a LRC embutida: só arquivo
                # (.lrc externo sempre intercalado) não é pendência.
                lrc_embutida = (
                    bool(getattr(destinos, "lrc_embutida", False))
                    if destinos is not None
                    else bool(embed_lyrics)
                )
                pendentes = []
                if (
                    not absorve
                    and "lyrics_separate_translation" not in parametros
                    and lyrics_separate_translation
                    and lrc_embutida
                ):
                    pendentes.append("tradução separada pedida, clone legado entregou juntas")
                if not absorve and "forcar" not in parametros and forcar:
                    pendentes.append("--force pedido, clone legado não aceita forcar")
                if pendentes and isinstance(result, dict):
                    result["layout_pendente"] = True
                    result["layout_pendente_reason"] = "; ".join(pendentes)
                    result["incompleto"] = True
                    result["parcial"] = True
                    if lyrics_separate_translation:
                        result["lyrics_separate_translation"] = True
                return chamar(
                    original,
                    parametros,
                    self,
                    {
                        "file_path": file_path,
                        "candidate": candidate,
                        "result": result,
                        "embed_lyrics": embed_lyrics,
                        "save_lrc": save_lrc,
                        "dry_run": dry_run,
                        "save_ttml": save_ttml,
                        "destinos": destinos,
                        "lyrics_separate_translation": lyrics_separate_translation,
                        "forcar": forcar,
                    },
                )

            adaptado = adaptado_entrega
        functools.wraps(original)(adaptado)
        # A assinatura exposta é a nova (a do contrato), não a legada
        # que o wraps herdaria via __wrapped__.
        adaptado.__signature__ = inspect.signature(getattr(LyricsEngine, nome))
        adaptado._ultra_hook_legado = True
        adaptado._ultra_hook_original = original
        return adaptado

    def _word_sync_ligado(self) -> bool:
        """`lyrics_word_sync` com padrão desligado, mesmo sem `settings`.

        `_inject_metadata` é chamado sem instância completa pelos
        programas (teste/ponte antiga: `self=None` ou `__new__` sem
        `__init__`); o padrão é linha por linha (Neutron), nunca erro.
        """
        return bool(getattr(getattr(self, "settings", None), "lyrics_word_sync", False))

    def _separate_translation_ligado(self) -> bool:
        """Representação da tradução: juntas (padrão) ou separadas.

        ``false``: original e tradução juntas em ``LYRICS``,
        intercalados com timestamps iguais (Neutron), sem campo.
        ``true``: separadas -- original só em ``LYRICS``, tradução só
        em ``LYRICS-<LANG>``, sem duplicar (só com LRC embutida).
        Settings antigo sem o atributo cai em juntas.
        """
        return bool(getattr(getattr(self, "settings", None), "lyrics_separate_translation", False))

    def _idioma_alvo(self) -> str:
        """Idioma alvo da tradução: ausente = pt-BR, explícito preservado.

        Atributo ausente no objeto de configurações (contrato antigo)
        cai no padrão pt-BR; ``""`` explícito continua sem tradução e
        outro idioma explícito continua sendo o alvo.
        """
        settings = getattr(self, "settings", None)
        if settings is None or not hasattr(settings, "lyrics_translation_lang"):
            return IDIOMA_ALVO_PADRAO
        return str(settings.lyrics_translation_lang or "").strip()

    def _intervalo_candidata(
        self, candidate: Any, *, assumida: bool = True, promover_automatica: bool | None = None
    ) -> tuple[int, int]:
        """Intervalo de classes da candidata na hierarquia do alvo.

        Automática no alvo sem opt-in é avaliada pelo original
        (classe 3, último recurso) e não promove sobre humana fora
        do alvo; com opt-in é classe 1. Bilíngue com tradução
        desconhecida é intervalo (0, 2): pode ser PT humana, então
        automática opt-in não a apaga na ordenação da reserva.
        ``promover_automatica=True`` força a classe real (relato/
        pendência de automática já entregue).
        """
        language = str(getattr(candidate, "language", "") or "")
        estruturada = getattr(candidate, "estruturada", None)
        bilingue_estruturada = bool(estruturada is not None and getattr(estruturada, "bilingue", False))
        if bilingue_estruturada and estruturada is not None:
            original, traducao = _partes_idioma(language)
            language = (
                f"{original or estruturada.idioma_original or 'unknown'}"
                f"+{traducao or estruturada.idioma_traducao or 'unknown'}"
            )
        optin = bool(getattr(getattr(self, "settings", None), "lyrics_auto_translation", False))
        tipo = getattr(candidate, "translation_kind", "")
        if bilingue_estruturada and not tipo:
            tipo = getattr(estruturada, "tipo_traducao", "") or "humana"
        return _intervalo_classe(
            language,
            bilingual=bool(getattr(candidate, "bilingual", False)) or bilingue_estruturada,
            translation_kind=tipo,
            idioma_alvo=self._idioma_alvo(),
            traducao_automatica=optin,
            assumida=assumida,
            promover_automatica=optin if promover_automatica is None else promover_automatica,
        )

    def _classe_candidata(self, candidate: Any, *, assumida: bool = True) -> int:
        """Pior classe provada da candidata (promoção conservadora)."""
        return self._intervalo_candidata(candidate, assumida=assumida)[1]

    def __init__(
        self,
        genius_token: Any = None,
        session: Any = None,
        settings: Any = None,
        user_agent: Any = None,
        terminal: Any = None,
        diario_erros: Any = None,
    ) -> None:
        """Motor de letras com dependências injetáveis.

        `settings` é duck-typed: basta ter `lyrics_providers`,
        `lyrics_word_sync` e `lyrics_translation_lang` (ver
        `provedores_letra.OpcoesLetra`); `lyrics_auto_translation`
        (tradução automática opt-in, padrão desligado) e
        `only_synced_lyrics` são lidos via `getattr`, então objeto
        antigo sem eles continua servindo. Só sincronizada é regra
        absoluta: `False` antigo não reabre a plana, nem a nativa do
        programa. Sem
        `settings`, valem os padrões de `OpcoesLetra`. `user_agent` troca a identificação HTTP e
        `terminal` troca o módulo de UI (precisa de `tree_last`,
        `tree_mid`, `tail`, `join_meta`, `tagged_lines` e `print_lock`).
        `diario_erros` é o diário que aprende (`DiarioErros`); sem ele,
        valem `settings.diario_erros*` (instância/caminho/pasta de
        config do programa) e, sem nenhum, aprendizado só de sessão
        com a variável `ULTRA_DIARIO_ERROS` (`off` desliga).
        """
        self.genius_token = genius_token
        self.genius = None
        self.settings = settings or OpcoesLetra()
        self.diario_erros = (
            diario_erros
            or getattr(self.settings, "diario_erros", None)
            or DiarioErros(
                caminho=getattr(self.settings, "diario_erros_caminho", None),
                pasta_config=getattr(self.settings, "diario_erros_pasta_config", None),
                env=getattr(self.settings, "diario_erros_env", None) or "ULTRA_DIARIO_ERROS",
            )
        )
        self.user_agent = user_agent or USER_AGENT_PADRAO
        self.terminal = terminal or _ui_padrao
        self._mxm_token: Any = None

        if self.genius_token and lyricsgenius:
            self.genius = lyricsgenius.Genius(self.genius_token, remove_section_headers=True)
            self.genius.verbose = False

        # Sessao HTTP sincrona separada (AsyncClient do downloader nao e' compativel)
        if session is None:
            self.session = make_sync_client(follow_redirects=True)
            self._owns_session = True
        else:
            self.session = session
            self._owns_session = False
        self._extra_providers = ExtraLyricsProviders(
            self.session,
            self.settings,
            LyricsCandidate,
            self._build_bilingual_lrc,
            user_agent=self.user_agent,
        )

    def _diario(self) -> Any:
        # Instância criada sem __init__ (testes/shims antigos) ganha
        # o diário de sessão na primeira consulta, sem quebrar.
        diario = self.__dict__.get("diario_erros")
        if diario is None:
            diario = DiarioErros()
            self.__dict__["diario_erros"] = diario
        return diario

    def close(self) -> None:
        """
        Fecha somente a sessao criada por esta classe; sessoes externas
        continuam vivas.
        """
        if self._owns_session:
            try:
                self.session.close()
            except Exception as e:
                logger.debug(f"Falha ao fechar sessao HTTP do LyricsEngine: {e}")

    @staticmethod
    def _ms_to_lrc_timestamp(ms: Any) -> str:
        """Converte milissegundos para o formato LRC [MM:SS.mmm]."""
        minutes = ms // 60000
        seconds = (ms % 60000) / 1000.0
        return f"[{minutes:02d}:{seconds:06.3f}]"

    def _qobuz_lines_to_lrc(self, lines: Any) -> Any:
        """Converte linhas sincronizadas do Qobuz para LRC canonico.

        Linhas vazias ({"line": ""}) sao marcadores de pausa enviados pela
        propria Qobuz. O simbolo "♪ ♪ ♪" so e' emitido quando a duracao real
        entre o fim da linha anterior e o inicio da seguinte e' de pelo menos
        MIN_PAUSE_DURATION_MS, e ENTRA NO FIM da linha anterior (o "end" dela):
        assim ele aparece assim que a voz para e cobre o silencio inteiro.

        O fim da linha anterior precisa ser conhecido ("end" presente e maior
        que o "start"). Sem ele nao da' para saber onde a pausa comeca: usar
        o "start" como fim contaria a propria duracao do verso cantado como
        se fosse silencio. Nesse caso nenhum simbolo e' emitido.
        """
        lrc_rows = []
        prev_end = None
        pausa_pendente = False

        for entry in lines:
            start = entry.get("start")
            text = (entry.get("line") or "").strip()
            end = entry.get("end")

            # Linha vazia = marcador de pausa da Qobuz
            if start is None and not text:
                if prev_end is not None:
                    pausa_pendente = True
                continue

            if start is None:
                continue

            if pausa_pendente:
                # A linha vazia do Qobuz é necessária, mas não suficiente:
                # pausas curtas demais não justificam um símbolo no player.
                if prev_end is not None:
                    intervalo_ms = start - prev_end
                    if intervalo_ms >= MIN_PAUSE_DURATION_MS:
                        marca = self._ms_to_lrc_timestamp(prev_end)
                        lrc_rows.append(f"{marca} ♪ ♪ ♪")

                pausa_pendente = False

            if text:
                lrc_rows.append(f"{self._ms_to_lrc_timestamp(start)}{text}")

            fim = _fim_confiavel(start, end)
            if fim is not None:
                prev_end = fim
            elif text:
                # Fim desconhecido ou invalido: sem como medir a pausa depois
                # desta linha, entao nenhuma pausa e' inferida a partir dela.
                prev_end = None

        return "\n".join(lrc_rows) if lrc_rows else None

    def _normalize_lrc(self, lrc_text: Any) -> str:
        """Normaliza uma letra LRC para o formato canonico do projeto."""
        if not lrc_text:
            return lrc_text

        timestamp_re = re.compile(r"\[(\d{2,}):(\d{2})\.(\d{1,3})\]")
        normalized = []

        for raw_line in lrc_text.splitlines():
            line = raw_line.rstrip()
            matches = list(timestamp_re.finditer(line))
            if not matches:
                normalized.append(line)
                continue

            # Mantem tags de tempo multiplas, mas normaliza todas para mm:ss.mmm.
            timestamps = []
            for match in matches:
                minutes = int(match.group(1))
                seconds = int(match.group(2))
                millis = int(match.group(3).ljust(3, "0")[:3])
                timestamps.append(self._ms_to_lrc_timestamp(minutes * 60000 + seconds * 1000 + millis))

            text = timestamp_re.sub("", line).lstrip()
            normalized.append("".join(timestamps) + text)

        return "\n".join(normalized)

    @staticmethod
    def _qobuz_lines_to_plain(lines: Any) -> Any:
        """Legado: plana nunca é produzida para gravação (sempre None).

        Mantido só para chamada antiga não quebrar; quem precisa da
        letra usa a sincronizada de ``extract_qobuz_lyrics``.
        """
        del lines
        return None

    def extract_qobuz_lyrics(self, lyrics_response: Any, translation_response: Any = None) -> Any:
        """
        Normaliza letra original e traducao do Qobuz em um formato interno.
        O resultado separa conteudo sincronizado, texto simples e idiomas.
        """
        if not lyrics_response or not isinstance(lyrics_response, dict):
            return None

        original = lyrics_response.get("original")
        if not original or not isinstance(original, dict):
            return None

        lines = original.get("lines") or []
        if not lines:
            return None

        synced = self._qobuz_lines_to_lrc(lines)

        if not synced:
            # Nativa sem sincronia não serve, em nenhuma hipótese.
            return None

        result = {
            "synced": synced,
            "plain": None,
            "source": "qobuz",
            # Sem lang da fonte é desconhecido, nunca chute "en":
            # a reconciliação pelo texto decide (ou fica unknown).
            "lang": original.get("lang") or "unknown",
            "translation_langs": lyrics_response.get("translation_langs", []),
            "translations": [],
        }

        if translation_response and isinstance(translation_response, dict):
            t_lines = translation_response.get("lines") or []
            if t_lines:
                t_synced = self._qobuz_lines_to_lrc(t_lines)
                if t_synced:
                    result["translations"].append(
                        {
                            "language": translation_response.get("lang", "translated"),
                            "plain": None,
                            "synced": t_synced,
                        }
                    )

        return result

    def _build_bilingual_lrc(
        self, original_lrc: str, translated_lrc: str, *, filtrar_duplicatas: bool = True
    ) -> str:
        """Combina letras originais e traduzidas com o mesmo timestamp.

        ``filtrar_duplicatas=False`` é para a tradução automática, cujas
        linhas nascem do verso exato que as originou (inalteradas já foram
        filtradas na origem): a tolerância de 1 s abaixo confundiria a
        tradução com outro verso próximo de mesmo texto em música que
        alterna idiomas. Fontes com horários independentes mantêm o filtro.
        """
        if not original_lrc:
            return translated_lrc or ""
        if not translated_lrc:
            return original_lrc

        # Aceita também [0:01], [00:01] e [00:01.5]: intercalar tradução
        # nunca pode apagar linha original só pelo formato do timestamp.
        tags_re = re.compile(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]")

        def parse_lrc(lrc_text: Any, is_translation: bool = False) -> Any:
            # Só entram linhas com timestamp: metadados LRC ([ti:], [ar:]...)
            # são descartados, já que o cabeçalho é gerado separadamente --
            # menos o [offset:], que ajusta a sincronia e é preservado
            # abaixo. Linha original só com horário é pausa vazia e fica;
            # tradução vazia não entra. Várias tags na mesma linha viram
            # várias entradas, uma por timestamp.
            lines = []
            for line in lrc_text.splitlines():
                tags = tags_re.findall(line)
                text = tags_re.sub("", line).strip()
                if not tags or (is_translation and not text):
                    continue
                for tag in tags:
                    lines.append((tag, text, is_translation))
            return lines

        orig_lines = parse_lrc(original_lrc, is_translation=False)
        trans_lines = parse_lrc(translated_lrc, is_translation=True)

        def tag_to_ms(tag: Any) -> int:
            if not tag:
                return -1
            m = re.match(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]", tag)
            if not m:
                return -1
            fracao = (m.group(3) or "0").ljust(3, "0")[:3]
            return int(m.group(1)) * 60000 + int(m.group(2)) * 1000 + int(fracao)

        # Alguns provedores repetem na resposta traduzida uma linha que não
        # precisou ser traduzida: texto idêntico a um verso original no
        # mesmo instante (ou a até 1 s dele, deriva de timestamp da fonte)
        # é duplicata e sai. O mesmo texto longe dali é outro verso --
        # música que alterna idiomas pode ter a tradução igual a um verso
        # original de outro horário, e ela fica no horário dela.
        originais_por_texto: dict[str, list[int]] = {}
        for tag, text, _ in orig_lines:
            if text:
                originais_por_texto.setdefault(text, []).append(tag_to_ms(tag))

        combined = []
        for tag, text, is_trans in orig_lines + trans_lines:
            if (
                is_trans
                and filtrar_duplicatas
                and any(
                    abs(tag_to_ms(tag) - instante) <= 1000 for instante in originais_por_texto.get(text, [])
                )
            ):
                continue
            combined.append((tag_to_ms(tag), tag, text, is_trans))

        # Ordena por timestamp e mantém a linha original antes da tradução.
        combined.sort(key=lambda x: (x[0], x[3]))

        result = []
        # [offset:] da original ajusta todos os horários no player:
        # descartá-lo dessincronizaria original e tradução juntas.
        offset = re.search(
            r"^\[offset:\s*[+-]?\d+\s*\]\s*$",
            original_lrc,
            flags=re.IGNORECASE | re.MULTILINE,
        )
        if offset:
            result.append(offset.group(0).strip())
        pausas_emitidas = set()
        for timestamp_ms, tag, text, _is_trans in combined:
            if not tag:
                continue

            # A Qobuz pode enviar a linha vazia de pausa tanto na letra original
            # quanto na tradução. Como ambas são convertidas para LRC antes da
            # combinação, isso gera dois marcadores no mesmo instante. A pausa
            # é um evento único: conserva apenas a primeira ocorrência por tempo.
            if text == "♪ ♪ ♪":
                if timestamp_ms in pausas_emitidas:
                    continue
                pausas_emitidas.add(timestamp_ms)

            result.append(f"{tag}{text}")

        return "\n".join(result)

    def _inject_instrumental_pauses(self, lrc_text: Any) -> str:
        """Pausas instrumentais agora vem das linhas vazias do proprio Qobuz.

        A antiga regra de intervalo > 10s foi desativada para não duplicar
        marcadores: as pausas explícitas vêm das linhas vazias do Qobuz e são
        convertidas por _qobuz_lines_to_lrc().
        """
        return lrc_text

    @contextlib.contextmanager
    def _trava_mxm(self) -> Any:
        """Trava do token do Musixmatch respeitando o prazo total.

        Em downloads paralelos outra faixa pode segurar a trava durante
        a obtenção do token; com prazo total aberto, esperar a trava
        também cabe no prazo -- vencido, ``HttpBudgetExceeded`` e a
        reserva é entregue em vez de ficar retida na trava. Sem prazo
        total, espera como sempre.
        """
        restante = tempo_restante_requisicao()
        if restante is None:
            with self._mxm_lock:
                yield
            return
        if restante <= 0 or not self._mxm_lock.acquire(timeout=restante):
            raise HttpBudgetExceeded("", 0.0, "tempo")
        try:
            yield
        finally:
            self._mxm_lock.release()

    def _fetch_musixmatch_lyrics(
        self,
        artist: Any,
        title: Any,
        album: Any = None,
        duration: Any = None,
        isrc: Any = None,
    ) -> Any:
        """Busca letras sincronizadas no Musixmatch (sincrono).

        `album`, `duration` (s) e `isrc` sao dicas opcionais que ajudam a achar
        a gravacao exata; sem elas a busca e' so por artista + titulo.
        """
        headers = {
            "x-mxm-app-version": "10.1.1",
            "User-Agent": "Musixmatch/2025120901 CFNetwork/1404.0.5 Darwin/22.3.0",
        }
        self._mxm_local.meta = None  # so' vale para a consulta que acabar bem

        try:
            with self._trava_mxm():
                if not self._mxm_token:
                    resp_token = request_sync(
                        self.session,
                        "GET",
                        "https://apic-appmobile.musixmatch.com/ws/1.1/token.get?app_id=mac-ios-v2.0",
                        headers=headers,
                        timeout=8,
                    )

                    if resp_token.status_code == 200:
                        data_token = resp_token.json()
                        if data_token.get("message", {}).get("header", {}).get("status_code") == 200:
                            corpo = data_token["message"]["body"]
                            self._mxm_token = corpo["user_token"]

            if self._mxm_token:
                params = {
                    "q_artist": artist,
                    "q_track": title,
                    "format": "json",
                    "namespace": "lyrics_richsynched",
                    "usertoken": self._mxm_token,
                    "app_id": "mac-ios-v2.0",
                }
                if album:
                    params["q_album"] = album
                if duration:
                    params["q_duration"] = round(float(duration))
                if isrc:
                    params["track_isrc"] = isrc
                params.update(self._mxm_part_param())

                resp_lyric = request_sync(
                    self.session,
                    "GET",
                    "https://apic-appmobile.musixmatch.com/ws/1.1/macro.subtitles.get",
                    params=params,
                    headers=headers,
                    timeout=8,
                )

                if resp_lyric.status_code != 200:
                    logger.debug(f"Musixmatch: HTTP {resp_lyric.status_code} para {artist!r} / {title!r}")
                if resp_lyric.status_code == 200:
                    data = resp_lyric.json()
                    cab = data.get("message", {}).get("header", {})
                    if cab.get("status_code") != 200:
                        logger.debug(
                            f"Musixmatch: status {cab.get('status_code')} "
                            f"({cab.get('hint') or 'sem dica'}) para "
                            f"{artist!r} / {title!r}"
                        )
                    if data.get("message", {}).get("header", {}).get("status_code") == 200:
                        body = data["message"]["body"]
                        if "macro_calls" in body and "track.subtitles.get" in body["macro_calls"]:
                            sub_msg = body["macro_calls"]["track.subtitles.get"]["message"]

                            if sub_msg["header"]["status_code"] == 200 and "subtitle_list" in sub_msg["body"]:
                                subtitle_list = sub_msg["body"]["subtitle_list"]
                                if subtitle_list:
                                    self._mxm_local.meta = self._mxm_meta(data, body)
                                    return subtitle_list[0]["subtitle"]["subtitle_body"]
                            logger.debug(
                                f"Musixmatch: sem letra sincronizada para "
                                f"{artist!r} / {title!r} "
                                f"(status {sub_msg['header']['status_code']})"
                            )
                        else:
                            logger.debug(f"Musixmatch: sem 'track.subtitles.get' para {artist!r} / {title!r}")
        except HttpBudgetExceeded:
            # Limite de requisições/prazo: quem chama (fetch_and_inject) pula
            # esta fonte em vez de repetir a mesma consulta com outras dicas.
            raise
        except Exception as e:
            logger.debug(f"Erro ao buscar no Musixmatch: {e}")
        return None

    def _mxm_wants_translation(self) -> bool:
        """True se o usuario pediu traducao e ela nao foi desligada por variavel."""
        if (
            os.environ.get(ENV_MXM_TRADUCAO) or os.environ.get(ENV_MXM_TRADUCAO_LEGADO, "")
        ).strip().lower() in {"off", "0", "no"}:
            return False
        return bool(self._idioma_alvo())

    def _mxm_part_param(self) -> dict:
        """Pede junto da letra, sem requisicao extra, em que idiomas ha' traducao."""
        if not self._mxm_wants_translation():
            return {}
        return {"part": "track_lyrics_translation_status"}

    @staticmethod
    def _mxm_meta(data: Any, body: Any) -> dict:
        """Id da faixa e status das traducoes, lidos da resposta da letra."""
        track_id = None
        identidade: dict[str, Any] = {}
        try:
            calls = body["macro_calls"]
            track = calls["matcher.track.get"]["message"]["body"]["track"]
            track_id = track.get("track_id")
            # Identidade declarada pela resposta (só leitura, se vier):
            # a barreira da cascata rejeita ISRC/título/artista de outra
            # gravação que a busca por nome tenha trazido.
            identidade = {
                "isrc": str(track.get("track_isrc") or ""),
                "duration": track.get("track_length")
                if isinstance(track.get("track_length"), (int, float))
                else None,
                "track": str(track.get("track_name") or ""),
                "artist": str(track.get("artist_name") or ""),
                "album": str(track.get("album_name") or ""),
            }
        except (KeyError, TypeError, AttributeError):
            # Resposta sem `matcher.track.get`: sem id da faixa nao ha' como pedir
            # a traducao; a letra em si continua valendo.
            pass
        return {
            "track_id": track_id,
            "status": mxm_traducao.status_entries(data),
            "identidade": identidade,
        }

    def _fetch_musixmatch_translation(self, track_id: Any, lang: str) -> Any:
        """Traducoes de uma faixa no Musixmatch (`crowd.track.translations.get`).

        Devolve o JSON da resposta ou None. Erros de rede sobem para quem chama.
        """
        headers = {
            "x-mxm-app-version": "10.1.1",
            "User-Agent": "Musixmatch/2025120901 CFNetwork/1404.0.5 Darwin/22.3.0",
        }
        if not self._mxm_token:
            return None
        response = request_sync(
            self.session,
            "GET",
            "https://apic-appmobile.musixmatch.com/ws/1.1/crowd.track.translations.get",
            params={
                "track_id": track_id,
                "selected_language": lang,
                "translation_fields_set": "minimal",
                "comment_format": "text",
                "format": "json",
                "app_id": "mac-ios-v2.0",
                "usertoken": self._mxm_token,
            },
            headers=headers,
            timeout=8,
        )
        if response.status_code != 200:
            return None
        data = response.json()
        header = (data.get("message") or {}).get("header") or {}
        return data if header.get("status_code") == 200 else None

    def _mxm_pode_traduzir(self, alvo: str, meta: Any) -> bool:
        """Ha' idioma pedido, id da faixa e a traducao nao foi desligada."""
        if not (alvo and meta and meta.get("track_id")):
            return False
        return self._mxm_wants_translation()

    def _mxm_veredito(self, text: str, meta: dict, base: str) -> Any:
        """Veredito da traducao (ou None se nao ha' o que verificar ou deu erro)."""
        try:
            if mxm_traducao.status_allows(meta.get("status"), base) is False:
                return None  # o proprio Musixmatch diz que nao ha' (ou esta' incompleta)
            data = self._fetch_musixmatch_translation(meta["track_id"], base)
            pares = mxm_traducao.parse_translation_list(data)
            return mxm_traducao.verify(text, pares, base)
        except Exception as e:
            # Inclui HttpBudgetExceeded (limite de requisicoes): a letra sincronizada
            # ja' achada vale mais que a traducao, entao segue sem ela.
            logger.debug(f"traducao do Musixmatch falhou: {e}", exc_info=True)
            return None

    def _musixmatch_with_translation(self, candidate: Any, query: Any) -> Any:
        """Junta a traducao do Musixmatch a letra SE ela passar em todas as checagens.

        Em qualquer duvida (sem traducao, incompleta, idioma errado, outra versao
        da letra, erro de rede) devolve `candidate` como veio: a letra sincronizada
        original nunca se perde por causa da traducao. Veja mxm_traducao.py.
        """
        alvo = self._idioma_alvo()
        meta: dict = getattr(self._mxm_local, "meta", None) or {}
        if not self._mxm_pode_traduzir(alvo, meta):
            return candidate
        base = mxm_traducao.lang_base(alvo)
        veredito = self._mxm_veredito(candidate.text, meta, base)
        if veredito is None or not veredito.ok:
            if veredito is not None:
                logger.debug(f"traducao do Musixmatch recusada: {veredito.motivo}")
            return candidate
        origem = veredito.idioma_original or "unknown"
        return LyricsCandidate(
            self._build_bilingual_lrc(candidate.text, veredito.lrc or ""),
            candidate.source,
            True,
            language=f"{origem}+{base}",
            bilingual=True,
            translation_kind="humana",
            estruturada=letra_de_lrcs(
                candidate.text,
                veredito.lrc or "",
                idioma_original=origem,
                idioma_traducao=base,
                tipo_traducao="humana",
            ),
            isrc=candidate.isrc,
            upc=candidate.upc,
            duration=candidate.duration,
            track=candidate.track,
            artist=candidate.artist,
            album=candidate.album,
        )

    # ------------------------------------------------------------------
    # Fontes de letra: cada `_provider_*` recebe um LyricsQuery e devolve um
    # LyricsCandidate (ou None). Excecoes de rede podem subir: quem chama
    # (fetch_and_inject) registra o erro e segue para a proxima fonte.
    # ------------------------------------------------------------------
    def _provider_qobuz(self, query: Any) -> Any:
        """Letra SINCRONIZADA enviada pela API do Qobuz (com traducao, se houver).

        Texto plano do Qobuz e' ignorado: sem timestamps, esta fonte nao serve.
        """
        lyrics = self.extract_qobuz_lyrics(query.qobuz_lyrics_response, query.qobuz_translation_response)
        if not lyrics:
            return None

        original_sync = lyrics.get("synced")
        if not original_sync:
            return None

        # Só tradução sincronizada NO IDIOMA ALVO serve (provedor Qobuz
        # só alvo): fora do alvo ela não entra nem como reserva daqui --
        # a candidata sai monolíngue e a cascata segue procurando PT
        # humana/automática; EN/outra humana de outra fonte vira reserva.
        # Sem alvo pedido (`lyrics_translation_lang` vazio explícito),
        # nenhuma tradução entra, mesmo entregue pelo chamador.
        alvo = self._idioma_alvo()
        base_alvo = mxm_traducao.lang_base(alvo) if alvo else ""
        translations = [t for t in lyrics.get("translations", []) if t.get("synced")] if base_alvo else []
        orig_lang = str(lyrics.get("lang") or "unknown").lower()
        # Variante exata do alvo primeiro (pt-BR), depois a base (pt).
        best = next(
            (
                t
                for t in translations
                if str(t.get("language", "")).strip().lower().replace("_", "-") == alvo.lower()
            ),
            None,
        ) or next(
            (t for t in translations if mxm_traducao.lang_base(t.get("language")) == base_alvo),
            None,
        )

        if best:
            trans_lang = str(best.get("language") or "unknown").lower()
            lang_tag = f"{orig_lang}+{trans_lang}"
            final_sync = self._build_bilingual_lrc(original_sync, best["synced"])
        else:
            trans_lang = ""
            lang_tag = orig_lang
            final_sync = original_sync

        estruturada = letra_de_lrcs(
            original_sync,
            best["synced"] if best else None,
            idioma_original=orig_lang,
            idioma_traducao=trans_lang,
            tipo_traducao="humana" if best else "",
        )
        if estruturada is not None:
            # Fim conhecido da fonte vence o "próxima linha" do render.
            fins: dict[int, int] = {}
            linhas_qobuz = ((query.qobuz_lyrics_response or {}).get("original") or {}).get("lines") or []
            for entrada in linhas_qobuz:
                if isinstance(entrada, dict):
                    fim = _fim_confiavel(entrada.get("start"), entrada.get("end"))
                    if fim is not None and entrada.get("start") is not None:
                        fins.setdefault(int(entrada["start"]), int(fim))
            if fins:
                from dataclasses import replace as _replace

                estruturada = _replace(
                    estruturada,
                    linhas=tuple(
                        _replace(linha, fim_ms=fins.get(linha.inicio_ms or -1, linha.fim_ms))
                        for linha in estruturada.linhas
                    ),
                )
        return LyricsCandidate(
            final_sync,
            "Qobuz",
            True,
            language=lang_tag,
            bilingual=bool(best),
            translation_kind="humana" if best else "",
            estruturada=estruturada,
        )

    def _provider_binilyrics(self, query: Any) -> Any:
        """BiniLyrics: TTML estilo Apple Music (sync por palavra/linha).

        Precisa da duracao da faixa (a API exige segundos) e usa o ISRC ou o
        UPC, quando existem, para achar a gravacao exata. Veja ultra_core/letras/binilyrics.py.
        """
        try:
            duration = round(float(query.duration))
        except (TypeError, ValueError):
            return None
        if duration <= 0:
            return None

        headers = {"User-Agent": self.user_agent}
        params = {
            "track": query.track,
            "artist": query.artist,
            "duration": duration,
            "album": query.album or "",
        }
        response = request_sync(
            self.session,
            "GET",
            binilyrics.API_URL,
            params=params,
            headers=headers,
            timeout=10,
        )
        if response.status_code != 200:
            return None

        chosen = binilyrics.select_candidate(
            (response.json() or {}).get("results"),
            isrc=query.isrc,
            upc=query.upc,
            title=query.track,
            artist=query.artist,
            album=query.album,
            duration=duration,
        )
        if not chosen:
            return None

        ttml = request_sync(self.session, "GET", chosen["lyricsUrl"], headers=headers, timeout=15)
        if ttml.status_code != 200:
            return None
        doc = binilyrics.parse_ttml(ttml.text)

        # Letra plana (TTML sem tempos) nao serve.
        if doc.timing == "plain":
            return None

        target = self._idioma_alvo()
        trans_lang = binilyrics.pick_translation_lang(
            doc,
            target or "",
            automatica_optin=bool(getattr(getattr(self, "settings", None), "lyrics_auto_translation", False)),
        )
        if trans_lang and binilyrics.translation_is_automatic(doc, trans_lang):
            logger.debug("BiniLyrics: tradução %s marcada como automática", trans_lang)
        language = str(doc.language or "unknown").lower()
        bilingual = False

        # Por palavra so se o projeto pedir (settings.lyrics_word_sync):
        # a maioria dos players nao entende o LRC estendido.
        use_words = doc.timing == "word" and self._word_sync_ligado()
        text = binilyrics.to_word_lrc(doc) if use_words else binilyrics.to_line_lrc(doc)
        if trans_lang:
            trans = binilyrics.translation_lrc(doc, trans_lang)
            if trans:
                text = self._build_bilingual_lrc(text, trans)
                bilingual = True

        if not has_lrc_timestamps(text):
            return None
        if bilingual:
            language = f"{language}+{trans_lang.lower()}"
        # TTML marcado como automático é nomeado como tal (COMMENT e rank);
        # o resto é tradução da fonte, humana.
        automatica = bool(bilingual and trans_lang and binilyrics.translation_is_automatic(doc, trans_lang))
        estruturada = letra_de_ttml(
            doc,
            # "zxx": nenhuma tradução escolhida não pode virar a
            # única do documento na estruturada (alvo vazio/original
            # já no alvo continuam monolíngues de verdade).
            idioma_traducao=trans_lang if bilingual else "zxx",
            tipo_traducao="automatica" if automatica else "humana" if bilingual else "",
        )
        if estruturada is not None and not self._word_sync_ligado():
            # Word-by-word só com lyrics_word_sync=true: desligado,
            # TTML vira linha preservando timestamp/tradução da linha.
            estruturada = sem_sincronizacao_palavra(estruturada)
        return LyricsCandidate(
            text,
            binilyrics.SOURCE_LABEL,
            True,
            language=language,
            bilingual=bilingual,
            translation_kind="automatica" if automatica else "humana" if bilingual else "",
            estruturada=estruturada,
            isrc=str(chosen.get("isrc") or ""),
            upc=str(chosen.get("upc") or chosen.get("barcode") or ""),
            duration=chosen.get("duration") if isinstance(chosen.get("duration"), (int, float)) else None,
            track=str(chosen.get("track_name") or ""),
            artist=str(chosen.get("artist_name") or ""),
            album=str(chosen.get("album_name") or ""),
        )

    # Provedores BitChord cuja resposta não depende do token Musixmatch.
    # O adaptador comum só devolve letras com timestamps válidos.
    def _provider_lrcred(self, query: Any) -> Any:
        return self._extra_providers.lrc_red(query)

    def _provider_betterlyrics(self, query: Any) -> Any:
        return self._extra_providers.betterlyrics(query)

    def _provider_lyricsplus(self, query: Any) -> Any:
        return self._extra_providers.lyricsplus(query)

    def _provider_simpmusic(self, query: Any) -> Any:
        return self._extra_providers.simpmusic(query)

    def _provider_unison(self, query: Any) -> Any:
        return self._extra_providers.unison(query)

    def _provider_kugou(self, query: Any) -> Any:
        return self._extra_providers.kugou(query)

    def _provider_megalobiz(self, query: Any) -> Any:
        return self._extra_providers.megalobiz(query)

    def _provider_musixmatch(self, query: Any) -> Any:
        """Musixmatch: so letra sincronizada (texto puro e' descartado).

        Ordem das tentativas: (1) so na primeira variante de nome, com o ISRC
        (identifica a gravacao exata, e e' dela que vem a traducao) + album +
        duracao; (2) album + duracao; (3) so artista + titulo. Cada variante
        limpa (sem feat. etc.) repete (2) e (3). Se o ISRC nao achar nada, tudo
        segue como antes: ele so' acrescenta uma tentativa, nunca tira uma.
        """
        hints = {"album": query.album, "duration": query.duration}
        has_hints = any(hints.values())
        isrc = self._mxm_isrc(query)
        for i, (artist, track) in enumerate(query_variants(query.artist, query.track)):
            attempts = [hints, {}] if has_hints else [{}]
            if isrc and i == 0:
                attempts.insert(0, {**hints, "isrc": isrc})
            for extra in attempts:
                text = self._fetch_musixmatch_lyrics(artist, track, **extra)
                if has_lrc_timestamps(text) and letra_sincronizada_valida(text):
                    meta = getattr(self._mxm_local, "meta", None) or {}
                    candidata = LyricsCandidate(text, "Musixmatch", True, **(meta.get("identidade") or {}))
                    if not self._identidade_compativel(candidata, query):
                        continue  # outra gravação: tenta a próxima variante
                    if not lrc_fits_duration(text, query.duration) and not self._identidade_forte(
                        candidata, query
                    ):
                        continue  # duração divergente sem identidade forte
                    return self._musixmatch_with_translation(candidata, query)
        return None

    @staticmethod
    def _mxm_isrc(query: Any) -> str:
        """ISRC valido (12 caracteres) para a busca, ou '' (sem ISRC ou desligado).

        `ULTRA_CORE_MXM_ISRC=off` volta a identificar so por nome/album/duracao.
        """
        if (os.environ.get(ENV_MXM_ISRC) or os.environ.get(ENV_MXM_ISRC_LEGADO, "")).strip().lower() in {
            "off",
            "0",
            "no",
        }:
            return ""
        isrc = re.sub(r"[\s-]", "", str(getattr(query, "isrc", "") or "")).upper()
        return isrc if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}\d{7}", isrc) else ""

    def _provider_lrclib(self, query: Any) -> Any:
        """LRCLIB: so `syncedLyrics`.

        Para cada variante (artista, titulo) tenta com album + duracao e repete
        sem o album. `plainLyrics` nunca entra. A duracao da faixa entra
        na busca e o resultado e' rejeitado se a duracao dele destoar
        sem identidade forte (titulo+artista+album conferindo vence).
        """
        url = "https://lrclib.net/api/get"
        headers = {"User-Agent": self.user_agent}
        try:
            duration = round(float(query.duration))
        except (TypeError, ValueError):
            duration = None
        if duration is not None and duration <= 0:
            duration = None

        for artist, track in query_variants(query.artist, query.track):
            params = {"artist_name": artist, "track_name": track}
            if query.album:
                params["album_name"] = query.album
            if duration:
                params["duration"] = duration
            response = request_sync(self.session, "GET", url, params=params, headers=headers, timeout=12)

            # Erros transitórios já passaram pelos retries de request_sync().
            # Repetir a mesma faixa sem álbum ou com outras variantes não ajuda
            # quando o próprio LRCLIB está indisponível (ex.: 502/503).
            status = response.status_code
            if status in {408, 425, 429} or status >= 500:
                logger.debug(
                    "LRCLIB indisponível para %s - %s (HTTP %s); interrompendo as variantes desta faixa",
                    artist,
                    track,
                    status,
                )
                return None

            # 404/resultado não encontrado pode se beneficiar da busca sem álbum.
            if status != 200 and "album_name" in params:
                params = {k: v for k, v in params.items() if k != "album_name"}
                response = request_sync(self.session, "GET", url, params=params, headers=headers, timeout=12)
                status = response.status_code
                if status in {408, 425, 429} or status >= 500:
                    logger.debug(
                        "LRCLIB indisponível para %s - %s (HTTP %s); interrompendo as variantes desta faixa",
                        artist,
                        track,
                        status,
                    )
                    return None
            if status != 200:
                continue

            data = response.json() or {}
            synced = data.get("syncedLyrics")
            if not isinstance(synced, str) or not letra_sincronizada_valida(synced):
                continue  # plainLyrics nunca entra
            found = data.get("duration")
            candidata = LyricsCandidate(
                synced,
                "LRCLIB",
                True,
                duration=float(found) if isinstance(found, (int, float)) else None,
                track=str(data.get("trackName") or ""),
                artist=str(data.get("artistName") or ""),
                album=str(data.get("albumName") or ""),
            )
            if not self._identidade_compativel(candidata, query):
                continue  # outra gravação: tenta a próxima variante
            if not self._identidade_forte(candidata, query):
                if duration and found:
                    try:
                        if abs(float(found) - duration) > binilyrics.DURATION_TOLERANCE_S:
                            continue
                    except (TypeError, ValueError):
                        # Duração inválida no resultado: aceita sem comparar.
                        pass
                if not lrc_fits_duration(synced, duration):
                    continue
            return candidata
        return None

    def _provider_genius(self, query: Any) -> None:
        """Genius so tem texto puro: desativado (nunca devolve letra)."""
        return

    # ------------------------------------------------------------------
    # Gravacao e mensagens (compartilhadas por todas as fontes)
    # ------------------------------------------------------------------
    @staticmethod
    def _delivery_message(
        candidate: Any,
        embed_lyrics: Any,
        save_lrc: Any,
        ok: Any,
        ident: str = "",
        terminal: Any = None,
        save_ttml: Any = False,
        embedded_ttml: Any = False,
    ) -> Any:
        """(tipo, mensagem) do resultado da gravação, no estilo da árvore.

        ``ident`` é o "[NN] título" da faixa: em modo paralelo a linha pode
        aparecer longe da que anunciou a busca, então ela se identifica.
        """
        terminal = terminal or _ui_padrao
        nome = f" {ident}" if ident else ""
        ramo = f" {terminal.tree_last()} "
        if not ok:
            return "error", terminal.tail(
                f"{ramo}Falha ao gravar letras:{nome}",
                terminal.join_meta("sincronizadas", f"via {candidate.source}"),
            )
        # O padrão (metadata + .lrc) não precisa ser repetido em toda linha:
        # só avisa quando a gravação foi parcial. TTML opt-in gravado é
        # nomeado (arquivo novo ao lado do áudio não passa em silêncio).
        if embed_lyrics and save_lrc:
            destino = ""
        elif save_lrc and not embed_lyrics:
            destino = "só em .lrc"
        elif embed_lyrics and not save_lrc:
            destino = "só no metadata"
        else:
            destino = "só em .ttml" if save_ttml else ""
        return ("ok" if embed_lyrics and save_lrc else "lyrics"), terminal.tail(
            f"{ramo}Letras:{nome}",
            terminal.join_meta(
                "BILINGUAL" if candidate.bilingual else "",
                "sincronizadas",
                destino,
                "TTML arquivo" if save_ttml and (embed_lyrics or save_lrc) else "",
                "TTML embutido" if embedded_ttml else "",
                f"via {candidate.source}",
            ),
        )

    @staticmethod
    def _estruturada_da_candidata(candidate: Any) -> LetraEstruturada | None:
        """Estruturada da candidata ou derivada inequívoca do texto dela.

        Estruturada sem tempos (TTML plano) nunca alimenta TTML/campo:
        é ignorada e a derivação cai no texto sincronizado da
        candidata -- sem texto sincronizado, nada é derivado.
        """
        estruturada = getattr(candidate, "estruturada", None)
        if estruturada is not None and estruturada.sincronizada:
            return estruturada
        derivada = derivar_de_principal(
            candidate.text,
            idioma=getattr(candidate, "language", "") or "",
            tipo_traducao=getattr(candidate, "translation_kind", "") or "",
        )
        if derivada is not None and derivada.sincronizada:
            return derivada
        idioma = str(getattr(candidate, "language", "") or "").split("+")[0]
        de_lrcs = letra_de_lrcs(candidate.text, idioma_original=idioma)
        return de_lrcs if de_lrcs is not None and de_lrcs.sincronizada else None

    def _deliver(
        self,
        file_path: Any,
        candidate: Any,
        result: Any,
        embed_lyrics: Any = True,
        save_lrc: Any = False,
        dry_run: bool = False,
        save_ttml: Any = False,
        destinos: DestinosLetra | None = None,
        lyrics_separate_translation: bool | None = None,
        forcar: bool = False,
    ) -> Any:
        """Grava a letra nos destinos formato x local e preenche `result`.

        Sem ``destinos``, vale o legado: ``embed_lyrics``=LRC embutida,
        ``save_lrc``=.lrc arquivo, ``save_ttml``=.ttml arquivo. Com
        destinos, os quatro são independentes: TTML embutido vai no
        campo LYRICS_TTML, arquivos são sidecars (``.lrc`` sempre
        juntas, timestamps iguais -- arquivo único não separa tags).
        Na LRC embutida, ``lyrics_separate_translation=False`` (padrão,
        juntas) grava original+tradução intercalados em ``LYRICS``;
        ``True`` (separadas) grava original só em ``LYRICS`` e tradução
        só em ``LYRICS-<LANG>``, sem duplicar.
        Destino fora da matriz nunca apaga o que já existe no arquivo;
        ``forcar`` sem opt-in só remove campo antigo exatamente igual
        à tradução já na principal nova, preservando alternativa.
        Sidecars gravam antes do embed para o COMMENT (slot 07) só
        nomear o que existe de fato. `dry_run` só preenche `result`.
        """
        if lyrics_separate_translation is None:
            lyrics_separate_translation = bool(
                getattr(destinos, "traducao_separada", False)
                or LyricsEngine._separate_translation_ligado(self)
            )
        if destinos is None:
            destinos = DestinosLetra(
                traducao_separada=bool(lyrics_separate_translation),
                formato="ambos" if save_ttml else "lrc",
                local=(
                    "ambos"
                    if (embed_lyrics and (save_lrc or save_ttml))
                    else "arquivo"
                    if (save_lrc or save_ttml)
                    else "embutida"
                ),
            )
            # Legado exato: save_ttml sem save_lrc não cria .lrc, e
            # embed+save_ttml sem save_lrc não embute TTML.
            destinos = _DestinosExatos(
                _lrc_embutida=bool(embed_lyrics),
                _lrc_arquivo=bool(save_lrc),
                _ttml_embutida=False,
                _ttml_arquivo=bool(save_ttml),
                formato=destinos.formato,
                local=destinos.local,
                traducao_separada=bool(lyrics_separate_translation),
            )
        candidate = self._reconciliar_idioma(candidate)
        result["synchronized"] = candidate.synchronized
        result["bilingual"] = candidate.bilingual
        result["translation_kind"] = getattr(candidate, "translation_kind", "") or ""
        result["language"] = candidate.language
        result["lyrics_format"] = destinos.formato
        result["lyrics_location"] = destinos.local
        result["lyrics_separate_translation"] = bool(lyrics_separate_translation)
        result.setdefault("translation_field", None)
        if not (candidate.synchronized and letra_sincronizada_valida(candidate.text)):
            # Barreira absoluta também na entrega direta: plana não
            # grava nada novo, em nenhum destino.
            result["synchronized"] = False
            result["success"] = False
            return False
        estruturada = self._estruturada_da_candidata(candidate)
        if estruturada is not None and not self._word_sync_ligado():
            estruturada = sem_sincronizacao_palavra(estruturada)
        campo = estruturada.campo_traducao if estruturada is not None else None
        texto_traducao = estruturada.texto_traducao() if estruturada is not None else None
        if not texto_traducao or not lyrics_separate_translation:
            campo = None
            texto_traducao = None
        # Fonte dentro do próprio TTML (arquivo e embutido): a próxima
        # atualização lê o rank dele, sem herdar o da LRC independente.
        texto_ttml = renderizar_ttml(estruturada, fonte=candidate.source) if estruturada is not None else None
        if not self._word_sync_ligado():
            # Neutron é linha por linha: word-sync da candidata só
            # fica com lyrics_word_sync=true explícito, no LRC, no
            # campo e no TTML -- timestamp da linha e tradução no
            # mesmo timestamp preservados.
            candidate.text = remover_sincronizacao_palavra_lrc(candidate.text)

        if dry_run:
            result["embedded_lrc"] = bool(destinos.lrc_embutida)
            result["embedded_ttml"] = bool(destinos.ttml_embutida and texto_ttml)
            result["embedded"] = bool(result["embedded_lrc"] or result["embedded_ttml"])
            result["saved_external"] = bool(destinos.lrc_arquivo)
            result["saved_ttml"] = bool(destinos.ttml_arquivo and estruturada is not None)
            result["translation_field"] = (
                campo if destinos.lrc_embutida and lyrics_separate_translation else None
            )
            result["success"] = True
            result["source"] = candidate.source
            return True

        if destinos.ttml_arquivo and estruturada is not None:
            result["saved_ttml"] = gravar_sidecar_ttml(
                file_path,
                estruturada,
                fonte=candidate.source,
                lyrics_word_sync=bool(self._word_sync_ligado()),
            )
        if destinos.lrc_embutida or destinos.ttml_embutida:
            gravou = self._inject_metadata(
                file_path,
                candidate.text if destinos.lrc_embutida else "",
                source=candidate.source,
                language=candidate.language,
                bilingual=candidate.bilingual,
                translation_kind=getattr(candidate, "translation_kind", "") or "",
                campo_traducao=campo if destinos.lrc_embutida else None,
                texto_traducao=texto_traducao if destinos.lrc_embutida else None,
                ttml_gravado=bool(result.get("saved_ttml")),
                texto_ttml=texto_ttml if destinos.ttml_embutida else None,
                lyrics_separate_translation=bool(lyrics_separate_translation),
                forcar=bool(forcar and destinos.lrc_embutida),
            )
            result["embedded_lrc"] = bool(gravou and destinos.lrc_embutida)
            result["embedded_ttml"] = bool(gravou and destinos.ttml_embutida and texto_ttml)
            result["embedded"] = bool(result["embedded_lrc"] or result["embedded_ttml"])
            if result["embedded_lrc"]:
                result["translation_field"] = campo
        if destinos.lrc_arquivo:
            result["saved_external"] = self._save_lrc_file(
                file_path,
                candidate.text,
                source=candidate.source,
                language=candidate.language,
                translation_kind=getattr(candidate, "translation_kind", "") or "",
            )

        if result["embedded"] or result["saved_external"] or result.get("saved_ttml"):
            result["success"] = True
            result["source"] = candidate.source
        return result["success"]

    def fetch_and_inject(
        self,
        file_path: Any,
        artist: Any,
        track: Any,
        album: Any,
        save_lrc: bool | None = None,
        embed_lyrics: bool | None = None,
        save_ttml: bool | None = None,
        lyrics_format: str | None = None,
        lyrics_location: str | None = None,
        lyrics_separate_translation: bool | None = None,
        qobuz_lyrics_response: Any = None,
        qobuz_translation_response: Any = None,
        track_number: Any = None,
        isrc: Any = None,
        duration: Any = None,
        quiet: bool = False,
        better_than: Any = None,
        current_translation_kind: Any = "",
        current_language: Any = "",
        forcar: bool = False,
        buffer_output: bool = False,
        network_budget: Any = None,
        total_budget: Any = None,
        on_provider: Any = None,
        dry_run: bool = False,
        upc: Any = None,
        video_id: Any = None,
        track_id: Any = None,
    ) -> Any:
        """
        Percorre as fontes de LyricsEngine.PROVIDERS e grava a primeira letra
        SINCRONIZADA encontrada,
        respeitando as opcoes de saida. Letra plana e' sempre descartada,
        em qualquer hipotese (``only_synced_lyrics=false`` antigo nao
        reabre, nem a nativa), e nao achar sincronizada nunca apaga
        letra ja' gravada nem grava nada novo. A
        traducao em portugues e priorizada quando estiver disponivel. Se uma
        fonte falhar (rede, API), segue para a proxima.
        Retorna dict com status da operacao para o chamador conferir.

        `track_number`, quando informado, prefixa toda linha impressa aqui
        com "[NN]" -- em modo paralelo, varias faixas buscam letra ao mesmo
        tempo, e sem essa marca nao da pra saber, so pelo texto, a qual
        faixa uma linha de resultado ("injetado!"/"sem traducao") pertence
        quando ela aparece longe da linha "Procurando letras para: "
        que a precedeu (misturada com outras linhas de progresso de
        download no meio). Mesma numeracao usada em "Em Progresso: [NN] ...".

        `isrc`, `upc`, `duration` (segundos) e `video_id` são opcionais;
        SimpMusic só é consultado quando há um ID de vídeo do YouTube válido.

        Formato/local: `lyrics_format`/`lyrics_location` da chamada
        vencem os das configurações (`lyrics_format=lrc`,
        `lyrics_location=embutida` por padrão); settings sem esses
        atributos caem no legado `embed_lyrics`/`save_lrc`/`save_ttml`
        (None segue `lyrics_ttml` legado). Representação da tradução:
        `lyrics_separate_translation=False` (padrão, juntas) intercala
        original+tradução em LYRICS com timestamps iguais; `True`
        (separadas) grava original só em LYRICS e tradução só em
        LYRICS-<LANG>, sem duplicar, só com LRC embutida. TTML
        embutido vai em LYRICS_TTML com a tradução em xml:lang.
        `quiet=True` omite as linhas de progresso/sucesso/aviso (quem chama,
        como o comando `lyrics`, monta a propria saida a partir do retorno).
        Linhas de ERRO continuam sendo impressas.

        `better_than` (prioridade, 1 a 5): so consulta fontes MELHORES que ela.
        Usado pelo comando `lyrics` para trocar uma letra de fonte inferior sem
        nunca gravar uma pior; sem resultado, o arquivo nao e' tocado.
        `current_translation_kind` ("humana"/"automatica"/"nenhuma", lido do
        COMMENT gravado) e `current_language` ("es+en", "en+pt", lido do
        LYRICS_LANG/COMMENT) refinam a comparação pela hierarquia do alvo
        (padrão pt-BR): humana no alvo nunca é substituída por fora do
        alvo/automática, mas humana fora do alvo (es+en) sobe p/ PT humana
        ou automática opt-in, e automática/sem tradução pode ser trocada
        por humana mesmo no empate de rank. Sem eles, o idioma/tipo são
        lidos da letra já gravada no arquivo.

        `forcar=True` (``--force``): a regra compartilhada de
        `decidir_substituicao_letra` -- existente sem sincronia é
        sobrescrita por sincronizada válida; sem sincronizada que
        sirva, a existente fica (``kept_existing=True``, sem erro);
        sincronizada boa nunca é apagada com vazio nem rebaixada
        (empate de rank/tipo renova, pior não entra). Sem
        `better_than`, a proteção é derivada da letra já gravada no
        arquivo (embutida ou sidecar ``.lrc``), com ou sem `forcar`.

        `buffer_output=True` (modo paralelo): guarda as linhas desta faixa e as
        escreve juntas, de uma vez, no fim -- sem ficar segurando o
        `print_lock` durante a rede, o que travava as outras faixas e o loop.

        `network_budget` (segundos, por fonte): limita quanto cada fonte pode
        ESPERAR (cooldown de 429, novas tentativas). Passando do combinado, a
        fonte e' pulada e a proxima e' tentada, em vez de dormir ate 60 s.
        `None` (padrao) mantem o comportamento de esperar o cooldown inteiro.

        `total_budget` (segundos, opcional): prazo total da cascata inteira,
        compartilhado por todos os provedores e pela tradução automática
        (Google) da entrega. O timeout de cada requisição é limitado ao
        tempo restante, fonte nova não é consultada com o prazo vencido e,
        vencido o prazo, a letra sincronizada de reserva já achada é
        entregue como está (sem esperar tradução humana/automática) em vez
        de se perder; sem reserva, devolve sem letra com
        ``deadline_exceeded=True`` e erro de tempo esgotado. A gravação
        local da entrega não é cortada pelo prazo. `None` (padrão) mantém
        os provedores sem teto total, mas o Google continua com teto
        próprio: no máximo 15 s no total (ou `network_budget`, se menor),
        compartilhados entre a espera do semáforo e todos os lotes; com
        `total_budget`, vale o menor entre esse teto e o restante total.

        `on_provider` (opcional): chamado com o rótulo da fonte
        (``"LRCLIB"``, ``"Musixmatch"``...) logo antes de cada consulta
        de provedor, para quem chama mostrar a etapa atual. Quando a
        tradução automática realmente vai consultar o Google (sem cache,
        com linhas enviáveis e prazo vivo), também recebe
        ``"Google Tradutor"`` antes da espera do semáforo; exceção do
        callback é ignorada e nunca derruba a cascata.
        """
        saida = []

        def _escrever(linhas: Any) -> None:
            if buffer_output:
                saida.extend(linhas)
                return
            for linha in linhas:
                tqdm.write(linha)

        # Prazo total da cascata: um orçamento só, com timeout de
        # requisição limitado ao restante, aberto aqui para valer nos
        # provedores e no Google da entrega (os orçamentos internos por
        # fonte/tradução aninham pegando o mais restrito, sem afrouxar).
        total_valor = None if total_budget is None else max(0.0, float(total_budget))
        prazo_total = None if total_valor is None else time.monotonic() + total_valor
        orcamento_total: Any = contextlib.nullcontext()
        if total_valor is not None:
            orcamento_total = http_budget(
                total_valor,
                max_cooldown_wait=min(LYRICS_MAX_COOLDOWN_WAIT, total_valor),
                limitar_timeout=True,
            )
        try:
            with orcamento_total:
                return self._fetch_and_inject(
                    _escrever,
                    network_budget,
                    file_path,
                    artist,
                    track,
                    album,
                    save_lrc=save_lrc,
                    embed_lyrics=embed_lyrics,
                    save_ttml=save_ttml,
                    lyrics_format=lyrics_format,
                    lyrics_location=lyrics_location,
                    lyrics_separate_translation=lyrics_separate_translation,
                    qobuz_lyrics_response=qobuz_lyrics_response,
                    qobuz_translation_response=qobuz_translation_response,
                    track_number=track_number,
                    isrc=isrc,
                    duration=duration,
                    quiet=quiet,
                    better_than=better_than,
                    current_translation_kind=current_translation_kind,
                    current_language=current_language,
                    forcar=forcar,
                    dry_run=dry_run,
                    upc=upc,
                    video_id=video_id,
                    track_id=track_id,
                    total_budget=total_valor,
                    prazo_total=prazo_total,
                    on_provider=on_provider,
                )
        finally:
            if saida:
                # Um bloco so' por faixa: o lock e' tomado por um instante, so'
                # para as linhas nao se misturarem com as de outras faixas.
                with self.terminal.print_lock:
                    for linha in saida:
                        tqdm.write(linha)

    # Dedup da busca por fonte: a mesma faixa repetida (playlist com
    # duplicata, álbum + faixa avulsa, re-download) consultava cada
    # fonte de novo, e faixas paralelas da mesma gravação disparavam
    # a mesma requisição ao mesmo tempo. Candidata positiva fica em
    # cache limitado da instância e consulta em voo é dividida entre
    # threads; negativa/erro NÃO é cacheada (fonte limitada ou erro
    # transitório tenta de novo na próxima faixa, como sempre).
    _DEDUP_MAXIMO = 512
    _dedup_lock_classe = threading.Lock()

    def _dedup_estado(self) -> tuple[threading.Lock, OrderedDict, dict]:
        estado = self.__dict__.get("_dedup_estado_cache")
        if estado is None:
            with LyricsEngine._dedup_lock_classe:
                estado = self.__dict__.get("_dedup_estado_cache")
                if estado is None:
                    estado = (threading.Lock(), OrderedDict(), {})
                    self.__dict__["_dedup_estado_cache"] = estado
        return estado

    def _chave_dedup(self, provider_name: str, query: Any, network_budget: Any) -> tuple:
        # A chave preserva TODAS as pistas que mudam o resultado do
        # provedor: track_id/ISRC complementam, não substituem
        # artista/faixa/álbum/duração/UPC/vídeo. Mesmo ISRC com
        # duração ou vídeo diferentes é outra versão para o
        # provedor (LRCLIB rejeita duração incompatível, SimpMusic
        # consulta pelo vídeo) e não pode herdar a candidata.
        identidade = (
            getattr(query, "track_id", None),
            str(query.isrc).strip().upper() if getattr(query, "isrc", None) else None,
            str(query.artist or "").strip().casefold(),
            str(query.track or "").strip().casefold(),
            str(query.album or "").strip().casefold(),
            query.duration,
            query.upc,
            query.video_id,
        )
        # A candidata de uma fonte depende do idioma de tradução e do
        # word-sync pedidos; a do Qobuz, da resposta entregue (outra
        # resposta = outra consulta, sem dedup entre elas).
        resposta = id(query.qobuz_lyrics_response) if provider_name == "_provider_qobuz" else None
        return (
            provider_name,
            identidade,
            self._idioma_alvo(),
            bool(self._word_sync_ligado()),
            network_budget,
            resposta,
        )

    def _consultar_fonte_dedup(self, provider_name: str, query: Any, network_budget: Any) -> Any:
        """``_consultar_fonte`` com dedup por track_id/ISRC e em voo.

        Candidata obtida com o prazo total já vencido (ex.: tradução do
        Musixmatch cortada pelo prazo, letra sincronizada sem tradução)
        vale como reserva desta chamada, mas não é publicada no cache
        como resultado completo: a próxima cópia da faixa, com tempo,
        consulta a fonte de novo. Seguidor em voo que ainda tem prazo
        também reconsulta em vez de herdar a versão interrompida.
        """
        chave = self._chave_dedup(provider_name, query, network_budget)
        trava, cache, em_voo = self._dedup_estado()
        reconsultou = False
        while True:
            with trava:
                pronta = cache.get(chave)
                if pronta is not None:
                    cache.move_to_end(chave)
                    return copy.copy(pronta)
                espera = em_voo.get(chave)
                if espera is None:
                    espera = [threading.Event(), None, None]
                    em_voo[chave] = espera
                    lider = True
                else:
                    lider = False
            if not lider:
                # Com prazo total aberto, esperar a consulta da outra thread
                # também cabe no prazo: vencido, desiste sem tocar na entrada
                # em voo (o líder conclui como sempre). Sem prazo total,
                # espera como sempre.
                restante = tempo_restante_requisicao()
                if restante is None:
                    espera[0].wait()
                elif restante <= 0 or not espera[0].wait(restante):
                    raise HttpBudgetExceeded("", 0.0, "tempo")
                if espera[2] is not None:
                    raise espera[2]
                candidata = espera[1]
                if (
                    candidata is not None
                    and getattr(candidata, "_prazo_interrompeu", False)
                    and not reconsultou
                    and (restante is None or restante > 0)
                ):
                    reconsultou = True
                    continue
                return copy.copy(candidata) if candidata is not None else None
            try:
                candidata = self._consultar_fonte(provider_name, query, network_budget)
            except BaseException as exc:
                with trava:
                    em_voo.pop(chave, None)
                    espera[2] = exc
                    espera[0].set()
                raise
            restante = tempo_restante_requisicao()
            interrompida = candidata is not None and restante is not None and restante <= 0
            if interrompida:
                candidata._prazo_interrompeu = True
            with trava:
                em_voo.pop(chave, None)
                if candidata is not None and not interrompida:
                    cache[chave] = copy.copy(candidata)
                    cache.move_to_end(chave)
                    while len(cache) > self._DEDUP_MAXIMO:
                        cache.popitem(last=False)
                espera[1] = candidata
                espera[0].set()
            return candidata

    def _somente_sincronizadas(self) -> bool:
        """Só sincronizada, sempre True.

        Regra absoluta: objeto antigo sem o atributo e ``False``
        legado nas configurações não reabrem a plana, em nenhuma
        rota (download/fila/retry/Atalho/delegado/lyrics/tags/force).
        """
        return True

    def _reconciliar_idioma(self, candidate: Any) -> Any:
        """Idioma rotulado = idioma da letra entregue, não chute da fonte.

        Detecção confiante pelo texto (palavras comuns, evidência
        mínima do ``mxm_traducao``) vence o metadado do provedor:
        letra em português rotulada EN vira PT no ``language``, na
        estruturada (campo ``LYRICS-<LANG>``/TTML) e, por consequência,
        no COMMENT slot 07, resumo e ``LYRICS_LANG``. Bilíngue detecta
        original e tradução separados (EN+PT continua EN+PT). Sem
        evidência suficiente, o rótulo da fonte fica como veio e
        ``unknown`` continua ``unknown`` -- nada é inventado.
        """
        if candidate is None:
            return candidate
        estruturada = getattr(candidate, "estruturada", None)
        if estruturada is not None and not estruturada.sincronizada:
            estruturada = None
        if estruturada is not None:
            originais = [linha.texto for linha in estruturada.linhas if linha.texto]
            traducoes = [linha.traducao for linha in estruturada.linhas if linha.traducao]
        elif getattr(candidate, "bilingual", False):
            derivada = self._estruturada_da_candidata(candidate)
            if derivada is None:
                return candidate
            originais = [linha.texto for linha in derivada.linhas if linha.texto]
            traducoes = [linha.traducao for linha in derivada.linhas if linha.traducao]
        else:
            originais = [
                re.sub(r"<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>", "", _LRC_TIMESTAMP_RE.sub("", linha)).strip()
                for linha in str(candidate.text or "").splitlines()
            ]
            originais = [linha for linha in originais if linha]
            traducoes = []

        detectado_original = mxm_traducao.detectar_idioma_confiante(originais)
        detectado_traducao = mxm_traducao.detectar_idioma_confiante(traducoes) if traducoes else None
        if detectado_original is None and detectado_traducao is None:
            return candidate

        partes = [parte.strip() for parte in str(candidate.language or "").split("+")]
        while len(partes) < 2:
            partes.append("")
        # Mesma base detectada preserva a região da fonte (pt-BR);
        # base diferente troca pelo detectado, sem região inventada.
        if detectado_original and mxm_traducao.lang_base(partes[0]) != detectado_original:
            partes[0] = detectado_original
        if detectado_traducao and mxm_traducao.lang_base(partes[1]) != detectado_traducao:
            partes[1] = detectado_traducao
        if getattr(candidate, "bilingual", False):
            candidate.language = "+".join(parte or "unknown" for parte in partes[:2])
        else:
            candidate.language = partes[0] or "unknown"
        if estruturada is not None:
            # Mesma reconciliação do retroativo local, antes das classes.
            candidate.estruturada = reconciliar_idioma_estruturada(estruturada)
        return candidate

    @staticmethod
    def _identidade_dicts(candidate: Any, query: Any) -> tuple[dict, dict]:
        return (
            {
                "isrc": getattr(candidate, "isrc", ""),
                "upc": getattr(candidate, "upc", ""),
                "duration": getattr(candidate, "duration", None),
                "track": getattr(candidate, "track", ""),
                "artist": getattr(candidate, "artist", ""),
                "album": getattr(candidate, "album", ""),
            },
            {
                "isrc": getattr(query, "isrc", ""),
                "upc": getattr(query, "upc", ""),
                "duration": getattr(query, "duration", None),
                "track": getattr(query, "track", ""),
                "artist": getattr(query, "artist", ""),
                "album": getattr(query, "album", ""),
            },
        )

    @staticmethod
    def _identidade_forte(candidate: Any, query: Any) -> bool:
        """ISRC exato ou título+artista+álbum conferindo (ver binilyrics)."""
        candidata, consulta = LyricsEngine._identidade_dicts(candidate, query)
        return binilyrics.identidade_forte(candidata, consulta)

    @staticmethod
    def _identidade_compativel(candidate: Any, query: Any) -> bool:
        """Prova local de identidade (ver `binilyrics.identidade_compativel`).

        UPC/ISRC só vão como parâmetro onde a API aceita (Musixmatch
        ``track_isrc``, LrcRed por ISRC, LyricsPlus ``isrc``,
        BiniLyrics na seleção); nos demais, validação local da
        identidade declarada, sem inventar campo.
        """
        candidata, consulta = LyricsEngine._identidade_dicts(candidate, query)
        return binilyrics.identidade_compativel(candidata, consulta)

    def _consultar_fonte(self, provider_name: str, query: Any, network_budget: Any) -> Any:
        """Consulta uma fonte e devolve a candidata (ou None).

        Cada fonte tem o proprio orcamento de espera: uma fonte limitada nao
        consome o tempo das seguintes. Barreira final: so letra sincronizada
        passa, qualquer que seja a fonte (inclusive as adicionadas no futuro
        e a nativa do programa) -- ``only_synced_lyrics=false`` antigo nao
        reabre a plana. Candidata descartada nao toca no arquivo: letra
        existente nunca e' apagada por nao ter achado sincronizada.
        """
        orcamento: Any = contextlib.nullcontext()
        if network_budget:
            orcamento = http_budget(
                network_budget,
                max_cooldown_wait=min(LYRICS_MAX_COOLDOWN_WAIT, network_budget),
            )
        with orcamento:
            candidate = getattr(self, provider_name)(query)
        if candidate is None:
            return None
        if not (candidate.synchronized and letra_sincronizada_valida(candidate.text)):
            logger.debug(
                "candidata sem sincronia descartada (only_synced_lyrics=%s; "
                "cascata do núcleo só sincronizada)",
                self._somente_sincronizadas(),
            )
            return None
        if not self._identidade_compativel(candidate, query):
            logger.debug(
                "candidata %s rejeitada: identidade divergente (ISRC/UPC/título/artista/duração)",
                getattr(candidate, "source", provider_name),
            )
            return None
        # Duração incompatível não vence nem grava como certa, de
        # qualquer fonte (TTML inclusive): último verso/fim além da
        # faixa + folga provada (_LAST_LINE_SLACK_S=5 s, a mesma do
        # LRC/Musixmatch/LRCLIB; duração reportada pelo provedor já
        # tem tolerância de 4 s na seleção). Diferença pequena de
        # fade/intro dentro da folga continua aceita; candidata mais
        # curta que a faixa não é rejeitada (outro instrumental longo
        # é comum e não prova versão errada). Identidade forte (ISRC
        # exato, ou título+artista+álbum conferindo -- caso LrcRed
        # 2:28 p/ arquivo de 2:12) vence a duração divergente; sem
        # ela, a tolerância recusa o homônimo.
        forte = self._identidade_forte(candidate, query)
        duracao = getattr(query, "duration", None)
        if duracao and not forte and not lrc_fits_duration(candidate.text, duracao):
            logger.debug(
                "candidata %s rejeitada: duração incompatível com a faixa (%ss)",
                getattr(candidate, "source", provider_name),
                duracao,
            )
            return None
        estruturada = getattr(candidate, "estruturada", None)
        if duracao and not forte and estruturada is not None:
            try:
                limite_ms = (float(duracao) + _LAST_LINE_SLACK_S) * 1000
            except (TypeError, ValueError):
                limite_ms = None
            if limite_ms is not None and any(
                tempo > limite_ms
                for linha in estruturada.linhas
                for tempo in (
                    linha.inicio_ms or 0,
                    linha.fim_ms or 0,
                    *(palavra.inicio_ms or 0 for palavra in linha.palavras),
                    *(palavra.fim_ms or 0 for palavra in linha.palavras),
                )
            ):
                logger.debug(
                    "candidata %s rejeitada: TTML além da duração da faixa (%ss)",
                    getattr(candidate, "source", provider_name),
                    duracao,
                )
                return None
        candidate = self._reconciliar_idioma(candidate)
        candidate.text = self._inject_instrumental_pauses(candidate.text)
        return candidate

    # Retroativo (`better_than` + tipo/classe da tradução já gravada):
    # classe de idioma manda (alvo humana > alvo automática opt-in >
    # fora do alvo humana > monolíngue), rank e tipo desempatam.
    # Humana NO ALVO é barreira: fora do alvo nunca a substitui, nem
    # no --force; humana fora do alvo (es+en) sobe p/ PT humana ou
    # automática opt-in. Automática/nenhuma pode virar humana no
    # empate de rank.
    _PENALIDADE_TIPO: ClassVar[dict[str, int]] = {"humana": 0, "automatica": 1, "nenhuma": 2}

    @staticmethod
    def _tipo_atual(valor: Any) -> str:
        tipo = str(valor or "").strip().lower()
        if tipo in {"automatica", "automática", "automatic"}:
            return "automatica"
        if tipo in {"humana", "human"}:
            return "humana"
        if tipo in {"nenhuma", "sem", "sem traducao", "sem tradução", "none"}:
            return "nenhuma"
        return ""  # desconhecido: comparação histórica só por rank

    def _elegivel_automatica(self, candidate: Any) -> bool:
        """Candidata que a entrega traduziria p/ o alvo (opt-in ligado).

        Monolíngue fora do alvo e bilíngue provada fora do alvo
        (es+en humana/automática): a seleção presume classe/tipo/rank
        da entrega automática. Lado desconhecido (en+unknown) não é
        elegível -- pode já ser PT humana e o Google não a apaga.
        """
        if not getattr(getattr(self, "settings", None), "lyrics_auto_translation", False):
            return False
        if not self._idioma_alvo():
            return False
        if getattr(candidate, "bilingual", False):
            return self._intervalo_candidata(candidate, assumida=False)[0] >= CLASSE_FORA_ALVO_HUMANA
        destino = normalizar_idioma_destino(self._idioma_alvo())
        idioma = str(getattr(candidate, "language", "") or "").strip().lower()
        return bool(
            destino and not (idioma and idioma != "unknown" and idioma.split("-")[0] == destino.split("-")[0])
        )

    def _tipo_assumido(self, candidate: Any) -> str:
        """Tipo com que a candidata seria entregue (automática entra na entrega)."""
        if getattr(candidate, "bilingual", False):
            if self._elegivel_automatica(candidate):
                return "automatica"
            tipo = str(getattr(candidate, "translation_kind", "") or "").strip().lower()
            return "automatica" if tipo in {"automatica", "automática", "automatic"} else "humana"
        if getattr(self.settings, "lyrics_auto_translation", False):
            destino = normalizar_idioma_destino(self._idioma_alvo())
            idioma = str(getattr(candidate, "language", "") or "").strip().lower()
            if destino and not (
                idioma and idioma != "unknown" and idioma.split("-")[0] == destino.split("-")[0]
            ):
                return "automatica"
        return "nenhuma"

    def _rank_assumido(self, candidate: Any, provider_name: str = "") -> int:
        """Rank com que a candidata seria entregue (seleção = entrega).

        Bilíngue fora do alvo elegível p/ automática opt-in perde o
        impulso de bilíngue humana já na seleção: entregue, ela é
        automática no alvo, com o rank da automática.
        """
        elegivel = getattr(candidate, "bilingual", False) and self._elegivel_automatica(candidate)
        rank = lyrics_source_rank(
            candidate.source,
            bilingual=bool(getattr(candidate, "bilingual", False)),
            translation_kind="automatica" if elegivel else getattr(candidate, "translation_kind", ""),
        )
        if rank is None:
            rank = self.PROVIDER_RANKS.get(provider_name, RANK_PLAIN)
        return rank

    def _provedor_pode_melhorar(
        self,
        provider_name: str,
        better_than: Any,
        tipo_atual: str,
        forcar: bool = False,
        classe_atual: Any = None,
    ) -> bool:
        """Vale consultar esta fonte no retroativo/force?"""
        if classe_atual is not None and classe_atual > CLASSE_ALVO_HUMANA and self._idioma_alvo():
            # Gravada fora do alvo/monolíngue: qualquer fonte pode
            # trazer classe melhor -- inclusive fonte sem tradução
            # (LRCLIB) com original já no alvo, classe 0 -- mesmo de
            # rank pior ou rank gravado desconhecido (teto 0): classe
            # provada vence rank, e pular a fonte perderia o PT.
            # Candidata que não provar classe melhor continua fora
            # na comparação (_candidata_melhor/final).
            return True
        if better_than is None:
            return True
        if not tipo_atual:
            rank = self.PROVIDER_RANKS.get(provider_name, RANK_PLAIN)
            return rank <= better_than if forcar else rank < better_than
        # Melhor rank que a fonte pode entregar (bilíngue humana): o
        # Musixmatch, por exemplo, vale 4 sem tradução e 3 com a humana.
        rotulo = self.PROVIDER_LABELS.get(provider_name, "")
        melhor = lyrics_source_rank(rotulo, bilingual=True, translation_kind="humana")
        if melhor is None:
            melhor = self.PROVIDER_RANKS.get(provider_name, RANK_PLAIN)
        melhor = min(melhor, self.PROVIDER_RANKS.get(provider_name, RANK_PLAIN))
        if tipo_atual == "humana" and not forcar:
            return melhor < better_than
        return melhor <= better_than  # empate: tipo desempata ou force renova

    def _candidata_melhor(
        self,
        candidate: Any,
        provider_name: str,
        better_than: Any,
        tipo_atual: str,
        forcar: bool = False,
        classe_atual: Any = None,
    ) -> bool:
        """A candidata supera a letra gravada (classe, rank, tipo)?"""
        if classe_atual is not None:
            classe_nova = self._classe_candidata(candidate, assumida=True)
            if classe_nova != classe_atual:
                return classe_nova < classe_atual
        if better_than is None:
            return True
        rank = self._rank_assumido(candidate, provider_name)
        if not tipo_atual:
            return rank <= better_than if forcar else rank < better_than
        tipo = self._tipo_assumido(candidate)
        if tipo_atual == "humana" and tipo != "humana":
            return False
        nova = (rank, self._PENALIDADE_TIPO[tipo])
        atual = (better_than, self._PENALIDADE_TIPO[tipo_atual])
        return nova <= atual if forcar else nova < atual

    def _candidata_final_melhor(
        self,
        candidate: Any,
        better_than: Any,
        tipo_atual: str,
        forcar: bool = False,
        classe_atual: Any = None,
    ) -> bool:
        """Confere o desempate na entrega, com classe/tipo REAIS.

        A seleção assume que a automática vai entrar; se o Google detectar
        o próprio idioma de destino (ou falhar), a candidata volta
        monolíngue (classe 3) e não grava por cima de humana fora do
        alvo (classe 2) sem trazer o alvo. PT automática confirmada
        (classe 1) grava por cima de es+en (classe 2) em qualquer rank.
        """
        if classe_atual is not None:
            classe_nova = self._classe_candidata(candidate, assumida=False)
            if classe_nova != classe_atual:
                return classe_nova < classe_atual
        if better_than is None:
            return True
        if not tipo_atual:
            if not forcar:
                return True
            rank_sem_tipo = lyrics_source_rank(
                candidate.source,
                bilingual=candidate.bilingual,
                translation_kind=getattr(candidate, "translation_kind", ""),
            )
            return rank_sem_tipo is not None and rank_sem_tipo <= better_than
        rank = lyrics_source_rank(
            candidate.source,
            bilingual=candidate.bilingual,
            translation_kind=getattr(candidate, "translation_kind", ""),
        )
        if rank is None:
            rank = better_than
        if getattr(candidate, "bilingual", False):
            tipo_bruto = str(getattr(candidate, "translation_kind", "") or "").strip().lower()
            tipo = "automatica" if tipo_bruto in {"automatica", "automática", "automatic"} else "humana"
        else:
            tipo = "nenhuma"
        if tipo_atual == "humana" and tipo != "humana":
            return False
        nova = (rank, self._PENALIDADE_TIPO[tipo])
        atual = (better_than, self._PENALIDADE_TIPO[tipo_atual])
        return nova <= atual if forcar else nova < atual

    def _acao_da_candidata(
        self, candidate: Any, provider_name: str, quer_traducao: bool, tem_reserva: bool
    ) -> str:
        """`entregar`, `reserva` (guarda e segue procurando) ou `seguir`.

        Com alvo pedido, só classe 0 (original no alvo ou tradução
        humana no alvo) encerra a cascata. Bilíngue fora do alvo --
        inclusive TTML com tradução EN rotulada PT, já reconciliada
        pelo texto -- vira reserva: PT humana/automática opt-in de
        fonte seguinte vence, e sem nada melhor a reserva é entregue
        no fim. Automática no alvo e monolíngue também são reserva
        pelo mesmo motivo. Sem alvo pedido, vale o comportamento
        histórico (humana entrega; automática/monolíngue de fonte
        que traduz espera as seguintes).
        """
        if not candidate or not candidate.text:
            return "seguir"
        if not quer_traducao:
            if (
                tem_reserva
                and candidate.bilingual
                and getattr(candidate, "translation_kind", "") == "automatica"
            ):
                return "seguir"
            return "entregar"
        if self._classe_candidata(candidate, assumida=True) == CLASSE_ALVO_HUMANA:
            return "entregar"
        return "reserva"

    def _original_monolingue(self, candidate: Any) -> Any:
        """Candidata só com o original (p/ automática no alvo vencer fora do alvo).

        A estrutura do TTML bilíngue é preservada inteira -- palavras,
        fins de linha/palavra, agentes e seções -- para a automática
        sobre ela não rebaixar o TTML entregue; só a tradução fora do
        alvo sai. O LRC segue o nível da configuração: word-sync só
        com ``lyrics_word_sync=true``, senão linha por linha (a
        entrega também converte a estruturada nesse caso).
        """
        estruturada = getattr(candidate, "estruturada", None)
        if estruturada is None or not estruturada.sincronizada:
            estruturada = self._estruturada_da_candidata(candidate)
        if estruturada is None or not estruturada.linhas:
            return None
        word_sync = self._word_sync_ligado()
        linhas = []
        for linha in estruturada.linhas:
            if linha.texto.strip() and linha.inicio_ms is not None:
                marca = f"[{linha.inicio_ms // 60000:02d}:{(linha.inicio_ms % 60000) / 1000:06.3f}]"
                palavras = [palavra for palavra in linha.palavras if palavra.texto]
                if word_sync and any(palavra.inicio_ms is not None for palavra in palavras):
                    pedacos = []
                    for posicao, palavra in enumerate(palavras):
                        if palavra.inicio_ms is not None:
                            pedacos.append(
                                f"<{palavra.inicio_ms // 60000:02d}:"
                                f"{(palavra.inicio_ms % 60000) / 1000:06.3f}>{palavra.texto}"
                            )
                        else:
                            pedacos.append(palavra.texto)
                        if palavra.espaco_apos and posicao < len(palavras) - 1:
                            pedacos.append(" ")
                    linhas.append(marca + "".join(pedacos))
                else:
                    linhas.append(marca + linha.texto.strip())
        if not linhas:
            return None
        original, _traducao = _partes_idioma(getattr(candidate, "language", ""))
        idioma = original or str(estruturada.idioma_original or "unknown").lower()
        mono_estruturada = LetraEstruturada(
            linhas=tuple(
                LinhaLetra(
                    texto=linha.texto,
                    inicio_ms=linha.inicio_ms,
                    fim_ms=linha.fim_ms,
                    palavras=linha.palavras,
                    agente=linha.agente,
                    secao=linha.secao,
                )
                for linha in estruturada.linhas
            ),
            idioma_original=estruturada.idioma_original or idioma,
            agentes=dict(estruturada.agentes),
        )
        return LyricsCandidate(
            "\n".join(linhas),
            candidate.source,
            True,
            language=idioma,
            bilingual=False,
            estruturada=mono_estruturada,
            isrc=getattr(candidate, "isrc", ""),
            upc=getattr(candidate, "upc", ""),
            duration=getattr(candidate, "duration", None),
            track=getattr(candidate, "track", ""),
            artist=getattr(candidate, "artist", ""),
            album=getattr(candidate, "album", ""),
        )

    def _com_traducao_automatica(
        self, candidate: Any, network_budget: Any = None, on_provider: Any = None
    ) -> Any:
        """Acrescenta tradução automática opt-in à candidata que vai ser entregue.

        Só no ponto de entrega: a reserva já esperou as fontes humanas
        seguintes e a candidata de fonte que não traduz só chega aqui depois
        da cascata humana anterior, então humana sempre vence e o Google só
        é chamado quando nenhuma fonte trouxe tradução. Desligado por
        padrão (``lyrics_auto_translation``), sem idioma de destino, já
        bilíngue ou já no idioma de destino: devolve a candidata como veio,
        sem tocar a rede. Falha/429 mantém a original (fail-open do módulo).
        A letra e os tempos não mudam: só intercala a tradução nos mesmos
        timestamps via ``_build_bilingual_lrc``.
        """
        if candidate is None or getattr(candidate, "_automatica_falhou", False):
            # Falha já constatada nesta entrega não repete o Google
            # ao completar outro destino com a mesma candidata.
            return candidate
        if getattr(candidate, "bilingual", False):
            # Humana/automática FORA do alvo provada + opt-in ligado:
            # PT automática (classe 1) vence EN/outra humana
            # (classe 2), então traduz o ORIGINAL p/ o alvo; se o
            # Google falhar, a bilíngue fora do alvo segue como
            # reserva entregue. Tradução desconhecida (en+unknown)
            # pode já ser PT humana: Google não a apaga.
            if (
                getattr(self.settings, "lyrics_auto_translation", False)
                and self._idioma_alvo()
                and self._intervalo_candidata(candidate, assumida=False)[0] >= CLASSE_FORA_ALVO_HUMANA
            ):
                mono = self._original_monolingue(candidate)
                if mono is not None:
                    convertida = self._com_traducao_automatica(mono, network_budget, on_provider)
                    if getattr(convertida, "bilingual", False):
                        return convertida
                candidate._automatica_falhou = True
            return candidate
        if not letra_sincronizada_valida(getattr(candidate, "text", "")):
            return candidate  # Google sobre plana, nunca
        # PT rotulada EN não pode disparar tradução PT->PT: o idioma
        # real do texto manda antes de decidir traduzir.
        candidate = self._reconciliar_idioma(candidate)
        if not getattr(self.settings, "lyrics_auto_translation", False):
            return candidate
        destino = normalizar_idioma_destino(self._idioma_alvo())
        if not destino:
            return candidate
        idioma = str(getattr(candidate, "language", "") or "").strip().lower()
        if idioma and idioma != "unknown" and idioma.split("-")[0] == destino.split("-")[0]:
            return candidate  # música já no idioma de destino: não duplicar
        # Teto total do Google, não só de espera: no máximo 15 s (ou o
        # `network_budget` menor que quem chama passou), compartilhados
        # entre fila do semáforo e todos os lotes sequenciais. Aninhado
        # no prazo total (`total_budget`), se houver, o `http_budget`
        # pega o prazo mais restrito: com 45 s de cascata, o Google fica
        # com o menor entre 15 s e o restante; sem `total_budget`, os
        # 15 s continuam valendo e lote nenhum ganha timeout cheio novo.
        try:
            orcamento_valor = min(
                LYRICS_NETWORK_BUDGET,
                max(0.0, float(network_budget or LYRICS_NETWORK_BUDGET)),
            )
            with http_budget(
                orcamento_valor,
                max_cooldown_wait=min(LYRICS_MAX_COOLDOWN_WAIT, orcamento_valor),
                limitar_timeout=True,
            ):
                traducao = traduzir_lrc_automatico(
                    self.session,
                    candidate.text,
                    destino,
                    user_agent=self.user_agent,
                    on_provider=on_provider,
                )
        except Exception as erro:  # orçamento/cooldown: original segue sozinha
            logger.debug(f"tradução automática pulada: {erro}")
            candidate._automatica_falhou = True
            return candidate
        if traducao is None:
            candidate._automatica_falhou = True
            return candidate
        texto = self._build_bilingual_lrc(candidate.text, traducao.lrc, filtrar_duplicatas=False)
        if not texto or texto == candidate.text:
            candidate._automatica_falhou = True
            return candidate

        # Intercalar nunca pode apagar linha original (formato de timestamp
        # estranho, pausa duplicada à parte): se apagou, fica só a original.
        def _normalizar(linha: str) -> str:
            return re.sub(r"^((?:\[[^\]]+\])+)\s+", r"\1", linha.strip())

        originais = {
            _normalizar(linha)
            for linha in candidate.text.splitlines()
            if linha.strip()
            and has_lrc_timestamps(linha)
            # Pausa vazia (só horário) não é verso: não cancela a tradução.
            and re.sub(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]", "", linha).strip()
        }
        entregues = {_normalizar(linha) for linha in texto.splitlines() if linha.strip()}
        # Linha com várias tags vira uma por tag no bilíngue; a comparação
        # direta só vale para as de uma tag (as demais já foram expandidas
        # a partir do mesmo texto, sem perda de verso).
        if any(
            len(re.findall(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]", linha)) == 1 and linha not in entregues
            for linha in originais
        ):
            logger.debug("tradução automática descartada: intercalar apagaria linha original")
            return candidate
        # E alguma linha traduzida precisa ter entrado de fato: sem isso,
        # marcar bilíngue seria promessa vazia.
        traduzidas = {_normalizar(linha) for linha in traducao.lrc.splitlines() if linha.strip()}
        if not (traduzidas & entregues) - originais:
            return candidate
        return LyricsCandidate(
            texto,
            candidate.source,
            candidate.synchronized,
            language=f"{traducao.idioma_origem}+{traducao.idioma_destino}",
            bilingual=True,
            translation_kind="automatica",
            estruturada=(
                com_traducao(
                    candidate.estruturada,
                    traducao.lrc,
                    idioma_traducao=traducao.idioma_destino,
                    tipo_traducao="automatica",
                )
                if getattr(candidate, "estruturada", None) is not None
                else None
            )
            or letra_de_lrcs(
                candidate.text,
                traducao.lrc,
                idioma_original=traducao.idioma_origem,
                idioma_traducao=traducao.idioma_destino,
                tipo_traducao="automatica",
            ),
            isrc=getattr(candidate, "isrc", ""),
            upc=getattr(candidate, "upc", ""),
            duration=getattr(candidate, "duration", None),
            track=getattr(candidate, "track", ""),
            artist=getattr(candidate, "artist", ""),
            album=getattr(candidate, "album", ""),
        )

    @staticmethod
    def _marcar_erro_letra(result: Any, mensagem: str) -> None:
        """Erro de letras = incompleto/parcial, nunca concluído limpo."""
        result["error"] = mensagem
        result["success"] = False
        result["incompleto"] = True
        result["parcial"] = True

    def _chamar_deliver(self, valores: dict, result: Any) -> Any:
        """Chama ``_deliver`` filtrando kwarg que o clone não aceita.

        Clone desencontrado (override legado via mixin, atribuição
        dinâmica ou núcleo/clone em versões diferentes) não derruba
        a entrega com ``unexpected keyword argument``: só vai o que
        a assinatura aceita. Layout pedido que não coube não some:
        separadas pedidas e não aceitas viram ``layout_pendente`` +
        incompleto/parcial (entregue em juntas, por completar);
        juntas pedidas são o padrão legado, layout preservado.
        ``forcar`` pedido e não aceito idem pendente.
        """
        metodo = self._deliver
        try:
            parametros: Any = inspect.signature(metodo).parameters
        except (TypeError, ValueError):
            parametros = {}
        absorve = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parametros.values())
        args: list[Any] = []
        kwargs: dict[str, Any] = {}
        consumidos: set[str] = set()
        # Parâmetros explícitos primeiro, inclusive renomeados
        # (_file_path/_dry_run): **kwargs só recebe o restante --
        # aceitar opções extras não satisfaz parâmetro explícito
        # (devin #134).
        for parametro in parametros.values():
            if parametro.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            ):
                if parametro.name in valores:
                    nome_valor = parametro.name
                else:
                    nome_valor = next(
                        (n for n in valores if n not in consumidos and n not in parametros),
                        None,
                    )
                if nome_valor is None:
                    continue
                consumidos.add(nome_valor)
                if parametro.kind is inspect.Parameter.POSITIONAL_ONLY:
                    args.append(valores[nome_valor])
                else:
                    kwargs[parametro.name] = valores[nome_valor]
            elif parametro.kind is inspect.Parameter.KEYWORD_ONLY:
                if parametro.name in valores:
                    kwargs[parametro.name] = valores[parametro.name]
                    consumidos.add(parametro.name)
            elif parametro.kind is inspect.Parameter.VAR_POSITIONAL:
                for nome_valor, valor in valores.items():
                    if nome_valor not in consumidos and nome_valor not in parametros:
                        args.append(valor)
                        consumidos.add(nome_valor)
        if absorve:
            for nome_valor, valor in valores.items():
                if nome_valor not in consumidos:
                    kwargs.setdefault(nome_valor, valor)
                    consumidos.add(nome_valor)
        destinos = valores.get("destinos")
        lrc_embutida = (
            bool(getattr(destinos, "lrc_embutida", False))
            if destinos is not None
            else bool(valores.get("embed_lyrics"))
        )
        pendentes = []
        if (
            "lyrics_separate_translation" not in consumidos
            and valores.get("lyrics_separate_translation")
            and lrc_embutida
        ):
            pendentes.append("tradução separada pedida, clone legado entregou juntas")
            result["lyrics_separate_translation"] = True
        if "forcar" not in consumidos and valores.get("forcar"):
            pendentes.append("--force pedido, clone legado não aceita forcar")
        if pendentes:
            result["layout_pendente"] = True
            result["layout_pendente_reason"] = "; ".join(pendentes)
            result["incompleto"] = True
            result["parcial"] = True
        return metodo(*args, **kwargs)

    def _entregar_letra(
        self,
        candidate: Any,
        result: Any,
        _tw: Any,
        _ident: str,
        track: Any,
        limitadas: list,
        destino: tuple,
    ) -> Any:
        """Grava `candidate`, avisa o usuario e devolve `result`.

        `destino` = (file_path, embed_lyrics, save_lrc, dry_run,
        save_ttml, destinos[, lyrics_separate_translation, forcar]).
        """
        file_path, embed_lyrics, save_lrc, dry_run, save_ttml, destinos, *resto = destino
        separate_entrega = resto[0] if resto else None
        forcar_entrega = bool(resto[1]) if len(resto) > 1 else False
        if limitadas:
            _tw(
                "warn",
                self.terminal.tail(
                    f" {self.terminal.tree_mid()} Letras: {_ident}",
                    self.terminal.join_meta(
                        f"limite de requisições em {', '.join(limitadas)}",
                        "usando outra fonte",
                    ),
                ),
            )
        try:
            ok = self._chamar_deliver(
                {
                    "file_path": file_path,
                    "candidate": candidate,
                    "result": result,
                    "embed_lyrics": embed_lyrics,
                    "save_lrc": save_lrc,
                    "dry_run": dry_run,
                    "save_ttml": save_ttml,
                    "destinos": destinos,
                    "lyrics_separate_translation": separate_entrega,
                    "forcar": forcar_entrega,
                },
                result,
            )
            _tw(
                *self._delivery_message(
                    candidate,
                    embed_lyrics,
                    save_lrc,
                    ok,
                    _ident,
                    self.terminal,
                    save_ttml=bool(result.get("saved_ttml")),
                    embedded_ttml=bool(result.get("embedded_ttml")),
                )
            )
        except Exception as e:
            _tw(
                "error",
                self.terminal.tail(
                    f" {self.terminal.tree_last()} Erro na pesquisa de letras: {_ident}",
                    str(e),
                ),
            )
            logger.debug(f"gravacao falhou para {track}: {e}", exc_info=True)
            self._marcar_erro_letra(result, str(e))
        return result

    def _provedores_ativos(self) -> tuple[str, ...]:
        """Fontes da cascata que a busca pode usar (`PROVIDERS` filtrada).

        Sem restrição (`settings.lyrics_providers` vazio) devolve todas. Com
        `--provedor musixmatch`, só essa; a ordem da cascata é sempre a de
        `PROVIDERS`, não a ordem em que o usuário escreveu os nomes.
        """
        escolhidos = getattr(self.settings, "lyrics_providers", None)
        if not isinstance(escolhidos, (tuple, list, set, frozenset)) or not escolhidos:
            return tuple(self.PROVIDERS)
        nomes = {f"_provider_{n}" for n in escolhidos}
        return tuple(p for p in self.PROVIDERS if p in nomes)

    def _rotulo_restricao(self) -> str:
        """ "Musixmatch" / "Musixmatch e LRCLIB" quando a busca foi restrita; senão ''."""
        ativos = self._provedores_ativos()
        if tuple(ativos) == tuple(self.PROVIDERS):
            return ""
        rotulos = [self.PROVIDER_LABELS.get(p, p) for p in ativos]
        if len(rotulos) == 1:
            return rotulos[0]
        return ", ".join(rotulos[:-1]) + " e " + rotulos[-1]

    def _avisar_sem_letra(self, result: Any, _tw: Any, _ident: str, last_error: Any, limitadas: list) -> None:
        """Nenhuma fonte entregou: diz por que (erro, limite de requisicoes ou nada)."""
        if last_error is not None:
            _tw(
                "error",
                self.terminal.tail(
                    f" {self.terminal.tree_last()} Erro na pesquisa de letras: {_ident}",
                    str(last_error),
                ),
            )
            self._marcar_erro_letra(result, str(last_error))
        elif limitadas:
            # Nao achou E houve fonte pulada: pode existir letra la. Avisa para
            # rodar de novo depois (o comando `lyrics` refaz so' as faltantes).
            _tw(
                "warn",
                self.terminal.tail(
                    f" {self.terminal.tree_last()} Nenhuma letra encontrada: {_ident}",
                    f"limite de requisições em {', '.join(limitadas)}",
                ),
            )
        else:
            restrita = self._rotulo_restricao()
            _tw(
                "warn",
                self.terminal.tail(
                    f" {self.terminal.tree_last()} Nenhuma letra encontrada: {_ident}",
                    f"buscado só em {restrita} (--provedor)",
                )
                if restrita
                else f" {self.terminal.tree_last()} Nenhuma letra encontrada: {_ident}",
            )

    def _fetch_and_inject(
        self,
        _escrever: Any,
        network_budget: Any,
        file_path: Any,
        artist: Any,
        track: Any,
        album: Any,
        save_lrc: bool | None = None,
        embed_lyrics: bool | None = None,
        save_ttml: bool | None = None,
        lyrics_format: str | None = None,
        lyrics_location: str | None = None,
        lyrics_separate_translation: bool | None = None,
        qobuz_lyrics_response: Any = None,
        qobuz_translation_response: Any = None,
        track_number: Any = None,
        isrc: Any = None,
        duration: Any = None,
        quiet: bool = False,
        better_than: Any = None,
        current_translation_kind: Any = "",
        current_language: Any = "",
        forcar: bool = False,
        dry_run: bool = False,
        upc: Any = None,
        video_id: Any = None,
        track_id: Any = None,
        total_budget: Any = None,
        prazo_total: Any = None,
        on_provider: Any = None,
    ) -> Any:
        """Corpo de `fetch_and_inject`; `_escrever(linhas)` e' o destino das linhas."""
        # "[NN] título": identifica a faixa em cada linha (modo paralelo).
        _ident = f"[{track_number}] {track}" if track_number else f"{track}"

        def _tw(kind: Any, msg: Any) -> None:
            """Escreve a mensagem no estilo unificado (tag + árvore + cinza).

            Formata com `self.terminal.tagged_lines` (sem escrever) e entrega ao destino:
            direto no `tqdm.write` ou guardada até o fim (`buffer_output`).
            Nunca toma o `print_lock` aqui (não reentrante), então também não
            pode chamar `self.terminal.ok()`/`self.terminal.step()`.
            """
            if quiet and kind != "error":
                return
            _escrever(self.terminal.tagged_lines(kind, msg))

        if lyrics_separate_translation is None:
            lyrics_separate_translation = self._separate_translation_ligado()
        destinos: DestinosLetra | None = None
        legado_explicito = save_lrc is not None or embed_lyrics is not None
        if lyrics_format is None and lyrics_location is None and legado_explicito:
            # Booleano legado explícito manda sobre o padrão das
            # configurações; omitido usa o padrão legado (True/True).
            embed_lyrics = True if embed_lyrics is None else embed_lyrics
            save_lrc = True if save_lrc is None else save_lrc
        elif lyrics_format is not None or lyrics_location is not None:
            destinos = destinos_letra(
                lyrics_format if lyrics_format is not None else getattr(self.settings, "lyrics_format", None),
                lyrics_location
                if lyrics_location is not None
                else getattr(self.settings, "lyrics_location", None),
                lyrics_ttml_legado=bool(getattr(self.settings, "lyrics_ttml", False))
                and lyrics_format is None
                and lyrics_location is None,
                lyrics_separate_translation=bool(lyrics_separate_translation),
            )
        elif hasattr(self.settings, "lyrics_format") or hasattr(self.settings, "lyrics_location"):
            destinos = destinos_letra(
                getattr(self.settings, "lyrics_format", None),
                getattr(self.settings, "lyrics_location", None),
                lyrics_separate_translation=bool(lyrics_separate_translation),
            )
        if destinos is not None and save_ttml is not None:
            # save_ttml isolado só ajusta o destino .ttml arquivo,
            # sem trocar formato/local configurados pelo legado.
            destinos = _DestinosExatos(
                _lrc_embutida=destinos.lrc_embutida,
                _lrc_arquivo=destinos.lrc_arquivo,
                _ttml_embutida=destinos.ttml_embutida,
                _ttml_arquivo=bool(save_ttml),
                formato=destinos.formato,
                local=destinos.local,
                traducao_separada=bool(lyrics_separate_translation),
            )
        if save_ttml is None:
            save_ttml = bool(getattr(self.settings, "lyrics_ttml", False))
        embed_lyrics = True if embed_lyrics is None else embed_lyrics
        save_lrc = True if save_lrc is None else save_lrc
        result: LyricsResult = {
            "success": False,
            "source": None,
            "language": None,
            "synchronized": False,
            "bilingual": False,
            "translation_kind": "",
            "embedded": False,
            "saved_external": False,
            "saved_ttml": False,
            "embedded_lrc": False,
            "embedded_ttml": False,
            "lyrics_format": destinos.formato if destinos else ("ambos" if save_ttml else "lrc"),
            "lyrics_location": destinos.local
            if destinos
            else (
                "ambos"
                if embed_lyrics and (save_lrc or save_ttml)
                else "arquivo"
                if (save_lrc or save_ttml)
                else "embutida"
            ),
            "lyrics_separate_translation": bool(lyrics_separate_translation),
            "translation_field": None,
            "error": None,
            "deadline_exceeded": False,
            "kept_existing": False,
            "translation_pending": False,
            "translation_pending_reason": "",
            "incompleto": False,
            "parcial": False,
            "layout_pendente": False,
            "layout_pendente_reason": "",
        }

        if destinos is not None:
            if not destinos.algum:
                return result
        elif not save_lrc and not embed_lyrics and not save_ttml:
            return result

        query = LyricsQuery(
            artist=artist,
            track=track,
            album=album,
            qobuz_lyrics_response=qobuz_lyrics_response,
            qobuz_translation_response=qobuz_translation_response,
            isrc=isrc,
            duration=duration,
            upc=upc,
            video_id=video_id,
            track_id=str(track_id) if track_id is not None else None,
        )

        _tw("search", f"Procurando letras: {_ident}")
        last_error = None
        # Fontes puladas por limite de requisicoes/prazo (nomes para o aviso).
        limitadas: list[str] = []
        # Letra sincronizada SEM traducao achada por uma fonte em TRANSLATION_SEEKERS
        # (BiniLyrics): fica de reserva enquanto as fontes que traduzem
        # (TRANSLATING_PROVIDERS, o Musixmatch) tentam achar a versao bilingue.
        # So' vale se o usuario pediu traducao.
        quer_traducao = bool(self._idioma_alvo())
        tipo_atual = self._tipo_atual(current_translation_kind)
        # Regra compartilhada, por destino: a letra já gravada em
        # cada destino manda no teto daquele destino -- vazia/plana
        # aceita sincronizada válida, sincronizada boa nunca é
        # rebaixada e rank desconhecido conta como boa (teto 0:
        # nada entra ali). Destino vazio não ganha teto da letra
        # boa de outro destino (completar o que falta não é
        # rebaixar), e a candidata que só preenche um destino não
        # sobrescreve o outro: a entrega grava só nos destinos em
        # que ela não é pior que a gravada. `better_than` de quem
        # chama vale como teto adicional em todos os destinos, sem
        # afrouxar a proteção do que já está gravado em cada um.
        if destinos is not None:
            escrita = {
                nome
                for nome in ("lrc_embutida", "lrc_arquivo", "ttml_embutida", "ttml_arquivo")
                if getattr(destinos, nome)
            }
        else:
            escrita = set()
            if embed_lyrics:
                escrita.add("lrc_embutida")
            if save_lrc:
                escrita.add("lrc_arquivo")
            if save_ttml:
                escrita.add("ttml_arquivo")
        existentes = self._letras_existentes(file_path, escrita, duration)
        existente = self._melhor_existente(existentes, escrita, idioma_alvo=self._idioma_alvo())
        principal_no_destino = bool(escrita)
        tipo_atual_chamador = tipo_atual

        def _calcular_limites(
            existentes_atuais: dict[str, dict[str, Any] | None],
        ) -> dict[str, tuple[Any, str, Any]]:
            limites_calculados: dict[str, tuple[Any, str, Any]] = {}
            for nome_destino in sorted(escrita):
                gravada = existentes_atuais.get(nome_destino)
                # Tag com várias versões (TTML multivalor): o teto é o
                # mais restritivo entre as sincronizadas válidas na
                # duração da faixa, e tradução humana de qualquer versão
                # protege o destino -- substituir apaga todas.
                versoes = (gravada or {}).get("versoes") or ([gravada] if gravada else [])
                sincronizadas = [
                    versao for versao in versoes if versao and self._existente_protegida(versao, duration)
                ]
                if not gravada or not gravada["texto"].strip():
                    teto_destino: Any = None  # vazio: preencher não rebaixa
                    tipo_destino = ""
                    classe_destino: Any = None
                elif sincronizadas:
                    ranks = [
                        lyrics_source_rank(
                            versao["source"],
                            bilingual=versao["bilingual"],
                            translation_kind=versao["tipo"],
                        )
                        for versao in sincronizadas
                    ]
                    teto_destino = min(rank if rank is not None else 0 for rank in ranks)
                    if tipo_atual_chamador:
                        tipo_destino = tipo_atual_chamador
                    elif any(
                        versao["bilingual"] and versao["tipo"] in ("", "humana") for versao in sincronizadas
                    ):
                        tipo_destino = "humana"
                    elif any(versao["tipo"] == "automatica" for versao in sincronizadas):
                        tipo_destino = "automatica"
                    else:
                        tipo_destino = "nenhuma"
                    # Classe mais restritiva entre as versões: PT humana
                    # de qualquer versão protege; es+en fica classe 2 e
                    # aceita upgrade p/ o alvo em qualquer rank.
                    classes = [
                        _classe_conhecida(
                            versao.get("language", "") or current_language,
                            bool(versao["bilingual"]),
                            versao["tipo"] or ("humana" if versao["bilingual"] else "nenhuma"),
                            self._idioma_alvo(),
                        )
                        for versao in sincronizadas
                    ]
                    conhecidas = [classe for classe in classes if classe is not None]
                    classe_destino = min(conhecidas) if conhecidas else None
                else:
                    # Plana/inválida: sincronizada válida sobrescreve,
                    # sem o tipo/classe dela bloquear a correção.
                    teto_destino = RANK_PLAIN
                    tipo_destino = "nenhuma"
                    classe_destino = CLASSE_MONOLINGUE
                if better_than is not None:
                    teto_destino = better_than if teto_destino is None else min(better_than, teto_destino)
                    if not tipo_destino:
                        tipo_destino = tipo_atual_chamador
                    if classe_destino is None and current_language:
                        # Humana sem idioma declarado pelo chamador é
                        # conservadora (classe desconhecida), nunca
                        # "fora do alvo" presumida.
                        classe_destino = _classe_conhecida(
                            current_language,
                            "+" in str(current_language or "")
                            or tipo_atual_chamador in {"humana", "automatica"},
                            tipo_atual_chamador,
                            self._idioma_alvo(),
                        )
                limites_calculados[nome_destino] = (teto_destino, tipo_destino, classe_destino)
            return limites_calculados

        limites = _calcular_limites(existentes)
        if existente and existente["texto"].strip() and principal_no_destino and not tipo_atual:
            tipo_atual = existente["tipo"] or ("humana" if existente["bilingual"] else "nenhuma")

        def _aplicar_local() -> Any:
            """Conversão/completude local sem rede, com alvo e opt-in.

            Preenche o resultado e devolve o resultado local quando
            algo sincronizado mudou; senão None. Destinos são só os
            da matriz/legado pedidos -- sidecar fora do destino serve
            de fonte e fica intacto.
            """
            if dry_run or not file_path or not os.path.isfile(file_path):
                return None
            try:
                local_resultado = aplicar_derivados_letra(
                    file_path,
                    formato=destinos.formato if destinos else None,
                    local=destinos.local if destinos else None,
                    only_synced_lyrics=self._somente_sincronizadas(),
                    forcar=forcar,
                    lyrics_separate_translation=bool(lyrics_separate_translation),
                    lyrics_word_sync=bool(self._word_sync_ligado()),
                    duracao=duration,
                    idioma_alvo=self._idioma_alvo(),
                    traducao_automatica=bool(
                        getattr(getattr(self, "settings", None), "lyrics_auto_translation", False)
                    ),
                    destinos_exatos=(
                        _DestinosExatos(
                            _lrc_embutida="lrc_embutida" in escrita,
                            _lrc_arquivo="lrc_arquivo" in escrita,
                            _ttml_embutida="ttml_embutida" in escrita,
                            _ttml_arquivo="ttml_arquivo" in escrita,
                            formato=destinos.formato if destinos else "lrc",
                            local=destinos.local if destinos else "embutida",
                            traducao_separada=bool(lyrics_separate_translation),
                        )
                        if destinos is None
                        else None
                    ),
                )
            except Exception:
                logger.debug("conversão local da letra falhou em %s", file_path, exc_info=True)
                return None
            if local_resultado is None or not local_resultado.alterou or not local_resultado.sincronizada:
                return None
            result["success"] = True
            result["kept_existing"] = False
            result["error"] = None
            result["source"] = local_resultado.fonte or result["source"]
            result["language"] = getattr(local_resultado, "idioma", "") or result["language"]
            result["translation_kind"] = (
                getattr(local_resultado, "tipo_traducao", "") if local_resultado.bilingue else ""
            )
            result["synchronized"] = local_resultado.sincronizada
            result["bilingual"] = local_resultado.bilingue
            result["embedded_lrc"] = bool(
                local_resultado.principal_acrescentada
                or local_resultado.principal_atualizada
                or local_resultado.campo_acrescentado
                or local_resultado.campo_atualizado
                or local_resultado.campo_removido
            )
            result["embedded_ttml"] = bool(
                local_resultado.ttml_embutido_acrescentado or local_resultado.ttml_embutido_atualizado
            )
            result["embedded"] = bool(result["embedded_lrc"] or result["embedded_ttml"])
            result["saved_external"] = bool(
                local_resultado.lrc_acrescentado or local_resultado.lrc_atualizado
            )
            result["saved_ttml"] = bool(local_resultado.ttml_acrescentado or local_resultado.ttml_atualizado)
            result["translation_field"] = local_resultado.campo_traducao
            return local_resultado

        # Retroativo local antes da rede: sidecar/TTML/campo PT
        # humana já gravado vence principal EN/fora do alvo sem
        # consultar fonte nenhuma e sem --force. Só antecipa quando
        # a melhor classe local provada melhora algum destino da
        # matriz; se todos os destinos fecham em classe 0, encerra
        # sem rede. Senão recalcula os limites e a cascata segue
        # procurando classe melhor (PT humana sobre automática etc).
        if quer_traducao and not forcar and not dry_run and file_path and os.path.isfile(file_path):
            optin_local = bool(getattr(getattr(self, "settings", None), "lyrics_auto_translation", False))

            def _intervalos_destino(
                por_destino: dict[str, dict[str, Any] | None], nome: str
            ) -> list[tuple[int, int]]:
                gravada_destino = por_destino.get(nome)
                versoes_destino = (gravada_destino or {}).get("versoes") or (
                    [gravada_destino] if gravada_destino else []
                )
                return [
                    _intervalo_classe(
                        versao.get("language", ""),
                        bilingual=bool(versao["bilingual"]),
                        translation_kind=versao["tipo"] or ("humana" if versao["bilingual"] else "nenhuma"),
                        idioma_alvo=self._idioma_alvo(),
                        promover_automatica=optin_local,
                    )
                    for versao in versoes_destino
                    if versao and self._existente_protegida(versao, duration)
                ]

            todos_locais = self._letras_existentes(
                file_path,
                {"lrc_embutida", "lrc_arquivo", "ttml_embutida", "ttml_arquivo"},
                duration,
            )
            intervalos_locais = [
                intervalo
                for nome_local in todos_locais
                for intervalo in _intervalos_destino(todos_locais, nome_local)
            ]
            # Principal monolíngue + campo PT já entra como bilíngue
            # embutida em _letras_existentes; campo alternativo sobre
            # principal bilíngue (es+en + LYRICS-PT) é candidata
            # independente e também antecipa o retroativo local.
            intervalos_locais.extend(
                _intervalo_classe(
                    candidata["language"],
                    bilingual=True,
                    translation_kind=candidata["tipo"],
                    idioma_alvo=self._idioma_alvo(),
                    promover_automatica=optin_local,
                )
                for candidata in self._candidatas_campo_alternativo(todos_locais.get("lrc_embutida"))
                if self._existente_protegida(candidata, duration)
            )
            melhor_local = min((intervalo[1] for intervalo in intervalos_locais), default=CLASSE_MONOLINGUE)
            melhora_local = any(
                melhor_local
                < min(
                    (intervalo[0] for intervalo in _intervalos_destino(existentes, nome_destino)),
                    default=CLASSE_MONOLINGUE,
                )
                for nome_destino in escrita
            )
            if melhora_local and melhor_local < CLASSE_MONOLINGUE and _aplicar_local() is not None:
                existentes = self._letras_existentes(file_path, escrita, duration)
                existente = self._melhor_existente(existentes, escrita, idioma_alvo=self._idioma_alvo())
                limites = _calcular_limites(existentes)
                tipo_atual = tipo_atual_chamador or (
                    existente["tipo"] or ("humana" if existente["bilingual"] else "nenhuma")
                    if existente and existente["texto"].strip()
                    else tipo_atual
                )
                if escrita and all(
                    _intervalos_destino(existentes, nome_destino)
                    and max(intervalo[1] for intervalo in _intervalos_destino(existentes, nome_destino))
                    == CLASSE_ALVO_HUMANA
                    for nome_destino in escrita
                ):
                    if existente:
                        result["source"] = existente["source"] or result["source"]
                        result["language"] = existente.get("language") or result["language"]
                        result["bilingual"] = bool(existente["bilingual"])
                        result["translation_kind"] = existente["tipo"] if existente["bilingual"] else ""
                    result["translation_pending"] = False
                    result["translation_pending_reason"] = ""
                    return result
        reserva: Any = None
        # Destinos que a reserva atende: fonte sem tradução só é
        # pulada se não puder melhorar nenhum destino fora dela.
        reserva_destinos: set[str] = set()
        # Candidatas que só atendem parte dos destinos: ficam
        # guardadas e a cascata segue aberta para os destinos
        # restantes (ex.: sem tradução, Unison preenche o .lrc e
        # LyricsPlus ainda pode melhorar a embutida).
        parciais: list[tuple[Any, set[str], tuple[int, int, int, int]]] = []
        # O que a reserva fez pular/descartar: se ela for rejeitada na
        # entrega (desempate do retroativo não confirmado), a cascata
        # retoma daqui, sem repetir consulta já feita.
        descartadas: list[Any] = []
        puladas: list[str] = []
        # Prazo total opcional vencido cortou a consulta de fontes: a
        # reserva sincronizada (se houver) é entregue como está e o
        # resultado marca `deadline_exceeded`.
        prazo_vencido = False

        def _prazo_vencido(com_tolerancia: bool = False) -> bool:
            nonlocal prazo_vencido
            # Prazo exato decide continuar a cascata e avalia respostas
            # normais. A tolerância curta só reconhece o timeout
            # limitado ao restante: ele termina no prazo, mas a
            # resolução do relógio monotônico (Windows) pode mostrar o
            # instante ainda um tick antes dele.
            tolerancia = min(0.025, (total_budget or 0) * 0.1) if com_tolerancia else 0.0
            if prazo_total is not None and time.monotonic() >= prazo_total - tolerancia:
                prazo_vencido = True
                result["deadline_exceeded"] = True
            return prazo_vencido

        def _provedor_vale(provider_name: str) -> bool:
            # Vale consultar se a fonte pode melhorar/preencher ao
            # menos um destino; destino já bom não bloqueia os demais.
            return any(
                self._provedor_pode_melhorar(provider_name, teto, tipo, forcar=forcar, classe_atual=classe)
                for teto, tipo, classe in limites.values()
            )

        def _candidata_vale(candidate: Any, provider_name: str) -> bool:
            return any(
                self._candidata_melhor(
                    candidate, provider_name, teto, tipo, forcar=forcar, classe_atual=classe
                )
                for teto, tipo, classe in limites.values()
            )

        def _entregar(candidate: Any, restringir: set[str] | None = None, traduzir: bool = True) -> Any:
            # Devolve (resultado, destinos gravados) ou None.
            # Tradução automática opt-in só aqui, no ponto de entrega: a
            # reserva já esperou as fontes humanas seguintes e quem não
            # traduz só é entregue após a cascata humana anterior.
            # Devolve None quando o desempate do retroativo não se confirma
            # com o tipo real (automática assumida que não entrou): nada é
            # gravado e a busca pode continuar nas fontes seguintes.
            # Entrega com prazo total já vencido marca o resultado; o
            # Google abaixo é limitado ao restante (vencido, nem chama)
            # e a gravação local segue mesmo depois do prazo.
            _prazo_vencido()
            original = candidate
            if traduzir:
                candidate = self._com_traducao_automatica(candidate, network_budget, on_provider)
            # Google pode consumir o restante e devolver a original sem
            # erro: marca o prazo vencido (com a tolerância do timeout)
            # só quando a tradução automática estava ligada e não entrou;
            # entrega normal dentro do prazo não é marcada.
            destino_google = normalizar_idioma_destino(self._idioma_alvo())
            idioma_original = str(getattr(original, "language", "") or "").strip().lower()
            tentou_google = bool(
                traduzir
                and getattr(self.settings, "lyrics_auto_translation", False)
                and destino_google
                and not getattr(original, "bilingual", False)
                and idioma_original.split("-")[0] != destino_google.split("-")[0]
            )
            _prazo_vencido(com_tolerancia=tentou_google and candidate is original)
            # Destinos em que a candidata, com o tipo REAL, não rebaixa
            # a gravada: grava só neles, preservando a melhor de cada
            # outro destino e preenchendo o vazio sem bloquear nele.
            permitidos = {
                nome
                for nome, (teto, tipo, classe) in limites.items()
                if self._candidata_final_melhor(candidate, teto, tipo, forcar=forcar, classe_atual=classe)
            }
            if restringir is not None:
                permitidos &= restringir
            if not permitidos:
                logger.debug("retroativo: candidata não supera a gravada sem a tradução assumida")
                return None
            # Só TTML permitido: candidata sem estruturada derivável
            # não entrega nada -- cascata continua p/ fonte compatível.
            if permitidos <= {"ttml_embutida", "ttml_arquivo"} and (
                self._estruturada_da_candidata(candidate) is None
            ):
                return None
            if destinos is not None:
                destinos_entrega: DestinosLetra | None = _DestinosExatos(
                    _lrc_embutida="lrc_embutida" in permitidos,
                    _lrc_arquivo="lrc_arquivo" in permitidos,
                    _ttml_embutida="ttml_embutida" in permitidos,
                    _ttml_arquivo="ttml_arquivo" in permitidos,
                    formato=destinos.formato,
                    local=destinos.local,
                    traducao_separada=bool(lyrics_separate_translation),
                )
            else:
                destinos_entrega = None
            entregue = self._entregar_letra(
                candidate, result, _tw, _ident, track, limitadas,
                (
                    file_path,
                    "lrc_embutida" in permitidos,
                    "lrc_arquivo" in permitidos,
                    dry_run,
                    "ttml_arquivo" in permitidos,
                    destinos_entrega,
                    bool(lyrics_separate_translation),
                    bool(forcar),
                ),
            )  # fmt: skip
            if (
                entregue is not None
                and forcar
                and not lyrics_separate_translation
                and not dry_run
                and file_path
                and os.path.isfile(file_path)
                and "lrc_embutida" not in permitidos
                and (destinos.lrc_embutida if destinos is not None else embed_lyrics)
            ):
                # Entrega parcial (só TTML/sidecar) não reescreve a
                # principal protegida, mas o --force ainda limpa a
                # duplicata exata do campo sobre ela.
                try:
                    from ultra_core.tags import OpcoesTags, gravar_tags

                    gravar_tags(file_path, {}, opcoes=OpcoesTags(forcar_letra=True))
                except Exception:
                    logger.debug("limpeza do campo exato falhou em %s", file_path, exc_info=True)
            if (
                quer_traducao
                and self._intervalo_candidata(candidate, assumida=False, promover_automatica=True)[0]
                >= CLASSE_FORA_ALVO_HUMANA
            ):
                # Tags sinaliza: fora do alvo provado (automática PT
                # sem opt-in e en+unknown não são pendência provada),
                # retroativo pode subir.
                result["translation_pending"] = True
                result["translation_pending_reason"] = (
                    f"tradução fora do alvo ({candidate.language}), falta {self._idioma_alvo()}"
                    if getattr(candidate, "bilingual", False)
                    else f"letra sem tradução {self._idioma_alvo()}"
                )
            return entregue, permitidos, candidate

        def _agregar_indicadores(antes: dict[str, Any]) -> None:
            # Duas entregas (candidata + reserva/faltantes) dividem o
            # mesmo resultado: indicador gravado na primeira não pode
            # ser apagado pela segunda (inclusive em dry_run).
            for chave in (
                "success",
                "embedded",
                "embedded_lrc",
                "embedded_ttml",
                "saved_external",
                "saved_ttml",
            ):
                result[chave] = bool(antes.get(chave) or result.get(chave))
            if antes.get("translation_field") and not result.get("translation_field"):
                result["translation_field"] = antes["translation_field"]

        def _chave_candidata(candidate: Any, provider_name: str = "") -> tuple[int, int, int, int]:
            rank = self._rank_assumido(candidate, provider_name)
            # Classe de idioma primeiro (alvo humana > alvo automática
            # opt-in > fora do alvo humana > monolíngue), tipo e rank
            # desempatam: PT de fonte pior vence EN de fonte melhor.
            # Intervalo (melhor, pior): en+unknown humana (0, 2) não
            # perde p/ automática PT opt-in (1, 1) -- pode já ser PT
            # humana -- mas PT humana provada (0, 0) vence ela.
            # Automática PT sem opt-in entra demitida (3, 3), abaixo
            # da humana fora do alvo e só acima da monolíngue no tipo.
            melhor_classe, pior_classe = self._intervalo_candidata(candidate, assumida=True)
            return (
                melhor_classe,
                pior_classe,
                self._PENALIDADE_TIPO[self._tipo_assumido(candidate)],
                rank,
            )

        def _chave_real(candidate: Any) -> tuple[int, int, int, int]:
            """Prioridade sem presumir automática (falha do Google)."""
            rank = lyrics_source_rank(
                candidate.source,
                bilingual=candidate.bilingual,
                translation_kind=getattr(candidate, "translation_kind", ""),
            )
            if rank is None:
                rank = RANK_PLAIN
            if getattr(candidate, "bilingual", False):
                tipo_real = (
                    "automatica"
                    if str(getattr(candidate, "translation_kind", "") or "").strip().lower()
                    in {"automatica", "automática", "automatic"}
                    else "humana"
                )
            else:
                tipo_real = "nenhuma"
            melhor_classe, pior_classe = self._intervalo_candidata(candidate, assumida=False)
            return (melhor_classe, pior_classe, self._PENALIDADE_TIPO[tipo_real], rank)

        def _permitidos_assumidos(candidate: Any, provider_name: str) -> set[str]:
            permitidos = {
                nome
                for nome, (teto, tipo, classe) in limites.items()
                if self._candidata_melhor(
                    candidate, provider_name, teto, tipo, forcar=forcar, classe_atual=classe
                )
            }
            if permitidos & {"ttml_embutida", "ttml_arquivo"} and (
                self._estruturada_da_candidata(candidate) is None
            ):
                # Sem estruturada derivável (ex.: LRC com offset),
                # não cobre destino TTML nem faz pular fonte capaz.
                permitidos -= {"ttml_embutida", "ttml_arquivo"}
            return permitidos

        def _humana(candidate: Any) -> bool:
            # Só humana NO ALVO proíbe Google nas demais: EN humana
            # entregue num destino não bloqueia PT automática no outro.
            return bool(
                candidate is not None
                and getattr(candidate, "bilingual", False)
                and getattr(candidate, "translation_kind", "") != "automatica"
                and self._classe_candidata(candidate, assumida=False) == CLASSE_ALVO_HUMANA
            )

        def _completar_pendentes(gravados: set[str], humana_entregue: bool) -> set[str]:
            """Entrega reserva/parciais nos destinos ainda não gravados.

            Mais recente primeiro (melhor para o destino dela);
            tradução humana já entregue proíbe Google nas demais.
            """
            pendentes: list[tuple[Any, set[str], tuple[int, int, int, int]]] = list(parciais)
            if reserva is not None:
                pendentes.append((reserva, set(reserva_destinos), _chave_candidata(reserva)))
            # Melhor prioridade primeiro por destino, não a mais
            # recente: fonte pior não ocupa destino de fonte melhor.
            pendentes.sort(key=lambda item: item[2])
            if not humana_entregue:
                # Elegível p/ automática presumida competindo com
                # pendente melhor no real: traduz antes de ocupar o
                # destino; se o Google falhar, ela volta à prioridade
                # real e a concorrente entrega primeiro -- falha não
                # piora o destino.
                resolvidas: list[tuple[Any, set[str], tuple[int, int, int, int]]] = []
                for pendente, atendidos, chave in pendentes:
                    restantes = atendidos - gravados
                    if (
                        restantes
                        and self._elegivel_automatica(pendente)
                        and any(
                            outra is not pendente
                            and (atendidos_outra & restantes)
                            and _chave_real(outra) < _chave_real(pendente)
                            for outra, atendidos_outra, _chave_outra in pendentes
                        )
                    ):
                        traduzida = self._com_traducao_automatica(pendente, network_budget, on_provider)
                        if getattr(traduzida, "bilingual", False) and (
                            self._classe_candidata(traduzida, assumida=False) == CLASSE_ALVO_AUTOMATICA
                        ):
                            pendente, chave = traduzida, _chave_candidata(traduzida)
                        else:
                            chave = _chave_real(pendente)
                    resolvidas.append((pendente, atendidos, chave))
                pendentes = sorted(resolvidas, key=lambda item: item[2])
            for pendente, atendidos, _chave in pendentes:
                restantes = atendidos - gravados
                if not restantes:
                    continue
                antes = dict(result)
                entrega = _entregar(pendente, restringir=restantes, traduzir=not humana_entregue)
                if entrega is not None:
                    _agregar_indicadores(antes)
                    gravados |= entrega[1]
                    humana_entregue = humana_entregue or _humana(pendente)
            return gravados

        def _entregar_e_completar(candidate: Any, provider_name: str = "") -> Any:
            """Entrega a candidata e completa com reserva/parciais.

            Candidata que melhora um destino não encerra deixando
            outro destino que só a reserva/parcial atendia sem
            preencher, nem ocupa destino em que uma pendente tem
            prioridade melhor.
            """
            chave = _chave_candidata(candidate, provider_name)
            pendentes = list(parciais)
            if reserva is not None and candidate is not reserva:
                pendentes.append((reserva, set(reserva_destinos), _chave_candidata(reserva)))
            restringir = {
                nome
                for nome in limites
                if not any(
                    nome in atendidos and chave_pendente < chave
                    for _pendente, atendidos, chave_pendente in pendentes
                )
            }
            entrega = _entregar(candidate, restringir=restringir)
            if entrega is None:
                return None
            entregue, permitidos, candidata_final = entrega
            gravados = _completar_pendentes(set(permitidos), _humana(candidate))
            # Destino excluído pela prioridade presumida de uma
            # pendente que não se confirmou na entrega volta para a
            # candidata principal, sem regravar o já atualizado.
            faltantes = (set(limites) - restringir) - gravados
            if faltantes:
                antes = dict(result)
                if _entregar(candidata_final, restringir=faltantes, traduzir=False) is not None:
                    _agregar_indicadores(antes)
            return entregue

        # Diário que aprende: falhas desta cascata, para marcar o
        # fallback vencedor nelas quando uma fonte seguinte entregar.
        falhas_diario: list[tuple[str, str, str]] = []

        def _consultar(provider_name: str) -> Any:
            nonlocal last_error
            fonte = provider_name.removeprefix("_provider_")
            rotulo = self.PROVIDER_LABELS.get(provider_name, provider_name)
            diario = self._diario()
            # Chave da faixa (hash, nunca identidade crua) e chave
            # global da fonte (limiar maior): provedor fora do ar
            # não é consultado faixa a faixa, mas uma faixa ruim não
            # penaliza as outras. Ausência (candidata None) não é
            # falha e não entra no diário.
            chave_faixa = chave_segura(query.track_id, query.isrc, query.artist, query.track, query.album)
            chaves_diario = [("letra_fonte", chave_segura("fonte", fonte), 3)]
            if chave_faixa:
                chaves_diario.insert(0, ("letra", chave_faixa, 2))
            # --force e --provedor explícito mandam consultar: o
            # diário não bloqueia pedido expresso do usuário.
            pedido_expresso = bool(forcar or getattr(self.settings, "lyrics_providers", ()))
            orcamento_fonte = network_budget
            if not pedido_expresso:
                for operacao_diario, chave_op, limiar in chaves_diario:
                    decisao = diario.decisao(operacao_diario, fonte, chave_op, min_vezes_pular=limiar)
                    if decisao.pular:
                        nome_limitada = f"{rotulo} (diário de erros)"
                        if nome_limitada not in limitadas:
                            limitadas.append(nome_limitada)
                        logger.debug(
                            "fonte %s pulada pelo diário (%sx %s: %s)",
                            provider_name,
                            decisao.vezes,
                            decisao.tipo,
                            decisao.motivo,
                        )
                        return None
                    if decisao.acao == "reduzir_prazo" and decisao.prazo_sugerido_s:
                        orcamento_fonte = (
                            decisao.prazo_sugerido_s
                            if not orcamento_fonte
                            else min(float(orcamento_fonte), decisao.prazo_sugerido_s)
                        )

            def _anotar_falha(tipo: str, erro: BaseException, duracao: float) -> None:
                # Dedup em voo entrega a MESMA exceção ao líder e aos
                # seguidores da mesma faixa: uma consulta, um registro
                # (senão o paralelo inflaria `vezes` e pularia cedo).
                if getattr(erro, "_ultra_diario_registrado", False):
                    return
                # Marca dinâmica na exceção compartilhada (o tipo
                # dela é de quem levantou, sem o atributo declarado).
                erro_marcado: Any = erro
                with contextlib.suppress(Exception):
                    erro_marcado._ultra_diario_registrado = True
                for operacao_diario, chave_op, _limiar in chaves_diario:
                    diario.registrar_falha(
                        operacao_diario,
                        fonte,
                        chave_op,
                        tipo=tipo,
                        motivo=f"{type(erro).__name__}: {erro}",
                        prazo_s=float(orcamento_fonte) if orcamento_fonte else None,
                        duracao_s=duracao,
                    )
                    falhas_diario.append((operacao_diario, fonte, chave_op))

            if on_provider is not None:
                try:
                    on_provider(rotulo)
                except Exception:  # evento é só aviso: nunca derruba a cascata
                    logger.debug("on_provider falhou para %s", provider_name, exc_info=True)
            inicio_fonte = time.monotonic()
            try:
                candidata = self._consultar_fonte_dedup(provider_name, query, orcamento_fonte)
            except HttpBudgetExceeded as e:
                if _prazo_vencido(com_tolerancia=True):
                    # Prazo total vencido no meio da fonte: não é limite
                    # de requisições nem erro da faixa -- a cascata para
                    # e a reserva (se houver) é entregue.
                    logger.debug(f"prazo total vencido em {provider_name} para {track}: {e}")
                    return None
                # Fonte em cooldown (429) ou sem prazo: pula para a proxima em
                # vez de esperar. Nao conta como erro da faixa. O
                # diário aprende: repetido, nem consulta dentro do
                # backoff.
                _anotar_falha("limite", e, time.monotonic() - inicio_fonte)
                if rotulo not in limitadas:
                    limitadas.append(rotulo)
                logger.debug(f"fonte {provider_name} pulada para {track}: {e}")
                return None
            except Exception as e:
                if _prazo_vencido(com_tolerancia=True):
                    # Timeout limitado ao restante do prazo total (ou
                    # fonte que só respondeu depois dele): idem acima.
                    logger.debug(f"prazo total vencido em {provider_name} para {track}: {e}")
                    return None
                # Uma fonte com problema nao pode impedir as seguintes.
                tipo_falha = (
                    "prazo"
                    if "timeout" in type(e).__name__.lower() or "timeout" in str(e).lower()
                    else "rede"
                )
                _anotar_falha(tipo_falha, e, time.monotonic() - inicio_fonte)
                last_error = e
                logger.debug(f"fonte {provider_name} falhou para {track}: {e}", exc_info=True)
                return None
            if candidata is not None:
                # Sucesso limpa a penalidade desta fonte e marca o
                # fallback vencedor nas fontes que falharam antes
                # nesta cascata (aprender o que funcionou).
                for operacao_diario, chave_op, _limiar in chaves_diario:
                    diario.registrar_sucesso(operacao_diario, fonte, chave_op)
                for operacao_diario, fonte_falha, chave_op in falhas_diario:
                    diario.registrar_fallback(operacao_diario, fonte_falha, chave_op, fonte)
            return candidata

        provedores = self._provedores_ativos()
        for indice_provedor, provider_name in enumerate(provedores):
            if _prazo_vencido():
                break  # prazo total vencido: entrega a reserva, sem consultar mais
            if not _provedor_vale(provider_name):
                continue
            # Com reserva/parcial, fonte sem tradução só é pulada se
            # não puder melhorar destino ainda não atendido (ex.:
            # reserva só preenche o .lrc vazio e a fonte seguinte
            # melhora a embutida).
            atendidos = set(reserva_destinos)
            for _parcial, destinos_parcial, _chave in parciais:
                atendidos |= destinos_parcial
            # Fonte sem tradução (LRCLIB/KuGou/Megalobiz) nunca é
            # pulada enquanto a reserva/parcial não é classe 0
            # provada: ela pode trazer original já no alvo (PT,
            # classe 0), que vence reserva fora do alvo, automática
            # opt-in e monolíngue -- além da automática opt-in sobre
            # humana fora do alvo, como antes.
            pior_pendente = max(
                [self._classe_candidata(reserva, assumida=True) if reserva is not None else 0]
                + [chave[1] for _parcial, _destinos, chave in parciais]
            )
            mono_bate_reserva = bool(quer_traducao and pior_pendente > CLASSE_ALVO_HUMANA)
            if (
                (reserva is not None or parciais)
                and provider_name not in self.TRANSLATING_PROVIDERS
                and not mono_bate_reserva
                and not any(
                    self._provedor_pode_melhorar(
                        provider_name, teto, tipo, forcar=forcar, classe_atual=classe
                    )
                    for nome, (teto, tipo, classe) in limites.items()
                    if nome not in atendidos
                )
            ):
                puladas.append(provider_name)
                continue
            candidate = _consultar(provider_name)
            if candidate is not None and not _candidata_vale(candidate, provider_name):
                continue

            acao = self._acao_da_candidata(candidate, provider_name, quer_traducao, reserva is not None)
            if acao == "reserva" and candidate is not None:
                # Reserva é a melhor classe até aqui; as demais ficam
                # parciais (destino que a reserva não atende) ou
                # descartadas (fallback se a automática assumida da
                # reserva não entrar na entrega). Nada encerra a
                # cascata antes de procurar classe melhor.
                permitidos_c = _permitidos_assumidos(candidate, provider_name)
                if reserva is None:
                    reserva, reserva_destinos = candidate, permitidos_c
                elif _chave_candidata(candidate, provider_name) < _chave_candidata(reserva):
                    if reserva_destinos - permitidos_c:
                        parciais.append((reserva, set(reserva_destinos), _chave_candidata(reserva)))
                    else:
                        descartadas.append(reserva)
                    reserva, reserva_destinos = candidate, permitidos_c
                elif permitidos_c - reserva_destinos:
                    parciais.append((candidate, permitidos_c, _chave_candidata(candidate, provider_name)))
                else:
                    descartadas.append(candidate)
            if acao != "entregar":
                if acao == "seguir" and reserva is not None and candidate is not None:
                    descartadas.append(candidate)
                continue
            # Candidata parcial: guarda e mantém a cascata aberta
            # para os destinos que ela não atende, se alguma fonte
            # restante puder melhorá-los.
            permitidos_assumidos = _permitidos_assumidos(candidate, provider_name)
            restantes = set(limites) - permitidos_assumidos - atendidos
            if restantes and any(
                self._provedor_pode_melhorar(
                    seguinte,
                    limites[nome][0],
                    limites[nome][1],
                    forcar=forcar,
                    classe_atual=limites[nome][2],
                )
                for seguinte in provedores[indice_provedor + 1 :]
                for nome in restantes
            ):
                parciais.append((candidate, permitidos_assumidos, _chave_candidata(candidate, provider_name)))
                continue
            # Achou: grava e encerra (nao tenta as fontes seguintes), salvo
            # se o desempate do retroativo não se confirmar na entrega.
            entrega = _entregar_e_completar(candidate, provider_name)
            if entrega is not None:
                return entrega

        if reserva is not None:
            # Reserva assumida como PT automática (monolíngue ou
            # bilíngue fora do alvo elegível): se o Google não entrar,
            # descartada melhor no real (humana fora do alvo sobre
            # monolíngue, rank melhor sobre bilíngue igual) vence --
            # pré-traduz p/ decidir e a falha não piora a entrega.
            if self._elegivel_automatica(reserva) and any(
                _chave_real(d) < _chave_real(reserva) for d in descartadas
            ):
                traduzida = self._com_traducao_automatica(reserva, network_budget, on_provider)
                if getattr(traduzida, "bilingual", False) and (
                    self._classe_candidata(traduzida, assumida=False) == CLASSE_ALVO_AUTOMATICA
                ):
                    reserva = traduzida
                else:
                    melhor_descartada = min(descartadas, key=_chave_real)
                    descartadas.remove(melhor_descartada)
                    descartadas.append(reserva)
                    reserva = melhor_descartada
                    reserva_destinos = _permitidos_assumidos(reserva, "")
            entrega_reserva = _entregar(reserva)
            if entrega_reserva is not None:
                entregue, permitidos, _final = entrega_reserva
                gravados = _completar_pendentes(set(permitidos), _humana(reserva))
                # Reserva/parciais gravaram menos destinos do que
                # atendiam na seleção (tipo real não confirmou):
                # retoma o pulado/descartado só para os faltantes.
                atendidos = set(reserva_destinos)
                for _parcial, destinos_parcial, _chave in parciais:
                    atendidos |= destinos_parcial
                faltantes = atendidos - gravados
                if faltantes:
                    antes = dict(result)
                    completou = False
                    for candidate in descartadas:
                        if _entregar(candidate, restringir=faltantes) is not None:
                            completou = True
                            break
                    if not completou:
                        for provider_name in puladas:
                            if _prazo_vencido():
                                break
                            candidate = _consultar(provider_name)
                            if candidate is None or not _candidata_vale(candidate, provider_name):
                                continue
                            if _entregar(candidate, restringir=faltantes) is not None:
                                completou = True
                                break
                    if completou:
                        _agregar_indicadores(antes)
                return entregue
            # Reserva rejeitada na entrega: retoma a cascata com as
            # candidatas descartadas por causa dela e as fontes puladas,
            # na ordem da cascata e sem repetir consulta já feita.
            reserva = None
            reserva_destinos = set()
            for candidate in descartadas:
                entrega = _entregar_e_completar(candidate)
                if entrega is not None:
                    return entrega
            for provider_name in puladas:
                if _prazo_vencido():
                    break
                candidate = _consultar(provider_name)
                if candidate is None or not _candidata_vale(candidate, provider_name):
                    continue
                entrega = _entregar_e_completar(candidate)
                if entrega is not None:
                    return entrega

        if parciais:
            # Fim da cascata: entrega as parciais por prioridade e
            # retoma puladas para o que faltar -- inclusive quando
            # nenhuma parcial conseguiu gravar.
            gravados = _completar_pendentes(set(), False)
            atendidos = set()
            for _parcial, destinos_parcial, _chave in parciais:
                atendidos |= destinos_parcial
            faltantes = atendidos - gravados
            if faltantes:
                antes = dict(result)
                for provider_name in puladas:
                    if _prazo_vencido():
                        break
                    candidate = _consultar(provider_name)
                    if candidate is None or not _candidata_vale(candidate, provider_name):
                        continue
                    if _entregar(candidate, restringir=faltantes) is not None:
                        _agregar_indicadores(antes)
                        gravados |= faltantes
                        break
            if gravados:
                return result

        # Última fonte pode retornar normalmente (sem letra) já depois
        # do prazo: confere o relógio antes de decidir o aviso.
        _prazo_vencido()
        # Nenhuma candidata nova serviu: conversão/completude local a
        # partir do que já está gravado (principal monolíngue + campo
        # de tradução, TTML embutido/arquivo, sidecar .lrc), só nos
        # destinos da matriz e sem apagar campo/TTML/sidecar fora dela.
        # Com --force, também pareia timestamps diferentes pela ordem.
        if _aplicar_local() is not None:
            return result
        if (
            existente
            and existente["texto"].strip()
            and self._existente_protegida(existente, duration)
            and (principal_no_destino or better_than is not None)
        ):
            # Nada que servisse: a existente SINCRONIZADA fica, sem
            # erro nem aviso de "sem letra" -- ela existe, completa,
            # e não foi rebaixada. Existente plana não completa:
            # cai no aviso de sem letra sincronizada (retry/lyrics
            # continuam devendo a sincronizada), sem apagar a plana.
            result["kept_existing"] = True
            result["source"] = existente["source"] or None
            result["synchronized"] = True
            result["bilingual"] = bool(existente["bilingual"])
            result["translation_kind"] = existente["tipo"] if existente["bilingual"] else ""
            result["language"] = existente.get("language") or result["language"]
            if quer_traducao:
                # Classifica o destino pedido: TTML PT gravado no
                # destino TTML não é ausência só porque falta LRC.
                pendencia = pendencia_traducao_letra(
                    file_path, idioma_alvo=self._idioma_alvo(), duracao=duration, destinos=escrita
                )
                result["translation_pending"] = bool(pendencia["pendente"])
                result["translation_pending_reason"] = str(pendencia["motivo"])
            return result
        if prazo_vencido:
            # Sem reserva para entregar: o motivo é o prazo total, não
            # erro/limite de uma fonte isolada.
            self._marcar_erro_letra(result, f"letra: tempo esgotado ({total_budget:g}s)")
            _tw(
                "warn",
                self.terminal.tail(
                    f" {self.terminal.tree_last()} Nenhuma letra encontrada: {_ident}",
                    f"tempo esgotado ({total_budget:g}s)",
                ),
            )
            return result
        self._avisar_sem_letra(result, _tw, _ident, last_error, limitadas)
        return result

    @staticmethod
    def _letras_existentes(
        file_path: Any, escrita: Any = None, duracao: Any = None
    ) -> dict[str, dict[str, Any] | None]:
        """Letra já gravada em cada destino que será escrito.

        ``escrita``: conjunto com ``lrc_embutida``/``lrc_arquivo``/
        ``ttml_embutida``/``ttml_arquivo``; ``None`` = embutida e
        sidecar ``.lrc``. Só leitura, para a regra de substituição
        por destino: cada destino devolve texto, fonte, bilíngue e
        tipo (``automatica`` só com a marca do COMMENT; bilíngue sem
        marca -- inclusive ``[la:en+pt]`` do sidecar -- conta
        humana, como no resto do motor), ou ``None`` se estiver
        vazio. A fonte do sidecar ``.ttml`` é a gravada nele mesmo
        (``ultra-core:fonte=``), nunca a da embutida independente;
        sidecar sem marca é origem desconhecida (conservador).
        """
        embutida: dict[str, Any] | None = None
        ttml_embutido_valores: list[str] = []
        campo_traducao_texto = ""
        campo_traducao_idioma = ""
        # Todos os campos separados (LYRICS-PT alternativo sobre
        # principal es+en inclusive): pendência e retroativo local
        # comparam a candidata independente de cada um.
        campos_traducao: dict[str, list[str]] = {}
        source = ""
        bilingual = False
        tipo = ""
        idioma = ""
        ext = os.path.splitext(str(file_path or ""))[1].lower()
        try:
            if ext == ".flac" and os.path.isfile(file_path):
                audio = FLAC(file_path)
                texto = str((audio.get("LYRICS") or [""])[0] or "")
                ttml_embutido_valores = [str(v or "") for v in (audio.get("LYRICS_TTML") or [])]
                for chave_audio in list(audio.keys()):
                    if eh_campo_traducao(chave_audio):
                        valores_campo = [str(v or "") for v in (audio.get(chave_audio) or [])]
                        achado = next((v for v in valores_campo if v.strip()), "")
                        if achado:
                            campo_traducao_texto = achado
                            campo_traducao_idioma = chave_audio.split("-", 1)[1].lower()
                            campos_traducao[chave_audio.upper()] = [v for v in valores_campo if v.strip()]
                source = str((audio.get("LYRICS_SOURCE") or [""])[0] or "")
                bilingual = str((audio.get("LYRICS_BILINGUAL") or [""])[0]) == "1"
                idioma = str((audio.get("LYRICS_LANG") or [""])[0] or "").strip().lower()
                tipo = lyrics_comment.tipo_traducao_da_linha(audio.get("COMMENT"))
                if not idioma:
                    idioma = lyrics_comment.idioma_da_linha(audio.get("COMMENT"))
                if not source:
                    source = lyrics_comment.source_from_comment(audio.get("COMMENT")) or ""
                if texto.strip():
                    embutida = {
                        "texto": texto,
                        "source": source,
                        "bilingual": bilingual,
                        "tipo": tipo,
                        "language": idioma,
                    }
            elif ext == ".mp3" and os.path.isfile(file_path):
                audio_id3 = ID3(file_path)
                frames = audio_id3.getall("USLT")

                def _numero_main(desc: object) -> int:
                    texto_desc = str(desc or "")
                    if texto_desc == "LYRICS-MAIN":
                        return 1
                    if texto_desc.startswith("LYRICS-MAIN-") and texto_desc[12:].isdigit():
                        return int(texto_desc[12:])
                    return 0

                # Marcador LYRICS-MAIN[-n] é a principal (maior n, a
                # mais nova) e não é fonte: a fonte vem do
                # TXXX:LYRICS_SOURCE/COMMENT abaixo.
                marcadas = [f for f in frames if _numero_main(f.desc)]
                principal = (
                    max(marcadas, key=lambda f: _numero_main(f.desc))
                    if marcadas
                    else next(
                        (f for f in frames if f.desc != "UNSYNCEDLYRICS" and not eh_campo_traducao(f.desc)),
                        None,
                    )
                )
                texto = ""
                if principal is not None:
                    texto = str(principal.text or "")
                    source = "" if _numero_main(principal.desc) else str(principal.desc or "")
                elif frames:
                    texto = str(frames[0].text or "")  # plana de outro programa
                for frame_uslt in frames:
                    if eh_campo_traducao(frame_uslt.desc) and str(frame_uslt.text or "").strip():
                        campo_traducao_texto = str(frame_uslt.text)
                        campo_traducao_idioma = frame_uslt.desc.split("-", 1)[1].lower()
                        campos_traducao.setdefault(frame_uslt.desc.upper(), []).append(str(frame_uslt.text))
                for frame in audio_id3.getall("TXXX"):
                    if frame.desc == "LYRICS_SOURCE" and frame.text:
                        source = str(frame.text[0])
                    elif frame.desc == "LYRICS_BILINGUAL" and frame.text:
                        bilingual = str(frame.text[0]) == "1"
                    elif frame.desc == "LYRICS_LANG" and frame.text:
                        idioma = str(frame.text[0]).strip().lower()
                    elif frame.desc == "LYRICS_TTML" and frame.text:
                        ttml_embutido_valores.extend(str(v) for v in frame.text)
                    elif eh_campo_traducao(frame.desc) and frame.text:
                        campo_traducao_texto = str(frame.text[0])
                        campo_traducao_idioma = frame.desc.split("-", 1)[1].lower()
                        campos_traducao[frame.desc.upper()] = [str(v) for v in frame.text if str(v).strip()]
                comm = next(
                    (f for f in audio_id3.getall("COMM") if any(str(t).strip() for t in (f.text or []))),
                    None,
                )
                if comm is not None:
                    tipo = lyrics_comment.tipo_traducao_da_linha(comm.text)
                    if not idioma:
                        idioma = lyrics_comment.idioma_da_linha(comm.text)
                    if not source:
                        source = lyrics_comment.source_from_comment(comm.text) or ""
                if texto.strip():
                    embutida = {
                        "texto": texto,
                        "source": source,
                        "bilingual": bilingual,
                        "tipo": tipo,
                        "language": idioma,
                    }
            elif ext in (".m4a", ".mp4") and os.path.isfile(file_path):
                audio_mp4 = MP4(file_path)
                tags: Any = audio_mp4.tags or {}
                texto = str((tags.get("\xa9lyr") or [""])[0] or "")

                def _livre(chave: str) -> str:
                    valores = tags.get(f"----:com.apple.iTunes:{chave}") or []
                    if not valores:
                        return ""
                    valor = valores[0]
                    return (
                        bytes(valor).decode("utf-8", "replace")
                        if isinstance(valor, (bytes, bytearray))
                        else str(valor)
                    )

                source = _livre("LYRICS_SOURCE")
                bilingual = _livre("LYRICS_BILINGUAL") == "1"
                idioma = _livre("LYRICS_LANG").strip().lower()
                for chave_mp4 in tags:
                    if chave_mp4.startswith("----:com.apple.iTunes:"):
                        nome_livre = chave_mp4[len("----:com.apple.iTunes:") :]
                        if eh_campo_traducao(nome_livre) and _livre(nome_livre).strip():
                            campo_traducao_texto = _livre(nome_livre)
                            campo_traducao_idioma = nome_livre.split("-", 1)[1].lower()
                            campos_traducao[nome_livre.upper()] = [_livre(nome_livre)]
                for objeto in tags.get("----:com.apple.iTunes:LYRICS_TTML") or []:
                    formato = getattr(objeto, "dataformat", AtomDataType.UTF8)
                    bruto_objeto = bytes(objeto) if isinstance(objeto, (bytes, bytearray)) else b""
                    # AtomDataType.UTF16 é UTF-16BE: sem BOM, a ordem
                    # nativa inverteria os bytes em máquina LE.
                    if formato == AtomDataType.UTF16:
                        codificacao = (
                            "utf-16" if bruto_objeto[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-16-be"
                        )
                    else:
                        codificacao = "utf-8"
                    ttml_embutido_valores.append(
                        bytes(objeto).decode(codificacao, "replace")
                        if isinstance(objeto, (bytes, bytearray))
                        else str(objeto)
                    )
                tipo = lyrics_comment.tipo_traducao_da_linha(tags.get("\xa9cmt"))
                if not idioma:
                    idioma = lyrics_comment.idioma_da_linha(tags.get("\xa9cmt"))
                if not source:
                    source = lyrics_comment.source_from_comment(tags.get("\xa9cmt")) or ""
                if texto.strip():
                    embutida = {
                        "texto": texto,
                        "source": source,
                        "bilingual": bilingual,
                        "tipo": tipo,
                        "language": idioma,
                    }
        except Exception:
            logger.debug("letra existente ilegível em %s", file_path, exc_info=True)
            embutida = None
            ttml_embutido_valores = []
            campo_traducao_texto = ""
            campo_traducao_idioma = ""
            campos_traducao = {}
        if (
            embutida
            and not embutida["bilingual"]
            and letra_sincronizada_valida(embutida["texto"], duracao)
            and letra_sincronizada_valida(campo_traducao_texto, duracao)
        ):
            # Principal monolíngue + campo de tradução sincronizado já
            # é bilíngue: candidata sem tradução não rebaixa nem apaga
            # o campo; a conversão local intercala os dois.
            idioma_atual = str(embutida.get("language") or "")
            if campo_traducao_idioma and "+" not in idioma_atual:
                original = idioma_atual or "unknown"
                idioma_atual = f"{original}+{campo_traducao_idioma}"
            embutida = {**embutida, "bilingual": True, "language": idioma_atual}
        if embutida and campos_traducao:
            embutida = {**embutida, "campos_traducao": campos_traducao}

        def _sidecar_lrc() -> dict[str, Any] | None:
            if not file_path:
                return None
            caminho = os.path.splitext(str(file_path))[0] + ".lrc"
            try:
                with open(caminho, encoding="utf-8", errors="replace") as arquivo:
                    bruto = arquivo.read()
            except OSError:
                return None
            fonte = ""
            bilingue = False
            tipo_sidecar = ""
            idioma_sidecar = ""
            linhas = []
            for linha in bruto.splitlines():
                marca = re.match(r"\[by:(.*)\]\s*$", linha.strip(), re.IGNORECASE)
                if marca:
                    fonte = marca.group(1).strip()
                    continue
                idioma = re.match(r"\[la:(.*)\]\s*$", linha.strip(), re.IGNORECASE)
                if idioma:
                    # [la:en+pt] = bilíngue gravado; tipo desconhecido
                    # conta humana (protege a tradução existente).
                    bilingue = "+" in idioma.group(1)
                    idioma_sidecar = idioma.group(1).strip().lower()
                    continue
                marca_tipo = re.match(r"\[tr:(.*)\]\s*$", linha.strip(), re.IGNORECASE)
                if marca_tipo:
                    if marca_tipo.group(1).strip().lower() in {"automatica", "automática"}:
                        tipo_sidecar = "automatica"
                    continue
                linhas.append(linha)
            texto = "\n".join(linhas).strip()
            if not texto:
                return None
            if not bilingue:
                # Sem [la:] com pares sincronizados (dois versos
                # distintos no mesmo timestamp): bilíngue de classe
                # incerta -- pode já ser PT e não é monolíngue.
                derivada_pares = derivar_de_principal(texto, idioma=idioma_sidecar)
                if derivada_pares is not None and derivada_pares.bilingue:
                    bilingue = True
                    if "+" not in idioma_sidecar:
                        idioma_sidecar = f"{idioma_sidecar or 'unknown'}+unknown"
                elif idioma_sidecar and derivada_pares is not None and pares_sincronizados_lrc(texto):
                    # Dueto monolíngue ([la:en] com pares nos dois
                    # conjuntos em EN): destino protegido como
                    # incerta p/ não apagar a segunda voz ao gravar.
                    # A evidência é o par sincronizado bruto: derivar
                    # com idioma declarado descarta os pares como
                    # monolíngue e não protege nada.
                    bilingue = True
                    idioma_sidecar = f"{idioma_sidecar}+unknown"
            if (
                not tipo_sidecar
                and bilingue
                and embutida
                and embutida["tipo"] == "automatica"
                and fonte
                and fonte == embutida["source"]
                and texto == embutida["texto"].strip()
            ):
                # Cópia antiga sem [tr:]: mesma letra/fonte da embutida
                # marcada automática herda a marca (não vira humana).
                tipo_sidecar = "automatica"
            return {
                "texto": texto,
                "source": fonte,
                "bilingual": bilingue,
                "tipo": tipo_sidecar,
                "language": idioma_sidecar,
            }

        def _de_ttml(bruto: str, fonte_sidecar: bool = False) -> dict[str, Any] | None:
            if not str(bruto or "").strip():
                return None
            marca = re.search(r"<!--\s*ultra-core:fonte=(.*?)\s*-->", str(bruto))
            if marca:
                fonte_ttml = marca.group(1).strip()
            elif fonte_sidecar:
                # Sidecar sem fonte gravada: origem desconhecida
                # (conservador), nunca a da embutida independente.
                fonte_ttml = ""
            else:
                # TTML embutido antigo, sem marca: a fonte das tags é
                # a única origem conhecida dele.
                fonte_ttml = source
            try:
                # Rótulo xml:lang reconciliado com os versos antes da
                # classe: tradução EN rotulada PT não protege como PT.
                estruturada = letra_de_ttml(reconciliar_idiomas_ttml(binilyrics.parse_ttml(str(bruto))))
            except Exception:
                return None
            if estruturada is None or not estruturada.linhas:
                return None
            linhas = []
            for linha in estruturada.linhas:
                inicio = linha.inicio_ms
                marca_tempo = (
                    f"[{inicio // 60000:02d}:{(inicio % 60000) / 1000:06.3f}]" if inicio is not None else ""
                )
                if linha.texto.strip():
                    linhas.append(marca_tempo + linha.texto.strip())
                if linha.traducao and linha.traducao.strip():
                    linhas.append(marca_tempo + linha.traducao.strip())
            if not linhas:
                return None
            idioma_ttml = str(estruturada.idioma_original or "").strip().lower()
            if estruturada.bilingue:
                idioma_ttml = (
                    f"{idioma_ttml or 'unknown'}+"
                    f"{str(estruturada.idioma_traducao or '').strip().lower() or 'unknown'}"
                )
            return {
                "texto": "\n".join(linhas),
                "source": fonte_ttml,
                "bilingual": bool(estruturada.bilingue),
                "tipo": estruturada.tipo_traducao or "",
                "language": idioma_ttml,
            }

        def _sidecar_ttml() -> dict[str, Any] | None:
            if not file_path:
                return None
            caminho = os.path.splitext(str(file_path))[0] + ".ttml"
            try:
                with open(caminho, encoding="utf-8", errors="replace") as arquivo:
                    return _de_ttml(arquivo.read(), fonte_sidecar=True)
            except OSError:
                return None

        def _ttml_embutido() -> dict[str, Any] | None:
            # Multivalor: a melhor versão protege o destino; valor
            # vazio/ilegível na frente não esconde a boa seguinte.
            candidatas = [_de_ttml(valor) for valor in ttml_embutido_valores]
            validas = [c for c in candidatas if c and c["texto"].strip()]
            if not validas:
                return None
            melhor = min(validas, key=lambda c: LyricsEngine._chave_letra_existente(c, duracao))
            # Todas as versões vão junto: o teto do destino respeita
            # cada uma (fonte e tradução humana), não só a escolhida.
            return {**melhor, "versoes": validas}

        leitores = {
            "lrc_embutida": lambda: embutida,
            "lrc_arquivo": _sidecar_lrc,
            "ttml_embutida": _ttml_embutido,
            "ttml_arquivo": _sidecar_ttml,
        }
        nomes = sorted(escrita) if escrita is not None else ["lrc_arquivo", "lrc_embutida"]
        return {nome: leitores[nome]() for nome in nomes if nome in leitores}

    @staticmethod
    def _letra_existente(
        file_path: Any, escrita: Any = None, duracao: Any = None, idioma_alvo: Any = IDIOMA_ALVO_PADRAO
    ) -> dict[str, Any] | None:
        """Melhor letra já gravada entre os destinos que serão escritos.

        Resumo para relato (``kept_existing``/fonte/tipo): a proteção
        de verdade é por destino, em ``_letras_existentes`` -- destino
        vazio não ganha teto da letra boa de outro destino, e a boa
        de um destino não é rebaixada pela candidata que só preenche
        o outro. Sem letra em nenhum destino escrito: None.
        """
        por_destino = LyricsEngine._letras_existentes(file_path, escrita, duracao)
        return LyricsEngine._melhor_existente(por_destino, escrita, idioma_alvo=idioma_alvo)

    @staticmethod
    def _candidatas_campo_alternativo(gravada: dict[str, Any] | None) -> list[dict[str, Any]]:
        """Candidatas independentes dos campos separados da embutida.

        Principal es+en + ``LYRICS-PT`` pareado sem ambiguidade vira
        candidata es+pt p/ pendência e retroativo local compararem
        pela classe -- sem reescrever o relato da principal gravada.
        """
        candidatas: list[dict[str, Any]] = []
        if not gravada:
            return candidatas
        for campo, valores in (gravada.get("campos_traducao") or {}).items():
            for valor in valores:
                alternativa = candidata_campo_alternativo(
                    gravada["texto"],
                    gravada.get("language", ""),
                    gravada.get("tipo", ""),
                    campo,
                    valor,
                    tipo_campo="automatica" if gravada.get("tipo") == "automatica" else "humana",
                )
                if alternativa is None or not alternativa.sincronizada:
                    continue
                candidatas.append(
                    {
                        "texto": texto_principal_lrc(alternativa),
                        "source": gravada.get("source", ""),
                        "bilingual": True,
                        "tipo": alternativa.tipo_traducao,
                        "language": f"{alternativa.idioma_original}+{alternativa.idioma_traducao}",
                    }
                )
        return candidatas

    @staticmethod
    def _existente_protegida(versao: dict[str, Any], duracao: Any = None) -> bool:
        """Existente sincronizada que manda no teto do destino.

        Verso além da duração local só protege com evidência de que
        foi aceita: fonte gravada ou bilíngue (ex.: LrcRed por
        identidade forte, arquivo 2:12 e último verso 2:20 -- a
        próxima atualização não rebaixa a bilíngue). Sem fonte nem
        tradução e fora da duração, é incompatível sem evidência:
        sincronizada válida sobrescreve.
        """
        if letra_sincronizada_valida(versao["texto"], duracao):
            return True
        return bool(
            letra_sincronizada_valida(versao["texto"])
            and (str(versao.get("source") or "").strip() or versao.get("bilingual"))
        )

    @staticmethod
    def _chave_letra_existente(
        candidata: dict[str, Any], duracao: Any = None, idioma_alvo: Any = IDIOMA_ALVO_PADRAO
    ) -> tuple:
        sincronizada = LyricsEngine._existente_protegida(candidata, duracao)
        rank = lyrics_source_rank(
            candidata["source"],
            bilingual=candidata["bilingual"],
            translation_kind=candidata["tipo"],
        )
        # Sincronizada primeiro; intervalo de classe antes do rank
        # (en+unknown humana (0, 2) não perde p/ automática PT
        # gravada (1, 1): pode já ser PT humana); rank desconhecido
        # conta como boa (0); tipo humana < automática < nenhuma.
        penalidade = {"humana": 0, "automatica": 1}.get(candidata["tipo"], 2)
        if candidata["bilingual"] and not candidata["tipo"]:
            penalidade = 0
        melhor_classe, pior_classe = _intervalo_classe(
            candidata.get("language", ""),
            bilingual=bool(candidata["bilingual"]),
            translation_kind=candidata["tipo"] or ("humana" if candidata["bilingual"] else ""),
            idioma_alvo=idioma_alvo,
        )
        return (not sincronizada, melhor_classe, pior_classe, rank if rank is not None else 0, penalidade)

    @staticmethod
    def _melhor_existente(
        por_destino: dict[str, dict[str, Any] | None],
        escrita: Any = None,
        idioma_alvo: Any = IDIOMA_ALVO_PADRAO,
    ) -> dict[str, Any] | None:
        if escrita is None:
            candidatas = [por_destino.get("lrc_embutida") or por_destino.get("lrc_arquivo")]
        else:
            candidatas = list(por_destino.values())
        validas = [c for c in candidatas if c and c["texto"].strip()]
        if not validas:
            return None
        melhor = min(validas, key=lambda c: LyricsEngine._chave_letra_existente(c, idioma_alvo=idioma_alvo))
        if melhor["bilingual"] and not melhor["tipo"]:
            melhor = {**melhor, "tipo": "humana"}
        return melhor

    def _save_lrc_file(
        self,
        audio_file_path: Any,
        synced_lyrics: Any,
        source: Any = None,
        language: Any = None,
        translation_kind: Any = "",
    ) -> bool:
        """
        Salva a letra sincronizada em .lrc com fonte e idioma no cabecalho.
        Retorna True/False para indicar sucesso. Letra plana (sem timestamps)
        nunca e' salva: devolve False sem tocar no disco.
        """
        if not self._word_sync_ligado():
            synced_lyrics = remover_sincronizacao_palavra_lrc(synced_lyrics)
        if not letra_sincronizada_valida(synced_lyrics):
            logger.debug("Letra plana/sem verso recusada: .lrc nao gravado")
            return False
        try:
            base_name = os.path.splitext(audio_file_path)[0]
            lrc_path = f"{base_name}.lrc"

            header_lines = []
            if source:
                header_lines.append(f"[by:{source}]")
            if language:
                header_lines.append(f"[la:{language}]")
            if str(translation_kind or "").strip().lower() in {"automatica", "automática"}:
                # Tipo no sidecar: reler não pode promover automática
                # a humana e bloquear a renovação no --force.
                header_lines.append("[tr:automatica]")

            synced_lyrics = self._normalize_lrc(synced_lyrics)

            content = ("\n".join(header_lines) + "\n" + synced_lyrics) if header_lines else synced_lyrics

            from ultra_core.auxiliares.arquivos import atomic_write_text

            atomic_write_text(lrc_path, content)
            return True
        except Exception as e:
            logger.debug(f"Falha ao salvar .lrc: {e}")
            return False

    @staticmethod
    def _ttml_com_fonte(texto_ttml: Any, fonte: Any) -> str:
        """TTML antigo com a fonte confiável gravada no próprio XML.

        Versões anteriores identificavam o TTML embutido só pela
        fonte compartilhada do áudio; ao regravar essa fonte (LRC
        novo preenchendo destino vazio), o TTML preservado herdaria
        a origem errada e poderia ser rebaixado na execução
        seguinte. A marca entra sem alterar a letra; já marcado fica
        como está e sem fonte conhecida a marca é ``desconhecida``
        (rank desconhecido protege, sem herdar a fonte nova).
        """
        texto = str(texto_ttml or "")
        fonte_limpa = str(fonte or "").replace("--", "-").strip() or "desconhecida"
        if not texto.strip():
            return texto
        if re.search(r"<!--\s*ultra-core:fonte=", texto):
            return texto
        marca = f"<!-- ultra-core:fonte={fonte_limpa} -->"
        for ancora in ("<head><metadata>", "<metadata>"):
            if ancora in texto:
                return texto.replace(ancora, ancora + marca, 1)
        return re.sub(r"(<tt\b[^>]*>)", r"\1" + marca, texto, count=1)

    def _inject_metadata(
        self,
        file_path: Any,
        lyrics: Any,
        source: Any = None,
        language: Any = None,
        bilingual: bool = False,
        translation_kind: Any = "",
        campo_traducao: Any = None,
        texto_traducao: Any = None,
        ttml_gravado: bool = False,
        texto_ttml: Any = None,
        lyrics_separate_translation: bool | None = None,
        forcar: bool = False,
    ) -> bool:
        """
        FLAC usa campos Vorbis; MP3 usa USLT e TXXX para idioma/bilinguismo;
        M4A usa (c)lyr, freeform para fonte/idioma/bilinguismo e (c)cmt no
        mesmo contrato de slot do COMMENT (07.1, nota em 08).
        Representação da tradução: ``lyrics_separate_translation``
        ``False`` (padrão, juntas) grava original+tradução intercalados
        em ``LYRICS`` com timestamps iguais, sem campo; ``True``
        (separadas) grava original só em ``LYRICS`` (MP3: USLT
        principal) e tradução só em ``LYRICS-<LANG>`` (MP3: TXXX),
        sem duplicar -- principal juntas inequívoca é separada aqui.
        Campo existente é
        preservado; ``forcar`` sem opt-in só remove o valor exatamente
        igual à tradução já na principal nova, alternativa fica.
        ``ttml_gravado`` só nomeia o sidecar no COMMENT; ``texto_ttml``
        grava o TTML embutido no campo LYRICS_TTML (FLAC Vorbis, MP3
        TXXX, M4A freeform). ``lyrics`` vazio + ``texto_ttml`` grava só
        o TTML, sem apagar principal/campo existentes; sem texto_ttml,
        LYRICS_TTML existente fica.
        Falhas de tagging sao REPORTADAS (tqdm.write + logger.debug com o
        traceback resumido), nao mais engolidas em silencio.
        Retorna True/False para permitir que o chamador confira o resultado real.
        """
        # `self` pode ser None (ponte antiga): chama sem ligar.
        if lyrics and not LyricsEngine._word_sync_ligado(self):
            lyrics = remover_sincronizacao_palavra_lrc(str(lyrics))
        tem_lrc = bool(str(lyrics or "").strip())
        tem_ttml = bool(str(texto_ttml or "").strip())
        if tem_lrc and not letra_sincronizada_valida(lyrics):
            logger.debug("Letra plana/sem verso recusada: metadata nao alterado")
            return False
        if tem_ttml:
            # TTML sem tempos (ou ilegível) não entra: só ele é
            # recusado, a principal sincronizada segue e o que já
            # existe no arquivo fica como está.
            try:
                estruturada_ttml = letra_de_ttml(str(texto_ttml))
            except Exception:
                estruturada_ttml = None
            if estruturada_ttml is None or not estruturada_ttml.sincronizada:
                logger.debug("TTML sem tempos recusado: LYRICS_TTML nao alterado")
                tem_ttml = False
                texto_ttml = None
            elif not LyricsEngine._word_sync_ligado(self):
                # Word-by-word só com lyrics_word_sync=true: TTML
                # embutido vira linha, preservando fonte/tradução.
                convertido = ttml_sem_sincronizacao_palavra(texto_ttml)
                if convertido:
                    texto_ttml = convertido
                else:
                    tem_ttml = False
                    texto_ttml = None
        if not tem_lrc and not tem_ttml:
            return False

        if lyrics_separate_translation is None:
            lyrics_separate_translation = LyricsEngine._separate_translation_ligado(self)
        campo = str(campo_traducao or "").strip().upper() or None
        if not lyrics_separate_translation:
            campo = None
            texto_traducao = None
        if campo and not eh_campo_traducao(campo):
            campo = None
        if campo and not texto_traducao:
            campo = None
        if campo and texto_traducao and not LyricsEngine._word_sync_ligado(self):
            texto_traducao = remover_sincronizacao_palavra_lrc(str(texto_traducao))
        if campo and not letra_sincronizada_valida(texto_traducao):
            # Campo só da tradução também é sincronizado de verdade
            # (timestamp com verso): tradução plana não entra.
            campo = None
            texto_traducao = None
        if campo is None and lyrics_separate_translation and bilingual and tem_lrc:
            derivada = derivar_de_principal(
                lyrics, idioma=language or "", tipo_traducao=translation_kind or ""
            )
            if derivada is not None:
                campo = derivada.campo_traducao
                texto_traducao = derivada.texto_traducao()
                if not texto_traducao:
                    campo = None
        if lyrics_separate_translation and tem_lrc and campo and texto_traducao:
            # Separadas: a tradução sai da principal e fica só no
            # campo. Alternativa diferente/ambígua não separa (as
            # duas ficam preservadas, sem descartar nenhuma).
            separada = separar_principal_intercalada(
                lyrics,
                idioma=language or "",
                tipo_traducao=translation_kind or "",
                campo_explicito=campo,
                texto_traducao_explicito=texto_traducao,
            )
            if separada is not None:
                lyrics, campo, texto_traducao = separada
        ext = os.path.splitext(file_path)[1].lower()
        try:
            if ext == ".flac":
                audio = FLAC(file_path)
                ttml_valores = [str(valor or "") for valor in (audio.get("LYRICS_TTML") or [])]
                fonte_antiga = str((audio.get("LYRICS_SOURCE") or [""])[0] or "")
                if not fonte_antiga:
                    fonte_antiga = lyrics_comment.source_from_comment(audio.get("COMMENT")) or ""
                campos_flac = {
                    chave.upper(): [str(v) for v in (audio.get(chave) or []) if str(v).strip()]
                    for chave in list(audio.keys())
                    if eh_campo_traducao(chave)
                }
                campo_comentario = campo or next(
                    (chave for chave, valores in campos_flac.items() if valores), None
                )
                if tem_lrc:
                    audio["LYRICS"] = lyrics
                    # Upgrade seguro: principal sincronizada gravada
                    # aposenta o UNSYNCEDLYRICS plano ao lado dela.
                    for chave in list(audio.keys()):
                        if chave.upper() == "UNSYNCEDLYRICS":
                            del audio[chave]
                    # Campo existente fica; --force sem opt-in só
                    # tira a duplicata exata, alternativa preservada.
                    restantes_flac: dict[str, list[str]] = {}
                    for chave, valores in campos_flac.items():
                        restantes = [
                            v
                            for v in valores
                            if not (
                                forcar
                                and not lyrics_separate_translation
                                and campo_eh_traducao_exata_da_principal(lyrics, chave, v, language or "")
                            )
                        ]
                        restantes_flac[chave] = restantes
                        if restantes != valores:
                            if restantes:
                                audio[chave] = restantes
                            elif chave in audio:
                                del audio[chave]
                    campo_comentario = campo or next(
                        (chave for chave, valores in restantes_flac.items() if valores), None
                    )
                    if campo and texto_traducao:
                        restantes = restantes_flac.get(campo, [])
                        audio[campo] = [texto_traducao, *[v for v in restantes if v != texto_traducao]]
                if tem_ttml:
                    audio["LYRICS_TTML"] = texto_ttml
                elif tem_lrc and ttml_valores:
                    # TTML preservado ganha a fonte antiga no XML
                    # antes de a fonte do áudio virar a do LRC novo;
                    # todos os valores ficam, já marcado não regrava.
                    marcados = [self._ttml_com_fonte(valor, fonte_antiga) for valor in ttml_valores]
                    if marcados != ttml_valores:
                        audio["LYRICS_TTML"] = marcados
                # Só TTML sobre LRC existente: fonte/idioma/COMMENT da
                # LRC ficam (não rotular tradução antiga no idioma novo).
                preservar_meta = not tem_lrc and bool(audio.get("LYRICS"))
                if not preservar_meta:
                    if source:
                        audio["LYRICS_SOURCE"] = source
                    if language:
                        audio["LYRICS_LANG"] = language
                    audio["LYRICS_BILINGUAL"] = "1" if bilingual else "0"
                if source and not preservar_meta:
                    # Origem tambem no COMMENT (junto do Trk ID e da capa).
                    audio["COMMENT"] = lyrics_comment.merge_flac(
                        audio.get("COMMENT"),
                        lyrics_comment.build_line(
                            source,
                            bilingual=bilingual,
                            language=language,
                            translation_kind=translation_kind,
                            campo_traducao=campo_comentario,
                            ttml_embutido=tem_ttml,
                            ttml_arquivo=ttml_gravado,
                        ),
                    )
                audio.save()
            elif ext == ".mp3":
                try:
                    audio_id3 = ID3(file_path)
                except ID3NoHeaderError:
                    audio_id3 = ID3()
                desc = source if source else ""
                ttml_valores_mp3: list[str] = []
                fonte_antiga_mp3 = ""
                for frame in audio_id3.getall("TXXX"):
                    if frame.desc == "LYRICS_TTML" and frame.text:
                        ttml_valores_mp3.extend(str(valor) for valor in frame.text)
                    elif frame.desc == "LYRICS_SOURCE" and frame.text:
                        fonte_antiga_mp3 = str(frame.text[0])
                if not fonte_antiga_mp3:
                    principal_antigo = next(
                        (f for f in audio_id3.getall("USLT") if f.desc != "UNSYNCEDLYRICS"), None
                    )
                    fonte_antiga_mp3 = str(principal_antigo.desc or "") if principal_antigo else ""
                if not fonte_antiga_mp3:
                    comm_antigo = next(
                        (f for f in audio_id3.getall("COMM") if any(str(t).strip() for t in (f.text or []))),
                        None,
                    )
                    if comm_antigo is not None:
                        fonte_antiga_mp3 = lyrics_comment.source_from_comment(comm_antigo.text) or ""
                # O frame USLT e' identificado por (descricao, idioma): sem apagar
                # os antigos, uma letra de outra fonte (descricao diferente) ficava
                # ao lado da nova e podia ser lida no lugar dela. Com a
                # principal sincronizada gravada, o UNSYNCEDLYRICS plano
                # ao lado dela também sai (upgrade seguro); sem
                # principal nova, ele fica intacto.
                campos_mp3: dict[str, list[str]] = {}
                for frame in audio_id3.getall("TXXX"):
                    if eh_campo_traducao(frame.desc):
                        campos_mp3.setdefault(str(frame.desc).strip().upper(), []).extend(
                            str(v) for v in frame.text if str(v).strip()
                        )
                campo_comentario = campo or next(
                    (chave for chave, valores in campos_mp3.items() if valores), None
                )
                if tem_lrc:
                    from ultra_core.tags.escrita import _numero_lyrics_main, _principal_uslt

                    principal_antigo_uslt = _principal_uslt(audio_id3)
                    outros_uslt = []
                    for frame in list(audio_id3.getall("USLT")):
                        if frame.desc == "UNSYNCEDLYRICS" or frame is principal_antigo_uslt:
                            del audio_id3[frame.HashKey]
                            continue
                        desc_frame = str(frame.desc or "").strip().upper()
                        base_frame = base_do_uslt(getattr(frame, "lang", ""))
                        campo_frame = (
                            desc_frame
                            if eh_campo_traducao(desc_frame)
                            else (f"LYRICS-{base_frame.upper()}" if base_frame else None)
                        )
                        if campo_frame:
                            campos_mp3.setdefault(campo_frame, []).append(str(frame.text or ""))
                        if (
                            campo_frame
                            and forcar
                            and not lyrics_separate_translation
                            and campo_eh_traducao_exata_da_principal(
                                lyrics, campo_frame, str(frame.text or ""), language or ""
                            )
                        ):
                            del audio_id3[frame.HashKey]
                            continue
                        if campo and campo_frame == campo and str(frame.text or "") == texto_traducao:
                            del audio_id3[frame.HashKey]
                            continue
                        outros_uslt.append(frame)
                    for frame in list(audio_id3.getall("TXXX")):
                        if not eh_campo_traducao(frame.desc):
                            continue
                        chave = str(frame.desc).strip().upper()
                        valores = [str(v) for v in frame.text]
                        if campo and chave == campo:
                            del audio_id3[frame.HashKey]
                            restantes = [v for v in valores if v != texto_traducao]
                            audio_id3.add(TXXX(encoding=3, desc=campo, text=[texto_traducao, *restantes]))
                        elif forcar and not lyrics_separate_translation:
                            restantes = [
                                v
                                for v in valores
                                if not campo_eh_traducao_exata_da_principal(lyrics, chave, v, language or "")
                            ]
                            if restantes != valores:
                                del audio_id3[frame.HashKey]
                                if restantes:
                                    audio_id3.add(TXXX(encoding=3, desc=chave, text=restantes))
                    if (
                        campo
                        and texto_traducao
                        and not any(
                            eh_campo_traducao(f.desc) and str(f.desc).strip().upper() == campo
                            for f in audio_id3.getall("TXXX")
                        )
                    ):
                        audio_id3.add(TXXX(encoding=3, desc=campo, text=texto_traducao))
                    restantes_mp3 = {
                        chave: [
                            v
                            for v in valores
                            if not (
                                forcar
                                and not lyrics_separate_translation
                                and campo_eh_traducao_exata_da_principal(lyrics, chave, v, language or "")
                            )
                        ]
                        for chave, valores in campos_mp3.items()
                    }
                    campo_comentario = campo or next(
                        (chave for chave, valores in restantes_mp3.items() if valores), None
                    )
                    # Idioma do frame = idioma da letra (ISO 639-2); bilíngue/desconhecido = xxx.
                    lang = uslt_lang(language, bilingual)
                    if outros_uslt:
                        numero = max((_numero_lyrics_main(f.desc) or 0 for f in outros_uslt), default=0) + 1
                        chaves_outros = {
                            (str(f.desc or ""), str(getattr(f, "lang", ""))) for f in outros_uslt
                        }
                        while True:
                            base_desc = "LYRICS-MAIN" if numero == 1 else f"LYRICS-MAIN-{numero}"
                            livre = next(
                                (
                                    c
                                    for c in [(base_desc, lang), (base_desc, "xxx")]
                                    if c not in chaves_outros
                                ),
                                None,
                            )
                            if livre is not None:
                                desc, lang = livre
                                break
                            numero += 1
                    audio_id3.add(USLT(encoding=3, lang=lang, desc=desc, text=lyrics))
                    for frame in outros_uslt:
                        del audio_id3[frame.HashKey]
                        audio_id3.add(frame)
                if tem_ttml:
                    audio_id3.delall("TXXX:LYRICS_TTML")
                    audio_id3.add(TXXX(encoding=3, desc="LYRICS_TTML", text=texto_ttml))
                elif tem_lrc and ttml_valores_mp3:
                    marcados_mp3 = [
                        self._ttml_com_fonte(valor, fonte_antiga_mp3) for valor in ttml_valores_mp3
                    ]
                    if marcados_mp3 != ttml_valores_mp3:
                        audio_id3.delall("TXXX:LYRICS_TTML")
                        audio_id3.add(TXXX(encoding=3, desc="LYRICS_TTML", text=marcados_mp3))
                preservar_meta = not tem_lrc and any(
                    f.desc != "UNSYNCEDLYRICS" for f in audio_id3.getall("USLT")
                )
                if not preservar_meta:
                    if language:
                        audio_id3.delall("TXXX:LYRICS_LANG")
                        audio_id3.add(TXXX(encoding=3, desc="LYRICS_LANG", text=language))
                    audio_id3.delall("TXXX:LYRICS_BILINGUAL")
                    audio_id3.add(
                        TXXX(
                            encoding=3,
                            desc="LYRICS_BILINGUAL",
                            text="1" if bilingual else "0",
                        )
                    )
                if source and not preservar_meta:
                    linha_letra = lyrics_comment.build_line(
                        source,
                        bilingual=bilingual,
                        language=language,
                        translation_kind=translation_kind,
                        campo_traducao=campo_comentario,
                        ttml_embutido=tem_ttml,
                        ttml_arquivo=ttml_gravado,
                    )
                    comm = next(
                        (f for f in audio_id3.getall("COMM") if any(str(t).strip() for t in (f.text or []))),
                        None,
                    )
                    if comm is not None:
                        atual = next((str(t) for t in comm.text if str(t).strip()), "")
                        comm.text = [lyrics_comment.merge_mp3(atual, linha_letra)]
                    else:
                        audio_id3.add(COMM(encoding=3, lang="eng", desc="", text=[linha_letra]))
                audio_id3.save(file_path)
            elif ext in (".m4a", ".mp4"):
                audio_mp4 = MP4(file_path)
                if audio_mp4.tags is None:
                    audio_mp4.add_tags()

                def _tags_mp4() -> Any:
                    # Relido a cada uso: gravar/apagar átomo muda o
                    # dict de tags, e o fallback {} de tags vazio não
                    # pode virar fotografia desconectada do arquivo.
                    return audio_mp4.tags or {}

                def _freeform(chave: str, valor: Any) -> None:
                    audio_mp4[f"----:com.apple.iTunes:{chave}"] = [MP4FreeForm(str(valor).encode("utf-8"))]

                def _ler_freeform_valores(chave: str) -> list[str]:
                    from ultra_core.tags.escrita import _texto_freeform_m4a

                    valores = _tags_mp4().get(f"----:com.apple.iTunes:{chave}") or []
                    return [_texto_freeform_m4a(valor) for valor in valores]

                def _ler_freeform(chave: str) -> str:
                    valores = _ler_freeform_valores(chave)
                    return valores[0] if valores else ""

                ttml_objetos_mp4 = list(_tags_mp4().get("----:com.apple.iTunes:LYRICS_TTML") or [])
                fonte_antiga_mp4 = _ler_freeform("LYRICS_SOURCE") or (
                    lyrics_comment.source_from_comment(audio_mp4.get("\xa9cmt")) or ""
                )
                campos_mp4: dict[str, list[str]] = {}
                for atomo, bruto in list(_tags_mp4().items()):
                    if atomo.startswith("----:"):
                        chave_atomo = atomo.rsplit(":", 1)[-1].upper()
                        if eh_campo_traducao(chave_atomo):
                            from ultra_core.tags.escrita import _texto_freeform_m4a

                            valores_atomo = bruto if isinstance(bruto, list) else [bruto]
                            campos_mp4.setdefault(chave_atomo, []).extend(
                                _texto_freeform_m4a(v) for v in valores_atomo
                            )
                campo_comentario = campo or next(
                    (chave for chave, valores in campos_mp4.items() if valores), None
                )
                if tem_lrc:
                    audio_mp4["\xa9lyr"] = [lyrics]
                    for atomo in list(_tags_mp4().keys()):
                        if atomo.startswith("----:") and atomo.rsplit(":", 1)[-1].upper() == "UNSYNCEDLYRICS":
                            del audio_mp4[atomo]
                    restantes_mp4: dict[str, list[str]] = {}
                    for chave, valores in campos_mp4.items():
                        restantes = [
                            v
                            for v in valores
                            if not (
                                forcar
                                and not lyrics_separate_translation
                                and campo_eh_traducao_exata_da_principal(lyrics, chave, v, language or "")
                            )
                        ]
                        restantes_mp4[chave] = restantes
                        if restantes != valores:
                            from ultra_core.tags.escrita import _filtrar_campo_m4a

                            _filtrar_campo_m4a(audio_mp4, chave, restantes)
                    campo_comentario = campo or next(
                        (chave for chave, valores in restantes_mp4.items() if valores), None
                    )
                    if campo and texto_traducao:
                        from ultra_core.tags.escrita import _filtrar_campo_m4a

                        restantes = restantes_mp4.get(campo, [])
                        _filtrar_campo_m4a(
                            audio_mp4,
                            campo,
                            [texto_traducao, *[v for v in restantes if v != texto_traducao]],
                        )
                if tem_ttml:
                    _freeform("LYRICS_TTML", texto_ttml)
                elif tem_lrc and ttml_objetos_mp4:
                    # Marca a fonte antiga em cada valor preservando
                    # codificação e tipo do átomo: UTF-16 continua
                    # UTF-16 (BE sem BOM, BOM respeitado), UTF-8/XML
                    # válido continua como está; ilegível fica intacto.
                    marcados_mp4: list[Any] = []
                    mudou_mp4 = False
                    for objeto in ttml_objetos_mp4:
                        formato = getattr(objeto, "dataformat", AtomDataType.UTF8)
                        bruto = bytes(objeto) if isinstance(objeto, (bytes, bytearray)) else b""
                        if formato == AtomDataType.UTF16:
                            if bruto[:2] == b"\xff\xfe":
                                codificacao, prefixo = "utf-16-le", b"\xff\xfe"
                            elif bruto[:2] == b"\xfe\xff":
                                codificacao, prefixo = "utf-16-be", b"\xfe\xff"
                            else:
                                codificacao, prefixo = "utf-16-be", b""
                        elif formato in (AtomDataType.UTF8, AtomDataType.XML):
                            codificacao, prefixo = "utf-8", b""
                        else:
                            marcados_mp4.append(objeto)
                            continue
                        try:
                            texto_objeto = bruto[len(prefixo) :].decode(codificacao)
                        except (TypeError, ValueError):
                            marcados_mp4.append(objeto)
                            continue
                        marcado = self._ttml_com_fonte(texto_objeto, fonte_antiga_mp4)
                        if marcado == texto_objeto:
                            marcados_mp4.append(objeto)
                        else:
                            mudou_mp4 = True
                            marcados_mp4.append(
                                MP4FreeForm(prefixo + marcado.encode(codificacao), dataformat=formato)
                            )
                    if mudou_mp4:
                        audio_mp4["----:com.apple.iTunes:LYRICS_TTML"] = marcados_mp4
                preservar_meta = not tem_lrc and bool(audio_mp4.get("\xa9lyr"))
                if not preservar_meta:
                    if source:
                        _freeform("LYRICS_SOURCE", source)
                    if language:
                        _freeform("LYRICS_LANG", language)
                    _freeform("LYRICS_BILINGUAL", "1" if bilingual else "0")
                if source and not preservar_meta:
                    # Origem tambem no (c)cmt, trocada no slot 07.1 do
                    # registro unico (nota do usuario segue em 08).
                    audio_mp4["\xa9cmt"] = [
                        lyrics_comment.merge_flac(
                            audio_mp4.get("\xa9cmt"),
                            lyrics_comment.build_line(
                                source,
                                bilingual=bilingual,
                                language=language,
                                translation_kind=translation_kind,
                                campo_traducao=campo_comentario,
                                ttml_embutido=tem_ttml,
                                ttml_arquivo=ttml_gravado,
                            ),
                        )
                    ]
                audio_mp4.save()
            else:
                return False
            return True
        except Exception as e:
            for linha in self.terminal.tagged_lines(
                "error",
                self.terminal.tail(
                    f" {self.terminal.tree_last()} Falha ao gravar a letra no metadata de "
                    f"{os.path.basename(file_path)}",
                    str(e),
                ),
            ):
                tqdm.write(linha)

            logger.debug(f"_inject_metadata falhou em {file_path}: {e}", exc_info=True)
            return False
