"""Criptografia autenticada para dados e arquivos pertencentes ao usuário.

Formato versionado: magic(9) + salt(16) + nonce(12) + AES-256-GCM(ciphertext).
A chave é derivada da senha com scrypt. A autenticação GCM detecta senha
incorreta e qualquer alteração no conteúdo. Não implementa nem expõe
protocolos de DRM ou descriptografia de streams de serviços terceiros.

Requer o extra opcional ``cryptography``; o núcleo continua instalável sem
bibliotecas compiladas ou dependências criptográficas adicionais.
"""

from __future__ import annotations

import os
from typing import Final

_MAGIC: Final[bytes] = b"ULTRACRY\x01"
_SALT_BYTES: Final[int] = 16
_NONCE_BYTES: Final[int] = 12
_KEY_BYTES: Final[int] = 32
_SCRYPT_N: Final[int] = 1 << 14
_SCRYPT_R: Final[int] = 8
_SCRYPT_P: Final[int] = 1


class ErroCriptografia(ValueError):
    """Senha incorreta, envelope inválido ou conteúdo adulterado."""


def _aesgcm():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:  # pragma: no cover - depende do extra instalado
        raise RuntimeError(
            "recurso criptográfico indisponível; instale ultra-core[security]"
        ) from exc
    return AESGCM


def _senha_bytes(senha: str | bytes) -> bytes:
    valor = senha.encode("utf-8") if isinstance(senha, str) else bytes(senha)
    if not valor:
        raise ValueError("a senha não pode ser vazia")
    return valor


def _derivar_chave(senha: str | bytes, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    return Scrypt(
        salt=salt,
        length=_KEY_BYTES,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
    ).derive(_senha_bytes(senha))


def criptografar(dados: bytes, senha: str | bytes) -> bytes:
    """Criptografa bytes com AES-256-GCM e retorna envelope autocontido."""
    AESGCM = _aesgcm()
    salt = os.urandom(_SALT_BYTES)
    nonce = os.urandom(_NONCE_BYTES)
    cabecalho = _MAGIC + salt + nonce
    chave = _derivar_chave(senha, salt)
    return cabecalho + AESGCM(chave).encrypt(nonce, bytes(dados), cabecalho)


def descriptografar(envelope: bytes, senha: str | bytes) -> bytes:
    """Descriptografa somente envelopes ULTRACRY válidos e autenticados."""
    AESGCM = _aesgcm()
    minimo = len(_MAGIC) + _SALT_BYTES + _NONCE_BYTES + 16
    if len(envelope) < minimo or not envelope.startswith(_MAGIC):
        raise ErroCriptografia("formato criptográfico inválido ou não suportado")
    inicio_salt = len(_MAGIC)
    salt = envelope[inicio_salt : inicio_salt + _SALT_BYTES]
    inicio_nonce = inicio_salt + _SALT_BYTES
    nonce = envelope[inicio_nonce : inicio_nonce + _NONCE_BYTES]
    cabecalho = envelope[: inicio_nonce + _NONCE_BYTES]
    chave = _derivar_chave(senha, salt)
    try:
        return AESGCM(chave).decrypt(nonce, envelope[len(cabecalho) :], cabecalho)
    except Exception as exc:
        # Não distinguir senha incorreta de adulteração: evita oráculo.
        raise ErroCriptografia("senha incorreta ou conteúdo adulterado") from exc
