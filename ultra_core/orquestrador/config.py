"""Configuração do orquestrador: INI próprio, perfis e pasta nativa.

Pasta nativa de cada sistema (``ultra_core.plataforma``): iOS/a-Shell
``Documents/.ultra-dl``, Windows ``%APPDATA%\\ultra-dl``, macOS
``~/Library/Application Support/ultra-dl``, Linux XDG
(``~/.config/ultra-dl``), Termux ``~/.config/ultra-dl``. O legado
``~/.config/ultra-dl/config.ini`` do Windows/macOS migra uma vez sem
perda (cópia atômica, origem fica) na primeira leitura. Só guarda
preferências de roteamento (nunca credencial: login continua em cada
programa). ``ULTRA_DL_CONFIG_DIR`` continua mandando em tudo.
"""

from __future__ import annotations

import configparser
import os
import sys
from dataclasses import dataclass, field

from ultra_core.auxiliares.arquivos import atomic_writer
from ultra_core.orquestrador.exceptions import ErroUso
from ultra_core.orquestrador.referencia import PROGRAMAS
from ultra_core.plataforma import (
    detectar_dispositivo,
    dividir_comando,
    expandir_caminho,
    migrar_arquivo_sem_perda,
    pasta_config_nativa,
)

ENV_CONFIG_DIR = "ULTRA_DL_CONFIG_DIR"
ENV_PERFIL = "ULTRA_DL_PERFIL"

CHAVES = (
    "accent_color",
    "programa_padrao",
    "isrc_padrao",
    "id_padrao",
    "executavel_qobuz",
    "executavel_tidal",
    "executavel_deezer",
    "flags_qobuz",
    "flags_tidal",
    "flags_deezer",
    "notificar",
    "trash_auto_clean",
    "trash_retention_days",
    "trash_max_size_mb",
)

_PADROES = {
    "accent_color": "95;168;211",
    "programa_padrao": "",
    "isrc_padrao": "",
    "id_padrao": "",
    "executavel_qobuz": "",
    "executavel_tidal": "",
    "executavel_deezer": "",
    "flags_qobuz": "",
    "flags_tidal": "",
    "flags_deezer": "",
    # Notificação de fim de fila: opt-in explícito (true), padrão não.
    "notificar": "",
    # Lixeira do a-Shell/iOS: mesmos nomes/defaults das chaves comuns
    # (ultra_core.configuracao); o udl varre antes de delegar e no
    # doctor. ULTRA_TRASH_AUTO_CLEAN=0/1 sobrescreve o ligado.
    "trash_auto_clean": "true",
    "trash_retention_days": "7",
    "trash_max_size_mb": "1024",
}


def eh_ios() -> bool:
    casa = os.path.expanduser("~")
    return (
        sys.platform in ("ios", "darwin")
        and "/Containers/Data/Application/" in casa
        and os.path.isdir(os.path.join(casa, "Documents"))
    )


def pasta_config_legada() -> str:
    """Onde a config morava antes da pasta nativa (Windows/macOS)."""
    return os.path.join(os.path.expanduser("~"), ".config", "ultra-dl")


def pasta_config() -> str:
    env = os.environ.get(ENV_CONFIG_DIR, "").strip()
    if env:
        return os.path.normpath(expandir_caminho(env))
    dispositivo = "ios" if eh_ios() else detectar_dispositivo()
    return pasta_config_nativa("ultra-dl", dispositivo=dispositivo)


def migrar_config_legada() -> bool:
    """Copia o ``config.ini`` legado para a pasta nativa, sem perda.

    Só quando a pasta nativa difere da legada, o destino ainda não
    existe e a origem existe; a origem fica onde estava. Com
    ``ULTRA_DL_CONFIG_DIR`` não migra (pasta escolhida pelo usuário).
    """
    if os.environ.get(ENV_CONFIG_DIR, "").strip():
        return False
    # config.ini E fila.json: migrar só o INI deixava os downloads
    # pendentes no legado e a fila nova nascia vazia (devin-ai PR #34).
    migrou = False
    for nome in ("config.ini", "fila.json"):
        destino = os.path.join(pasta_config(), nome)
        origem = os.path.join(pasta_config_legada(), nome)
        try:
            migrou = migrar_arquivo_sem_perda(origem, destino) or migrou
        except OSError:
            continue
    return migrou


def caminho_config() -> str:
    return os.path.join(pasta_config(), "config.ini")


def caminho_fila() -> str:
    """``fila.json`` antigo do udl (fonte de migração, backup).

    A fila de verdade é a única compartilhada
    (:func:`caminho_fila_compartilhada`); o arquivo antigo só é lido
    pela migração de ``ultra_core.fila`` e fica como backup marcado.
    """
    migrar_config_legada()
    return os.path.join(pasta_config(), "fila.json")


def caminho_fila_compartilhada() -> str:
    """Pasta da fila única compartilhada (udl + Qobuz + Tidal)."""
    from ultra_core.fila import diretorio_padrao

    return diretorio_padrao()


@dataclass
class Config:
    valores: dict[str, str] = field(default_factory=lambda: dict(_PADROES))
    perfil: str = ""
    caminho: str = ""

    def __getitem__(self, chave: str) -> str:
        return self.valores.get(chave, "")

    def flags(self, programa: str) -> list[str]:
        # Regra do sistema: no Windows, flag com caminho
        # C:\\...\\pasta não pode perder as barras para o shlex POSIX.
        bruto = self.valores.get(f"flags_{programa}", "")
        try:
            return dividir_comando(bruto)
        except ValueError:
            return bruto.split()

    @property
    def notificar(self) -> bool:
        return self.valores.get("notificar", "").strip().lower() in ("true", "1", "yes", "on")


def _parser(caminho: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    if os.path.isfile(caminho):
        parser.read(caminho, encoding="utf-8")
    return parser


def perfis_disponiveis(caminho: str | None = None) -> list[str]:
    parser = _parser(caminho or caminho_config())
    return sorted(secao.split(":", 1)[1] for secao in parser.sections() if secao.startswith("perfil:"))


def ler_config(perfil: str = "", caminho: str | None = None) -> Config:
    if caminho is None:
        migrar_config_legada()
    caminho = caminho or caminho_config()
    perfil = perfil or os.environ.get(ENV_PERFIL, "").strip()
    parser = _parser(caminho)
    valores = dict(_PADROES)
    for secao in ("geral", f"perfil:{perfil}" if perfil else ""):
        if secao and parser.has_section(secao):
            for chave in CHAVES:
                if parser.has_option(secao, chave):
                    valores[chave] = parser.get(secao, chave).strip()
    if perfil and not parser.has_section(f"perfil:{perfil}"):
        raise ErroUso(
            f"perfil {perfil!r} não existe em {caminho} (crie com: udl config set --perfil NOME chave valor)"
        )
    return Config(valores=valores, perfil=perfil, caminho=caminho)


def gravar(chave: str, valor: str, *, perfil: str = "", caminho: str | None = None) -> str:
    if chave not in CHAVES:
        raise ErroUso(f"chave desconhecida: {chave!r} (válidas: {', '.join(CHAVES)})")
    if chave == "trash_auto_clean" and valor.strip().lower() not in (
        "true",
        "false",
        "1",
        "0",
        "yes",
        "no",
        "on",
        "off",
    ):
        raise ErroUso(f"trash_auto_clean inválido: {valor!r} (use true ou false)")
    if chave in ("trash_retention_days", "trash_max_size_mb"):
        teto = 365 if chave == "trash_retention_days" else 1048576
        try:
            numero = int(valor.strip())
        except ValueError:
            raise ErroUso(f"{chave} inválido: {valor!r} (use um número inteiro)") from None
        if not 0 <= numero <= teto:
            raise ErroUso(f"{chave} inválido: {valor!r} (use de 0 a {teto})")
        valor = str(numero)
    if chave in ("programa_padrao", "isrc_padrao", "id_padrao") and valor:
        if valor.strip().lower() not in PROGRAMAS:
            raise ErroUso(f"{chave} inválido: {valor!r} (use qobuz, tidal, deezer ou vazio)")
        valor = valor.strip().lower()
    if caminho is None:
        migrar_config_legada()
    caminho = caminho or caminho_config()
    parser = _parser(caminho)
    secao = f"perfil:{perfil}" if perfil else "geral"
    if not parser.has_section(secao):
        parser.add_section(secao)
    parser.set(secao, chave, valor)
    with atomic_writer(caminho, "w", privada=True) as arquivo:
        parser.write(arquivo)
    return caminho
