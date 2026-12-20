"""Configuração do orquestrador: INI próprio, perfis e caminhos iOS.

Mesmo desenho dos irmãos: no iOS/a-Shell mora em
``Documents/.ultra-dl/config.ini``; fora dele, em
``~/.config/ultra-dl/config.ini``. Só guarda preferências de
roteamento (nunca credencial: login continua em cada programa).
"""

from __future__ import annotations

import configparser
import os
import shlex
import sys
from dataclasses import dataclass, field

from ultra_core.orquestrador.exceptions import ErroUso
from ultra_core.orquestrador.referencia import PROGRAMAS

ENV_CONFIG_DIR = "ULTRA_DL_CONFIG_DIR"
ENV_PERFIL = "ULTRA_DL_PERFIL"

CHAVES = (
    "accent_color",
    "programa_padrao",
    "isrc_padrao",
    "id_padrao",
    "executavel_qobuz",
    "executavel_tidal",
    "flags_qobuz",
    "flags_tidal",
)

_PADROES = {
    "accent_color": "95;168;211",
    "programa_padrao": "",
    "isrc_padrao": "",
    "id_padrao": "",
    "executavel_qobuz": "",
    "executavel_tidal": "",
    "flags_qobuz": "",
    "flags_tidal": "",
}


def eh_ios() -> bool:
    casa = os.path.expanduser("~")
    return (
        sys.platform in ("ios", "darwin")
        and "/Containers/Data/Application/" in casa
        and os.path.isdir(os.path.join(casa, "Documents"))
    )


def pasta_config() -> str:
    env = os.environ.get(ENV_CONFIG_DIR, "").strip()
    if env:
        return os.path.normpath(os.path.expanduser(env))
    if eh_ios():
        return os.path.join(os.path.expanduser("~/Documents"), ".ultra-dl")
    return os.path.join(os.path.expanduser("~"), ".config", "ultra-dl")


def caminho_config() -> str:
    return os.path.join(pasta_config(), "config.ini")


def caminho_fila() -> str:
    return os.path.join(pasta_config(), "fila.json")


@dataclass
class Config:
    valores: dict[str, str] = field(default_factory=lambda: dict(_PADROES))
    perfil: str = ""
    caminho: str = ""

    def __getitem__(self, chave: str) -> str:
        return self.valores.get(chave, "")

    def flags(self, programa: str) -> list[str]:
        bruto = self.valores.get(f"flags_{programa}", "")
        try:
            return shlex.split(bruto)
        except ValueError:
            return bruto.split()


def _parser(caminho: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    if os.path.isfile(caminho):
        parser.read(caminho, encoding="utf-8")
    return parser


def perfis_disponiveis(caminho: str | None = None) -> list[str]:
    parser = _parser(caminho or caminho_config())
    return sorted(
        secao.split(":", 1)[1] for secao in parser.sections() if secao.startswith("perfil:")
    )


def ler_config(perfil: str = "", caminho: str | None = None) -> Config:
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
            f"perfil {perfil!r} não existe em {caminho} "
            "(crie com: udl config set --perfil NOME chave valor)"
        )
    return Config(valores=valores, perfil=perfil, caminho=caminho)


def gravar(chave: str, valor: str, *, perfil: str = "", caminho: str | None = None) -> str:
    if chave not in CHAVES:
        raise ErroUso(f"chave desconhecida: {chave!r} (válidas: {', '.join(CHAVES)})")
    if chave in ("programa_padrao", "isrc_padrao", "id_padrao") and valor:
        if valor.strip().lower() not in PROGRAMAS:
            raise ErroUso(f"{chave} inválido: {valor!r} (use qobuz, tidal ou vazio)")
        valor = valor.strip().lower()
    caminho = caminho or caminho_config()
    parser = _parser(caminho)
    secao = f"perfil:{perfil}" if perfil else "geral"
    if not parser.has_section(secao):
        parser.add_section(secao)
    parser.set(secao, chave, valor)
    os.makedirs(os.path.dirname(caminho) or ".", exist_ok=True)
    temporario = caminho + ".tmp"
    with open(temporario, "w", encoding="utf-8") as arquivo:
        parser.write(arquivo)
    os.chmod(temporario, 0o600)
    os.replace(temporario, caminho)
    return caminho
