"""Limpeza automática segura da lixeira do a-Shell/iOS (``.Trash``).

No iPad/iPhone, apagar arquivo no a-Shell ou no app Arquivos manda o
conteúdo para ``~/Documents/.Trash`` e nada esvazia essa pasta sozinho:
ela já chegou a 13 GB ocupando o aparelho. Este módulo é o contrato
único dos programas ultra para varrer essa lixeira sem risco:

- **Só no iOS/a-Shell** (``detectar_dispositivo(...) == "ios"``);
  fora disso é no-op com motivo, nunca toca em lixeira de outro
  sistema.
- **Candidatos fechados**: ``~/Documents/.Trash`` e ``~/.Trash``,
  deduplicados. Cada um só vale se existir, for diretório, **não**
  for symlink, tiver nome exatamente ``.Trash`` e o pai resolvido
  conferir com o esperado. A pasta ``.Trash`` em si nunca é apagada;
  só conteúdos de primeiro nível, como unidade.
- **Symlink nunca é seguido**: symlink dentro da lixeira apaga só o
  link, e o tamanho recursivo não atravessa symlink nenhum.
- **Regra**: apaga entradas de primeiro nível com ``mtime`` mais
  velho que a retenção (padrão 7 dias); se o total restante passar
  do teto (padrão 1024 MB, ``0`` = sem teto), apaga as mais antigas
  até caber -- mas nunca entrada com menos de 1 hora (graça para
  recuperação e para operação do Arquivos em curso). A graça vale
  também para a retenção via ``ctime``: mover para a lixeira
  preserva o ``mtime`` antigo, mas renomear atualiza o ``ctime``,
  então arquivo antigo recém-jogado na lixeira não some na hora.
- **Throttle**: marcador compartilhado
  ``~/Documents/.ultra-dl/.trash-auto-clean`` (o ``mtime`` dele);
  varredura automática no máximo 1x/24h, exceto espaço livre baixo
  (< 2 GiB) ou força explícita (``doctor --fix``/``cleanup``).
  Marcador que não dá para gravar nunca quebra a limpeza.
- **Erro por entrada não derruba**: coleta em ``erros`` e segue.
- ``ULTRA_TRASH_AUTO_CLEAN=0/1`` sobrescreve o ``habilitado`` da
  configuração. ``dry_run`` só simula: não apaga nem grava marcador.

Só biblioteca padrão (a-Shell sem compilar nada) e parâmetros
injetáveis (``casa``/``env``/``sistema``/``agora``/``espaco_livre``)
para o teste provar tudo no Linux sem tocar em lixeira real.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from ultra_core.plataforma import detectar_dispositivo

__all__ = [
    "ENV_LIXEIRA",
    "GRACA_SEGUNDOS",
    "INTERVALO_SEGUNDOS",
    "LIMITE_ESPACO_LIVRE",
    "ResultadoLimpezaLixeira",
    "inspecionar_lixeira",
    "limpar_lixeira_automatica",
]

ENV_LIXEIRA = "ULTRA_TRASH_AUTO_CLEAN"
# Graça mínima: entrada com menos de 1 hora nunca sai pelo teto.
GRACA_SEGUNDOS = 3600.0
# Varredura automática no máximo 1x por dia (marcador compartilhado).
INTERVALO_SEGUNDOS = 24 * 3600.0
# Abaixo disto o throttle não segura: o aparelho está sem espaço.
LIMITE_ESPACO_LIVRE = 2 * 1024**3
# Aviso antes de apagar só quando há volume de verdade (demora
# provável); limpeza pequena é instantânea e não merece linha.
_LIMIAR_AVISO_BYTES = 64 * 1024**2


@dataclass
class ResultadoLimpezaLixeira:
    """Desfecho de uma inspeção/varredura da lixeira.

    ``executou`` diz se a varredura rodou (``False`` em no-op:
    fora do iOS, desligada ou segurada pelo throttle); ``motivo``
    explica o no-op ou o que destravou a varredura. Em ``dry_run``,
    ``itens_removidos``/``bytes_liberados`` são o que **sairia**.
    ``pastas`` são as ``.Trash`` válidas encontradas.
    """

    executou: bool = False
    motivo: str = ""
    itens_removidos: int = 0
    bytes_liberados: int = 0
    bytes_restantes: int = 0
    itens_restantes: int = 0
    erros: list[str] = field(default_factory=list)
    simulado: bool = False
    pastas: list[str] = field(default_factory=list)

    @property
    def dry_run(self) -> bool:
        """Apelido de ``simulado`` no nome da flag."""
        return self.simulado

    def como_dict(self) -> dict[str, object]:
        """Forma serializável (``doctor --json``, objeto ``trash``)."""
        return {
            "executou": self.executou,
            "motivo": self.motivo,
            "itens_removidos": self.itens_removidos,
            "bytes_liberados": self.bytes_liberados,
            "bytes_restantes": self.bytes_restantes,
            "itens_restantes": self.itens_restantes,
            "erros": list(self.erros),
            "simulado": self.simulado,
            "dry_run": self.simulado,
            "pastas": list(self.pastas),
        }


@dataclass
class _Entrada:
    caminho: str
    mtime: float
    tamanho: int
    ctime: float = 0.0


def _eh_ios(env: Mapping[str, str], sistema: str | None, casa: str) -> bool:
    if sistema == "ios":
        return True
    return detectar_dispositivo(env, sistema, casa) == "ios"


def _habilitado_env(env: Mapping[str, str], habilitado: bool) -> bool:
    bruto = env.get(ENV_LIXEIRA, "").strip().lower()
    if bruto in ("0", "false", "nao", "não", "off"):
        return False
    if bruto in ("1", "true", "sim", "on"):
        return True
    return habilitado


def _candidatos(casa: str) -> list[str]:
    """``~/Documents/.Trash`` e ``~/.Trash``, deduplicados."""
    vistos: set[str] = set()
    saida: list[str] = []
    for candidato in (
        os.path.join(casa, "Documents", ".Trash"),
        os.path.join(casa, ".Trash"),
    ):
        chave = os.path.normcase(os.path.abspath(candidato))
        if chave not in vistos:
            vistos.add(chave)
            saida.append(candidato)
    return saida


def _pasta_valida(candidato: str, casa: str) -> bool:
    """A ``.Trash`` candidata é mesmo a lixeira esperada?

    Existe, é diretório, não é symlink, nome exatamente ``.Trash`` e
    o pai resolvido confere com o pai esperado resolvido (um pai
    trocado por symlink para outro lugar recusa a pasta inteira).
    """
    if os.path.basename(candidato) != ".Trash":
        return False
    if os.path.islink(candidato) or not os.path.isdir(candidato):
        return False
    pai = os.path.dirname(os.path.abspath(candidato))
    casa_real = os.path.realpath(casa)
    if os.path.abspath(candidato) == os.path.join(os.path.abspath(casa), "Documents", ".Trash"):
        documentos = os.path.join(casa, "Documents")
        # Documents redirecionado por symlink é outra pasta (ex.:
        # compartilhada com .Trash própria): não é a lixeira do
        # a-Shell, mesmo resolvendo igual dos dois lados.
        if os.path.islink(documentos):
            return False
        esperado = os.path.join(casa_real, "Documents")
    else:
        esperado = casa_real
    return os.path.realpath(pai) == esperado


def _tamanho(caminho: str) -> int:
    """Tamanho recursivo sem seguir symlink (link conta o próprio)."""
    try:
        info = os.lstat(caminho)
    except OSError:
        return 0
    if os.path.islink(caminho) or not os.path.isdir(caminho):
        return info.st_size
    total = 0
    pilha = [caminho]
    while pilha:
        atual = pilha.pop()
        try:
            with os.scandir(atual) as varredura:
                filhos = list(varredura)
        except OSError:
            continue
        for filho in filhos:
            try:
                if filho.is_symlink():
                    total += filho.stat(follow_symlinks=False).st_size
                elif filho.is_dir(follow_symlinks=False):
                    pilha.append(filho.path)
                else:
                    total += filho.stat(follow_symlinks=False).st_size
            except OSError:
                continue
    return total


def _entradas(pastas: list[str], erros: list[str]) -> list[_Entrada]:
    """Conteúdos de primeiro nível das lixeiras válidas, mais velhos 1º."""
    entradas: list[_Entrada] = []
    for pasta in pastas:
        try:
            with os.scandir(pasta) as varredura:
                filhos = list(varredura)
        except OSError as erro:
            erros.append(f"{pasta}: {erro}")
            continue
        for filho in filhos:
            try:
                info = filho.stat(follow_symlinks=False)
            except OSError as erro:
                erros.append(f"{filho.path}: {erro}")
                continue
            entradas.append(_Entrada(filho.path, info.st_mtime, _tamanho(filho.path), info.st_ctime))
    entradas.sort(key=lambda entrada: entrada.mtime)
    return entradas


def _apagar(entrada: _Entrada) -> None:
    """Apaga uma entrada de primeiro nível sem seguir symlink."""
    if os.path.islink(entrada.caminho) or not os.path.isdir(entrada.caminho):
        os.unlink(entrada.caminho)
    else:
        shutil.rmtree(entrada.caminho)


def _marcador(casa: str) -> str:
    return os.path.join(casa, "Documents", ".ultra-dl", ".trash-auto-clean")


def _ultima_varredura(casa: str) -> float | None:
    try:
        return os.path.getmtime(_marcador(casa))
    except OSError:
        return None


def _gravar_marcador(casa: str, agora: float) -> None:
    """Atualiza o marcador; falha aqui nunca quebra a limpeza."""
    caminho = _marcador(casa)
    documentos = os.path.join(casa, "Documents")
    pasta = os.path.dirname(caminho)
    if os.path.islink(documentos) or os.path.islink(pasta):
        return  # marcador nunca atravessa symlink p/ fora da casa
    try:
        os.makedirs(pasta, exist_ok=True)
        with open(caminho, "a", encoding="utf-8"):
            pass
        os.utime(caminho, (agora, agora))
    except OSError:
        pass


def _espaco_livre(casa: str, injetado: int | None) -> int | None:
    if injetado is not None:
        return injetado
    try:
        return shutil.disk_usage(casa).free
    except OSError:
        return None


def _preparar(
    *,
    casa: str | None,
    env: Mapping[str, str] | None,
    sistema: str | None,
    habilitado: bool,
) -> tuple[str, Mapping[str, str], bool, list[str]]:
    lar = os.path.expanduser("~") if casa is None else casa
    ambiente: Mapping[str, str] = os.environ if env is None else env
    ligado = _habilitado_env(ambiente, habilitado)
    pastas: list[str] = []
    if _eh_ios(ambiente, sistema, lar):
        pastas = [c for c in _candidatos(lar) if _pasta_valida(c, lar)]
    return lar, ambiente, ligado, pastas


def inspecionar_lixeira(
    *,
    casa: str | None = None,
    env: Mapping[str, str] | None = None,
    sistema: str | None = None,
    habilitado: bool = True,
    retention_days: int = 7,
    max_size_mb: int = 1024,
) -> ResultadoLimpezaLixeira:
    """Só mede a lixeira (nunca apaga, nunca grava marcador)."""
    lar, ambiente, ligado, pastas = _preparar(casa=casa, env=env, sistema=sistema, habilitado=habilitado)
    resultado = ResultadoLimpezaLixeira(pastas=pastas, simulado=True)
    if not _eh_ios(ambiente, sistema, lar):
        resultado.motivo = "fora do iOS/a-Shell"
        return resultado
    if not ligado:
        resultado.motivo = "limpeza automática desligada"
    entradas = _entradas(pastas, resultado.erros)
    resultado.itens_restantes = len(entradas)
    resultado.bytes_restantes = sum(entrada.tamanho for entrada in entradas)
    if not resultado.motivo:
        resultado.motivo = "inspeção (nada apagado)"
    return resultado


def limpar_lixeira_automatica(
    *,
    casa: str | None = None,
    env: Mapping[str, str] | None = None,
    sistema: str | None = None,
    agora: float | None = None,
    forcar: bool = False,
    dry_run: bool = False,
    habilitado: bool = True,
    retention_days: int = 7,
    max_size_mb: int = 1024,
    espaco_livre: int | None = None,
    aviso: Callable[[int, int], None] | None = None,
) -> ResultadoLimpezaLixeira:
    """Varre a lixeira do a-Shell/iOS conforme retenção e teto.

    ``forcar`` ignora o throttle de 24h (``doctor --fix``/``cleanup``)
    mas não ignora ``habilitado``/env nem a graça de 1 hora do teto.
    ``dry_run`` calcula o que sairia sem apagar nem gravar marcador.
    ``aviso(itens, bytes)`` é chamado antes de apagar quando o volume
    é grande (demora provável), para a superfície humana não atrasar
    em silêncio. Nunca levanta por erro de entrada/marcador.
    """
    instante = time.time() if agora is None else agora
    lar, ambiente, ligado, pastas = _preparar(casa=casa, env=env, sistema=sistema, habilitado=habilitado)
    resultado = ResultadoLimpezaLixeira(pastas=pastas, simulado=dry_run)
    if not _eh_ios(ambiente, sistema, lar):
        resultado.motivo = "fora do iOS/a-Shell"
        return resultado
    if not ligado and not dry_run:
        # Desligada: nem varre nem apaga (força explícita também não
        # atropela a escolha; quem quer limpar liga de novo).
        resultado.motivo = "limpeza automática desligada"
        entradas = _entradas(pastas, resultado.erros)
        resultado.itens_restantes = len(entradas)
        resultado.bytes_restantes = sum(entrada.tamanho for entrada in entradas)
        return resultado
    if not dry_run and not forcar:
        ultima = _ultima_varredura(lar)
        if ultima is not None and instante - ultima < INTERVALO_SEGUNDOS:
            livre = _espaco_livre(lar, espaco_livre)
            if livre is None or livre >= LIMITE_ESPACO_LIVRE:
                resultado.motivo = "já varrida nas últimas 24h"
                entradas = _entradas(pastas, resultado.erros)
                resultado.itens_restantes = len(entradas)
                resultado.bytes_restantes = sum(entrada.tamanho for entrada in entradas)
                return resultado
            resultado.motivo = "espaço livre baixo"
    if forcar:
        resultado.motivo = "forçada"
    elif not resultado.motivo:
        resultado.motivo = "automática"

    entradas = _entradas(pastas, resultado.erros)
    limite_idade = instante - max(0, retention_days) * 86400.0
    teto = max(0, max_size_mb) * 1024**2
    total = sum(entrada.tamanho for entrada in entradas)

    # 1) Retenção: mais velho que o prazo sai -- mas nunca na
    # primeira hora após chegar à lixeira: mover preserva o mtime
    # antigo e atualiza o ctime, então ctime fresco é entrada
    # recém-movida (graça de recuperação, devin PR #89).
    sair: list[_Entrada] = []
    restantes: list[_Entrada] = []
    for entrada in entradas:
        if entrada.mtime < limite_idade and instante - entrada.ctime >= GRACA_SEGUNDOS:
            sair.append(entrada)
        else:
            restantes.append(entrada)
    # 2) Teto: mais antigas primeiro até caber, respeitando a graça.
    if teto:
        sobrando = total - sum(entrada.tamanho for entrada in sair)
        ainda: list[_Entrada] = []
        for entrada in restantes:  # já ordenadas da mais velha p/ nova
            if (
                sobrando > teto
                and instante - entrada.mtime >= GRACA_SEGUNDOS
                and instante - entrada.ctime >= GRACA_SEGUNDOS
            ):
                sair.append(entrada)
                sobrando -= entrada.tamanho
            else:
                ainda.append(entrada)
        restantes = ainda

    bytes_sair = sum(entrada.tamanho for entrada in sair)
    resultado.executou = True
    if dry_run:
        resultado.itens_removidos = len(sair)
        resultado.bytes_liberados = bytes_sair
        resultado.itens_restantes = len(restantes)
        resultado.bytes_restantes = total - bytes_sair
        if not ligado:
            resultado.motivo = "limpeza automática desligada (simulação)"
        return resultado

    if aviso is not None and sair and bytes_sair >= _LIMIAR_AVISO_BYTES:
        with contextlib.suppress(Exception):
            aviso(len(sair), bytes_sair)
    removidos = 0
    liberados = 0
    for entrada in sair:
        try:
            _apagar(entrada)
        except OSError as erro:
            resultado.erros.append(f"{entrada.caminho}: {erro}")
            restantes.append(entrada)
        else:
            removidos += 1
            liberados += entrada.tamanho
    resultado.itens_removidos = removidos
    resultado.bytes_liberados = liberados
    resultado.itens_restantes = len(restantes)
    resultado.bytes_restantes = total - liberados
    _gravar_marcador(lar, instante)
    return resultado
