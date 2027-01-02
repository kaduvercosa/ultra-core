"""Capa embutida: tipo da imagem e dimensões lidas do cabeçalho.

Python puro, sem Pillow: no a-Shell o Pillow é opcional e comparar capas
não pode depender dele (mesma razão do ``_dimensions_from_header`` do
qobuz-dl-ultra, de onde esta leitura veio).
"""

from __future__ import annotations

import struct
from collections.abc import Iterable


def image_mime(data: bytes) -> str:
    """MIME da imagem pelos bytes iniciais; JPEG no desconhecido.

    O padrão JPEG espelha o tidal-dl-ultra (capa de serviço é JPEG ou PNG;
    na dúvida, os players tratam o APIC/covr como JPEG).
    """
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def dimensoes_imagem(data: bytes | None) -> tuple[int, int] | None:
    """(largura, altura) lidas só do cabeçalho de JPEG, PNG, GIF ou WebP.

    Devolve ``None`` para dados truncados, corrompidos ou de outro formato.
    """
    if not data or len(data) < 12:
        return None
    largura = altura = 0
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            if len(data) < 24 or data[12:16] != b"IHDR":
                return None
            largura, altura = struct.unpack(">II", data[16:24])
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            largura, altura = struct.unpack("<HH", data[6:10])
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            tipo = data[12:16]
            if tipo == b"VP8 " and len(data) >= 30:
                largura, altura = struct.unpack("<HH", data[26:30])
                largura, altura = largura & 0x3FFF, altura & 0x3FFF
            elif tipo == b"VP8L" and len(data) >= 25:
                b0, b1, b2, b3 = data[21:25]
                largura = 1 + (((b1 & 0x3F) << 8) | b0)
                altura = 1 + (((b3 & 0x0F) << 10) | (b2 << 2) | ((b1 & 0xC0) >> 6))
            elif tipo == b"VP8X" and len(data) >= 30:
                largura = 1 + int.from_bytes(data[24:27], "little")
                altura = 1 + int.from_bytes(data[27:30], "little")
            else:
                return None
        elif data[:2] == b"\xff\xd8":
            i, n = 2, len(data)
            while i + 4 <= n:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marcador = data[i + 1]
                if marcador == 0xFF:
                    i += 1
                    continue
                if marcador in (0x01, 0xD8) or 0xD0 <= marcador <= 0xD7:
                    i += 2
                    continue
                if marcador == 0xD9:
                    return None
                tamanho = struct.unpack(">H", data[i + 2 : i + 4])[0]
                # SOF0..SOF15, exceto DHT (C4), JPG (C8) e DAC (CC).
                if 0xC0 <= marcador <= 0xCF and marcador not in (0xC4, 0xC8, 0xCC):
                    if i + 9 > n:
                        return None
                    altura, largura = struct.unpack(">HH", data[i + 5 : i + 9])
                    break
                i += 2 + tamanho
            else:
                return None
        else:
            return None
    except (struct.error, IndexError):
        return None
    if largura > 0 and altura > 0:
        return (largura, altura)
    return None


def imagem_quadrada(
    dimensoes_ou_dados: tuple[int, int] | bytes | None,
    tolerancia: float = 0.03,
) -> bool:
    """True se a imagem é praticamente quadrada (3% de tolerância padrão).

    Aceita ``(largura, altura)`` ou os bytes da imagem. Sem dimensões
    legíveis, ``False``.
    """
    if isinstance(dimensoes_ou_dados, (bytes, bytearray)):
        dimensoes = dimensoes_imagem(bytes(dimensoes_ou_dados))
    else:
        dimensoes = dimensoes_ou_dados
    if not dimensoes:
        return False
    largura, altura = dimensoes
    if largura <= 0 or altura <= 0:
        return False
    return abs(largura - altura) <= tolerancia * max(largura, altura)


def capa_candidata_substitui(
    existentes: Iterable[bytes | None] | bytes | None,
    candidata: bytes | None,
) -> tuple[bool, str]:
    """``(deve_trocar, motivo)`` da capa embutida, sem rebaixar.

    Regra única dos irmãos (referência: qobuz-dl-ultra
    ``should_replace_embedded_cover``), p/ completar existente/
    retroativo: sem capa atual a candidata entra; com capa atual,
    só substitui se tiver mais pixels que TODAS as embutidas e não
    trocar uma quadrada por uma cortada/esticada. Dimensão ilegível
    (candidata ou atual) preserva a atual -- completar nunca
    rebaixa o embed que já estava entregue. ``motivo`` é ``""``
    quando a comparação foi decisiva, ``"unreadable"`` ou
    ``"not_square"`` quando ela barrou a troca, p/ o relato não
    dizer que a atual "já é melhor" sem prova. Tamanho de embed
    configurado/``--force`` explícito é decisão de quem chama:
    este helper é a guarda do completar, não do pedido explícito.
    """
    if not candidata:
        return False, "unreadable"
    dimensoes_candidata = dimensoes_imagem(candidata)
    if not dimensoes_candidata:
        return False, "unreadable"
    if existentes is None:
        atuais: list[bytes] = []
    elif isinstance(existentes, (bytes, bytearray)):
        atuais = [bytes(existentes)] if existentes else []
    else:
        atuais = [bytes(atual) for atual in existentes if atual]
    if not atuais:
        return True, ""
    areas: list[int] = []
    alguma_quadrada = False
    for atual in atuais:
        dimensoes = dimensoes_imagem(atual)
        if not dimensoes:
            return False, "unreadable"
        areas.append(dimensoes[0] * dimensoes[1])
        alguma_quadrada = alguma_quadrada or imagem_quadrada(dimensoes)
    if alguma_quadrada and not imagem_quadrada(dimensoes_candidata):
        return False, "not_square"
    return dimensoes_candidata[0] * dimensoes_candidata[1] > max(areas), ""
