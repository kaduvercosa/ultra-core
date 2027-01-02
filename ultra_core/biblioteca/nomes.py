"""Nomes de pasta/arquivo únicos: templates, sanitização e release type.

É a regra da auditoria de unificação (seções 1.1/1.2): mesma organização
em disco nos dois programas; só muda o que a fonte impõe. A referência é
o qobuz-dl-ultra (templates, fullwidth, truncamento no meio, marcador de
explícito, título sem versão, ``Playlist/`` singular sem índice,
heurística de release type), somada ao que o tidal-dl-ultra fazia melhor
(nomes reservados do Windows, validação de placeholders, remoção de
caracteres de controle). O sufixo de qualidade é um só e nunca sai
``[ATMOS ]`` com espaço sobrando.
"""

from __future__ import annotations

import contextlib
import functools
import os
import re
import string
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from ultra_core.explicito import (
    MARCADOR_EXPLICITO,
    eh_explicito,
    nome_com_marcador_explicito,
    tem_marcador_explicito,
    titulo_sem_marcador_explicito,
)
from ultra_core.plataforma import ajustar_caminho_total, truncar_componente_bytes
from ultra_core.qualidade import (
    AgregadoQualidade,
    QualidadeReal,
    agregar_qualidades,
    agregar_qualidades_de_arquivos,
    qualidade_de_registro,
    valores_template_agregado,
    valores_template_faixa,
)

# ---------------------------------------------------------------------------
# Templates padrão (referência: qobuz-dl-ultra)
# ---------------------------------------------------------------------------

TEMPLATE_PASTA_ALBUM = "{release_type}/{album_artist} - {album_title} ({year}) [{quality_tag}]"
# Faixa pelo título BASE (sem "(versão)"): a versão continua nas tags.
TEMPLATE_FAIXA = "{track_number}. {track_title_base} {explicit}"
# Multi-disco: quem diz o disco é a subpasta "CD 01"; o nome é o normal
# (não duplica o disco como o tidal fazia: "CD 01/1.01 - Faixa").
TEMPLATE_FAIXA_MULTIDISCO = TEMPLATE_FAIXA
# Playlist: pasta singular fixa e faixa "artista - título", sem índice.
TEMPLATE_PASTA_PLAYLIST = "Playlist/{playlist_title}"
TEMPLATE_FAIXA_PLAYLIST = "{artist} - {track_title}"

# Aliases com os nomes que os programas já usam nos seus constants.py.
DEFAULT_FOLDER = TEMPLATE_PASTA_ALBUM
DEFAULT_TRACK = TEMPLATE_FAIXA
DEFAULT_MULTIPLE_DISC_TRACK = TEMPLATE_FAIXA_MULTIDISCO
PLAYLIST_FOLDER = "Playlist"

# Marcadores de estado no nome da pasta (o scan entende os dois).
MARK_IN_PROGRESS = "[IN PROGRESS] "
MARK_INCOMPLETE = "[INCOMPLETE] "

_MARCADOR_ESTADO_RE = re.compile(r"^\s*\[(IN PROGRESS|INCOMPLETE)\]\s*", re.IGNORECASE)

# "CD 01", "CD-01", "Disc 2", "Disco 3", "Disk 1", "DVD 1": regra
# única de subpasta de disco (scan da biblioteca e renomeio seguro
# reconhecem o mesmo conjunto; divergir recusava álbum válido).
_PASTA_DISCO_RE = re.compile(r"^(?:cd|dis[ck]o?|dvd)[\s._-]*\d+\b", re.IGNORECASE)


def eh_pasta_disco(nome: str, *, estrito: bool = False) -> bool:
    """Subpasta de multi-disco pelo nome (``CD 01``, ``DVD 1``...).

    ``estrito`` exige o nome inteiro só o rótulo de disco: o scan
    agrupa por prefixo (``DVD 1 - Ao vivo`` entra no álbum), mas o
    renomeio seguro não pode tratar coleção independente com esse
    nome como disco e deslocá-la junto (Devin qobuz #178).
    """
    if estrito:
        return bool(re.fullmatch(r"(?i)(?:cd|dis[ck]o?|dvd)[\s._-]*\d+", str(nome or "")))
    return bool(_PASTA_DISCO_RE.match(str(nome or "")))


def estado_marcador_pasta(nome: str) -> str:
    """``"in_progress"`` | ``"incomplete"`` | ``"ok"`` pelo nome da pasta.

    Contrato de retomada: baixar de novo o mesmo álbum reconhece a
    pasta ``[INCOMPLETE]``/``[IN PROGRESS]`` (com ou sem espaço após
    o marcador, qualquer caixa) como o MESMO álbum incompleto --
    nunca como pasta nova para duplicar o áudio já entregue.
    """
    achado = _MARCADOR_ESTADO_RE.match(str(nome or ""))
    if not achado:
        return "ok"
    return "in_progress" if achado.group(1).upper() == "IN PROGRESS" else "incomplete"


def nome_sem_marcador_estado(nome: str) -> str:
    """Nome final da pasta, sem ``[INCOMPLETE]``/``[IN PROGRESS]``."""
    return _MARCADOR_ESTADO_RE.sub("", str(nome or ""), count=1)


def variantes_pasta_estado(base: str, nome: str) -> list[str]:
    """Caminhos candidatos do mesmo álbum: final, incompleta, em curso.

    Quem chama confere identidade (sentinela/tag) antes de adotar;
    a ordem é a de preferência quando mais de uma variante existe.
    """
    limpo = nome_sem_marcador_estado(nome)
    variantes = [
        os.path.join(base, limpo),
        os.path.join(base, f"{MARK_INCOMPLETE}{limpo}"),
        os.path.join(base, f"{MARK_IN_PROGRESS}{limpo}"),
    ]
    return list(dict.fromkeys(variantes))


def pasta_existente_estado(base: str, nome: str) -> str | None:
    """Variante que já existe em disco, preferindo a retomada.

    Reconhece as variantes que :func:`estado_marcador_pasta` aceita
    (caixa/espaço do marcador), não só o nome canônico: pasta
    ``[incomplete]Álbum`` em disco é o mesmo álbum incompleto.
    Existindo a incompleta/em curso E a limpa ao mesmo tempo, a
    incompleta é a retomada (a limpa não é mesclada nem adotada no
    lugar dela, senão o áudio já entregue fica órfão e o download
    duplica/pula por cima). Quem chama confere identidade
    (sentinela/tag) antes de adotar, como nas variantes.
    """
    limpo = nome_sem_marcador_estado(nome).strip()
    if not limpo:
        return None
    try:
        entradas = os.listdir(base)
    except OSError:
        entradas = []
    candidatas = [
        os.path.join(base, entrada)
        for entrada in entradas
        if nome_sem_marcador_estado(entrada).strip() == limpo and os.path.isdir(os.path.join(base, entrada))
    ]
    if not candidatas:
        # Base ilegível p/ listdir mas caminho canônico acessível.
        for variante in variantes_pasta_estado(base, nome):
            if os.path.isdir(variante):
                candidatas.append(variante)
    if not candidatas:
        return None
    ordem_estado = {"incomplete": 0, "in_progress": 1, "ok": 2}
    canonicas = {f"{MARK_INCOMPLETE}{limpo}", f"{MARK_IN_PROGRESS}{limpo}", limpo}
    candidatas.sort(
        key=lambda caminho: (
            ordem_estado[estado_marcador_pasta(os.path.basename(caminho))],
            0 if os.path.basename(caminho) in canonicas else 1,
            os.path.basename(caminho),
        )
    )
    return candidatas[0]


def _renomear_pasta_para(pasta: str, nome_destino: str) -> str:
    """Renomeia p/ ``nome_destino`` sem duplicar nem perder conteúdo.

    Destino já existente vazio é removido; destino com conteúdo NÃO
    é mesclado nem sobrescrito -- mantém a origem e devolve ela
    (quem chama avisa), para retry/force nunca gerar cópia nem
    apagar a pasta que já estava lá.
    """
    if not pasta or not nome_destino:
        return pasta
    destino = os.path.join(os.path.dirname(pasta), nome_destino)
    if os.path.abspath(destino) == os.path.abspath(pasta) or not os.path.isdir(pasta):
        return pasta
    if os.path.exists(destino):
        try:
            if os.path.isdir(destino) and not os.listdir(destino):
                os.rmdir(destino)
            else:
                return pasta
        except OSError:
            return pasta
    try:
        os.rename(pasta, destino)
    except OSError:
        return pasta
    return destino


def _renomear_pasta_aninhada(
    origem: str,
    destino: str,
    *,
    ancestral: bool,
    avisar: Callable[[str], None] | None,
) -> str:
    """Troca origem/destino aninhados via temporária irmã (ver abaixo)."""
    _origem_abs = os.path.abspath(origem)
    _destino_abs = os.path.abspath(destino)
    if ancestral:
        # Cadeia destino -> ... -> pai da origem: cada nível só pode
        # conter o próximo, senão há conteúdo alheio no destino.
        _rel = os.path.relpath(_origem_abs, _destino_abs).split(os.sep)
        _nivel = _destino_abs
        for _parte in _rel:
            try:
                if os.listdir(_nivel) != [_parte]:
                    if avisar is not None:
                        avisar(
                            "Pasta de destino já existe e não foi sobrescrita: "
                            f"{os.path.basename(destino)} (mantida "
                            f"{os.path.basename(origem)})"
                        )
                    return origem
            except OSError:
                return origem
            _nivel = os.path.join(_nivel, _parte)
        _base_temp = os.path.dirname(_destino_abs)
    else:
        if os.path.exists(destino) and (not os.path.isdir(destino) or os.listdir(destino)):
            if avisar is not None:
                avisar(
                    "Pasta de destino já existe e não foi sobrescrita: "
                    f"{os.path.basename(destino)} (mantida "
                    f"{os.path.basename(origem)})"
                )
            return origem
        # Subpasta da origem que não é de disco (CD 01) nem o próprio
        # destino vazio é conteúdo de outra edição/coleção morando
        # na pasta: a troca inteira o deslocaria p/ dentro do álbum.
        # Recusa sem tocar; quem chama move só o que é dele.
        _rel_destino = os.path.relpath(_destino_abs, _origem_abs).split(os.sep)
        try:
            _subpastas = [
                nome
                for nome in os.listdir(_origem_abs)
                if os.path.isdir(os.path.join(_origem_abs, nome))
                and nome != _rel_destino[0]
                and not eh_pasta_disco(nome, estrito=True)
            ]
        except OSError:
            return origem
        if _subpastas:
            if avisar is not None:
                avisar(
                    "Pasta de destino já existe e não foi sobrescrita: "
                    f"{os.path.basename(destino)} (mantida "
                    f"{os.path.basename(origem)})"
                )
            return origem
        _base_temp = os.path.dirname(_origem_abs)
    if not _base_temp or _base_temp == os.sep:
        return origem
    # Nome temporário curto e independente do álbum (nome de 250
    # bytes + sufixo estouraria o limite do volume), reservado de
    # forma exclusiva com mkdir antes da troca.
    _temp = ""
    for _n in range(1, 100):
        _candidato = os.path.join(_base_temp, f".renomeando-{os.getpid()}-{_n}")
        try:
            os.mkdir(_candidato)
        except FileExistsError:
            continue
        except OSError:
            return origem
        _temp = _candidato
        break
    if not _temp:
        return origem
    _movido = False
    try:
        os.rmdir(_temp)
        os.rename(_origem_abs, _temp)
        _movido = True
        if ancestral:
            _nivel = os.path.dirname(_origem_abs)
            while True:
                os.rmdir(_nivel)
                if _nivel == _destino_abs:
                    break
                _nivel = os.path.dirname(_nivel)
        else:
            os.makedirs(os.path.dirname(_destino_abs), exist_ok=True)
        os.rename(_temp, _destino_abs)
    except OSError as e:
        # Recuperação: conteúdo nunca fica na temporária sem aviso.
        # No descendente a origem foi recriada vazia como pai do
        # destino: remove a cadeia vazia recriada (só rmdir, de
        # baixo p/ cima) antes de restaurar; se algo não sair com
        # segurança, devolve a temporária nomeada.
        if _movido and os.path.isdir(_temp):
            try:
                if not ancestral:
                    # Nível que o makedirs falho nem criou não pode
                    # travar a restauração: rmdir só no que existe,
                    # subindo até a origem mesmo com buraco no meio.
                    _nivel = os.path.dirname(_destino_abs)
                    while True:
                        with contextlib.suppress(OSError):
                            os.rmdir(_nivel)
                        if _nivel == _origem_abs:
                            break
                        _nivel = os.path.dirname(_nivel)
                if not os.path.exists(_origem_abs):
                    os.makedirs(os.path.dirname(_origem_abs), exist_ok=True)
                    os.rename(_temp, _origem_abs)
                else:
                    raise OSError("origem recriada com conteúdo")
            except OSError:
                if os.path.isdir(_temp):
                    if avisar is not None:
                        avisar(
                            f"Não foi possível corrigir o nome da pasta; conteúdo preservado em {_temp} ({e})"
                        )
                    return _temp
        if not _movido:
            with contextlib.suppress(OSError):
                os.rmdir(_temp)
        if avisar is not None:
            avisar(f"Não foi possível corrigir o nome da pasta ({e})")
        return origem
    return destino


def renomear_pasta_seguro(
    origem: str,
    destino: str,
    *,
    raiz: str | None = None,
    avisar: Callable[[str], None] | None = None,
) -> str:
    """Renomeia a pasta sem sobrescrever destino; devolve o caminho final.

    Contrato único dos irmãos (nasceu no qobuz #176; tidal recusava
    aninhado e renomeava a raiz inteira, deezer varria conteúdo
    alheio p/ dentro do destino). Destino igual à origem: nada a
    fazer. Destino existente vazio: remove e renomeia. Destino
    existente com conteúdo: NÃO mescla nem apaga -- mantém a origem
    e avisa via ``avisar`` (quem chama decide a tela; sem callback,
    silêncio e o retorno diz o que ficou).

    Destino ancestral da origem (ex.: ``{album_title}/{format}``
    provisório ``Álbum/FLAC``, final misto ``Álbum``) ou descendente
    dela (``{album_title}/{bit_depth:02}`` provisório ``Álbum``,
    final ``Álbum/24``): troca via pasta temporária irmã curta, só
    quando a cadeia entre os dois contém apenas a própria origem --
    conteúdo alheio no caminho recusa sem tocar em nada. Falha no
    meio tenta restaurar a origem no lugar; se não der, devolve a
    temporária nomeada (conteúdo nunca some sem aviso).

    ``raiz`` é a raiz da biblioteca: origem ou destino igual a ela
    nunca renomeia (template sem componente põe o álbum na raiz;
    renomear a raiz moveria os outros álbuns junto).
    """
    if not origem or not destino or os.path.abspath(origem) == os.path.abspath(destino):
        return origem
    if not os.path.isdir(origem):
        return origem
    _origem_abs = os.path.abspath(origem)
    _destino_abs = os.path.abspath(destino)
    # Identidade, não texto: raiz configurada por caminho com pai
    # symlink e origem pelo caminho real são a mesma pasta -- comparar
    # só abspath deixava renomear a biblioteca inteira (Devin #138).
    _origem_real = os.path.realpath(origem)
    _destino_real = os.path.realpath(destino)
    if raiz and os.path.realpath(str(raiz)) in (_origem_real, _destino_real):
        if avisar is not None:
            avisar(
                "Pasta é a raiz da biblioteca e não foi renomeada: "
                f"{os.path.basename(origem) or origem} (mantida)"
            )
        return origem
    _ancestral = _origem_real.startswith(_destino_real + os.sep)
    _descendente = _destino_real.startswith(_origem_real + os.sep)
    if (_ancestral or _descendente) and (os.path.islink(origem) or os.path.islink(destino)):
        # Troca aninhada no alvo real quebraria o link do último
        # componente (origem/destino symlink p/ dentro do outro):
        # recusa sem tocar; renomear o link em si é o caminho irmão.
        if avisar is not None:
            avisar(
                "Pasta de destino já existe e não foi sobrescrita: "
                f"{os.path.basename(destino)} (mantida "
                f"{os.path.basename(origem)})"
            )
        return origem
    if _ancestral or _descendente:
        _final = _renomear_pasta_aninhada(_origem_real, _destino_real, ancestral=_ancestral, avisar=avisar)
        if _final == _destino_real:
            return destino
        if _final == _origem_real:
            return origem
        return _final
    if os.path.exists(destino):
        try:
            if os.path.isdir(destino) and not os.listdir(destino):
                os.rmdir(destino)
            else:
                if avisar is not None:
                    avisar(
                        "Pasta de destino já existe e não foi sobrescrita: "
                        f"{os.path.basename(destino)} (mantida "
                        f"{os.path.basename(origem)})"
                    )
                return origem
        except OSError:
            return origem
    try:
        os.makedirs(os.path.dirname(destino) or ".", exist_ok=True)
        os.rename(origem, destino)
        # Destino irmão de um ancestral da origem (ex.: final
        # [INCOMPLETE] ao lado de Álbum/, trabalho em Álbum/24):
        # a cadeia que só continha a origem não fica vazia p/ trás.
        _pai_destino = os.path.dirname(_destino_abs)
        _nivel = os.path.dirname(_origem_abs)
        while _nivel != _pai_destino and _nivel.startswith(_pai_destino + os.sep):
            try:
                os.rmdir(_nivel)
            except OSError:
                break
            _nivel = os.path.dirname(_nivel)
        return destino
    except OSError as e:
        if avisar is not None:
            avisar(f"Não foi possível corrigir o nome da pasta ({e})")
        return origem


def renomear_pasta_sem_marcador(pasta: str) -> str:
    """Remove o marcador renomeando -- primitiva, sem auditar nada.

    ``[INCOMPLETE] X`` vira ``X`` uma vez só. Quem decide se pode
    é a auditoria de completude: o caminho dos programas é
    :func:`finalizar_pasta_album`, que só chama isto com
    letras/tags/capa/booklet provados. Chamar direto sem auditar
    foi o erro de tirar o ``INCOMPLETE`` de álbum incompleto.
    """
    if not pasta or estado_marcador_pasta(os.path.basename(pasta)) == "ok":
        return pasta
    return _renomear_pasta_para(pasta, nome_sem_marcador_estado(os.path.basename(pasta)))


@dataclass(frozen=True)
class CompletudeAlbum:
    """Auditoria de completude do álbum, parte por parte provada.

    Cada campo é ``True`` só quando a parte foi CONFERIDA e está
    completa: ``letras`` (sincronizada entregue ou ausência provada
    na cascata), ``tags`` (tags/COMMENT gravados e relidos),
    ``capa`` (salva e embutida, ou ausência provada) e ``booklet``
    (Digital Booklet/Tracklist gravado, ou inexistência provada no
    catálogo). ``False``/``None`` = faltando ou não conferido --
    nos dois casos o álbum NÃO está provado completo e o marcador
    fica. Áudio presente sozinho nunca prova completude.
    """

    letras: bool | None = None
    tags: bool | None = None
    capa: bool | None = None
    booklet: bool | None = None

    @property
    def completo(self) -> bool:
        return all(parte is True for parte in (self.letras, self.tags, self.capa, self.booklet))

    @property
    def faltando(self) -> tuple[str, ...]:
        """Partes não provadas, na ordem letras/tags/capa/booklet."""
        return tuple(
            nome
            for nome, parte in (
                ("letras", self.letras),
                ("tags", self.tags),
                ("capa", self.capa),
                ("booklet", self.booklet),
            )
            if parte is not True
        )


def _completude_de(completude: CompletudeAlbum | Mapping[str, Any] | None) -> CompletudeAlbum:
    if isinstance(completude, CompletudeAlbum):
        return completude
    if isinstance(completude, Mapping):
        return CompletudeAlbum(
            letras=completude.get("letras") is True or None,
            tags=completude.get("tags") is True or None,
            capa=completude.get("capa") is True or None,
            booklet=completude.get("booklet") is True or None,
        )
    return CompletudeAlbum()


def marcar_pasta_incompleta(pasta: str) -> str:
    """Mantém/restaura o ``[INCOMPLETE]`` da pasta, sem duplicar.

    Pasta limpa volta a ``[INCOMPLETE] X`` (marcador tirado antes
    da hora é restaurado), ``[IN PROGRESS]`` de rodada que terminou
    incompleta vira ``[INCOMPLETE]`` e incompleta fica como está.
    Destino com conteúdo não é mesclado/apagado: mantém a origem.
    """
    if not pasta or not os.path.isdir(pasta):
        return pasta
    nome = os.path.basename(pasta)
    if estado_marcador_pasta(nome) == "incomplete":
        return pasta
    return _renomear_pasta_para(pasta, f"{MARK_INCOMPLETE}{nome_sem_marcador_estado(nome)}")


def finalizar_pasta_album(
    pasta: str,
    completude: CompletudeAlbum | Mapping[str, Any] | None,
) -> tuple[str, bool]:
    """``(pasta_final, completo)``: marcador só sai com auditoria completa.

    Contrato único dos irmãos no fim do download/retomada/retry:
    letras, tags, capa E booklet provados (:class:`CompletudeAlbum`)
    removem o marcador uma vez só; qualquer parte faltando ou não
    conferida mantém/restaura o ``[INCOMPLETE]`` e devolve
    ``completo=False`` p/ o resumo sair parcial honesto e o retry
    completar depois -- nunca sucesso limpo de álbum incompleto.
    Colisão com destino com conteúdo mantém a origem marcada e
    ``completo=False`` mesmo com auditoria completa (não provou a
    promoção), sem mesclar nem apagar nada.
    """
    auditoria = _completude_de(completude)
    if not auditoria.completo:
        return marcar_pasta_incompleta(pasta), False
    final = renomear_pasta_sem_marcador(pasta)
    promovido = estado_marcador_pasta(os.path.basename(final)) == "ok" and os.path.isdir(final)
    if not promovido:
        return marcar_pasta_incompleta(final), False
    return final, True


# Limites do qobuz: componente de pasta e nome de faixa (sem extensão).
LIMITE_COMPONENTE_PASTA = 120
LIMITE_NOME_FAIXA = 180
OK_MAX_CHARACTER_LENGTH = LIMITE_NOME_FAIXA

# Placeholders aceitos: conjunto rico do qobuz + os do tidal, validados
# (placeholder desconhecido é erro de configuração, não nome quebrado).
PLACEHOLDERS_PASTA = frozenset(
    {
        "release_type",
        "album_artist",
        "album_title",
        "album_title_base",
        "year",
        "format",
        "bit_depth",
        "sampling_rate",
        "quality_tag",
        "quality",
        "album_id",
        "album_url",
        "artist",
        "album",
        "album_genre",
        "album_composer",
        "label",
        "copyright",
        "upc",
        "barcode",
        "release_date",
        "media_type",
        "album_version",
        "version_tag",
        "disc_count",
        "track_count",
        "explicit",
        "ExplicitFlag",
    }
)
PLACEHOLDERS_FAIXA = frozenset(
    {
        "track_number",
        "disc_number",
        "track_title",
        "track_title_base",
        "track_artist",
        "artist",
        "album_artist",
        "albumartist",
        "album_title",
        "album_title_base",
        "track_id",
        "track_composer",
        "isrc",
        "bit_depth",
        "sampling_rate",
        "version",
        "year",
        "release_date",
        "explicit",
        "ExplicitFlag",
    }
)
PLACEHOLDERS_PASTA_PLAYLIST = frozenset({"playlist_title", "playlist_id", "creator"})
PLACEHOLDERS_FAIXA_PLAYLIST = frozenset(
    {
        "artist",
        "track_title",
        "track_title_base",
        "track_artist",
        "explicit",
        "track_id",
        "album_title",
        "album_artist",
    }
)
# Aliases no vocabulário do tidal (settings.py valida com estes nomes).
FOLDER_PLACEHOLDERS = PLACEHOLDERS_PASTA
TRACK_PLACEHOLDERS = PLACEHOLDERS_FAIXA


def validar_template(template: str, permitidos: Iterable[str]) -> list[str]:
    """Placeholders desconhecidos de ``template`` (lista vazia = ok)."""
    permitidos = set(permitidos)
    desconhecidos: list[str] = []
    try:
        for _, campo, _, _ in string.Formatter().parse(template):
            if campo and campo.split(".")[0].split("[")[0] not in permitidos:
                desconhecidos.append(campo)
    except ValueError as exc:
        return [f"template inválido: {exc}"]
    return desconhecidos


# Alias com o nome que o tidal já usa.
validate_template = validar_template


# ---------------------------------------------------------------------------
# Classificação de release type (heurística do qobuz, type da API como dado)
# ---------------------------------------------------------------------------


def classificar_release_type(
    title: Any = None,
    version: Any = None,
    track_count: int | None = 0,
    duration_seconds: int | None = 0,
    api_release_type: Any = None,
    item_type: str = "unknown",
) -> str:
    """Classifica o tipo de release (minúsculo: ``album``/``ep``/...).

    Prioridade (a mesma do qobuz, parametrizada com o ``type`` de
    qualquer API -- ``"ALBUM"``/``"EP"``/``"SINGLE"`` do tidal entram
    como ``api_release_type``):

      1) Palavras-chave explícitas no título/versão (live, best of,
         greatest hits, "... EP") -- intenção humana rotulada.
      2) Contagem real de faixas: <=3 Single, 4-7 EP, >7 Album -- vale
         mesmo que a API tenha marcado outra coisa no trio, porque a
         tag da API vem errada com frequência.
      3) Sem contagem: duração longa vira Album; senão o type da API;
         senão ``item_type``.
    """
    base_title = str(title or "").lower()
    version_tag = str(version or "").lower()
    r_type = str(api_release_type or "unknown").strip().lower() or "unknown"
    track_count = int(track_count or 0)
    duration_seconds = int(duration_seconds or 0)

    if "live" in version_tag or "(live" in base_title or "- live" in base_title:
        return "live"
    if any(
        kw in base_title or kw in version_tag
        for kw in ["best of", "greatest hits", "anthology", "collection", "compilation"]
    ):
        return "compilation"
    if " ep" in base_title or version_tag == "ep":
        return "ep"
    if track_count > 0:
        if track_count <= 3:
            return "single"
        if track_count <= 7:
            return "ep"
        return "album"
    if duration_seconds >= 1740:
        return "album"
    if r_type != "unknown":
        return r_type
    return item_type


# Alias com o nome que o qobuz já usa.
classify_release_type = classificar_release_type


def rotulo_release_type(
    api_release_type: Any = None,
    track_count: Any = 0,
    title: Any = None,
    version: Any = None,
    duration_seconds: Any = 0,
) -> str:
    """Texto final de ``{release_type}`` na pasta: Album/EP/Single/..."""
    tipo = classificar_release_type(
        title=title,
        version=version,
        track_count=int(track_count or 0),
        duration_seconds=int(duration_seconds or 0),
        api_release_type=api_release_type,
    )
    if not tipo or tipo == "unknown":
        return "Desconhecido"
    if tipo == "ep":
        return "EP"
    return tipo.title()


# Alias com o nome que o qobuz já usa (download_utils.format_release_type).
format_release_type = rotulo_release_type


# ---------------------------------------------------------------------------
# Sufixo de qualidade e marcador de explícito
# ---------------------------------------------------------------------------

_CODECS_ATMOS = {"ATMOS", "DOLBY_ATMOS", "EAC3", "EC-3", "EC+3", "AC-4", "AC4"}


def sufixo_qualidade(
    formato: Any = None,
    bit_depth: Any = None,
    *,
    atmos: bool = False,
    taxa_hz: Any = None,
    bitrate_kbps: Any = None,
) -> str:
    """``quality_tag`` único: ``FLAC 24``, ``MP3``, ``AAC``, ``ATMOS``.

    Delega para :class:`ultra_core.qualidade.QualidadeReal` (a base da
    qualidade real): com ``taxa_hz`` conhecida sai ``FLAC 24/96``, com
    ``bitrate_kbps`` sai ``AAC 320``. Formato com perda não ganha
    profundidade ("[MP3 16]" enganaria: os 16 bits são do PCM de
    origem, não do arquivo). Atmos não tem profundidade PCM -- sai só
    ``ATMOS``, nunca ``ATMOS `` com espaço.

    Compatibilidade histórica desta função: codec da lista Atmos
    (``ec-3``/``EAC3``/``ac-4``...) continua saindo ``ATMOS``, como os
    programas já gravavam. Código novo que só sabe o codec do arquivo
    (sem saber se é Atmos) deve usar ``QualidadeReal``/
    ``sondar_qualidade``, que não deduzem Atmos do contêiner.
    """
    fmt = str(formato or "").strip().upper()
    if atmos or fmt in _CODECS_ATMOS:
        return "ATMOS"
    if not fmt:
        return ""
    return QualidadeReal(
        formato=fmt,
        bits=bit_depth,
        taxa_hz=taxa_hz,
        bitrate_kbps=bitrate_kbps,
    ).rotulo_pasta


def marcador_explicito(explicito: Any) -> str:
    """Marcador de explícito do qobuz, ou vazio (o tidal usava "(Explicit)").

    Parsing robusto (``ultra_core.explicito``): ``"false"``/``"0"``/
    ``"não"``/``2`` (clean do iTunes) em texto ou número são limpo e
    não viram 🅴; ``true/1/yes/sim/on`` e o rótulo legado
    ``"(Explicit)"`` viram.
    """
    return MARCADOR_EXPLICITO if eh_explicito(explicito) else ""


@functools.lru_cache(maxsize=4096)
def _titulo_sem_versao_texto(texto: str, versao: str) -> str:
    if versao:
        for sufixo in (f"({versao})", f"[{versao}]", f"- {versao}"):
            if texto.lower().endswith(sufixo.lower()):
                return texto[: -len(sufixo)].strip(" -")
    return texto


def titulo_sem_versao(titulo: Any, versao: Any = None) -> str:
    """Título base: tira o sufixo ``(versão)``/``- versão`` se presente.

    Cacheada (limitada) sobre o texto já convertido: o mesmo título
    de álbum/faixa se repete em pasta, nome de faixa, playlist e
    retroativos, e a função é pura.
    """
    return _titulo_sem_versao_texto(str(titulo or "").strip(), str(versao or "").strip())


# ---------------------------------------------------------------------------
# Sanitização (fullwidth do qobuz + reservados/controle do tidal)
# ---------------------------------------------------------------------------

_FULLWIDTH = {
    "/": "／",
    "\\": "＼",
    ":": "：",
    "*": "＊",
    "?": "？",
    '"': "＂",
    "<": "＜",
    ">": "＞",
    "|": "｜",
}
_CONTROLE_RE = re.compile(r"[\x00-\x1f\x7f]")
_RESERVADOS_WINDOWS = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


_FULLWIDTH_TABELA = str.maketrans(_FULLWIDTH)
_CHARMAP_LEGADO_TABELA = str.maketrans(
    {":": "-", "?": "", "/": "-", "\\": "-", "*": "-", '"': "'", "<": "[", ">": "]", "|": "-"}
)
_SEPARADORES_RE = re.compile(r"(?:\s*([,.:;|/\\_])\s*){2,}")
_ESPACOS_RE = re.compile(r"\s+")
_TRACOS_LEGADO_RE = re.compile(r"\s*-\s*-+")
_PARENTESES_VAZIOS_RES = tuple(
    re.compile(padrao)
    for padrao in (
        r"\(\s*\W*\s*\)",
        r"\[\s*\W*\s*\]",
        r"\{\s*\W*\s*\}",
        r"<\s*\W*\s*>",
        r"《\s*\W*\s*》",
        r"〈\s*\W*\s*〉",
        r"「\s*\W*\s*」",
        r"『\s*\W*\s*』",
        r"（\s*\W*\s*）",
        r"［\s*\W*\s*］",
        r"【\s*\W*\s*】",
        r"(?<=[\(\[\{<《〈「『（［【])(\s*[,.:;|/\\_]\s*)\b",
        r"\b(\s*[,.:;|/\\_]\s*)(?=[】］）』」〉》>\}\]\)])",
    )
)


def caracteres_invalidos_para_fullwidth(nome: str) -> str:
    """Ilegais do Windows viram fullwidth (``AC/DC`` vira ``AC／DC``)."""
    return nome.translate(_FULLWIDTH_TABELA)


# Alias com o nome que o qobuz já usa.
invalid_chars_to_fullwidth = caracteres_invalidos_para_fullwidth


def aplicar_charmap_legado(nome: str) -> str:
    """Charmap ASCII legado (``legacy_charmap`` do qobuz), p/ quem prefere."""
    return _TRACOS_LEGADO_RE.sub(" -", nome.translate(_CHARMAP_LEGADO_TABELA))


# Alias com o nome que o qobuz já usa.
apply_legacy_charmap = aplicar_charmap_legado


@functools.lru_cache(maxsize=8192)
def _limpar_nome_texto(nome: str, legacy_charmap: bool) -> str:
    texto = unicodedata.normalize("NFC", nome)
    texto = _CONTROLE_RE.sub("", texto)
    # Funde separadores consecutivos (não inclui "-") num só.
    texto = _SEPARADORES_RE.sub(r"\1 ", texto)
    for padrao in _PARENTESES_VAZIOS_RES:
        texto = padrao.sub("", texto)
    texto = _ESPACOS_RE.sub(" ", texto).strip().strip(".").strip()
    texto = aplicar_charmap_legado(texto) if legacy_charmap else caracteres_invalidos_para_fullwidth(texto)
    # Reservados do Windows (CON, PRN, AUX, NUL, COM1-9, LPT1-9): o
    # tidal já tratava; o qobuz passou a tratar igual.
    if texto.split(".")[0].upper() in _RESERVADOS_WINDOWS:
        texto = "_" + texto
    return texto


def limpar_nome(nome: Any, legacy_charmap: bool = False) -> str:
    """Limpeza do qobuz: NFC, funde separadores, apaga ``() [] {}`` vazios.

    Não garante componente não-vazio (quem monta caminho trata); para um
    componente pronto use :func:`sanitizar_componente`. Caracteres de
    controle somem (o tidal já removia; o qobuz dependia do pathvalidate).
    Cacheada (limitada) sobre o texto convertido -- artista/álbum se
    repetem em cada faixa do mesmo álbum/playlist; argumento de
    qualquer tipo continua aceito (a conversão vem antes do cache).
    """
    return _limpar_nome_texto(str(nome if nome is not None else ""), bool(legacy_charmap))


# Alias com o nome que o qobuz já usa.
clean_filename = limpar_nome


def sanitizar_componente(valor: Any, *, legacy_charmap: bool = False, max_len: int | None = None) -> str:
    """Um componente de caminho seguro e nunca vazio (``"_"`` se sobrar nada)."""
    texto = limpar_nome(valor, legacy_charmap=legacy_charmap)
    texto = texto.rstrip(". ")
    if max_len is not None and len(texto) > max_len:
        texto = texto[:max_len].rstrip(". ")
    return texto or "_"


# Alias com o nome que o tidal já usa.
sanitize_component = sanitizar_componente


# ---------------------------------------------------------------------------
# Truncamento no meio (qobuz): preserva começo e fim, "..." no meio
# ---------------------------------------------------------------------------


def truncar_meio(nome: str, limite: int, inicio: int, fim: int) -> str:
    """Corta ``nome`` p/ ``limite`` mantendo ``inicio``+``...``+``fim``.

    ``limite`` manda: se ``inicio``+``fim``+``...`` não cabe nele, os
    dois lados encolhem na mesma proporção -- nunca sai nome maior
    que o limite pedido.
    """
    if len(nome) <= limite:
        return nome
    if limite <= 3:
        return nome[: max(0, limite)]
    orcamento = limite - 3  # "..."
    if inicio + fim > orcamento:
        inicio = orcamento * inicio // (inicio + fim) if inicio + fim else 0
        fim = orcamento - inicio
    comeco = nome[:inicio].rstrip(" .\"-_'")
    final = nome[-fim:].lstrip(" .\"-_'") if fim else ""
    return f"{comeco}...{final}"


def truncar_componente_pasta(nome: str, limite: int = LIMITE_COMPONENTE_PASTA) -> str:
    """Componente de pasta >120 vira ``60...50`` (regra do qobuz).

    E nunca passa de 255 **bytes** UTF-8: 120 caracteres fullwidth/
    emoji estouram o limite do sistema de arquivos contando caractere.
    """
    return truncar_componente_bytes(truncar_meio(nome, limite, 60, 50))


def truncar_nome_faixa(
    nome: str,
    limite: int = LIMITE_NOME_FAIXA,
    extensao: str = "",
    *,
    _canonicalizar_marcador: bool = True,
) -> str:
    """Nome de faixa >180 vira ``110...60`` (regra do qobuz).

    ``extensao`` (com ou sem ponto) conta no limite quando informada.
    Marcador ``🅴``/``[E]`` em qualquer posição do nome já montado
    (organize retroativo) move para o fim do nome -- último token
    antes da extensão -- e o truncamento preserva esse fim.
    ``_canonicalizar_marcador=False`` é o caminho interno de
    :func:`nome_faixa`/:func:`nome_faixa_playlist`, que já
    canonicalizaram antes de sanitizar: a sanitização legada pode
    criar um ``[E]`` literal (``<E>`` -> ``[E]``) que não é
    marcador e não pode virar 🅴 em faixa limpa (devin #129).
    """
    if _canonicalizar_marcador:
        nome = nome_com_marcador_explicito(nome)
    ext = extensao if extensao.startswith(".") or not extensao else f".{extensao}"
    truncado = truncar_meio(nome, max(8, limite - len(ext)), 110, 60)
    # 180 caracteres com emoji/fullwidth passam de 255 bytes: o teto
    # do sistema de arquivos é em bytes, extensão incluída.
    if ext:
        com_ext = truncar_componente_bytes(truncado + ext)
        # Só tira a extensão se ela sobreviveu inteira ao teto de
        # bytes; cortar às cegas comia o fim do nome.
        return com_ext[: -len(ext)] if com_ext.endswith(ext) else com_ext
    return truncar_componente_bytes(truncado)


# ---------------------------------------------------------------------------
# Renderização de templates
# ---------------------------------------------------------------------------


class _DictSeguro(dict):
    def __missing__(self, chave: str) -> str:
        raise KeyError(chave)


def renderizar_template(template: str, valores: dict, fallback: str | None = None) -> str:
    """Formata ``template``; chave faltante usa ``fallback`` (ou levanta)."""
    try:
        return template.format_map(_DictSeguro(valores))
    except (KeyError, IndexError, ValueError):
        if fallback is None:
            raise
        return fallback.format_map(_DictSeguro(valores)) if "{" in fallback else fallback


# Alias com o nome que o tidal já usa.
render_template = renderizar_template


def renderizar_caminho(
    template: str,
    valores: dict,
    fallback: str | None = None,
    *,
    legacy_charmap: bool = False,
) -> str:
    """Template de pasta -> caminho relativo sanitizado e truncado.

    Os VALORES são sanitizados antes (``/`` dentro de um valor vira
    fullwidth, não subpasta) e cada componente do resultado passa pela
    limpeza + truncamento de pasta do qobuz. Componente que esvazia
    (ex.: ``{year}`` vazio dentro de ``()``) some sem quebrar o resto.
    """
    limpos = {
        chave: (limpar_nome(valor, legacy_charmap=legacy_charmap) if isinstance(valor, str) else valor)
        for chave, valor in valores.items()
    }
    # Marcador literal escrito no template ("[E]/{album_title}",
    # "{album_title} 🅴 ({year})") não posiciona o símbolo: sai do
    # texto literal e quem recoloca um 🅴 só, no fim, é a regra do
    # estado (nome_pasta_album/caminho_playlist). Placeholder
    # {explicit} não é marcador literal e fica.
    template = _separar_placeholder_explicito(_template_sem_marcador_literal(template, limpos))
    if fallback and "{" in fallback:
        fallback = _separar_placeholder_explicito(_template_sem_marcador_literal(fallback, limpos))
    bruto = renderizar_template(template, limpos, fallback)
    partes = []
    for parte in bruto.replace("\\", "/").split("/"):
        componente = limpar_nome(parte, legacy_charmap=legacy_charmap).rstrip(". ")
        if componente:
            partes.append(truncar_componente_pasta(componente))
    return os.path.join(*partes) if partes else "_"


# Alias com o nome que o tidal já usa.
render_path = renderizar_caminho


def _literal_template(template: str | None, valores: dict | None = None) -> str:
    """Texto literal do template, sem os placeholders ``{campo}``.

    Via ``string.Formatter().parse``: ``{{``/``}}`` são chaves
    literais (``{{[E]}}`` é texto ``{[E]}``, marcador literal
    detectável), não campo.
    """
    try:
        # Barreira NUL onde há campo com conteúdo (ou ausente, que
        # aciona o reserva): literais dos dois lados não se juntam
        # fabricando marcador ("[{creator}E]" com criador "DJ" não
        # é [E]). Campo presente mas vazio não é barreira: os
        # literais se juntam de verdade na renderização e o [E]
        # formado é marcador ("[{creator}E]" sem criador).
        partes = []
        for literal, campo, especificador, conversao in string.Formatter().parse(template or ""):
            partes.append(literal)
            if campo is None:
                continue
            barreira = True
            if valores is not None:
                expressao = "{" + campo
                if conversao:
                    expressao += f"!{conversao}"
                if especificador:
                    expressao += f":{especificador}"
                try:
                    formatado = (expressao + "}").format_map(_DictSeguro(valores))
                except (KeyError, IndexError, ValueError, AttributeError, TypeError):
                    formatado = None
                if formatado is not None and not formatado.strip():
                    barreira = False
            if barreira:
                partes.append("\x00")
        return "".join(partes)
    except ValueError:
        return re.sub(r"\{[^{}]*\}", "", template or "")


def _template_sem_marcador_literal(template: str, valores: dict | None = None) -> str:
    """Template sem marcador explícito no texto literal.

    Campos viram sentinelas durante a limpeza para o contexto dos
    vizinhos não se perder (``{artist} - [E] {album}`` mantém o
    `` - ``, ``{artist} [E] {album}`` mantém um espaço) e voltam
    com conversão/especificador originais; chaves literais são
    reescapadas para o ``format_map``. Campo presente mas vazio
    (``{explicit}`` esvaziado, ``{creator}`` ausente no valor) não
    ocupa espaço: sai sem sentinela para o separador órfão cair
    junto (``{album} - [E] {explicit}`` não deixa ``-`` sobrando).
    Campo ausente mantém a sentinela e a expressão, para o erro
    de campo continuar acionando o template de reserva. Sem
    marcador literal, o template volta como entregue.
    """
    if not tem_marcador_explicito(_literal_template(template, valores)):
        return template
    try:
        partes = list(string.Formatter().parse(template))
    except ValueError:
        return template
    campos: list[str] = []
    texto = ""
    for literal, campo, especificador, conversao in partes:
        texto += literal
        if campo is not None:
            expressao = "{" + campo
            if conversao:
                expressao += f"!{conversao}"
            if especificador:
                expressao += f":{especificador}"
            expressao += "}"
            if valores is not None:
                try:
                    formatado = expressao.format_map(_DictSeguro(valores))
                except (KeyError, IndexError, ValueError, AttributeError, TypeError):
                    formatado = None
                if formatado is not None and not formatado.strip():
                    # Espaços da largura formatada continuam
                    # separando palavras, sem contar como conteúdo.
                    texto += formatado
                    continue
            campos.append(expressao)
            # Sentinela com contexto de palavra nas pontas: marcador
            # literal colado entre campos ("{artist}[E]{album}")
            # não cola os valores ao sair.
            texto += f"A\x00{len(campos) - 1}\x00A"
    limpo = titulo_sem_marcador_explicito(texto)
    # Reescapa chaves literais antes de restaurar os campos.
    limpo = limpo.replace("{", "{{").replace("}", "}}")
    for indice, expressao in enumerate(campos):
        limpo = limpo.replace(f"A\x00{indice}\x00A", expressao)
    return limpo


def _separar_placeholder_explicito(template: str) -> str:
    """Espaço onde ``{explicit}`` vazio colaria palavra/campo vizinho.

    ``{artist}{explicit}{track_title}`` renderizaria os valores
    colados ao esvaziar o placeholder; entra um espaço de cada
    lado colado em campo ou literal alfanumérico. Placeholder já
    cercado de espaço/pontuação fica como está.
    """
    try:
        partes = list(string.Formatter().parse(template))
    except ValueError:
        return template
    # Segmentos: ("lit", texto) / ("campo", expressao, nome)
    segmentos: list[tuple[str, str, str]] = []
    for literal, campo, especificador, conversao in partes:
        if literal:
            segmentos.append(("lit", literal, ""))
        if campo is not None:
            expressao = "{" + campo
            if conversao:
                expressao += f"!{conversao}"
            if especificador:
                expressao += f":{especificador}"
            segmentos.append(("campo", expressao + "}", campo.split(".")[0].split("[")[0]))
    saida = ""
    for indice, (tipo, texto, nome) in enumerate(segmentos):
        if tipo == "campo" and nome in ("explicit", "ExplicitFlag"):
            antes = segmentos[indice - 1] if indice else None
            depois = segmentos[indice + 1] if indice + 1 < len(segmentos) else None
            cola_antes = bool(antes and (antes[0] == "campo" or antes[1][-1:].isalnum()))
            cola_depois = bool(depois and (depois[0] == "campo" or depois[1][:1].isalnum()))
            # Um espaço só, e só se os dois vizinhos colariam:
            # "{track_number}{explicit}. {title}" mantém "01.".
            if cola_antes and cola_depois:
                saida += " "
            saida += texto
        elif tipo == "lit":
            saida += texto.replace("{", "{{").replace("}", "}}")
        else:
            saida += texto
    return saida


def _ordem_campos_template(template: str | None) -> list[str]:
    """Campos do template na ordem em que aparecem (com repetição)."""
    if not template:
        return []
    try:
        return [
            campo.split(".")[0].split("[")[0]
            for _, campo, _, _ in string.Formatter().parse(template)
            if campo
        ]
    except ValueError:
        return []


def _campos_template(template: str | None) -> set[str]:
    return set(_ordem_campos_template(template))


def _aplicar_qualidade_pasta(preparados: dict) -> None:
    """``{quality_tag}`` da pasta padrão, calculado no núcleo.

    Ordem de verdade (igual nos três programas):

    1. agregado/qualidades reais entregues (``agregado_qualidade``,
       ``qualidades`` com :class:`QualidadeReal` por faixa ou
       ``qualidade_real`` de uma faixa): o cálculo do núcleo vence
       qualquer ``quality_tag``/número velho ou teto configurado --
       uniforme ``FLAC 24/48``, misto lista as distintas sem
       prometer a maior;
    2. registro com formato/bits/taxa/bitrate (``format``,
       ``bit_depth``, ``sampling_rate`` em kHz ou Hz/``taxa_hz``,
       ``bitrate_kbps``, ``atmos``): deriva ``FLAC 24/48``/``AAC
       320`` via :func:`qualidade_de_registro` (codec Atmos legado
       continua ``ATMOS``, como os programas já gravavam);
    3. ``quality_tag`` entregue sem fonte melhor: fica como está
       (compatibilidade de clone antigo).
    """
    agregado = preparados.get("agregado_qualidade") or preparados.get("qualidade_agregada")
    if not isinstance(agregado, AgregadoQualidade):
        agregado = None
    if (
        agregado is None
        and isinstance(preparados.get("qualidades"), Iterable)
        and not isinstance(preparados.get("qualidades"), (str, bytes, dict))
    ):
        agregado = agregar_qualidades(
            q if isinstance(q, QualidadeReal) or q is None else QualidadeReal()
            for q in preparados["qualidades"]
        )
    if agregado is not None:
        preparados.update(valores_template_agregado(agregado))
        return
    qualidade_real = preparados.get("qualidade_real")
    if isinstance(qualidade_real, QualidadeReal):
        preparados.update(valores_template_faixa(qualidade_real))
        return
    if preparados.get("quality_tag"):
        return
    fmt = str(preparados.get("format") or "").strip().upper()
    if preparados.get("atmos") or fmt in _CODECS_ATMOS:
        preparados["quality_tag"] = "ATMOS"
        return
    taxa = preparados.get("sampling_rate")
    if taxa is None:
        taxa = preparados.get("taxa_hz")
    preparados["quality_tag"] = qualidade_de_registro(
        preparados.get("format"),
        preparados.get("bit_depth"),
        taxa,
        preparados.get("bitrate_kbps"),
    ).rotulo_pasta


def _preparar_valores(
    valores: dict,
    template: str | None = None,
    *,
    faixa: bool = False,
) -> tuple[dict, bool | None]:
    """Normaliza valores comuns: explícito, números, quality_tag, release.

    Devolve ``(valores, estado)``: na faixa, ``estado`` é
    ``True``/``False`` quando o explícito é conhecido (entregue ou
    inferido do marcador em qualquer posição de um título de
    entrada) e ``None`` sem informação nenhuma.

    Na faixa (``faixa=True``), o 🅴 é **sempre o último token do
    nome**, independente do template e dos sufixos ativados
    (versão/ISRC/qualidade/ano depois do título): os títulos saem
    sem marcador em posição nenhuma, ``{explicit}``/
    ``{ExplicitFlag}`` renderizam vazios onde quer que estejam no
    template (meio, começo, repetidos, os dois aliases) e quem
    recoloca exatamente um 🅴 é o fim do nome já renderizado
    (:func:`_renderizar_faixa`) -- limpo (inclusive
    ``explicit="false"``/``"0"``) não recoloca nenhum. Sem
    ``explicit`` entregue, o marcador do título manda. Pasta
    (``faixa=False``) segue a mesma regra: marcador sai de qualquer
    campo/posição, ``{explicit}`` renderiza vazio onde estiver e
    quem recoloca um 🅴 só é o fim do último componente do caminho
    (:func:`nome_pasta_album`), depois de ano/qualidade; limpo não
    tem marcador em posição nenhuma e a saída nunca é ``[E]``.
    """
    preparados = dict(valores)
    campos = _campos_template(template)
    usa_placeholder = bool(campos & {"explicit", "ExplicitFlag"})
    # O estado que manda no título: o do placeholder que o template
    # usa; sem placeholder, ``explicit`` e depois ``ExplicitFlag``.
    # Alias presente mas vazio não apaga a informação do outro
    # (``explicit=True`` com ``ExplicitFlag=""`` continua explícito);
    # os dois vazios entregues continuam limpo, como sempre.
    candidatos = [chave for chave in ("explicit", "ExplicitFlag") if chave in campos and chave in preparados]
    candidatos += [
        chave for chave in ("explicit", "ExplicitFlag") if chave in preparados and chave not in candidatos
    ]
    chave_estado = next(
        (
            chave
            for chave in candidatos
            if preparados[chave] is not None and str(preparados[chave]).strip() != ""
        ),
        candidatos[0] if candidatos else None,
    )
    estado_conhecido = chave_estado is not None
    explicito = eh_explicito(preparados[chave_estado]) if chave_estado else False
    # Campos derivados normalizados ANTES de inferir marcador do
    # template: [{quality_tag}E] com quality_tag vazio mas formato
    # conhecido renderiza [FLAC 24E], não [E] (devin #130).
    for chave in ("track_number", "disc_number"):
        valor = preparados.get(chave)
        if isinstance(valor, int):
            preparados[chave] = f"{valor:02d}"
    _aplicar_qualidade_pasta(preparados)
    tipo = preparados.get("release_type")
    if isinstance(tipo, str) and tipo and tipo == tipo.lower():
        preparados["release_type"] = "EP" if tipo == "ep" else tipo.title()
    if faixa:
        if not estado_conhecido:
            # Sem estado entregue, marcador em qualquer posição de
            # qualquer título de entrada é a informação (antes de
            # derivar a base, que sai sem marcador): ele volta uma
            # vez só, no fim do nome renderizado.
            # Marcador em qualquer campo que o template renderiza
            # (artista, álbum...) ou no literal dele também manda:
            # sem isso o {explicit} ausente cairia no reserva e
            # descartaria sufixos preenchidos (ISRC) e o marcador.
            explicito = tem_marcador_explicito(_literal_template(template, preparados)) or any(
                tem_marcador_explicito(preparados.get(chave))
                for chave in campos | {"track_title_base", "track_title"}
                if chave not in ("explicit", "ExplicitFlag")
            )
            estado_conhecido = explicito
        # Base deriva do título sem marcador: "X 🅴 (Remix)" com
        # versão Remix tem base "X", não "X 🅴 (Remix)".
        if not preparados.get("track_title_base") and preparados.get("track_title"):
            preparados["track_title_base"] = titulo_sem_versao(
                titulo_sem_marcador_explicito(preparados["track_title"]),
                preparados.get("version"),
            )
        # Títulos sempre sem marcador, em qualquer posição: quem
        # recoloca o 🅴 (ou não, se limpo) é o fim do nome pronto,
        # depois de qualquer sufixo do template.
        for chave in ("track_title", "track_title_base"):
            titulo = preparados.get(chave)
            if isinstance(titulo, str) and titulo:
                preparados[chave] = titulo_sem_marcador_explicito(titulo)
    if not faixa:
        # Pasta: sem estado entregue, marcador em qualquer campo de
        # texto manda; todos os campos saem sem marcador (limpo
        # inclusive) e o 🅴 volta uma vez só no fim do caminho.
        if not estado_conhecido:
            explicito = tem_marcador_explicito(_literal_template(template, preparados)) or any(
                tem_marcador_explicito(valor)
                for chave, valor in preparados.items()
                if chave not in ("explicit", "ExplicitFlag") and isinstance(valor, str)
            )
            estado_conhecido = explicito
        for chave, valor in list(preparados.items()):
            if chave not in ("explicit", "ExplicitFlag") and isinstance(valor, str) and valor:
                preparados[chave] = titulo_sem_marcador_explicito(valor)
    if faixa:
        # Placeholder não posiciona mais o símbolo: renderiza vazio
        # onde estiver e o 🅴 entra no fim do nome renderizado.
        # Sem estado conhecido o alias ausente continua ausente: é
        # o erro de campo que aciona o template de reserva
        # (devin #125); com estado (entregue ou inferido do
        # título), o placeholder que faltava entra vazio.
        for chave in ("explicit", "ExplicitFlag"):
            if chave in preparados or (usa_placeholder and estado_conhecido):
                preparados[chave] = ""
    else:
        # Pasta idem: placeholder vazio onde estiver; o 🅴 entra no
        # fim do último componente (nome_pasta_album). Alias ausente
        # sem estado continua ausente (template de reserva).
        for chave in ("explicit", "ExplicitFlag"):
            if chave in preparados or (usa_placeholder and estado_conhecido):
                preparados[chave] = ""
    if not faixa and not preparados.get("track_title_base") and preparados.get("track_title"):
        preparados["track_title_base"] = titulo_sem_versao(
            preparados["track_title"], preparados.get("version")
        )
    estado = explicito if estado_conhecido else None
    return preparados, estado


def nome_pasta_album(
    valores: dict,
    template: str = TEMPLATE_PASTA_ALBUM,
    *,
    legacy_charmap: bool = False,
) -> str:
    """Caminho relativo da pasta do álbum (padrão igual ao qobuz).

    Ex.: ``Album/Artista - Álbum (1979) [FLAC 24/48]`` uniforme;
    misto ``[FLAC 24/96 · 16/44.1]`` quando ``valores`` traz
    ``qualidades``/``agregado_qualidade`` reais por faixa (o cálculo
    é do núcleo e vence ``quality_tag`` velho/teto). Sem qualidade
    conhecida, o ``[]`` órfão some na limpeza do template.
    """
    preparados, estado = _preparar_valores(valores, template)
    fallback = "{album_artist} - {album_title}"
    caminho = renderizar_caminho(template, preparados, fallback, legacy_charmap=legacy_charmap)
    # Só recoloca onde o marcador estava ativado: placeholder no
    # template ou marcador vindo num campo. Template de pasta sem
    # {explicit} e sem marcador de entrada não ganha 🅴 inventado.
    ativado = (
        bool(_campos_template(template) & {"explicit", "ExplicitFlag"})
        or tem_marcador_explicito(_literal_template(template, preparados))
        or any(
            tem_marcador_explicito(valor)
            for chave, valor in valores.items()
            if chave not in ("explicit", "ExplicitFlag") and isinstance(valor, str)
        )
    )
    if estado and ativado:
        # 🅴 último token do último componente, depois de
        # ano/qualidade; truncamento de pasta preserva esse fim.
        partes = caminho.split(os.sep)
        partes[-1] = truncar_componente_pasta(f"{partes[-1]} {MARCADOR_EXPLICITO}")
        caminho = os.sep.join(partes)
    return caminho


def nome_pasta_album_de_arquivos(
    valores: dict,
    arquivos: Iterable[Any],
    template: str = TEMPLATE_PASTA_ALBUM,
    *,
    legacy_charmap: bool = False,
    sondar: Any = None,
) -> str:
    """Pasta do álbum no organize/retroativo, sondando os arquivos.

    A qualidade sai do que está no disco, faixa a faixa
    (:func:`agregar_qualidades_de_arquivos`): uniforme
    ``[FLAC 24/48]``, misto honesto sem prometer a maior e sem
    dividir o álbum por qualidade, ilegível como desconhecida.
    ``sondar`` injetável p/ probe cacheado do programa.
    """
    agregado = agregar_qualidades_de_arquivos(arquivos, sondar=sondar)
    return nome_pasta_album(
        {**valores, "agregado_qualidade": agregado},
        template,
        legacy_charmap=legacy_charmap,
    )


def _renderizar_faixa(valores: dict, template: str, fallback: str, *, playlist: bool = False) -> str:
    """Template da faixa; faltando campo, o reserva é repreparado.

    O 🅴 não sai da posição do ``{explicit}`` nem grudado no
    título: títulos e placeholders renderizam sem marcador e o
    símbolo entra uma vez só como último token do nome pronto,
    depois de qualquer sufixo do template (versão/ISRC/qualidade/
    ano/álbum...); limpo não entra nenhum, em posição nenhuma.
    Faltando campo no template principal, o reserva é repreparado
    dos valores originais para não perder o marcador (devin #122).
    """

    def preparar(modelo: str) -> tuple[dict, bool | None]:
        preparados, estado = _preparar_valores(valores, modelo, faixa=True)
        if playlist and not preparados.get("artist"):
            preparados["artist"] = preparados.get("track_artist", "")
        return preparados, estado

    try:
        preparados, estado = preparar(template)
        bruto = renderizar_template(_separar_placeholder_explicito(template), preparados)
    except (KeyError, IndexError, ValueError):
        preparados, estado = preparar(fallback)
        bruto = renderizar_template(_separar_placeholder_explicito(fallback), preparados)
    # estado None (sem informação): marcador em qualquer campo do
    # nome renderizado manda e move para o fim; sem marcador, nada.
    return nome_com_marcador_explicito(bruto, estado)


def nome_faixa(
    valores: dict,
    template: str = TEMPLATE_FAIXA,
    *,
    extensao: str = "",
    legacy_charmap: bool = False,
) -> str:
    """Nome do arquivo da faixa (sem extensão), truncado a 180.

    Título base (sem versão) e marcador de explícito pelo template
    padrão; multi-disco usa o mesmo nome dentro da subpasta de
    :func:`pasta_disco`.
    """
    fallback = "{track_number}. {track_title_base}"
    bruto = _renderizar_faixa(valores, template, fallback)
    nome = sanitizar_componente(bruto, legacy_charmap=legacy_charmap)
    return truncar_nome_faixa(nome, extensao=extensao, _canonicalizar_marcador=False)


def pasta_disco(numero: Any, prefixo: str = "CD") -> str:
    """Subpasta de multi-disco: ``CD 01``."""
    try:
        return f"{prefixo} {int(numero):02d}"
    except (TypeError, ValueError):
        return f"{prefixo} 01"


def caminho_playlist(
    playlist_title: Any,
    template: str = TEMPLATE_PASTA_PLAYLIST,
    *,
    playlist_id: Any = "",
    creator: Any = "",
    legacy_charmap: bool = False,
) -> str:
    """Caminho relativo da playlist: ``Playlist/<nome>`` (singular)."""
    # Título da playlist com marcador legado/existente: sai de
    # qualquer posição e volta um 🅴 só no fim do último
    # componente; a saída nunca é ``[E]``.
    explicito = tem_marcador_explicito(
        _literal_template(
            template,
            {"playlist_title": playlist_title, "playlist_id": playlist_id, "creator": creator},
        )
    ) or any(tem_marcador_explicito(valor) for valor in (playlist_title, creator))
    valores = {
        "playlist_title": titulo_sem_marcador_explicito(playlist_title),
        "playlist_id": playlist_id,
        "creator": titulo_sem_marcador_explicito(creator),
    }
    caminho = renderizar_caminho(template, valores, "{playlist_title}", legacy_charmap=legacy_charmap)
    if explicito:
        partes = caminho.split(os.sep)
        partes[-1] = truncar_componente_pasta(f"{partes[-1]} {MARCADOR_EXPLICITO}")
        caminho = os.sep.join(partes)
    return caminho


def nome_faixa_playlist(
    valores: dict,
    template: str = TEMPLATE_FAIXA_PLAYLIST,
    *,
    extensao: str = "",
    legacy_charmap: bool = False,
) -> str:
    """Nome da faixa na playlist: ``artista - título``, SEM índice."""
    bruto = _renderizar_faixa(valores, template, "{artist} - {track_title}", playlist=True)
    nome = sanitizar_componente(bruto, legacy_charmap=legacy_charmap)
    return truncar_nome_faixa(nome, extensao=extensao, _canonicalizar_marcador=False)


def caminho_final(
    base: str,
    relativo: str,
    *,
    sistema: str | None = None,
    limite_total: int | None = None,
) -> str:
    """``base/relativo`` dentro do orçamento do sistema (260 no Windows).

    Componente em 255 bytes e, no Windows, caminho total em 260
    caracteres truncando o componente mais longo -- base longa de
    ``C:\\Users\\...\\Music`` + álbum + faixa não estoura mais só na
    hora de gravar. Ver :func:`ultra_core.plataforma.ajustar_caminho_total`.
    """
    return ajustar_caminho_total(base, relativo, sistema=sistema, limite_total=limite_total)
