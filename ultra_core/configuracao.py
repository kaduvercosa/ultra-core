"""Base unificada de configuração (``config.ini``) dos dois programas.

Auditoria de unificação, seção 5: 112 chaves no qobuz × 28 no tidal, 13
coincidentes e o resto divergindo sem motivo (nome, polaridade, default).
Aqui mora a tabela ÚNICA das chaves comuns -- nome, polaridade e default
um só -- mais a leitura com migração das chaves antigas dos dois
programas e o ``get``/``set``/``completar`` genéricos sobre o INI.

Regras que não se quebram:

- **Formato atual intacto**: mesmo ``config.ini``, seção parametrizada
  (``[qobuz]``/``[tidal]``), edição linha a linha preservando comentários
  e ordem, gravação atômica 0600. Nenhum arquivo existente precisa mudar:
  a chave nova manda quando existe; a antiga continua sendo lida (e
  convertida) quando é a única presente.
- **Polaridade positiva** nas chaves unificadas (``allow_quality_fallback``,
  ``save_lrc``, ``lyrics``...): a migração inverte as antigas negativas
  (``no_fallback``, ``no_lrc_files``). As que já eram iguais nos dois
  (``no_database``) mantêm o nome histórico.
- **Valor inválido é erro claro** (``ErroConfig`` com chave e valor), o
  comportamento do tidal -- não o fallback silencioso do qobuz. Única
  exceção: ``accent_color`` é cosmético e nunca bloqueia comando --
  nome de cor válido (``red``/``vermelho``, ver
  ``ultra_core.ui.cor.CORES_NOMEADAS``) normaliza para ``R;G;B`` e valor
  inválido degrada para o padrão com aviso no log.
- Credenciais não entram na tabela nem são aceitas no ``set`` genérico;
  cada programa injeta as suas chaves específicas (tags/hooks do qobuz,
  vídeo do tidal) como tabela extra, sem o núcleo conhecê-las.
"""

from __future__ import annotations

import configparser
import contextlib
import logging
import os
import re
import uuid
from collections.abc import Container, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from ultra_core.auxiliares.arquivos import atomic_write_text
from ultra_core.biblioteca.nomes import (
    DEFAULT_FOLDER,
    DEFAULT_MULTIPLE_DISC_TRACK,
    DEFAULT_TRACK,
    TEMPLATE_PASTA_PLAYLIST,
)
from ultra_core.plataforma import (
    aplicar_permissao_privada,
    migrar_arquivo_sem_perda,
    pasta_config_nativa,
)
from ultra_core.ui.cor import ACCENT_PADRAO, analisar_rgb, formatar_rgb
from ultra_core.ui.terminal import LAYOUTS_INTERATIVOS

logger = logging.getLogger(__name__)

TIPOS = ("bool", "int", "float", "texto", "escolha")


class ErroConfig(Exception):
    """Configuração inválida ou pedido inválido (chave/valor/seção)."""


# Apelido no nome que o qobuz já usa no config_cmd.
ConfigErro = ErroConfig


@dataclass(frozen=True)
class ChaveConfig:
    """Uma chave da tabela: nome único, tipo, default e migração.

    ``padrao`` é o valor em texto (como vai no INI); ``None`` = o default
    é do programa (ex.: ``directory``, ``quality`` -- pastas e escalas de
    qualidade são do serviço) e a chave nunca é completada sozinha.
    ``antigas`` são ``(nome_antigo, inverter)``: leitura cai nelas quando
    a nova não existe. ``opcoes`` fecha a lista (tipo ``escolha``);
    ``minimo``/``maximo`` limitam números.
    """

    nome: str
    tipo: str = "texto"
    padrao: str | None = ""
    antigas: tuple[tuple[str, bool], ...] = ()
    opcoes: tuple[str, ...] = ()
    minimo: float | None = None
    maximo: float | None = None
    completavel: bool = True
    descricao: str = ""

    @property
    def entra_no_completar(self) -> bool:
        return self.completavel and self.padrao is not None


# Tabela das chaves comuns (auditoria §5). Defaults únicos escolhidos:
# max_workers=3 (tabela do qobuz; o tidal usava 1 e o próprio qobuz tinha
# fallback 1 -- inconsistência interna apontada na auditoria),
# lyrics_translation_lang="pt-BR" quando ausente (explícita, inclusive
# vazia ou outro idioma, é preservada), capas separadas
# embedded/saved="org" (qobuz, mais rico; cover_size do tidal migra
# para as duas).
CHAVES_COMUNS: tuple[ChaveConfig, ...] = (
    # Identidade/visual
    ChaveConfig(
        "accent_color",
        "texto",
        ACCENT_PADRAO,
        descricao="cor de destaque R;G;B ou nome (ex.: red, vermelho)",
    ),
    ChaveConfig(
        "interactive_layout",
        "escolha",
        "auto",
        opcoes=LAYOUTS_INTERATIVOS,
        descricao="layout da lista interativa",
    ),
    ChaveConfig(
        "interactive_sort_date",
        "bool",
        "false",
        descricao="ordenar a lista interativa por data (false = ordem do serviço)",
    ),
    ChaveConfig("progress_bar", "bool", "true", descricao="barra de progresso sequencial"),
    ChaveConfig("progress_json", "bool", "false", descricao="progresso em JSON"),
    # Pasta e qualidade (default do programa/serviço)
    ChaveConfig(
        "directory",
        "texto",
        None,
        antigas=(("default_folder", False),),
        descricao="pasta de downloads",
    ),
    ChaveConfig(
        "quality",
        "int",
        None,
        minimo=0,
        antigas=(("default_quality", False),),
        descricao="qualidade padrão (escala do serviço)",
    ),
    ChaveConfig(
        "allow_quality_fallback",
        "bool",
        "true",
        antigas=(("no_fallback", True),),
        descricao="aceitar qualidade menor quando a pedida não existe",
    ),
    ChaveConfig(
        "default_limit",
        "int",
        "500",
        minimo=1,
        descricao="limite padrão de itens por listagem/busca",
    ),
    # Desempenho e rede
    ChaveConfig(
        "max_workers",
        "int",
        "3",
        minimo=1,
        maximo=16,
        descricao="downloads em paralelo (1 = barra sequencial)",
    ),
    ChaveConfig("delay", "float", "0", minimo=0, descricao="pausa (s) entre faixas"),
    ChaveConfig(
        "retries",
        "int",
        "5",
        minimo=1,
        maximo=10,
        descricao="tentativas por faixa antes de marcar falha",
    ),
    ChaveConfig(
        "requests_per_minute",
        "int",
        "240",
        minimo=1,
        descricao="teto de requisições por minuto ao serviço",
    ),
    # FFmpeg explícito estilo yt-dlp (ultra_core.ffmpeg): pasta ou
    # arquivo, ~/$VAR/%VAR% expandidos na descoberta. Vazio =
    # ULTRA_CORE_FFMPEG_LOCATION > $APPDIR/bin > PATH seguro. O
    # programa repassa o valor como ffmpeg_location às APIs do
    # núcleo (ReplayGain e afins); inválido é motivo claro, sem
    # cair para o PATH em silêncio.
    ChaveConfig(
        "ffmpeg_location",
        "texto",
        "",
        descricao="pasta ou arquivo do FFmpeg (vazio = ambiente/$APPDIR/bin/PATH)",
    ),
    # Nomes de pasta e arquivo (templates únicos da biblioteca)
    ChaveConfig(
        "folder_format",
        "texto",
        DEFAULT_FOLDER,
        descricao="modelo do nome da pasta do álbum ({artist}, {album}, {year}...)",
    ),
    ChaveConfig(
        "track_format",
        "texto",
        DEFAULT_TRACK,
        descricao="modelo do nome do arquivo da faixa ({tracknumber}, {title}...)",
    ),
    ChaveConfig(
        "multiple_disc_track_format",
        "texto",
        DEFAULT_MULTIPLE_DISC_TRACK,
        descricao="modelo do nome da faixa em álbum com vários discos",
    ),
    ChaveConfig(
        "playlist_folder",
        "texto",
        TEMPLATE_PASTA_PLAYLIST,
        descricao="modelo do nome da pasta de playlist",
    ),
    # Capas
    ChaveConfig(
        "embed_art",
        "bool",
        "true",
        antigas=(("no_cover", True),),
        descricao="embutir a capa no arquivo",
    ),
    ChaveConfig("save_cover_file", "bool", "true", descricao="gravar cover.jpg solto"),
    ChaveConfig(
        "embedded_art_size",
        "texto",
        "org",
        antigas=(("cover_size", False),),
        descricao="tamanho da capa embutida (org = original; ou largura em px)",
    ),
    ChaveConfig(
        "saved_art_size",
        "texto",
        "org",
        antigas=(("cover_size", False),),
        descricao="tamanho da capa solta cover.jpg (org = original; ou largura em px)",
    ),
    # Capa Apple HQ + links Apple Music (ultra_core.apple): og_cover liga a
    # busca da capa original na Apple (mesma chave/default históricos do
    # qobuz); desligada, vale só a capa do serviço, sem links Apple novos.
    ChaveConfig(
        "og_cover",
        "bool",
        "true",
        descricao="buscar a capa em alta resolução na Apple (com prova de identidade)",
    ),
    # Arquivos auxiliares (ultra_core.auxiliares): no_credits desliga o
    # "<Álbum> - Tracklist.txt" (mesma chave/default do qobuz; o
    # .report.json/report.html/collection_index.jsonl são sempre gerados).
    ChaveConfig(
        "no_credits",
        "bool",
        "false",
        descricao="não gerar o arquivo Tracklist.txt (créditos e notas do álbum)",
    ),
    # IDs do MusicBrainz (ultra_core.musicbrainz), opt-in nos dois.
    ChaveConfig(
        "musicbrainz",
        "bool",
        "false",
        descricao="gravar IDs do MusicBrainz quando título/versão/álbum/artista conferem",
    ),
    # Letras
    ChaveConfig(
        "lyrics",
        "bool",
        "true",
        antigas=(("fetch_lyrics", False), ("embed_lyrics", False)),
        descricao="buscar e embutir letra sincronizada",
    ),
    # Legada: quem manda no destino é lyrics_location (padrão
    # embutida). save_lrc não entra no completar -- completar com
    # save_lrc=true fazia tidal/deezer gravarem .lrc arquivo mesmo com
    # lyrics_location=embutida. Explícito antigo sem lyrics_location
    # migra o local (ambos/arquivo); com lyrics_location presente, o
    # valor lido deriva dele (ver valor_bruto).
    ChaveConfig(
        "save_lrc",
        "bool",
        "false",
        antigas=(("no_lrc_files", True),),
        completavel=False,
        descricao="legada: deriva de lyrics_location (arquivo/ambos grava .lrc)",
    ),
    # Só sincronizada, em qualquer hipótese: letra plana/TTML sem
    # tempos é descartada e nunca apaga a existente sem substituto
    # sincronizado. `false` antigo no config.ini é lido como `true`,
    # o completar o corrige para `true` e definir `false` grava
    # `true` -- a chave fica por compatibilidade, sem reabrir a plana
    # (nem a nativa do programa).
    ChaveConfig(
        "only_synced_lyrics",
        "bool",
        "true",
        descricao="só letra sincronizada, sempre (false antigo é corrigido p/ true)",
    ),
    ChaveConfig(
        "lyrics_providers",
        "texto",
        "",
        descricao="ordem/subconjunto de provedores de letra (vazio = cascata padrão)",
    ),
    ChaveConfig(
        "lyrics_word_sync",
        "bool",
        "false",
        descricao=(
            "sincronização por palavra/letra em LRC/TTML "
            "(false = padrão, linha por linha; true explícito mantém palavra)"
        ),
    ),
    ChaveConfig(
        "lyrics_translation_lang",
        "texto",
        "pt-BR",
        descricao="idioma alvo da tradução da letra (ausente = pt-BR; explícito preservado)",
    ),
    # Tradução automática é opt-in e vem desligada: ligada, quando nenhuma
    # fonte traz tradução humana, as linhas da letra são enviadas ao Google
    # Tradutor web não oficial (pode limitar/mudar sem aviso; falha mantém
    # só a original). O assistente dos programas pergunta antes, com o
    # aviso explícito; aqui mora só nome/polaridade/default únicos.
    ChaveConfig(
        "lyrics_auto_translation",
        "bool",
        "false",
        descricao=(
            "tradução automática opt-in pelo Google Tradutor web não oficial "
            "(linhas da letra enviadas ao Google) sem tradução humana"
        ),
    ),
    # Formato e local da letra são independentes (aprovado 2026-12-25):
    # padrão lrc + embutida (principal intercalada de sempre, Neutron).
    # ttml embutido vai no campo LYRICS_TTML; arquivo é sidecar
    # .lrc/.ttml. lyrics_word_sync continua independente dos dois.
    ChaveConfig(
        "lyrics_format",
        "escolha",
        "lrc",
        opcoes=("lrc", "ttml", "ambos"),
        descricao="formato da letra: lrc, ttml ou ambos",
    ),
    ChaveConfig(
        "lyrics_location",
        "escolha",
        "embutida",
        opcoes=("embutida", "arquivo", "ambos"),
        descricao="local da letra: embutida, arquivo ou ambos",
    ),
    # Representação da tradução: false (padrão, juntas) grava
    # original+tradução intercalados em LYRICS com timestamps iguais
    # (Neutron), sem campo; true (separadas) grava original só em
    # LYRICS e tradução só em LYRICS-<LANG>, sem duplicar, só quando
    # há LRC embutida na matriz lyrics_format x lyrics_location.
    # Migração de representação existente é só com --force;
    # alternativa diferente é preservada. Juntas é o formato que
    # Neutron/Poweramp/OpenLyrics leem; separadas é opt-in de
    # arquivo -- nenhum player comum lê LYRICS-<LANG>.
    ChaveConfig(
        "lyrics_separate_translation",
        "bool",
        "false",
        descricao=(
            "tradução juntas ou separadas (false = juntas em LYRICS com "
            "timestamps iguais; true = original em LYRICS e tradução em "
            "LYRICS-<LANG>, sem duplicar, só com LRC embutida; aviso: "
            "nenhum player comum lê LYRICS-<LANG>, a tradução pode "
            "não aparecer)"
        ),
    ),
    # Legada: lyrics_ttml=true migra para formato=ambos e local=ambos
    # (superset do sidecar antigo, sem apagar nada); não entra no
    # completar -- quem manda são lyrics_format/lyrics_location.
    ChaveConfig(
        "lyrics_ttml",
        "bool",
        "false",
        completavel=False,
        descricao="legada: migra para lyrics_format/lyrics_location=ambos",
    ),
    # Lixeira do a-Shell/iOS (ultra_core.lixeira): limpeza automática
    # segura de ~/Documents/.Trash só no iOS, 1x/24h (espaço livre
    # baixo ou doctor --fix/cleanup destravam). Retenção apaga o mais
    # velho que o prazo; teto apaga as mais antigas até caber, com
    # graça de 1 hora. 0 no teto = sem teto. Completar só acrescenta
    # a chave faltante, nunca sobrescreve a escolha gravada.
    ChaveConfig(
        "trash_auto_clean",
        "bool",
        "true",
        descricao="limpar a lixeira do a-Shell/iOS automaticamente (só no iOS)",
    ),
    ChaveConfig(
        "trash_retention_days",
        "int",
        "7",
        minimo=0,
        maximo=365,
        descricao="dias na lixeira do iOS antes de apagar (0 = sem espera)",
    ),
    ChaveConfig(
        "trash_max_size_mb",
        "int",
        "1024",
        minimo=0,
        maximo=1048576,
        descricao="teto da lixeira do iOS em MB (0 = sem teto; graça de 1 hora)",
    ),
    # Estado/biblioteca
    ChaveConfig(
        "no_database",
        "bool",
        "false",
        descricao="não usar o banco local de downloads/biblioteca",
    ),
    ChaveConfig(
        "write_sentinel",
        "bool",
        "true",
        descricao="gravar o marcador de download completo na pasta",
    ),
    ChaveConfig(
        "disable_keyring",
        "bool",
        "false",
        descricao="não guardar credenciais no chaveiro do sistema",
    ),
)

# Chaves que nunca são impressas nem aceitas no `set` genérico.
CHAVES_SENSIVEIS: frozenset[str] = frozenset(
    {
        "email",
        "password",
        "user_token",
        "user_auth_token",
        "auth_token",
        "genius_token",
        "app_id",
        "secrets",
        "webhook_url",
        "webhook_secret",
        "ntfy",
        "ntfy_token",
        "subsonic_password",
        "plex_token",
        "jellyfin_api_key",
    }
)

_BOOLEANOS = {
    "true": True,
    "1": True,
    "yes": True,
    "on": True,
    "false": False,
    "0": False,
    "no": False,
    "off": False,
}


def tabela_completa(
    extras: Iterable[ChaveConfig] = (),
) -> dict[str, ChaveConfig]:
    """``{nome: ChaveConfig}`` das comuns + extras do programa.

    Extra com o mesmo nome de uma comum substitui a comum (o programa
    pode fixar outro default, ex.: ``disable_keyring`` no iOS) -- mas o
    nome/polaridade continuam os da tabela.
    """
    tabela = {chave.nome: chave for chave in CHAVES_COMUNS}
    for chave in extras:
        tabela[chave.nome] = chave
    return tabela


def _converter(chave: ChaveConfig, bruto: str) -> Any:
    """Texto do INI -> valor tipado, ou ``ErroConfig`` claro."""
    texto = str(bruto).strip()
    if chave.nome == "accent_color" and texto:
        # Cor é cosmética: nome válido normaliza para o R;G;B canônico
        # (R;G;B bem formado volta idêntico) e inválido degrada para o
        # padrão com aviso -- nunca ErroConfig bloqueando o comando
        # (um accent_color = red já barrou o login de um programa).
        rgb = analisar_rgb(texto)
        if rgb is not None:
            # R;G;B já no formato do INI volta byte a byte (inclusive
            # zeros à esquerda); nome/vírgula/espaço normaliza.
            if re.fullmatch(r"(?:\d+;){2}\d+", texto):
                return texto
            return formatar_rgb(rgb)
        logger.warning(
            "accent_color inválido: %r (use R;G;B, ex.: %s, ou nome de cor, "
            "ex.: red/vermelho); usando o padrão %s",
            bruto,
            ACCENT_PADRAO,
            ACCENT_PADRAO,
        )
        return ACCENT_PADRAO
    if chave.tipo == "bool":
        valor_bool = _BOOLEANOS.get(texto.lower())
        if valor_bool is None:
            raise ErroConfig(f"valor inválido em {chave.nome}={bruto!r}: use true ou false")
        return valor_bool
    if chave.tipo in ("int", "float"):
        try:
            numero: float = int(texto) if chave.tipo == "int" else float(texto)
        except ValueError:
            rotulo = "número inteiro" if chave.tipo == "int" else "número"
            raise ErroConfig(f"valor inválido em {chave.nome}={bruto!r}: esperado {rotulo}") from None
        if chave.minimo is not None and numero < chave.minimo:
            raise ErroConfig(f"{chave.nome}={bruto!r} abaixo do mínimo {chave.minimo:g}")
        if chave.maximo is not None and numero > chave.maximo:
            raise ErroConfig(f"{chave.nome}={bruto!r} acima do máximo {chave.maximo:g}")
        return numero
    if chave.tipo == "escolha":
        if texto.lower() not in chave.opcoes:
            raise ErroConfig(f"valores aceitos para {chave.nome}: {', '.join(chave.opcoes)} (veio {bruto!r})")
        return texto.lower()
    return texto


def _para_texto(chave: ChaveConfig, valor: Any) -> str:
    if isinstance(valor, bool):
        return "true" if valor else "false"
    return str(valor)


def validar_valor(
    chave: ChaveConfig | str,
    valor: Any,
    *,
    extras: Iterable[ChaveConfig] = (),
) -> Any:
    """Valida ``valor`` para a chave e devolve o valor tipado.

    Aceita o nome (procura na tabela) ou a própria ``ChaveConfig``.
    """
    if isinstance(chave, str):
        tabela = tabela_completa(extras)
        encontrada = tabela.get(chave.lower())
        if encontrada is None:
            raise ErroConfig(f"opção desconhecida: '{chave}'")
        chave = encontrada
    if chave.nome == "only_synced_lyrics":
        # Regra absoluta: validar ainda exige booleano legível, mas o
        # valor efetivo é sempre True (false não reabre a plana).
        _converter(chave, _para_texto(chave, valor))
        return True
    if isinstance(valor, bool) and chave.tipo == "bool":
        return valor
    return _converter(chave, _para_texto(chave, valor))


def ler_config(caminho: str) -> configparser.ConfigParser:
    """Lê o INI sem interpolação (templates usam chaves e ``%``)."""
    cfg = configparser.ConfigParser(interpolation=None)
    try:
        cfg.read(caminho, encoding="utf-8")
    except configparser.Error as exc:
        raise ErroConfig(f"config.ini ilegível: {exc}") from exc
    return cfg


def secao_padrao(cfg: configparser.ConfigParser, preferida: str) -> str:
    """``[preferida]`` quando existe, senão ``[DEFAULT]`` (formato antigo)."""
    return preferida if cfg.has_section(preferida) else "DEFAULT"


def valor_bruto(cfg: configparser.ConfigParser, secao: str, chave: ChaveConfig) -> tuple[str, str] | None:
    """``(texto, origem)`` da chave: nova manda; antiga migra; senão None.

    ``origem`` é o nome da chave de onde o valor veio (para diagnóstico).
    Nas antigas com inversão, o booleano já volta invertido em texto.
    """
    if chave.nome == "save_lrc" and cfg.has_option(secao, "lyrics_location"):
        # lyrics_location é a escolha atual e manda no destino: com
        # embutida, save_lrc lido é false mesmo se um completar antigo
        # gravou save_lrc=true no arquivo (o arquivo não é reescrito,
        # só a leitura deriva). arquivo/ambos -> true.
        local = cfg.get(secao, "lyrics_location").strip().lower()
        return ("true" if local in ("arquivo", "ambos") else "false"), "lyrics_location"
    if chave.nome == "save_lrc" and _bool_opcao(cfg, secao, "lyrics_ttml"):
        # lyrics_ttml=true legado migra local para ambos (superset).
        return "true", "lyrics_ttml"
    if cfg.has_option(secao, chave.nome):
        bruto = cfg.get(secao, chave.nome)
        # only_synced_lyrics false antigo é lido como true (valor
        # inválido continua erro nomeado na conversão de quem lê).
        if chave.nome == "only_synced_lyrics" and _BOOLEANOS.get(bruto.strip().lower()) is not None:
            return "true", chave.nome
        return bruto, chave.nome
    if chave.nome in ("lyrics_format", "lyrics_location"):
        migrado = _migrar_formato_local(cfg, secao, chave.nome)
        if migrado is not None:
            return migrado
    if chave.nome == "lyrics" and all(cfg.has_option(secao, antiga) for antiga, _ in chave.antigas):
        # fetch_lyrics + embed_lyrics (qobuz) viram uma chave só: só é
        # "lyrics" se buscava E embutia; buscar só p/ .lrc vira save_lrc.
        valores = [_BOOLEANOS.get(cfg.get(secao, antiga).strip().lower()) for antiga, _ in chave.antigas]
        if any(v is None for v in valores):
            raise ErroConfig("valor inválido em fetch_lyrics/embed_lyrics: use true ou false")
        return ("true" if all(valores) else "false"), "fetch_lyrics+embed_lyrics"
    for antiga, inverter in chave.antigas:
        if cfg.has_option(secao, antiga):
            bruto = cfg.get(secao, antiga)
            if inverter:
                booleano = _BOOLEANOS.get(bruto.strip().lower())
                if booleano is None:
                    raise ErroConfig(f"valor inválido em {antiga}={bruto!r}: use true ou false")
                bruto = "false" if booleano else "true"
            return bruto, antiga
    return None


def _bool_opcao(cfg: configparser.ConfigParser, secao: str, nome: str) -> bool | None:
    if not cfg.has_option(secao, nome):
        return None
    valor = _BOOLEANOS.get(cfg.get(secao, nome).strip().lower())
    if valor is None:
        raise ErroConfig(f"valor inválido em {nome}={cfg.get(secao, nome)!r}: use true ou false")
    return valor


def _migrar_formato_local(cfg: configparser.ConfigParser, secao: str, nome: str) -> tuple[str, str] | None:
    """Migração lyrics_ttml/lyrics/save_lrc -> lyrics_format/location.

    ``lyrics_ttml=true`` (sidecar TTML além da principal) vira
    formato=ambos e local=ambos: superset que preserva sidecar e
    embutida, sem apagar destino nenhum. Sem lyrics_ttml, o local
    deriva de lyrics/save_lrc explícitos quando presentes; senão
    vale o padrão aprovado (lrc + embutida).
    """
    ttml = _bool_opcao(cfg, secao, "lyrics_ttml")
    if nome == "lyrics_format":
        if ttml is None:
            return None
        return ("ambos" if ttml else "lrc"), "lyrics_ttml"
    if ttml:
        return "ambos", "lyrics_ttml"
    embutir = _bool_opcao(cfg, secao, "lyrics")
    if embutir is None:
        fetch = _bool_opcao(cfg, secao, "fetch_lyrics")
        embed = _bool_opcao(cfg, secao, "embed_lyrics")
        if fetch is not None and embed is not None:
            embutir = fetch and embed
        elif embed is not None:
            embutir = embed
    arquivo = _bool_opcao(cfg, secao, "save_lrc")
    if arquivo is None:
        sem_lrc = _bool_opcao(cfg, secao, "no_lrc_files")
        arquivo = None if sem_lrc is None else not sem_lrc
    if embutir is None and arquivo is None:
        return None
    # Defaults antigos: embutir e .lrc ligados; explícito só desliga.
    embutir = True if embutir is None else embutir
    arquivo = True if arquivo is None else arquivo
    if embutir and arquivo:
        return "ambos", "lyrics+save_lrc"
    if arquivo:
        return "arquivo", "lyrics+save_lrc"
    return "embutida", "lyrics+save_lrc"


def ler_valores(
    cfg: configparser.ConfigParser,
    secao: str,
    *,
    extras: Iterable[ChaveConfig] = (),
    padroes_programa: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Todos os valores tipados da tabela, com migração e defaults.

    Chave sem default na tabela (``directory``/``quality``) usa
    ``padroes_programa`` quando dado; sem nenhum dos dois, fica fora do
    dict (quem chama sabe o próprio default). Valor inválido levanta
    ``ErroConfig`` nomeando a chave -- nada de fallback silencioso,
    exceto ``accent_color`` (cosmético: nome normaliza para ``R;G;B`` e
    inválido degrada para o padrão com aviso, sem bloquear o comando).
    """
    padroes = dict(padroes_programa or {})
    valores: dict[str, Any] = {}
    for chave in tabela_completa(extras).values():
        achado = valor_bruto(cfg, secao, chave)
        if achado is not None:
            valores[chave.nome] = _converter(chave, achado[0])
        elif chave.nome in padroes:
            valores[chave.nome] = padroes[chave.nome]
        elif chave.padrao is not None:
            valores[chave.nome] = _converter(chave, chave.padrao)
    return valores


def obter(
    caminho: str,
    secao: str,
    nome: str,
    *,
    extras: Iterable[ChaveConfig] = (),
    sensiveis: Container[str] = CHAVES_SENSIVEIS,
) -> str:
    """``config get``: o valor em texto (migrado, se vier de chave antiga).

    Sensível volta ``<redacted>``; chave conhecida mas ausente devolve o
    default da tabela; desconhecida e ausente é erro.
    """
    nome = nome.lower()
    cfg = ler_config(caminho)
    secao_real = secao_padrao(cfg, secao)
    chave = tabela_completa(extras).get(nome)
    if chave is not None:
        achado = valor_bruto(cfg, secao_real, chave)
        if achado is not None:
            bruto = achado[0]
            return "<redacted>" if nome in sensiveis and bruto else bruto
        if chave.padrao is not None:
            return chave.padrao
        raise ErroConfig(f"a opção '{nome}' não está no config.ini")
    if cfg.has_option(secao_real, nome):
        bruto = cfg.get(secao_real, nome)
        return "<redacted>" if nome in sensiveis and bruto else bruto
    raise ErroConfig(f"opção desconhecida: '{nome}'")


_SECAO = re.compile(r"^\s*\[(?P<nome>[^\]]+)\]\s*$")
_LINHA_CHAVE = re.compile(r"^(?P<recuo>[ \t]*)(?P<chave>[^\s=:#;][^=:]*?)(?P<sep>\s*[=:]\s*)(?P<valor>.*)$")


def definir_no_texto(
    texto: str, secao: str, chave: str, valor: str, *, criar: bool = False
) -> tuple[str, str | None]:
    """Troca (ou cria) ``chave`` na ``secao`` preservando o resto do arquivo.

    Comentários, linhas em branco e ordem ficam; continuação recuada do
    valor antigo some junto. Devolve ``(novo_texto, valor_antigo)``.
    """
    linhas = texto.splitlines()
    alvo = secao.lower()
    dentro = False
    achou_secao = False
    ultima_da_secao: int | None = None
    for i, linha in enumerate(linhas):
        casamento = _SECAO.match(linha)
        if casamento:
            dentro = casamento.group("nome").strip().lower() == alvo
            achou_secao = achou_secao or dentro
            if dentro:
                ultima_da_secao = i
            continue
        if not dentro:
            continue
        if linha.strip():
            ultima_da_secao = i
        casamento_chave = _LINHA_CHAVE.match(linha)
        if casamento_chave and casamento_chave.group("chave").strip().lower() == chave.lower():
            antigo = casamento_chave.group("valor").rstrip()
            # Continuação do INI é recuo MAIOR que o da chave; opção
            # seguinte com o mesmo recuo é preferência, não valor, e
            # não pode sumir junto. Linha em branco/comentário no meio
            # não encerra a continuação (o ConfigParser segue lendo o
            # valor depois deles): só sai junto se houver continuação
            # de verdade depois, senão fica onde estava.
            recuo_chave = len(casamento_chave.group("recuo"))
            # Só as linhas de continuação saem: branco/comentário no
            # meio fica no arquivo (comentário do usuário não é valor).
            remover: set[int] = set()
            fim = i + 1
            while fim < len(linhas):
                seguinte = linhas[fim]
                if not seguinte.strip() or seguinte.lstrip(" \t")[:1] in ("#", ";"):
                    adiante = fim + 1
                    while adiante < len(linhas) and (
                        not linhas[adiante].strip() or linhas[adiante].lstrip(" \t")[:1] in ("#", ";")
                    ):
                        adiante += 1
                    if (
                        adiante < len(linhas)
                        and len(linhas[adiante]) - len(linhas[adiante].lstrip(" \t")) > recuo_chave
                    ):
                        remover.add(adiante)
                        fim = adiante + 1
                        continue
                    break
                if len(seguinte) - len(seguinte.lstrip(" \t")) > recuo_chave:
                    remover.add(fim)
                    fim += 1
                    continue
                break
            nova_linha = (
                f"{casamento_chave.group('recuo')}{casamento_chave.group('chave')}"
                f"{casamento_chave.group('sep')}{valor}"
            )
            linhas = [
                nova_linha if indice == i else linha_atual
                for indice, linha_atual in enumerate(linhas)
                if indice not in remover
            ]
            return _juntar(linhas, texto), antigo
    if not achou_secao:
        raise ErroConfig(f"a seção [{secao}] não existe no config.ini.")
    if not criar:
        raise ErroConfig(f"a opção '{chave}' não existe na seção [{secao}]. Use --nova para criá-la.")
    if ultima_da_secao is None:
        raise ErroConfig(f"não foi possível localizar a seção [{secao}] no config.ini.")
    linhas.insert(ultima_da_secao + 1, f"{chave} = {valor}")
    return _juntar(linhas, texto), None


def _juntar(linhas: list[str], original: str) -> str:
    fim = "\n" if original.endswith("\n") else ""
    return "\n".join(linhas) + fim


def gravar_texto(caminho: str, texto: str) -> None:
    """Gravação atômica privada (0600 POSIX/ACL Windows): pode ter credencial."""
    atomic_write_text(caminho, texto, privada=True)


def caminho_config_nativo(programa: str, **simulacao: Any) -> str:
    """``config.ini`` na pasta nativa do sistema para ``programa``.

    Windows ``%APPDATA%``, macOS ``~/Library/Application Support``,
    Linux XDG, Termux ``~/.config``, iOS ``Documents/.<programa>``.
    ``simulacao`` repassa ``env``/``sistema``/``casa``/``dispositivo``
    de :func:`ultra_core.plataforma.pasta_config_nativa` (teste).
    """
    return os.path.join(pasta_config_nativa(programa, **simulacao), "config.ini")


def migrar_config_legada(origem: str, destino: str) -> bool:
    """Migra o config legado para o nativo sem perda (origem fica)."""
    return migrar_arquivo_sem_perda(origem, destino)


_RE_SENSIVEL_BACKUP = re.compile(
    r"(token|password|senha|secret|cookie|auth|credential|api[_-]?key|"
    r"^\s*(proxy|webhook_url|webhook_secret|ntfy|ntfy_token|app_id|"
    r"secrets|email)\s*$)",
    re.IGNORECASE,
)


def texto_sem_segredos(texto: str, sensiveis: Container[str] = CHAVES_SENSIVEIS) -> str:
    """Texto do INI com valor de chave sensível trocado por ``<redacted>``.

    Contrato dos programas: vale a tabela :data:`CHAVES_SENSIVEIS`,
    qualquer chave cujo nome pareça credencial (``*_token``,
    ``*_secret``...) e os destinos secretos dos hooks (``proxy`` com
    senha na URL, ``webhook_url``, ``ntfy``). Separador ``:`` do INI
    também redige. Continuação multilinha (recuo maior que o da
    chave) vira ``<redacted>`` recuado da chave + 4 -- o backup
    continua um INI legível -- e linha em branco/comentário no meio
    não encerra a continuação, como no ``ConfigParser``. Recuo maior
    é continuação mesmo se a linha parecer opção conhecida: no
    backup, não vazar manda mais que preservar preferência recuada.
    """
    linhas: list[str] = []
    redigindo = False
    recuo_chave = 0
    for linha in texto.splitlines():
        recuo = len(linha) - len(linha.lstrip(" \t"))
        if redigindo and (not linha.strip() or linha.lstrip(" \t")[:1] in ("#", ";")):
            # Branco/comentário não encerra valor multilinha: mantém
            # a redação aberta para a continuação que vem depois.
            linhas.append(linha)
            continue
        if redigindo and recuo > recuo_chave:
            linhas.append(f"{' ' * (recuo_chave + 4)}<redacted>")
            continue
        redigindo = False
        casamento = _LINHA_CHAVE.match(linha)
        if casamento:
            chave = casamento.group("chave").strip().lower()
            if chave in sensiveis or _RE_SENSIVEL_BACKUP.search(chave):
                redigindo = True
                recuo_chave = len(casamento.group("recuo"))
                if casamento.group("valor").strip():
                    linha = (
                        f"{casamento.group('recuo')}{casamento.group('chave')}"
                        f"{casamento.group('sep')}<redacted>"
                    )
                linhas.append(linha)
                continue
        linhas.append(linha)
    return "\n".join(linhas) + ("\n" if texto.endswith("\n") else "")


def _gravar_backup_exclusivo(candidato: str, conteudo: str) -> None:
    """Grava ``conteudo`` em ``candidato`` sem sobrescrever nem deixar parcial.

    Temporário privado na mesma pasta, flush+fsync e publicação com
    ``os.link`` (falha se o destino já existe): o nome final só
    aparece com o conteúdo completo. Sistema de arquivos sem link
    (ex.: FAT) cai para criação exclusiva direta, apagando o parcial
    se a gravação falhar -- repetir o comando nunca encontra um
    backup incompleto ocupando o nome.
    """
    pasta = os.path.dirname(os.path.abspath(candidato))
    os.makedirs(pasta, exist_ok=True)
    temporario = os.path.join(pasta, f".backup-{os.getpid()}-{uuid.uuid4().hex}.tmp")
    try:
        fd = os.open(temporario, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as arquivo:
                arquivo.write(conteudo)
                arquivo.flush()
                os.fsync(arquivo.fileno())
        except BaseException:
            # fdopen pode ter falhado antes de assumir o descritor.
            with contextlib.suppress(OSError):
                os.close(fd)
            raise
        try:
            os.link(temporario, candidato)
        except OSError as erro_link:
            if isinstance(erro_link, FileExistsError):
                raise
            # Sem hard link neste sistema de arquivos: exclusivo direto.
            fd = os.open(candidato, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as arquivo:
                    arquivo.write(conteudo)
                    arquivo.flush()
                    os.fsync(arquivo.fileno())
            except BaseException:
                with contextlib.suppress(OSError):
                    os.close(fd)
                with contextlib.suppress(OSError):
                    os.unlink(candidato)
                raise
    finally:
        with contextlib.suppress(OSError):
            os.unlink(temporario)
    aplicar_permissao_privada(candidato)


def backup_sem_segredos(caminho: str, destino: str | None = None) -> str:
    """Backup do config sem segredos, privado; devolve o destino.

    Sem ``destino``, grava ao lado como ``config.ini.backup.ini``
    (o contrato dos programas); ocupado, ganha sufixo `` (2)``,
    `` (3)``... sem sobrescrever anterior. Destino explícito que já
    existe -- inclusive o próprio config ativo -- é
    ``FileExistsError``: backup nunca sobrescreve, nem em corrida
    (publicação exclusiva) nem deixa parcial em falha de gravação.
    """
    with open(caminho, encoding="utf-8") as arquivo:
        texto = arquivo.read()
    conteudo = texto_sem_segredos(texto)
    if destino is not None:
        if os.path.exists(destino):
            raise FileExistsError(f"o destino do backup já existe: {destino}")
        candidatos = [destino]
    else:
        alvo = f"{caminho}.backup.ini"
        raiz, ext = os.path.splitext(alvo)
        candidatos = [alvo] + [f"{raiz} ({numero}){ext}" for numero in range(2, 1000)]
    for candidato in candidatos:
        try:
            _gravar_backup_exclusivo(candidato, conteudo)
        except FileExistsError:
            if destino is not None:
                raise
            continue
        return candidato
    raise FileExistsError(f"sem nome livre para o backup de {caminho}")


def definir(
    caminho: str,
    secao: str,
    nome: str,
    valor: Any,
    *,
    criar: bool = False,
    extras: Iterable[ChaveConfig] = (),
    sensiveis: Container[str] = CHAVES_SENSIVEIS,
) -> str | None:
    """``config set``: valida pela tabela e grava preservando comentários.

    Chave da tabela é criada sozinha quando falta (arquivo antigo); chave
    fora da tabela só com ``criar=True``. Sensível é recusada. Devolve o
    valor antigo (``None`` se a chave não existia).
    """
    nome = nome.lower()
    if nome in sensiveis:
        raise ErroConfig(f"'{nome}' é credencial e não é editável por aqui")
    chave = tabela_completa(extras).get(nome)
    if chave is not None:
        tipado = validar_valor(chave, valor)
        texto_valor = _para_texto(chave, tipado)
        criar = True
    elif not criar:
        raise ErroConfig(f"opção desconhecida: '{nome}' (use --nova para criá-la)")
    else:
        texto_valor = str(valor)
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            texto = arquivo.read()
    except FileNotFoundError:
        raise ErroConfig(f"o config.ini não existe em {caminho}") from None
    cfg = ler_config(caminho)
    secao_real = secao_padrao(cfg, secao)
    novo_texto, antigo = definir_no_texto(texto, secao_real, nome, texto_valor, criar=criar)
    gravar_texto(caminho, novo_texto)
    return antigo


def faltando(
    cfg: configparser.ConfigParser,
    secao: str,
    *,
    extras: Iterable[ChaveConfig] = (),
) -> dict[str, str]:
    """Chaves completáveis ausentes (nem nova nem antiga presente)."""
    resultado: dict[str, str] = {}
    for chave in tabela_completa(extras).values():
        if not chave.entra_no_completar:
            continue
        if valor_bruto(cfg, secao, chave) is None:
            assert chave.padrao is not None
            resultado[chave.nome] = chave.padrao
    return resultado


def completar(
    caminho: str,
    secao: str,
    *,
    extras: Iterable[ChaveConfig] = (),
) -> list[str]:
    """``config completar``: acrescenta as que faltam, sem tocar nas existentes.

    Nunca muda comportamento: o valor acrescentado é o default que a
    leitura já usaria, e chave antiga presente conta como presente (não
    cria a nova por cima dela). Única correção: ``only_synced_lyrics``
    ``false`` antigo vira ``true`` no arquivo (só sincronizada, sempre;
    a leitura já o tratava como ``true``). Devolve as chaves
    acrescentadas/corrigidas.
    """
    extras = list(extras)  # iterador não pode esgotar entre leituras
    cfg = ler_config(caminho)
    secao_real = secao_padrao(cfg, secao)
    ausentes = faltando(cfg, secao_real, extras=extras)
    corrigir_only_synced = bool(
        cfg.has_option(secao_real, "only_synced_lyrics")
        and _BOOLEANOS.get(cfg.get(secao_real, "only_synced_lyrics").strip().lower()) is False
    )
    if not ausentes and not corrigir_only_synced:
        return []
    with open(caminho, encoding="utf-8") as arquivo:
        texto = arquivo.read()
    tabela = tabela_completa(extras)
    acrescentadas: list[str] = []
    if corrigir_only_synced:
        # criar=True: false herdado de [DEFAULT] ganha substituição
        # explícita na seção ativa em vez de falhar a edição.
        texto, _antigo = definir_no_texto(texto, secao_real, "only_synced_lyrics", "true", criar=True)
        acrescentadas.append("only_synced_lyrics")
    for nome, valor in ausentes.items():
        # Cada chave acrescentada leva a explicação da tabela como
        # comentário no próprio config.ini: é onde o usuário lê o
        # que a opção faz, sem caçar em outro lugar.
        descricao = tabela[nome].descricao.strip()
        if descricao:
            texto, _antigo = definir_no_texto(texto, secao_real, nome, valor, criar=True)
            linhas = texto.splitlines()
            dentro = False
            for indice, linha in enumerate(linhas):
                secao_linha = _SECAO.match(linha)
                if secao_linha:
                    dentro = secao_linha.group("nome").strip().lower() == secao_real.lower()
                    continue
                if dentro and linha.strip().lower().startswith(f"{nome} ="):
                    comentario = [f"# {nome}: {descricao.splitlines()[0]}"] + [
                        f"# {linha}" for linha in descricao.splitlines()[1:]
                    ]
                    linhas[indice:indice] = comentario
                    break
            texto = "\n".join(linhas) + ("\n" if texto.endswith("\n") else "")
        else:
            texto, _antigo = definir_no_texto(texto, secao_real, nome, valor, criar=True)
        acrescentadas.append(nome)
    gravar_texto(caminho, texto)
    return acrescentadas


def dados_visiveis(
    cfg: configparser.ConfigParser,
    sensiveis: Container[str] = CHAVES_SENSIVEIS,
) -> dict[str, dict[str, str]]:
    """``{seção: {chave: valor}}`` com credenciais como ``<redacted>``."""
    saida: dict[str, dict[str, str]] = {}
    for secao in cfg.sections() or ["DEFAULT"]:
        itens = dict(cfg[secao]) if secao != "DEFAULT" else dict(cfg.defaults())
        saida[secao] = {
            chave: ("<redacted>" if chave.lower() in sensiveis and valor else valor)
            for chave, valor in itens.items()
        }
    return saida
