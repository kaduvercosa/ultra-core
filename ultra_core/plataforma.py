"""Primitivas cross-platform do núcleo: Windows, macOS, Linux, iOS e Termux.

O que os programas irmãos não podem reinventar cada um do seu jeito:

- **comando em texto** (:func:`dividir_comando`/:func:`juntar_comando`):
  ``shlex`` POSIX come as barras de ``C:\\Users\\...`` e cita com aspa
  simples, que nem CMD nem PowerShell executam. No Windows vale a
  regra do ``CommandLineToArgvW`` (aspa dupla agrupa, barra só escapa
  aspa/barra antes de aspa) e a citação do ``list2cmdline``.
- **executável** (:func:`resolver_executavel`): ``%VAR%``/``~`` expandem
  e o ``PATHEXT`` (``.EXE``/``.BAT``/``.CMD``/``.COM``) entra na busca,
  com caminho entre aspas e espaço funcionando.
- **pastas nativas** (:func:`pasta_config_nativa` e irmãs): config no
  ``%APPDATA%`` (Windows), ``~/Library/Application Support`` (macOS),
  XDG (Linux), ``Documents/.ultra-dl`` (iOS/a-Shell) e ``~/.config``
  (Termux); cache no ``%LOCALAPPDATA%``/``~/Library/Caches``/XDG.
  Migração sem perda (:func:`migrar_arquivo_sem_perda`) copia o legado
  uma vez e nunca sobrescreve nem apaga a origem.
- **orçamento de caminho** (:func:`ajustar_caminho_total`): caminho
  total do Windows dentro de 260 caracteres e cada componente dentro
  de 255 **bytes** UTF-8 (emoji/fullwidth estoura contando caractere),
  truncando o componente mais longo e preservando a extensão.
- **colisão** (:func:`chave_colisao`/:func:`resolver_colisao`):
  ``Álbum.flac`` NFC, ``Álbum.flac`` NFD e ``álbum.FLAC`` são o mesmo
  arquivo no Windows/macOS -- a chave é NFC + ``casefold`` e a
  resolução ganha sufixo ``(2)``, ``(3)``... sem apagar nada.
- **terminal** (:func:`preparar_terminal`): UTF-8 nos fluxos e VT
  (``ENABLE_VIRTUAL_TERMINAL_PROCESSING``) no console do Windows, para
  cor/OSC 8 funcionarem no CMD/PowerShell antigos.
- **permissão privada** (:func:`aplicar_permissao_privada`): ``0600``
  no POSIX; no Windows, ACL via ``icacls`` quando viável (best-effort,
  falha nunca derruba a gravação).
- **notificação opt-in** (:func:`notificar`): só com ``habilitado``
  explícito; ``termux-notification``/``osascript``/``notify-send``/
  toast do PowerShell, sempre best-effort.
- **sinais** (:func:`sinais_encerramento`): SIGTERM/SIGINT viram
  callback (encerrar filho, gravar fila) em vez de morte órfã.

Tudo com parâmetros de simulação (``sistema``/``env``/``casa``/
``runner``) para o teste rodar no Linux provando o Windows/Termux.
Só biblioteca padrão (a-Shell/Termux sem compilar nada).
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import logging
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unicodedata
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import Any

from ultra_core._partida import eh_ios as _eh_ios

logger = logging.getLogger(__name__)

__all__ = [
    "LIMITE_CAMINHO_WINDOWS",
    "LIMITE_COMPONENTE_BYTES",
    "IndiceColisao",
    "ajustar_caminho_total",
    "aplicar_permissao_privada",
    "chave_colisao",
    "citar_argumento",
    "comando_notificacao",
    "detectar_dispositivo",
    "dividir_comando",
    "eh_windows",
    "estado_terminal",
    "exemplos_hooks",
    "expandir_caminho",
    "juntar_comando",
    "migrar_arquivo_sem_perda",
    "notificar",
    "pasta_cache_nativa",
    "pasta_config_nativa",
    "pasta_dados_nativa",
    "pasta_downloads_padrao",
    "preparar_terminal",
    "resolver_colisao",
    "resolver_executavel",
    "rotulo_dispositivo",
    "sinais_encerramento",
    "truncar_componente_bytes",
]

# MAX_PATH clássico do Windows (260 com o NUL): o orçamento do caminho
# TOTAL, não do componente -- base longa + álbum + faixa estoura mesmo
# com cada nome "curto". Componente: 255 bytes UTF-8 (ext4/APFS/NTFS).
LIMITE_CAMINHO_WINDOWS = 260
LIMITE_COMPONENTE_BYTES = 255

_PATHEXT_SEGURO = (".EXE", ".BAT", ".CMD", ".COM")

_ROTULOS_DISPOSITIVO = {
    "ios": "iOS/a-Shell",
    "termux": "Android/Termux",
    "windows": "Windows",
    "macos": "macOS",
    "linux": "Linux",
    "outro": "este dispositivo",
}


def eh_windows(sistema: str | None = None) -> bool:
    return (sys.platform if sistema is None else sistema).startswith("win")


def detectar_dispositivo(
    env: Mapping[str, str] | None = None,
    sistema: str | None = None,
    casa: str | None = None,
) -> str:
    """Dispositivo em uso: ios/termux/windows/macos/linux/outro.

    Sinais, nesta ordem: iOS/a-Shell (plataforma ``ios`` ou o container
    do app no ``HOME``), Android/Termux (``TERMUX_VERSION``, ``PREFIX``
    ou casa com ``com.termux``, plataforma ``android``), Windows, macOS
    e Linux pelo ``sys.platform``. Parâmetros são para simulação em
    teste; sem eles, lê o ambiente real.
    """
    ambiente = os.environ if env is None else env
    plataforma = sys.platform if sistema is None else sistema
    lar = os.path.expanduser("~") if casa is None else casa
    if _eh_ios(plataforma, lar):
        return "ios"
    prefixo = ambiente.get("PREFIX", "")
    if (
        plataforma == "android"
        or ambiente.get("TERMUX_VERSION")
        or "com.termux" in prefixo
        or "com.termux" in lar
    ):
        return "termux"
    if plataforma.startswith("win"):
        return "windows"
    if plataforma == "darwin":
        return "macos"
    if plataforma.startswith("linux"):
        return "linux"
    return "outro"


def rotulo_dispositivo(dispositivo: str) -> str:
    return _ROTULOS_DISPOSITIVO.get(dispositivo, _ROTULOS_DISPOSITIVO["outro"])


# ---------------------------------------------------------------------------
# Comando em texto: shlex POSIX x regra do Windows
# ---------------------------------------------------------------------------


def dividir_comando(texto: str, *, windows: bool | None = None) -> list[str]:
    """Divide ``texto`` em argv na regra do sistema alvo.

    POSIX: ``shlex.split``. Windows: regra do ``CommandLineToArgvW``
    simplificada -- espaço/tab separa, aspa dupla agrupa (e some),
    barra invertida só é escape antes de aspa ou de outra barra antes
    de aspa; ``C:\\Users\\Eduardo\\qdl.exe`` sai intacto e
    ``"C:\\Program Files\\qdl.exe" --flag "a b"`` vira 3 itens.
    Aspa sem par no Windows não levanta (o resto vira um argumento),
    igual ao sistema; no POSIX levanta ``ValueError`` (quem chama já
    trata como configuração inválida).
    """
    if not (eh_windows() if windows is None else windows):
        return shlex.split(texto)
    partes: list[str] = []
    atual: list[str] = []
    dentro_aspa = False
    tem_atual = False
    i = 0
    while i < len(texto):
        char = texto[i]
        if char == "\\":
            # Conta a sequência de barras: só escapa se vier aspa depois.
            j = i
            while j < len(texto) and texto[j] == "\\":
                j += 1
            barras = j - i
            if j < len(texto) and texto[j] == '"':
                atual.append("\\" * (barras // 2))
                if barras % 2:
                    atual.append('"')
                else:
                    dentro_aspa = not dentro_aspa
                tem_atual = True
                i = j + 1
            else:
                atual.append("\\" * barras)
                tem_atual = True
                i = j
            continue
        if char == '"':
            dentro_aspa = not dentro_aspa
            tem_atual = True
            i += 1
            continue
        if char in " \t" and not dentro_aspa:
            if tem_atual:
                partes.append("".join(atual))
                atual, tem_atual = [], False
            i += 1
            continue
        atual.append(char)
        tem_atual = True
        i += 1
    if tem_atual:
        partes.append("".join(atual))
    return partes


_METACARACTERES_CMD = set(" &|<>^;,=()[]{}!'\"`$")


def citar_argumento(argumento: str, *, windows: bool | None = None) -> str:
    """Um argumento citado para **colar** no shell do sistema alvo.

    No Windows não basta o ``list2cmdline`` (serialização para o
    parser do executável): URL com ``&`` sem aspas é cortada pelo CMD
    antes de chegar ao programa. Metacaractere do CMD força aspa
    dupla em volta, que é o que CMD e PowerShell respeitam.
    """
    if eh_windows() if windows is None else windows:
        if (
            not argumento
            or any(char in argumento for char in ' \t"')
            or any(char in _METACARACTERES_CMD for char in argumento)
        ):
            # Aspa em volta sempre que o CMD pode cortar (metacaractere,
            # mesmo com aspa literal dentro: R&B"90s"), escapando aspa
            # interna e dobrando barra antes de aspa/fecho para o
            # parser do executável ler o argumento inteiro.
            escapado = re.sub(r'(\\*)"', lambda m: m.group(1) * 2 + '\\"', argumento)
            barras_finais = len(argumento) - len(argumento.rstrip("\\"))
            return '"' + escapado + "\\" * barras_finais + '"'
        return subprocess.list2cmdline([argumento])
    return shlex.quote(argumento)


def juntar_comando(partes: Sequence[str], *, windows: bool | None = None) -> str:
    """Argv -> linha copiável no shell do sistema alvo (nunca aspa simples no Windows)."""
    if eh_windows() if windows is None else windows:
        return " ".join(citar_argumento(parte, windows=True) for parte in partes)
    return shlex.join(list(partes))


def expandir_caminho(
    texto: str,
    *,
    env: Mapping[str, str] | None = None,
    casa: str | None = None,
) -> str:
    """Expande ``~``, ``%VAR%`` e ``$VAR``/``${VAR}`` com o ambiente dado.

    Variável desconhecida fica como veio (não vira vazio e apaga meio
    caminho configurado). ``casa`` substitui o ``~`` na simulação.
    """
    ambiente = os.environ if env is None else env
    resultado = str(texto).strip()
    if casa is not None and (resultado == "~" or resultado.startswith(("~/", "~\\"))):
        resultado = casa + resultado[1:]
    else:
        resultado = os.path.expanduser(resultado)

    def _trocar(nome: str, original: str) -> str:
        return ambiente.get(nome, original)

    # %VAR% (Windows) e $VAR/${VAR} (POSIX/Termux), sem apagar o resto.
    saida: list[str] = []
    i = 0
    while i < len(resultado):
        char = resultado[i]
        if char == "%":
            fim = resultado.find("%", i + 1)
            if fim > i + 1:
                saida.append(_trocar(resultado[i + 1 : fim], resultado[i : fim + 1]))
                i = fim + 1
                continue
        if char == "$":
            if resultado[i + 1 : i + 2] == "{":
                fim = resultado.find("}", i + 2)
                if fim > i + 2:
                    saida.append(_trocar(resultado[i + 2 : fim], resultado[i : fim + 1]))
                    i = fim + 1
                    continue
            j = i + 1
            while j < len(resultado) and (resultado[j].isalnum() or resultado[j] == "_"):
                j += 1
            if j > i + 1:
                saida.append(_trocar(resultado[i + 1 : j], resultado[i:j]))
                i = j
                continue
        saida.append(char)
        i += 1
    return "".join(saida)


def resolver_executavel(
    nome: str,
    *,
    env: Mapping[str, str] | None = None,
    windows: bool | None = None,
    casa: str | None = None,
) -> str | None:
    """Caminho do executável ``nome`` ou ``None`` (nunca levanta).

    Com separador no nome, testa o caminho (expandido) e, no Windows,
    as extensões do ``PATHEXT`` seguro quando ele vem sem extensão.
    Nome pelado procura no ``PATH`` do ambiente dado -- no Windows
    também com ``.EXE``/``.BAT``/``.CMD``/``.COM`` (o ``qdl`` do pip é
    ``qdl.exe``; procurar só ``qdl`` dizia "não instalado"). No
    Windows, nome sem extensão só casa via ``PATHEXT``: arquivo
    pelado ao lado (sobra de clone/shebang) não é executável pelo
    ``cmd``/``CreateProcess`` e não pode sombrear o ``.exe``.
    """
    ambiente = os.environ if env is None else env
    win = eh_windows() if windows is None else windows
    bruto = expandir_caminho(str(nome).strip().strip('"'), env=ambiente, casa=casa)
    if not bruto:
        return None
    extensoes: tuple[str, ...] = ("",)
    if win:
        pathext = ambiente.get("PATHEXT", "")
        do_env = tuple(
            ext if ext.startswith(".") else f".{ext}"
            for ext in (parte.strip().upper() for parte in pathext.split(";"))
            if ext
        )
        seguras = tuple(ext for ext in do_env if ext in _PATHEXT_SEGURO) or _PATHEXT_SEGURO
        # Maiúscula e minúscula: no Windows o FS ignora caixa, na
        # simulação em Linux o arquivo qdl.exe precisa casar com .EXE.
        variantes = tuple(dict.fromkeys(var for ext in seguras for var in (ext.lower(), ext)))
        extensoes = variantes if not os.path.splitext(bruto)[1] else ("",)
    if os.path.sep in bruto or (win and ("\\" in bruto or "/" in bruto)):
        for ext in extensoes:
            candidato = bruto + ext
            if os.path.isfile(candidato):
                return candidato
        return None
    separador = ";" if win else os.pathsep
    for pasta in ambiente.get("PATH", "").split(separador):
        if not pasta:
            continue
        base = expandir_caminho(pasta, env=ambiente, casa=casa)
        for ext in extensoes:
            candidato = os.path.join(base, bruto + ext)
            if os.path.isfile(candidato) and (win or os.access(candidato, os.X_OK)):
                return candidato
    if not win and ambiente.get("PATH"):
        # PATH vazio no ambiente dado é "sem PATH", nunca o PATH real
        # do processo (o `or None` vazava para os.environ) nem o cwd
        # (which com path="" procura na pasta atual).
        return shutil.which(bruto, path=ambiente["PATH"])
    return None


# ---------------------------------------------------------------------------
# Pastas nativas por sistema
# ---------------------------------------------------------------------------


def _casa(env: Mapping[str, str], casa: str | None) -> str:
    if casa is not None:
        return casa
    return env.get("HOME") or env.get("USERPROFILE") or os.path.expanduser("~")


def pasta_config_nativa(
    app: str,
    *,
    env: Mapping[str, str] | None = None,
    sistema: str | None = None,
    casa: str | None = None,
    dispositivo: str | None = None,
) -> str:
    """Pasta de configuração nativa do ``app`` neste sistema.

    Windows ``%APPDATA%\\<app>``; macOS ``~/Library/Application
    Support/<app>``; Linux ``$XDG_CONFIG_HOME/<app>`` ou
    ``~/.config/<app>``; Termux ``~/.config/<app>`` (dentro do HOME do
    app, sobrevive sem ``termux-setup-storage``); iOS/a-Shell
    ``~/Documents/.<app>`` (o Documents é o que o usuário enxerga).
    """
    ambiente = os.environ if env is None else env
    aparelho = dispositivo or detectar_dispositivo(ambiente, sistema, casa)
    lar = _casa(ambiente, casa)
    if aparelho == "ios":
        return os.path.join(lar, "Documents", f".{app}")
    if aparelho == "windows":
        base = ambiente.get("APPDATA") or os.path.join(lar, "AppData", "Roaming")
        return os.path.join(base, app)
    if aparelho == "macos":
        return os.path.join(lar, "Library", "Application Support", app)
    if aparelho == "termux":
        return os.path.join(lar, ".config", app)
    xdg = ambiente.get("XDG_CONFIG_HOME", "").strip()
    return os.path.join(xdg or os.path.join(lar, ".config"), app)


def pasta_cache_nativa(
    app: str,
    *,
    env: Mapping[str, str] | None = None,
    sistema: str | None = None,
    casa: str | None = None,
    dispositivo: str | None = None,
) -> str:
    """Pasta de cache nativa (descartável, fora da config)."""
    ambiente = os.environ if env is None else env
    aparelho = dispositivo or detectar_dispositivo(ambiente, sistema, casa)
    lar = _casa(ambiente, casa)
    if aparelho == "ios":
        return os.path.join(lar, "Documents", f".{app}", "cache")
    if aparelho == "windows":
        base = ambiente.get("LOCALAPPDATA") or os.path.join(lar, "AppData", "Local")
        return os.path.join(base, app, "Cache")
    if aparelho == "macos":
        return os.path.join(lar, "Library", "Caches", app)
    if aparelho == "termux":
        return os.path.join(lar, ".cache", app)
    xdg = ambiente.get("XDG_CACHE_HOME", "").strip()
    return os.path.join(xdg or os.path.join(lar, ".cache"), app)


def pasta_dados_nativa(
    app: str,
    *,
    env: Mapping[str, str] | None = None,
    sistema: str | None = None,
    casa: str | None = None,
    dispositivo: str | None = None,
) -> str:
    """Pasta de dados nativa (estado que não é config nem cache)."""
    ambiente = os.environ if env is None else env
    aparelho = dispositivo or detectar_dispositivo(ambiente, sistema, casa)
    lar = _casa(ambiente, casa)
    if aparelho == "ios":
        return os.path.join(lar, "Documents", f".{app}")
    if aparelho == "windows":
        base = ambiente.get("LOCALAPPDATA") or os.path.join(lar, "AppData", "Local")
        return os.path.join(base, app)
    if aparelho == "macos":
        return os.path.join(lar, "Library", "Application Support", app)
    if aparelho == "termux":
        return os.path.join(lar, ".local", "share", app)
    xdg = ambiente.get("XDG_DATA_HOME", "").strip()
    return os.path.join(xdg or os.path.join(lar, ".local", "share"), app)


def pasta_downloads_padrao(
    *,
    env: Mapping[str, str] | None = None,
    sistema: str | None = None,
    casa: str | None = None,
    dispositivo: str | None = None,
) -> str:
    """Destino padrão de download neste dispositivo (só sugere, não cria).

    Termux: ``~/storage/shared/Download`` quando o
    ``termux-setup-storage`` já rodou (``~/storage`` existe), senão
    ``~/Downloads`` dentro do app. iOS: ``~/Documents``. Windows/macOS/
    Linux: ``~/Downloads`` (``XDG_DOWNLOAD_DIR`` manda no Linux).
    """
    ambiente = os.environ if env is None else env
    aparelho = dispositivo or detectar_dispositivo(ambiente, sistema, casa)
    lar = _casa(ambiente, casa)
    if aparelho == "ios":
        return os.path.join(lar, "Documents")
    if aparelho == "termux":
        if os.path.isdir(os.path.join(lar, "storage")):
            return os.path.join(lar, "storage", "shared", "Download")
        return os.path.join(lar, "Downloads")
    if aparelho == "linux":
        xdg = ambiente.get("XDG_DOWNLOAD_DIR", "").strip()
        if xdg:
            return expandir_caminho(xdg, env=ambiente, casa=lar)
    return os.path.join(lar, "Downloads")


def migrar_arquivo_sem_perda(origem: str, destino: str) -> bool:
    """Copia ``origem`` para ``destino`` uma vez, sem perder nada.

    Devolve ``True`` se copiou. Destino já existente manda (nunca
    sobrescreve), origem ausente é ``False``, e a origem **fica** onde
    estava (migração não apaga o legado: voltar atrás continua
    possível). Cópia atômica (temporário + ``os.replace`` + fsync) e
    privada (``0600``/ACL) quando viável, porque config pode guardar
    credencial.
    """
    if os.path.abspath(origem) == os.path.abspath(destino):
        return False
    if os.path.exists(destino) or not os.path.isfile(origem):
        return False
    pasta = os.path.dirname(os.path.abspath(destino))
    os.makedirs(pasta, exist_ok=True)
    fd, temporario = tempfile.mkstemp(prefix=".migracao.", dir=pasta)
    try:
        with os.fdopen(fd, "wb") as saida, open(origem, "rb") as entrada:
            shutil.copyfileobj(entrada, saida)
            saida.flush()
            os.fsync(saida.fileno())
        # Publica com link atômico que FALHA se o destino nasceu no
        # meio (outra sessão migrou e já atualizou a fila): replace
        # sobrescreveria o download recém-adicionado (devin-ai #34).
        try:
            os.link(temporario, destino)
        except FileExistsError:
            os.unlink(temporario)
            return False
        except OSError:
            if os.path.exists(destino):
                os.unlink(temporario)
                return False
            os.replace(temporario, destino)
        else:
            os.unlink(temporario)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporario)
        raise
    aplicar_permissao_privada(destino)
    return True


def aplicar_permissao_privada(
    caminho: str,
    *,
    sistema: str | None = None,
    env: Mapping[str, str] | None = None,
    runner: Callable[..., Any] | None = None,
) -> bool:
    """Restringe ``caminho`` ao dono: ``0600`` POSIX, ACL no Windows.

    Best-effort de propósito: ``False`` (sem permissão, sem
    ``icacls``, sem usuário) nunca derruba quem gravou -- o arquivo já
    está na pasta do usuário; a restrição é reforço, não portão.
    """
    if not eh_windows(sistema):
        try:
            os.chmod(caminho, 0o600)
            return True
        except OSError:
            return False
    ambiente = os.environ if env is None else env
    usuario = ambiente.get("USERNAME", "").strip()
    if not usuario:
        return False
    executar = runner or subprocess.run
    try:
        resultado = executar(
            ["icacls", caminho, "/inheritance:r", "/grant:r", f"{usuario}:F"],
            capture_output=True,
            text=True,
            # Saída do icacls não é interpretada (só o código): UTF-8
            # com replace nunca levanta decode no locale cp1252.
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return getattr(resultado, "returncode", 1) == 0


# ---------------------------------------------------------------------------
# Orçamento de caminho e colisão case-insensitive/NFC-NFD
# ---------------------------------------------------------------------------


def _bytes(texto: str) -> int:
    return len(texto.encode("utf-8"))


def _cortar_bytes(texto: str, limite: int) -> str:
    """Prefixo de ``texto`` com no máximo ``limite`` bytes UTF-8.

    Não parte caractere nem deixa marca combinante órfã no fim.
    """
    if limite <= 0:
        return ""
    cortado = texto.encode("utf-8")[:limite].decode("utf-8", errors="ignore")
    while cortado and unicodedata.combining(cortado[-1]):
        cortado = cortado[:-1]
    return cortado.rstrip(" .")


def truncar_componente_bytes(nome: str, limite: int = LIMITE_COMPONENTE_BYTES) -> str:
    """Componente dentro de ``limite`` bytes, preservando a extensão.

    Trunca no meio (``começo...fim``) para o fim do nome -- qualidade,
    ``[FLAC 24/96]``, versão -- continuar legível; nome já dentro do
    limite volta idêntico (NFC normalizado).
    """
    texto = unicodedata.normalize("NFC", str(nome))
    if _bytes(texto) <= limite:
        return texto
    raiz, ext = os.path.splitext(texto)
    if not ext or _bytes(ext) > 16 or raiz in ("", "."):
        raiz, ext = texto, ""
    orcamento = limite - _bytes(ext) - 3  # "..."
    if orcamento < 8:
        # Limite zero/negativo não admite nem o "_": devolve vazio em
        # vez de um componente maior que o orçamento pedido.
        return _cortar_bytes(texto, limite) or ("_" if limite >= 1 else "")
    inicio = _cortar_bytes(raiz, (orcamento * 2) // 3)
    resto = orcamento - _bytes(inicio)
    fim_bruto = raiz.encode("utf-8")[-resto:].decode("utf-8", errors="ignore") if resto > 0 else ""
    fim = fim_bruto.lstrip(" .")
    while fim and unicodedata.combining(fim[0]):
        fim = fim[1:]
    resultado = f"{inicio}...{fim}{ext}" if fim else f"{inicio}...{ext}"
    return resultado if _bytes(resultado) <= limite else _cortar_bytes(resultado, limite)


@functools.lru_cache(maxsize=8192)
def _chave_colisao_texto(caminho: str) -> str:
    texto = unicodedata.normalize("NFC", caminho).replace("\\", "/")
    return "/".join(parte.casefold() for parte in texto.split("/"))


def chave_colisao(caminho: str) -> str:
    """Chave de colisão: NFC + casefold, separador único.

    ``Álbum/01 - Música.flac`` em NFC, NFD ou caixa trocada produz a
    mesma chave -- é assim que Windows e macOS (APFS) enxergam os dois
    como um arquivo só. Cacheada (limitada): a mesma pasta/nome é
    conferida faixa a faixa num lote.
    """
    return _chave_colisao_texto(str(caminho))


class IndiceColisao:
    """Índice reutilizável de nomes ocupados para resolver colisões em lote.

    ``resolver_colisao`` solto reconstrói o conjunto de ocupados (e,
    sem ``existentes``, relê a pasta) a cada chamada: num álbum de
    100 faixas na mesma pasta são 100 ``listdir`` + 100 reconstruções
    do mesmo conjunto. O índice lê uma vez, resolve cada destino em
    O(1) amortizado e ``registrar``/``resolver_e_registrar`` faz o
    destino já escolhido contar como ocupado para o próximo -- sem
    isso, duas faixas novas de mesmo nome no mesmo lote resolveriam
    para o MESMO caminho livre.

    ``existentes``: nomes/caminhos já ocupados (gerador é consumido
    uma vez só). ``pasta``: lê os nomes da pasta uma vez (pasta
    ausente/ilegível = nenhum ocupado, como em ``resolver_colisao``).
    Sem nenhum dos dois, começa vazio e só ``registrar`` povoa.
    """

    def __init__(
        self,
        existentes: Iterable[str] | None = None,
        *,
        pasta: str | os.PathLike[str] | None = None,
    ) -> None:
        self._por_pasta = pasta is not None
        self._ocupados: set[str] = set()
        if pasta is not None:
            pasta_abs = os.path.abspath(os.fspath(pasta))
            try:
                nomes = os.listdir(pasta_abs)
            except OSError:
                # A pasta pode ter sido nomeada em NFD enquanto no
                # disco ela é NFC (ou o contrário em sistema que
                # distingue): tenta a outra grafia antes de concluir
                # que não há ocupados. A chave já normaliza, então
                # os nomes listados casam com o destino em NFC.
                pasta_nfc = unicodedata.normalize("NFC", pasta_abs)
                try:
                    nomes = os.listdir(pasta_nfc) if pasta_nfc != pasta_abs else []
                except OSError:
                    nomes = []
            self._ocupados = {chave_colisao(os.path.join(pasta_abs, nome)) for nome in nomes}
        elif existentes is not None:
            for item in existentes:
                self._ocupados.add(chave_colisao(item))
                self._ocupados.add(chave_colisao(os.path.basename(item)))

    def registrar(self, caminho: str) -> None:
        """Marca ``caminho`` como ocupado para as próximas resoluções."""
        if self._por_pasta:
            self._ocupados.add(chave_colisao(os.path.abspath(str(caminho))))
        else:
            self._ocupados.add(chave_colisao(caminho))
            self._ocupados.add(chave_colisao(os.path.basename(str(caminho))))

    def ocupado(self, caminho: str) -> bool:
        """``caminho`` colide com algum nome já ocupado/registrado?"""
        destino = unicodedata.normalize("NFC", str(caminho))
        if self._por_pasta:
            return chave_colisao(os.path.abspath(destino)) in self._ocupados
        return bool({chave_colisao(destino), chave_colisao(os.path.basename(destino))} & self._ocupados)

    def resolver(self, caminho: str) -> str:
        """``caminho`` livre de colisão (mesma regra de ``resolver_colisao``).

        Não registra o resultado: duas chamadas iguais devolvem o
        mesmo caminho. Em lote, use :meth:`resolver_e_registrar`.
        """
        destino = unicodedata.normalize("NFC", str(caminho))
        if not self.ocupado(destino):
            return destino
        raiz, ext = os.path.splitext(destino)
        pasta, nome_raiz = os.path.split(raiz)
        for numero in range(2, 1000):
            sufixo = f" ({numero})"
            # O sufixo não pode estourar o teto de bytes do componente:
            # corta a raiz (nunca o sufixo nem a extensão) e só então
            # confere a colisão do candidato final, já cortado.
            orcamento = LIMITE_COMPONENTE_BYTES - _bytes(sufixo) - _bytes(ext)
            if orcamento < 1:  # "extensão" gigante: o teto de bytes manda
                nome = truncar_componente_bytes(f"{nome_raiz}{sufixo}{ext}")
            else:
                nome = f"{_cortar_bytes(nome_raiz, orcamento)}{sufixo}{ext}"
            candidato = os.path.join(pasta, nome) if pasta else nome
            # ocupado() aplica a MESMA regra do destino inicial
            # (absoluto no índice por pasta; nome pelado no índice
            # por existentes). Conferir o candidato relativo cru
            # contra ocupados absolutos deixava duas faixas do lote
            # caírem no mesmo " (2)".
            if not self.ocupado(candidato):
                return candidato
        sufixo = f" ({uuid.uuid4().hex[:8]})"
        orcamento = LIMITE_COMPONENTE_BYTES - _bytes(sufixo) - _bytes(ext)
        if orcamento < 1:
            nome = truncar_componente_bytes(f"{nome_raiz}{sufixo}{ext}")
        else:
            nome = f"{_cortar_bytes(nome_raiz, orcamento)}{sufixo}{ext}"
        return os.path.join(pasta, nome) if pasta else nome

    def resolver_e_registrar(self, caminho: str) -> str:
        """Resolve e já registra o resultado como ocupado (lote)."""
        resolvido = self.resolver(caminho)
        self.registrar(resolvido)
        return resolvido


def resolver_colisao(
    caminho: str,
    existentes: Iterable[str] | None = None,
) -> str:
    """``caminho`` livre de colisão case-insensitive/NFC-NFD.

    Sem colisão devolve o caminho (NFC). Colidindo com nome diferente
    só por caixa/acentuação -- ou com ele mesmo -- ganha `` (2)``,
    `` (3)``... antes da extensão. ``existentes`` é a lista de nomes
    já ocupados (caminhos completos ou só nomes do mesmo nível); sem
    ela, lê a pasta do destino quando ela existe. Para vários
    destinos na mesma pasta, :class:`IndiceColisao` lê uma vez só.
    """
    if existentes is None:
        # O destino devolvido é NFC, então é a pasta NFC que tem de
        # ser listada: caminho em NFD listava a pasta errada em
        # sistema que distingue as grafias e não via o arquivo que
        # já existe no destino NFC.
        pasta = os.path.dirname(os.path.abspath(unicodedata.normalize("NFC", str(caminho))))
        return IndiceColisao(pasta=pasta).resolver(caminho)
    return IndiceColisao(existentes).resolver(caminho)


def ajustar_caminho_total(
    base: str,
    relativo: str,
    *,
    limite_total: int | None = None,
    sistema: str | None = None,
    limite_componente: int = LIMITE_COMPONENTE_BYTES,
) -> str:
    """Caminho final ``base/relativo`` dentro do orçamento do sistema.

    Cada componente do relativo cabe em ``limite_componente`` bytes;
    no Windows (ou com ``limite_total`` dado) o caminho **total** cabe
    em 260 caracteres, truncando primeiro o componente relativo mais
    longo (extensão do arquivo preservada). Base sozinha maior que o
    orçamento é ``ValueError`` claro -- truncar a base mandaria o
    download para outra pasta sem avisar.
    """
    win = eh_windows(sistema)
    teto = limite_total if limite_total is not None else (LIMITE_CAMINHO_WINDOWS if win else None)
    base_limpa = str(base).rstrip("/\\") or str(base)
    partes = [
        truncar_componente_bytes(parte, limite_componente)
        for parte in str(relativo).replace("\\", "/").split("/")
        if parte not in ("", ".")
    ]
    if not partes:
        return base_limpa
    separador = "\\" if win else os.path.sep

    def montar() -> str:
        return separador.join([base_limpa, *partes])

    if teto is None:
        return montar()
    if len(base_limpa) + 1 + len(partes) > teto:
        raise ValueError(
            f"pasta base longa demais para o limite de {teto} caracteres: {base_limpa!r} "
            f"({len(base_limpa)} caracteres); escolha uma pasta mais curta"
        )
    while len(montar()) > teto:
        # Trunca o componente relativo mais longo (em caracteres, que é
        # a unidade do limite total), um passo por vez. Cada passo tem
        # de encolher o componente em caracteres -- sem isso o laço
        # gira para sempre recalculando o mesmo caminho (componente
        # multibyte com ponto: preservar a "extensão" longa fazia o
        # corte forçado sair igual ou maior que o original).
        # Piso de cada componente: o último reserva 1 caractere de
        # nome + a extensão curta (.flac) -- cortar a faixa até
        # perder a extensão quando a pasta ainda pode ceder é erro.
        def piso(indice_parte: int) -> int:
            if indice_parte != len(partes) - 1:
                return 1
            raiz_parte, ext_parte = os.path.splitext(partes[indice_parte])
            if ext_parte and raiz_parte and _bytes(ext_parte) <= 16:
                return 1 + len(ext_parte)
            return 1

        candidatos = [i for i in range(len(partes)) if len(partes[i]) > piso(i)]
        if not candidatos:
            raise ValueError(
                f"caminho não cabe em {teto} caracteres mesmo truncando: {montar()!r}; "
                "escolha uma pasta base mais curta"
            )
        indice = max(candidatos, key=lambda i: len(partes[i]) - piso(i))
        atual = partes[indice]
        excesso = len(montar()) - teto
        raiz, ext = os.path.splitext(atual)
        ext_curta = bool(ext and raiz and _bytes(ext) <= 16)
        novo_limite_bytes = max(8, _bytes(atual) - excesso)
        novo = truncar_componente_bytes(atual, novo_limite_bytes)
        # O passo em bytes também não pode furar o piso nem comer a
        # extensão da faixa: se furar, o corte forçado abaixo decide.
        if (
            len(novo) >= len(atual)
            or len(novo) < piso(indice)
            or (indice == len(partes) - 1 and ext_curta and not novo.endswith(ext))
        ):
            # Bytes x caracteres: força redução estrita em caracteres.
            # Extensão curta de verdade (.flac) é preservada quando
            # isso encolhe; sufixo de pasta pontuada (raiz de 1
            # caractere) não é extensão e cai no corte genérico.
            alvo = max(piso(indice), len(atual) - excesso)
            novo = ""
            if ext_curta:
                corte = alvo - len(ext) - 3
                candidato = f"{raiz[:corte]}...{ext}" if corte >= 1 else ""
                minimo = raiz[: max(1, alvo - len(ext))] + ext
                if candidato and len(candidato) < len(atual):
                    novo = candidato
                elif len(minimo) < len(atual):
                    novo = minimo
            if not novo:
                corte = max(1, alvo - 3)
                novo = f"{atual[:corte]}..."
                if len(novo) >= len(atual):
                    novo = atual[: max(1, alvo)]
        if len(novo) >= len(atual):  # rede de segurança: nunca girar
            raise ValueError(
                f"caminho não cabe em {teto} caracteres mesmo truncando: {montar()!r}; "
                "escolha uma pasta base mais curta"
            )
        partes[indice] = novo
    return montar()


# ---------------------------------------------------------------------------
# Terminal: UTF-8 + VT no Windows
# ---------------------------------------------------------------------------


def _habilitar_vt_windows() -> bool:
    """Liga ``ENABLE_VIRTUAL_TERMINAL_PROCESSING`` no console (best-effort)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        for handle_id in (-11, -12):  # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
            handle = kernel32.GetStdHandle(handle_id)
            modo = ctypes.c_ulong()
            if kernel32.GetConsoleMode(handle, ctypes.byref(modo)):
                kernel32.SetConsoleMode(handle, modo.value | 0x0004)
        return True
    except Exception:  # sem console/ctypes: cor degrada, nunca quebra
        return False


def preparar_terminal(
    *,
    sistema: str | None = None,
    fluxos: Sequence[Any] | None = None,
    habilitar_vt: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """UTF-8 nos fluxos e VT no Windows; devolve o estado aplicado.

    ``errors="replace"``: caractere fora do encoding vira ``?`` em vez
    de derrubar o comando com ``UnicodeEncodeError`` (o clássico do
    CMD em cp1252 com ``✔``/emoji). Idempotente e best-effort.
    """
    win = eh_windows(sistema)
    vt = False
    if win:
        vt = (habilitar_vt or _habilitar_vt_windows)()
    utf8 = True
    for fluxo in fluxos if fluxos is not None else (sys.stdout, sys.stderr):
        reconfigurar = getattr(fluxo, "reconfigure", None)
        if reconfigurar is None:
            continue
        try:
            reconfigurar(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            utf8 = False
    return {"windows": win, "vt": vt, "utf8": utf8}


def estado_terminal(
    *,
    env: Mapping[str, str] | None = None,
    sistema: str | None = None,
    fluxo: Any = None,
) -> dict[str, Any]:
    """Estado do terminal para o doctor (sem tocar em nada)."""
    ambiente = os.environ if env is None else env
    saida = sys.stdout if fluxo is None else fluxo
    encoding = str(getattr(saida, "encoding", "") or "")
    return {
        "tty": bool(getattr(saida, "isatty", lambda: False)()),
        "encoding": encoding,
        "utf8": encoding.lower().replace("-", "") == "utf8",
        "no_color": "NO_COLOR" in ambiente,
        "term": ambiente.get("TERM", ""),
        "vt": bool(
            ambiente.get("WT_SESSION")
            or ambiente.get("ANSICON")
            or ambiente.get("TERM_PROGRAM")
            or not eh_windows(sistema)
        ),
    }


# ---------------------------------------------------------------------------
# Notificação opt-in e sinais
# ---------------------------------------------------------------------------


def comando_notificacao(
    titulo: str,
    mensagem: str,
    *,
    dispositivo: str | None = None,
    env: Mapping[str, str] | None = None,
    sistema: str | None = None,
    casa: str | None = None,
) -> list[str] | None:
    """Comando de notificação do dispositivo, ou ``None`` sem rota."""
    aparelho = dispositivo or detectar_dispositivo(env, sistema, casa)
    if aparelho == "termux":
        return ["termux-notification", "--title", titulo, "--content", mensagem]
    if aparelho == "macos":
        seguro = mensagem.replace('"', "'")
        titulo_seguro = titulo.replace('"', "'")
        return ["osascript", "-e", f'display notification "{seguro}" with title "{titulo_seguro}"']
    if aparelho == "linux":
        return ["notify-send", titulo, mensagem]
    if aparelho == "windows":
        script = (
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
            "ContentType = WindowsRuntime] > $null; "
            "$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
            "[Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
            "$textos = $xml.GetElementsByTagName('text'); "
            "$textos.Item(0).AppendChild($xml.CreateTextNode('" + titulo.replace("'", "''") + "')) > $null; "
            "$textos.Item(1).AppendChild($xml.CreateTextNode('"
            + mensagem.replace("'", "''")
            + "')) > $null; "
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('ultra-dl')"
            ".Show([Windows.UI.Notifications.ToastNotification]::new($xml))"
        )
        return ["powershell", "-NoProfile", "-Command", script]
    return None


def notificar(
    titulo: str,
    mensagem: str,
    *,
    habilitado: bool = False,
    dispositivo: str | None = None,
    env: Mapping[str, str] | None = None,
    runner: Callable[..., Any] | None = None,
) -> bool:
    """Notifica **só** com opt-in explícito; falha nunca levanta."""
    if not habilitado:
        return False
    comando = comando_notificacao(titulo, mensagem, dispositivo=dispositivo, env=env)
    if comando is None:
        return False
    executar = runner or subprocess.run
    try:
        resultado = executar(
            comando,
            capture_output=True,
            text=True,
            # Saída não interpretada (só o código): UTF-8/replace não
            # levanta decode sob locale cp1252 do Windows.
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return getattr(resultado, "returncode", 1) == 0


@contextlib.contextmanager
def sinais_encerramento(
    callback: Callable[[int], None],
    *,
    sinais: Sequence[int] | None = None,
) -> Iterator[None]:
    """SIGTERM/SIGINT chamam ``callback(sinal)`` durante o bloco.

    Fora da thread principal (ou sem o sinal no sistema) vira no-op:
    quem chama não precisa testar onde está. Ao sair, mesmo com
    exceção, restaura o handler anterior de cada sinal -- callable,
    ``SIG_DFL`` ou ``SIG_IGN``, como estava -- mas só se o handler
    instalado ainda for o deste bloco: se quem rodou dentro trocou o
    handler, a troca é de quem trocou e não é atropelada pela
    restauração.
    """
    # Sem duplicata: instalar duas vezes guardaria o próprio _handler
    # como "anterior" na segunda e a restauração o deixaria vazado.
    alvos = list(dict.fromkeys(sinais)) if sinais is not None else [signal.SIGTERM, signal.SIGINT]
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    anteriores: dict[int, Any] = {}

    def _handler(numero: int, _frame: Any) -> None:
        callback(numero)

    try:
        for numero in alvos:
            with contextlib.suppress(OSError, ValueError, AttributeError):
                anteriores[numero] = signal.signal(numero, _handler)
        yield
    finally:
        for numero, anterior in anteriores.items():
            with contextlib.suppress(OSError, ValueError, AttributeError):
                if signal.getsignal(numero) is not _handler:
                    continue  # troca feita dentro do bloco: respeita
                # Anterior None = handler posto fora do Python (C):
                # não há como repô-lo pela API; SIG_DFL ao menos não
                # deixa o _handler vazado engolindo o sinal depois.
                signal.signal(numero, signal.SIG_DFL if anterior is None else anterior)


def exemplos_hooks() -> str:
    """Exemplos de hook por shell (PowerShell, CMD, bash/zsh, Termux)."""
    return "\n".join(
        [
            "Hooks são comandos seus rodados ao fim de cada item; o programa",
            "passa o caminho e o estado por variáveis de ambiente",
            "(ULTRA_EVENTO, ULTRA_CAMINHO, ULTRA_PROGRAMA) e nunca por",
            "interpolação na linha de comando.",
            "",
            "PowerShell (Windows):",
            "  $env:ULTRA_HOOK = 'powershell -NoProfile -Command "
            '"Add-Content $HOME\\ultra.log $env:ULTRA_CAMINHO"\'',
            "",
            "CMD (Windows):",
            '  set ULTRA_HOOK=cmd /c echo %ULTRA_CAMINHO% >> "%USERPROFILE%\\ultra.log"',
            "",
            "bash/zsh (macOS/Linux):",
            '  export ULTRA_HOOK=\'printf "%s\\n" "$ULTRA_CAMINHO" >> ~/ultra.log\'',
            "",
            "Termux (Android, com Termux:API):",
            "  export ULTRA_HOOK='termux-notification --title ultra-dl --content \"$ULTRA_CAMINHO\"'",
            "",
            "Caminho com espaço/aspas vai só na variável: hook que monta",
            "comando com $ULTRA_CAMINHO entre aspas no texto quebra no",
            "primeiro álbum com aspa no nome.",
        ]
    )


def hash_chave(chave: str) -> str:
    """Hash estável de uma chave (nome de arquivo de cache)."""
    return hashlib.sha256(chave.encode("utf-8")).hexdigest()
