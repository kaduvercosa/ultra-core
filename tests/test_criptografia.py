from __future__ import annotations

import pytest

pytest.importorskip("cryptography")

from ultra_core.criptografia import ErroCriptografia, criptografar, descriptografar


def test_ciclo_bytes():
    original = b"arquivo local do usuario\x00\xff"
    envelope = criptografar(original, "senha longa de teste")
    assert envelope != original
    assert descriptografar(envelope, "senha longa de teste") == original


def test_envelopes_usam_nonce_e_salt_novos():
    a = criptografar(b"mesmo conteudo", "senha")
    b = criptografar(b"mesmo conteudo", "senha")
    assert a != b
    assert descriptografar(a, "senha") == descriptografar(b, "senha")


def test_senha_incorreta_nao_revela_causa():
    envelope = criptografar(b"segredo", "correta")
    with pytest.raises(ErroCriptografia, match="senha incorreta ou conteúdo adulterado"):
        descriptografar(envelope, "incorreta")


def test_adulteracao_e_detectada():
    envelope = bytearray(criptografar(b"dados", "senha"))
    envelope[-1] ^= 1
    with pytest.raises(ErroCriptografia):
        descriptografar(bytes(envelope), "senha")


def test_formato_invalido():
    with pytest.raises(ErroCriptografia):
        descriptografar(b"nao e um envelope", "senha")


def test_senha_vazia_recusada():
    with pytest.raises(ValueError, match="senha não pode ser vazia"):
        criptografar(b"dados", "")
