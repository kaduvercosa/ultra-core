"""COMMENT com categorias e endereço fixo (registro único do núcleo).

Decisões de Eduardo (2026-12-23): cabeçalho de categoria só no painel,
slot vazio colapsa, notas do usuário na categoria 08 (fim). Estes testes
são o contrato que qobuz/tidal consomem em todos os caminhos.
"""

from __future__ import annotations

import re
import struct
from unittest.mock import MagicMock

import pytest
from mutagen.flac import FLAC
from mutagen.mp4 import MP4

from ultra_core.apple.links import extrair_linhas as extrair_apple
from ultra_core.apple.links import mesclar as mesclar_apple
from ultra_core.comentario import (
    CATEGORIAS_COMENTARIO,
    CHAVES_SLOTS_COMENTARIO,
    SLOTS_COMENTARIO,
    agrupar_comentario,
    analisar_comentario,
    atualizar_comentario,
    comentarios_equivalentes,
    comparar_comentarios,
    extrair_linha_comentario,
    forcar_ordem_canonica_comentario,
    largura_rotulo_comentario,
    mesclar_comentario,
    mesmo_conteudo_fora_de_ordem,
    montar_comentario,
    ordenar_comentario,
    precisa_canonicalizar_comentario,
    precisa_reordenar_comentario,
    rotulo_canonico_comentario,
    valor_do_slot_comentario,
)
from ultra_core.letras import comentario as letra_comentario
from ultra_core.letras.engine import LyricsEngine
from ultra_core.tags import VocabularioServico, gravar_tags, ler_tags, urls_do_comentario
from ultra_core.ui import Apresentacao, DiffCampo, TerminalUI
from ultra_core.ui.texto import largura_celulas, sem_ansi

pytestmark = pytest.mark.unit

ESPINHA = {
    "fonte": "Qobuz",
    "qualidade": "FLAC 24-bit / 96 kHz",
    "maximo_servico": "FLAC 24-bit / 192 kHz",
    "hi_res": "Sim",
    "duracao": "3:45",
    "tipo": "Album",
    "lancamento": "2020-05-01",
    "trk_id": "555",
    "faixa_servico": "https://open.qobuz.com/track/555",
    "album_servico": "https://open.qobuz.com/album/999",
    "artista_servico": "https://open.qobuz.com/artist/111",
    "faixa_apple": "https://music.apple.com/br/album/x/999?i=555",
    "album_apple": "https://music.apple.com/br/album/x/999",
    "capa_embutida": "Apple | 3000x3000",
    "capa": "Apple/iTunes",
    "letra": "Qobuz (sincronizada, EN)",
}


def test_registro_categorias_e_slots_na_ordem_aprovada():
    assert [(c.endereco, c.titulo) for c in CATEGORIAS_COMENTARIO] == [
        ("01", "ORIGEM"),
        ("02", "QUALIDADE"),
        ("03", "FAIXA"),
        ("04", "LINKS DO SERVIÇO"),
        ("05", "LINKS EXTERNOS"),
        ("06", "CAPA"),
        ("07", "LETRA"),
        ("08", "NOTAS"),
    ]
    assert CHAVES_SLOTS_COMENTARIO == (
        "fonte",
        "qualidade",
        "maximo_servico",
        "hi_res",
        "duracao",
        "tipo",
        "lancamento",
        "trk_id",
        "faixa_servico",
        "album_servico",
        "artista_servico",
        "faixa_apple",
        "album_apple",
        "capa_embutida",
        "capa",
        "letra",
        "notas",
    )
    enderecos = {slot.chave: slot.endereco for slot in SLOTS_COMENTARIO}
    assert enderecos["maximo_servico"] == "02.2"
    assert enderecos["hi_res"] == "02.3"
    assert enderecos["album_apple"] == "05.2"
    assert enderecos["capa_embutida"] == "06.1"
    assert enderecos["letra"] == "07.1"
    assert rotulo_canonico_comentario("maximo_servico", "Tidal") == "Máx. no Tidal"
    assert rotulo_canonico_comentario("artista_servico", "Qobuz") == "Artista Qobuz"
    assert largura_rotulo_comentario() == 17
    assert largura_rotulo_comentario("Amazon Music") == 20


def test_montar_espinha_completa_sem_cabecalho_na_tag():
    comentario = montar_comentario(ESPINHA, servico="Qobuz", notas=["minha nota"])
    assert comentario.splitlines() == [
        "Fonte: Qobuz",
        "Qualidade: FLAC 24-bit / 96 kHz",
        "Máx. no Qobuz: FLAC 24-bit / 192 kHz",
        "Hi-res: Sim",
        "Duração: 3:45",
        "Tipo: Album",
        "Lançamento: 2020-05-01",
        "Trk ID: 555",
        "Faixa Qobuz: https://open.qobuz.com/track/555",
        "Álbum Qobuz: https://open.qobuz.com/album/999",
        "Artista Qobuz: https://open.qobuz.com/artist/111",
        "Faixa Apple Music: https://music.apple.com/br/album/x/999?i=555",
        "Álbum Apple Music: https://music.apple.com/br/album/x/999",
        "Capa embutida: Apple | 3000x3000",
        "Capa: Apple/iTunes",
        "Letra: Qobuz (sincronizada, EN)",
        "minha nota",
    ]
    assert "01 ORIGEM" not in comentario


def test_slot_vazio_colapsa_e_vizinhos_nao_mudam_de_endereco():
    valores = dict(ESPINHA, maximo_servico=None, faixa_apple="", capa=None)
    linhas = montar_comentario(valores, servico="Qobuz").splitlines()
    assert "Hi-res: Sim" in linhas
    assert not any(linha.startswith("Máx.") for linha in linhas)
    assert not any("—" in linha for linha in linhas)
    analisadas = {linha.slot: linha.endereco for linha in analisar_comentario(linhas)}
    assert analisadas["hi_res"] == "02.3"
    assert analisadas["album_apple"] == "05.2"
    assert analisadas["capa_embutida"] == "06.1"


def test_mesclar_troca_no_slot_e_sem_novo_mantem_o_antigo():
    antigo = montar_comentario(ESPINHA, servico="Qobuz", notas=["nota do Eduardo"])
    # Caminho parcial (--covers-only): só a capa nova entra, no 06.2.
    novo = mesclar_comentario(antigo, {"capa": "Qobuz"}, servico="Qobuz")
    linhas = novo.splitlines()
    assert linhas[14] == "Capa: Qobuz"
    assert linhas[15] == "Letra: Qobuz (sincronizada, EN)"
    assert linhas[16] == "nota do Eduardo"
    # Re-download sem capa/letra/Apple novos: nada some (vazio não apaga).
    rebaixado = mesclar_comentario(
        antigo,
        {"fonte": "Qobuz", "qualidade": "FLAC 24-bit / 96 kHz", "capa": None, "letra": ""},
        servico="Qobuz",
    )
    assert rebaixado == antigo
    # atualizar_comentario é o mesmo contrato com palavras-chave.
    assert atualizar_comentario(antigo, servico="Qobuz", capa="Qobuz") == novo


def test_letra_nova_nao_desce_pro_fim_nem_passa_da_nota():
    antigo = "Fonte: Tidal\nminha nota\nLetra: LRCLIB (sincronizada)\noutra nota"
    novo = letra_comentario.merge_flac(antigo, "Letra: Musixmatch (sincronizada)")
    assert novo.splitlines() == [
        "Fonte: Tidal",
        "Letra: Musixmatch (sincronizada)",
        "minha nota",
        "outra nota",
    ]
    legado = "Tidal | Trk ID: 1 | Letra: LRCLIB (sincronizada) | Capa: Tidal"
    assert letra_comentario.merge_mp3(legado, "Letra: Genius (sincronizada)") == (
        "Tidal | Trk ID: 1 | Capa: Tidal | Letra: Genius (sincronizada)"
    )


def test_fragmento_preenche_depois_no_lugar_certo():
    fragmento = "Capa: Apple/iTunes\nLetra: Genius (sincronizada)"
    completo = mesclar_comentario(fragmento, ESPINHA | {"capa": None, "letra": None}, servico="Qobuz")
    linhas = completo.splitlines()
    assert linhas[0] == "Fonte: Qobuz"
    assert linhas[13] == "Capa embutida: Apple | 3000x3000"
    assert linhas[14] == "Capa: Apple/iTunes"
    assert linhas[15] == "Letra: Genius (sincronizada)"


def test_duplicata_primeira_ocorrencia_e_novo_explicito_vence():
    antigo = (
        "Faixa Qobuz: https://open.qobuz.com/track/1\n"
        "Faixa Qobuz: https://open.qobuz.com/track/2\n"
        "Álbum Apple Music: https://music.apple.com/br/album/x/1\n"
        "Álbum Apple Music: https://music.apple.com/br/album/x/2"
    )
    ordenado = ordenar_comentario(antigo)
    assert "track/1" in ordenado and "track/2" not in ordenado
    assert ordenado.endswith("album/x/1")
    novo = mesclar_comentario(
        antigo,
        {"faixa_servico": "https://open.qobuz.com/track/9"},
        servico="Qobuz",
    )
    assert "track/9" in novo and "track/1" not in novo
    # Apple segue a mesma regra (antes a última ocorrência vencia).
    assert mesclar_apple([], extrair_apple(antigo)) == [
        "Álbum Apple Music: https://music.apple.com/br/album/x/1"
    ]


def test_legado_reconhecido_preservando_texto_ate_reescrever():
    antigo = (
        "minha nota\n"
        "Cover: Apple\n"
        "Álbum na Apple Music: https://music.apple.com/br/album/x/999\n"
        "Artist Qobuz: https://open.qobuz.com/artist/111\n"
        "Track Qobuz: https://open.qobuz.com/track/555\n"
        "Album Qobuz: https://open.qobuz.com/album/999\n"
        "Fonte: Qobuz"
    )
    assert ordenar_comentario(antigo).splitlines() == [
        "Fonte: Qobuz",
        "Track Qobuz: https://open.qobuz.com/track/555",
        "Album Qobuz: https://open.qobuz.com/album/999",
        "Artist Qobuz: https://open.qobuz.com/artist/111",
        "Álbum na Apple Music: https://music.apple.com/br/album/x/999",
        "Cover: Apple",
        "minha nota",
    ]
    # Mesclar outra parte não reescreve o legado; reescrever o slot, sim.
    mesclado = mesclar_comentario(antigo, {"letra": "Genius (sincronizada)"}, servico="Qobuz")
    assert "Cover: Apple" in mesclado
    assert "Track Qobuz:" in mesclado
    reescrito = mesclar_comentario(
        antigo,
        {"capa_embutida": "Apple | 3000x3000", "faixa_servico": "https://open.qobuz.com/track/555"},
        servico="Qobuz",
    )
    assert "Capa embutida: Apple | 3000x3000" in reescrito
    assert "Faixa Qobuz: https://open.qobuz.com/track/555" in reescrito
    assert "Cover:" not in reescrito and "Track Qobuz:" not in reescrito


def test_legado_mp3_pipe_e_fonte_sem_rotulo():
    legado = "Qobuz | Letra: LRCLIB (sincronizada) | Trk ID: 555 | Capa: Apple/iTunes"
    assert ordenar_comentario(legado) == (
        "Qobuz | Trk ID: 555 | Capa: Apple/iTunes | Letra: LRCLIB (sincronizada)"
    )
    assert valor_do_slot_comentario(legado, "fonte") == "Qobuz"
    assert extrair_linha_comentario(legado, "capa") == "Capa: Apple/iTunes"
    # Pipe dentro de valor/nota não vira campo novo.
    nota = "Fonte: Qobuz\nNota: edição remasterizada | Mix: original"
    assert ordenar_comentario(nota) == nota
    capa = "Capa embutida: Apple | 3000x3000"
    assert valor_do_slot_comentario(capa, "capa_embutida") == "Apple | 3000x3000"


def test_so_reordenar_nao_e_diff():
    antigo = "minha nota\nLetra: Genius (sincronizada)\nCover: Apple\nFonte: Qobuz"
    canonico = (
        "Fonte: Qobuz\nCapa embutida: Apple\nLetra: Genius (sincronizada)\nminha nota"
    )
    assert comentarios_equivalentes(antigo, ordenar_comentario(antigo))
    # Rótulo legado x canônico com o mesmo valor também não é diff.
    assert comentarios_equivalentes(antigo, canonico)
    assert comparar_comentarios(antigo, canonico) == ()
    diferencas = comparar_comentarios(
        antigo, canonico.replace("Genius", "Musixmatch").replace("minha nota", "outra")
    )
    assert [(d.slot, d.endereco, d.antigo, d.novo) for d in diferencas] == [
        ("letra", "07.1", "Genius (sincronizada)", "Musixmatch (sincronizada)"),
        ("notas", "08", "minha nota", "outra"),
    ]


def test_notas_sempre_categoria_08_ordem_relativa_e_somam():
    antigo = "primeira nota\nFonte: Tidal\nsegunda nota\nLetra: Genius (sincronizada)"
    novo = mesclar_comentario(antigo, {"capa": "Tidal", "notas": ["terceira nota"]}, servico="Tidal")
    assert novo.splitlines()[-3:] == ["primeira nota", "segunda nota", "terceira nota"]
    # Nota nova repetida não duplica; omitir nota nunca apaga.
    assert mesclar_comentario(novo, {"notas": ["primeira nota"]}) == novo
    assert mesclar_comentario(novo, {"capa": "Apple"}) .splitlines()[-3:] == [
        "primeira nota",
        "segunda nota",
        "terceira nota",
    ]


def test_album_apple_novo_derruba_faixa_apple_antiga():
    antigo = montar_comentario(ESPINHA, servico="Qobuz")
    novo = mesclar_comentario(
        antigo,
        {"album_apple": "https://music.apple.com/br/album/y/111"},
        servico="Qobuz",
    )
    assert "Faixa Apple Music:" not in novo
    assert "Álbum Apple Music: https://music.apple.com/br/album/y/111" in novo
    # Com faixa nova junto, as duas trocam no slot.
    par = mesclar_comentario(
        antigo,
        {
            "faixa_apple": "https://music.apple.com/br/album/y/111?i=222",
            "album_apple": "https://music.apple.com/br/album/y/111",
        },
        servico="Qobuz",
    )
    assert "album/y/111?i=222" in par


def test_agrupar_categorias_duplicata_mantida_e_vazio_colapsa():
    grupos = agrupar_comentario(
        "nota\nLetra: Genius\nFonte: Qobuz\nFonte: Tidal\nMáx. no Qobuz:\nHi-res: Sim"
    )
    assert [grupo.cabecalho for grupo in grupos] == [
        "01 ORIGEM",
        "02 QUALIDADE",
        "07 LETRA",
        "08 NOTAS",
    ]
    assert [linha.texto for linha in grupos[0].linhas] == ["Fonte: Qobuz", "Fonte: Tidal"]
    assert [linha.slot for linha in grupos[1].linhas] == ["hi_res"]


def test_urls_derivadas_do_comentario_final_inclusive_legado():
    vocabulario = VocabularioServico(
        nome_fonte="Qobuz",
        links=(
            ("Faixa Qobuz:", "QOBUZ_TRACK_URL", "Qobuz (faixa)"),
            ("Álbum Apple Music:", "APPLE_MUSIC_ALBUM_URL", "Apple Music (álbum)"),
        ),
    )
    comentario = (
        "Track Qobuz: https://open.qobuz.com/track/555\n"
        "Álbum na Apple Music: https://music.apple.com/br/album/x/999"
    )
    assert urls_do_comentario(comentario, vocabulario) == {
        "QOBUZ_TRACK_URL": "https://open.qobuz.com/track/555",
        "APPLE_MUSIC_ALBUM_URL": "https://music.apple.com/br/album/x/999",
    }


def _flac_minimo(caminho):
    info = (
        struct.pack(">HH", 4096, 4096)
        + (0).to_bytes(3, "big")
        + (0).to_bytes(3, "big")
        + ((44100 << 44) | (1 << 41) | (15 << 36)).to_bytes(8, "big")
        + bytes(16)
    )
    caminho.write_bytes(b"fLaC" + bytes([0x80, 0, 0, 34]) + info)
    return str(caminho)


def test_gravar_tags_ordena_comment_entregue(tmp_path):
    arquivo = _flac_minimo(tmp_path / "a.flac")
    gravar_tags(
        arquivo,
        {"COMMENT": "minha nota\nLetra: Genius (sincronizada)\nFonte: Qobuz\nCapa: Apple"},
    )
    assert ler_tags(arquivo)["COMMENT"] == [
        "Fonte: Qobuz\nCapa: Apple\nLetra: Genius (sincronizada)\nminha nota"
    ]


def _m4a_minimo(caminho):
    def box(tipo, payload):
        return struct.pack(">I", 8 + len(payload)) + tipo + payload

    caminho.write_bytes(box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42") + box(b"moov", b""))
    return str(caminho)


def test_motor_de_letras_m4a_cmt_no_slot(tmp_path):
    arquivo = _m4a_minimo(tmp_path / "a.m4a")
    gravar_tags(arquivo, {"COMMENT": "minha nota\nFonte: Tidal\nCapa: Tidal"})
    engine = LyricsEngine(session=MagicMock())
    try:
        ok = engine._inject_metadata(
            arquivo,
            "[00:01.000]Letra",
            source="Musixmatch",
            language="pt",
            bilingual=False,
        )
    finally:
        engine.close()
    assert ok is True
    audio = MP4(arquivo)
    assert audio["©lyr"] == ["[00:01.000]Letra"]
    assert audio["©cmt"] == [
        "Fonte: Tidal\nCapa: Tidal\nLetra: Musixmatch (sincronizada, PT)\nminha nota"
    ]
    fonte = audio["----:com.apple.iTunes:LYRICS_SOURCE"][0]
    assert bytes(fonte).decode("utf-8") == "Musixmatch"


def _painel(largura, comentario):
    ap = Apresentacao(TerminalUI(accent="255;128;0", cor=True, unicode=True, largura=largura))
    return ap.painel("OUTRAS TAGS (1)", pares=[("COMMENT", comentario)])


def test_painel_agrupado_coluna_fixa_sem_maximo():
    com_maximo = (
        "Fonte: Tidal\nQualidade: FLAC 24-bit / 96 kHz\n"
        "Máx. no Tidal: FLAC 24-bit / 192 kHz\nHi-res: Sim\nminha nota"
    )
    sem_maximo = "Fonte: Tidal\nQualidade: FLAC 24-bit / 96 kHz\nHi-res: Sim\nminha nota"
    for comentario in (com_maximo, sem_maximo):
        texto = "\n".join(sem_ansi(linha) for linha in _painel(72, comentario))
        assert "01 ORIGEM" in texto
        assert "02 QUALIDADE" in texto
        assert "08 NOTAS" in texto
        # Coluna de valores fixa: o ":" cai sempre na mesma coluna.
        colunas = {
            linha.index(":")
            for linha in texto.splitlines()
            if re.search(r"(Fonte|Qualidade|Máx\. no Tidal|Hi-res)\s+:", linha)
        }
        assert len(colunas) == 1
    # Sem Máx., Hi-res sobe mas a coluna não anda (mesma posição do ":").
    def coluna_hi_res(comentario):
        for linha in sem_ansi("\n".join(_painel(72, comentario))).splitlines():
            if "Hi-res" in linha:
                return linha.index(":")
        raise AssertionError("Hi-res fora do painel")

    assert coluna_hi_res(com_maximo) == coluna_hi_res(sem_maximo)


def test_painel_link_segmentado_dentro_do_retangulo_estreito():
    url = "https://music.apple.com/br/album/mare-alta/1234567890?i=1234567891"
    comentario = f"Fonte: Tidal\nÁlbum Apple Music: {url}\nLetra: Genius (sincronizada)"
    linhas = _painel(40, comentario)
    assert all(largura_celulas(linha) == 39 for linha in linhas)
    segmentos = re.findall(
        r"\x1b\]8;id=([^;]*);([^\x1b]*)\x1b\\([^\x1b]*)\x1b\]8;;\x1b\\",
        "\n".join(linhas),
    )
    do_link = [(ident, visivel) for ident, alvo, visivel in segmentos if alvo == url]
    assert do_link
    assert len({ident for ident, _visivel in do_link}) == 1  # um link só
    assert "".join(visivel for _ident, visivel in do_link) == url
    texto = "\n".join(sem_ansi(linha) for linha in linhas)
    assert "05 LINKS EXTERNOS" in texto
    assert texto.index("05 LINKS EXTERNOS") < texto.index("07 LETRA")


def test_diff_agrupado_e_reordenacao_nao_vira_massa():
    ap = Apresentacao(TerminalUI(accent="255;128;0", cor=True, unicode=True, largura=72))
    linhas = ap.bloco_item(
        "a.flac",
        status="alterado",
        diffs=[
            DiffCampo(
                "COMMENT",
                antigos="minha nota\nLetra: Genius (sincronizada)\nFonte: Tidal",
                novos="Fonte: Tidal\nLetra: Musixmatch (sincronizada)\nminha nota",
            )
        ],
    )
    texto = "\n".join(sem_ansi(linha) for linha in linhas)
    assert texto.index("- 01 ORIGEM") < texto.index("- 07 LETRA") < texto.index("- 08 NOTAS")
    assert "-   Fonte            : Tidal" in texto
    assert "+   Letra            : Musixmatch (sincronizada)" in texto


def test_montar_slot_desconhecido_e_erro_claro():
    with pytest.raises(ValueError, match="slot"):
        montar_comentario({"fontee": "Qobuz"}, servico="Qobuz")


def test_tags_retroativo_forca_ordem_mesmo_sem_valor_novo(tmp_path):
    """Decisão de Eduardo (2026-12-23): no ``tags``, reordenação pura regrava.

    COMMENT fora de ordem, nenhum valor novo: a decisão do retroativo
    (``precisa_canonicalizar_comentario``) manda regravar na ordem
    canônica; na segunda execução já está canônico e nada muda (sem
    diff fantasma). Nos outros caminhos, a comparação por slot continua
    dizendo que é o mesmo conteúdo.
    """
    fora_de_ordem = (
        "minha nota\n"
        "Letra: Genius (sincronizada)\n"
        "Capa: Apple/iTunes\n"
        "Fonte: Qobuz\n"
        "Qualidade: FLAC 24-bit / 96 kHz"
    )
    canonico = (
        "Fonte: Qobuz\n"
        "Qualidade: FLAC 24-bit / 96 kHz\n"
        "Capa: Apple/iTunes\n"
        "Letra: Genius (sincronizada)\n"
        "minha nota"
    )
    arquivo = _flac_minimo(tmp_path / "a.flac")
    audio = FLAC(arquivo)
    audio["COMMENT"] = fora_de_ordem
    audio.save()

    atual = ler_tags(arquivo)["COMMENT"][0]
    assert atual == fora_de_ordem
    # Nenhum valor novo: por slot é o mesmo conteúdo (outros caminhos
    # não regravariam), mas está fora de ordem.
    assert comparar_comentarios(atual, canonico) == ()
    assert comentarios_equivalentes(atual, canonico)
    assert mesmo_conteudo_fora_de_ordem(atual, canonico)
    assert precisa_reordenar_comentario(atual)
    assert precisa_canonicalizar_comentario(atual)
    assert forcar_ordem_canonica_comentario(atual) == canonico

    # Primeira execução do tags: regrava só pela ordem.
    gravar_tags(arquivo, {"COMMENT": forcar_ordem_canonica_comentario(atual)})
    regravado = ler_tags(arquivo)["COMMENT"][0]
    assert regravado == canonico

    # Segunda execução: já canônico, sem mudança nem diff fantasma.
    assert not precisa_reordenar_comentario(regravado)
    assert not precisa_canonicalizar_comentario(regravado)
    assert not mesmo_conteudo_fora_de_ordem(regravado, canonico)
    assert forcar_ordem_canonica_comentario(regravado) == regravado
    assert comparar_comentarios(regravado, canonico) == ()


def test_forcar_ordem_legado_duplicata_e_vazio():
    # Legado na posição certa não força reescrita (texto preservado).
    legado = "Fonte: Qobuz\nCover: Apple\nLetra: Genius (sincronizada)"
    assert not precisa_reordenar_comentario(legado)
    assert not precisa_canonicalizar_comentario(legado)
    # Fonte de outro serviço é excedente misto: desce para a 08 (não
    # cai), então está fora de ordem no meio e canonicalizar a move.
    duplicado = "Fonte: Qobuz\nFonte: Tidal\nMáx. no Qobuz:\nHi-res: Sim"
    assert precisa_reordenar_comentario(duplicado)
    assert precisa_canonicalizar_comentario(duplicado)
    assert forcar_ordem_canonica_comentario(duplicado) == (
        "Fonte: Qobuz\nHi-res: Sim\nFonte: Tidal"
    )
    assert not precisa_canonicalizar_comentario(
        forcar_ordem_canonica_comentario(duplicado)
    )
    # Legado MP3 fora de ordem força mantendo o separador antigo.
    pipe = "Qobuz | Letra: Genius (sincronizada) | Trk ID: 555"
    assert precisa_canonicalizar_comentario(pipe)
    assert forcar_ordem_canonica_comentario(pipe) == (
        "Qobuz | Trk ID: 555 | Letra: Genius (sincronizada)"
    )


def test_devin_nota_mp3_nao_some_em_duas_atualizacoes():
    # Comentário só com nota livre: a primeira letra não pode serializar
    # "Letra: ... | minha nota" (a releitura engoliria a nota).
    primeira = letra_comentario.merge_mp3(
        "minha edição favorita", "Letra: LRCLIB (sincronizada)"
    )
    assert primeira == "Letra: LRCLIB (sincronizada)\nminha edição favorita"
    segunda = letra_comentario.merge_mp3(primeira, "Letra: Musixmatch (sincronizada)")
    assert segunda == "Letra: Musixmatch (sincronizada)\nminha edição favorita"
    # Legado que já traz a nota depois da letra: nota separada e mantida.
    legado = "Letra: LRCLIB (sincronizada) | minha nota"
    assert letra_comentario.merge_mp3(legado, "Letra: Musixmatch (sincronizada)") == (
        "Letra: Musixmatch (sincronizada)\nminha nota"
    )


def test_devin_nota_parecida_com_link_nao_some_nem_apaga_link():
    link = "Faixa Tidal: https://tidal.com/track/999"
    nota = "Faixa bônus: versão ao vivo"
    for comentario in (f"{link}\n{nota}", f"{nota}\n{link}"):
        novo = letra_comentario.merge_flac(comentario, "Letra: Genius (sincronizada)")
        assert link in novo
        assert nota in novo
        assert novo.splitlines()[-1] == nota  # nota em 08
    # "Máx. no volume" também é nota, não o slot 02.2.
    assert valor_do_slot_comentario("Máx. no volume: alto", "maximo_servico") is None


def test_devin_link_de_outro_servico_nao_alimenta_tag(tmp_path):
    vocabulario = VocabularioServico(
        nome_fonte="Qobuz",
        links=(("Faixa Qobuz:", "QOBUZ_APP_TRACK_URL", "Qobuz (faixa)"),),
    )
    assert urls_do_comentario("Faixa Tidal: https://tidal.com/track/999", vocabulario) == {}
    # Mesmo serviço em rótulo legado EN continua alimentando.
    assert urls_do_comentario(
        "Track Qobuz: https://open.qobuz.com/track/555", vocabulario
    ) == {"QOBUZ_APP_TRACK_URL": "https://open.qobuz.com/track/555"}
    # Editar outro metadado sem COMMENT novo não grava URL do Tidal na
    # tag do Qobuz.
    arquivo = _flac_minimo(tmp_path / "a.flac")
    audio = FLAC(arquivo)
    audio["COMMENT"] = "Faixa Tidal: https://tidal.com/track/999"
    audio.save()
    gravar_tags(arquivo, {"TITLE": "Novo título"}, vocabulario=vocabulario)
    assert "QOBUZ_APP_TRACK_URL" not in ler_tags(arquivo, vocabulario)


def test_devin_legado_multivalor_mantem_tag_de_link(tmp_path):
    vocabulario = VocabularioServico(
        nome_fonte="Qobuz",
        links=(("Faixa Qobuz:", "QOBUZ_APP_TRACK_URL", "Qobuz (faixa)"),),
    )
    arquivo = _flac_minimo(tmp_path / "a.flac")
    audio = FLAC(arquivo)
    audio["COMMENT"] = [
        "Fonte: Qobuz | Faixa Qobuz: https://open.qobuz.com/track/555",
        "Letra: Qobuz (sincronizada)",
    ]
    audio.save()
    gravar_tags(arquivo, {"TITLE": "Novo título"}, vocabulario=vocabulario)
    assert ler_tags(arquivo, vocabulario)["QOBUZ_APP_TRACK_URL"] == [
        "https://open.qobuz.com/track/555"
    ]


def test_devin_pipe_dentro_de_valor_nao_regrava_para_sempre():
    capa = "Capa embutida: Apple  |  3000x3000"
    assert forcar_ordem_canonica_comentario(capa) == capa
    assert not precisa_canonicalizar_comentario(capa)
    # Fora de ordem no legado continua sinalizando.
    assert precisa_canonicalizar_comentario(
        "Letra: Genius (sincronizada) | Fonte: Qobuz"
    )


def test_devin_servico_solto_depois_de_campo_e_nota():
    # "Fonte: Qobuz | Tidal": Tidal é nota, não uma segunda origem que
    # a mesclagem apagaria.
    novo = letra_comentario.merge_mp3("Fonte: Qobuz | Tidal", "Letra: Genius (sincronizada)")
    assert novo == "Fonte: Qobuz\nLetra: Genius (sincronizada)\nTidal"
    # Sem origem explícita, o nome solto depois da letra também é nota.
    novo = letra_comentario.merge_mp3(
        "Letra: LRCLIB (sincronizada) | Tidal", "Letra: Musixmatch (sincronizada)"
    )
    assert novo == "Letra: Musixmatch (sincronizada)\nTidal"
    assert valor_do_slot_comentario(novo, "fonte") is None
    # No início do legado, continua sendo a fonte sem rótulo.
    assert valor_do_slot_comentario("Qobuz | Trk ID: 555", "fonte") == "Qobuz"


def test_devin_nota_por_pipe_dispara_primeira_gravacao_do_tags():
    legado = "Letra: LRCLIB (sincronizada) | minha nota"
    assert precisa_canonicalizar_comentario(legado)
    canonico = forcar_ordem_canonica_comentario(legado)
    assert canonico == "Letra: LRCLIB (sincronizada)\nminha nota"
    assert not precisa_canonicalizar_comentario(canonico)
    # Multi-valor com legado pipe num dos valores: idem.
    multi = ["Fonte: Qobuz | Trk ID: 555", "Letra: Qobuz (sincronizada)"]
    assert precisa_canonicalizar_comentario(multi)
    assert not precisa_canonicalizar_comentario(
        forcar_ordem_canonica_comentario(multi)
    )


def test_devin_origem_legada_em_segundo_valor_multivalor():
    valores = ["Letra: LRCLIB (sincronizada)", "Qobuz | Trk ID: 555"]
    novo = letra_comentario.merge_flac(valores, "Letra: Genius (sincronizada)")
    assert novo.splitlines() == [
        "Qobuz",
        "Trk ID: 555",
        "Letra: Genius (sincronizada)",
    ]
    assert valor_do_slot_comentario(novo, "fonte") == "Qobuz"


def test_devin_nota_multilinha_com_servico_nao_vira_origem():
    valores = ["Fonte: Tidal", "Qobuz\nMinha cópia de referência"]
    novo = letra_comentario.merge_flac(valores, "Letra: Genius (sincronizada)")
    assert novo.splitlines() == [
        "Fonte: Tidal",
        "Letra: Genius (sincronizada)",
        "Qobuz",
        "Minha cópia de referência",
    ]


def test_biblioteca_mista_qobuz_tidal_excedente_e_tag_derivada(tmp_path):
    """Biblioteca mista: link do outro serviço no mesmo slot não some.

    Achado do tidal: ``ordenar_comentario``/``gravar_tags``
    deduplicavam por slot e derrubavam o excedente misto (``Faixa
    Tidal:`` ao lado de ``Faixa Qobuz:``), e com ele a tag de link
    derivada do Tidal. O excedente desce com o texto exato para a
    categoria 08 (fim/notas), continua alimentando a tag do serviço
    dele e a do ocupante do slot segue intacta. Duplicata do mesmo
    serviço continua caindo.
    """
    vocabulario_qobuz = VocabularioServico(
        nome_fonte="Qobuz",
        links=(
            ("Faixa Qobuz:", "QOBUZ_TRACK_URL", "Qobuz (faixa)"),
            ("Álbum Qobuz:", "QOBUZ_ALBUM_URL", "Qobuz (álbum)"),
            ("Artista Qobuz:", "QOBUZ_ARTIST_URL", "Qobuz (artista)"),
        ),
    )
    vocabulario_tidal = VocabularioServico(
        nome_fonte="Tidal",
        links=(
            ("Faixa Tidal:", "TIDAL_TRACK_URL", "Tidal (faixa)"),
            ("Álbum Tidal:", "TIDAL_ALBUM_URL", "Tidal (álbum)"),
            ("Artista Tidal:", "TIDAL_ARTIST_URL", "Tidal (artista)"),
        ),
    )
    misto = (
        "minha nota\n"
        "Fonte: Qobuz\n"
        "Qualidade: FLAC 24-bit / 96 kHz\n"
        "Máx. no Qobuz: FLAC 24-bit / 192 kHz\n"
        "Máx. no Tidal: FLAC 24-bit / 192 kHz\n"
        "Faixa Qobuz: https://open.qobuz.com/track/555\n"
        "Faixa Tidal: https://tidal.com/track/777\n"
        "Faixa Tidal: https://tidal.com/track/778\n"
        "Álbum Qobuz: https://open.qobuz.com/album/999\n"
        "Álbum Tidal: https://tidal.com/album/888\n"
        "Artista Qobuz: https://open.qobuz.com/artist/111\n"
        "Artista Tidal: https://tidal.com/artist/222\n"
        "Letra: Genius (sincronizada)"
    )
    canonico = (
        "Fonte: Qobuz\n"
        "Qualidade: FLAC 24-bit / 96 kHz\n"
        "Máx. no Qobuz: FLAC 24-bit / 192 kHz\n"
        "Faixa Qobuz: https://open.qobuz.com/track/555\n"
        "Álbum Qobuz: https://open.qobuz.com/album/999\n"
        "Artista Qobuz: https://open.qobuz.com/artist/111\n"
        "Letra: Genius (sincronizada)\n"
        "minha nota\n"
        "Máx. no Tidal: FLAC 24-bit / 192 kHz\n"
        "Faixa Tidal: https://tidal.com/track/777\n"
        "Álbum Tidal: https://tidal.com/album/888\n"
        "Artista Tidal: https://tidal.com/artist/222"
    )
    # Ordenar preserva o excedente na 08, na ordem relativa dele com a
    # nota; a duplicata do mesmo serviço (track/778) é a única que cai.
    assert ordenar_comentario(misto) == canonico
    assert ordenar_comentario(canonico) == canonico
    assert precisa_reordenar_comentario(misto)
    assert not precisa_reordenar_comentario(canonico)
    assert precisa_canonicalizar_comentario(misto)
    assert not precisa_canonicalizar_comentario(canonico)
    assert comentarios_equivalentes(misto, canonico)
    # Derrubar o excedente é perda de conteúdo, não reordenação.
    sem_excedente = canonico.replace("Faixa Tidal: https://tidal.com/track/777\n", "")
    assert not comentarios_equivalentes(canonico, sem_excedente)
    # As tags derivadas dos dois serviços saem do COMMENT canônico: a
    # do Tidal, do excedente na 08; a do Qobuz, do ocupante do slot.
    assert urls_do_comentario(canonico, vocabulario_tidal) == {
        "TIDAL_TRACK_URL": "https://tidal.com/track/777",
        "TIDAL_ALBUM_URL": "https://tidal.com/album/888",
        "TIDAL_ARTIST_URL": "https://tidal.com/artist/222",
    }
    assert urls_do_comentario(canonico, vocabulario_qobuz) == {
        "QOBUZ_TRACK_URL": "https://open.qobuz.com/track/555",
        "QOBUZ_ALBUM_URL": "https://open.qobuz.com/album/999",
        "QOBUZ_ARTIST_URL": "https://open.qobuz.com/artist/111",
    }
    # Caminho parcial (só capa) não derruba o excedente.
    parcial = mesclar_comentario(canonico, {"capa": "Tidal"}, servico="Tidal")
    assert parcial == canonico.replace(
        "Letra: Genius (sincronizada)", "Capa: Tidal\nLetra: Genius (sincronizada)"
    )
    # Troca completa para o Tidal: o Qobuz deslocado desce para a 08
    # com o texto exato, sem duplicar o excedente Tidal substituído.
    trocado = mesclar_comentario(
        canonico,
        {
            "fonte": "Tidal",
            "maximo_servico": "FLAC 24-bit / 192 kHz",
            "faixa_servico": "https://tidal.com/track/777",
            "album_servico": "https://tidal.com/album/888",
            "artista_servico": "https://tidal.com/artist/222",
        },
        servico="Tidal",
    )
    assert trocado == (
        "Fonte: Tidal\n"
        "Qualidade: FLAC 24-bit / 96 kHz\n"
        "Máx. no Tidal: FLAC 24-bit / 192 kHz\n"
        "Faixa Tidal: https://tidal.com/track/777\n"
        "Álbum Tidal: https://tidal.com/album/888\n"
        "Artista Tidal: https://tidal.com/artist/222\n"
        "Letra: Genius (sincronizada)\n"
        "Fonte: Qobuz\n"
        "Máx. no Qobuz: FLAC 24-bit / 192 kHz\n"
        "Faixa Qobuz: https://open.qobuz.com/track/555\n"
        "Álbum Qobuz: https://open.qobuz.com/album/999\n"
        "Artista Qobuz: https://open.qobuz.com/artist/111\n"
        "minha nota"
    )
    assert ordenar_comentario(trocado) == trocado
    # gravar_tags com o vocabulário do Tidal: COMMENT exato, tags do
    # Tidal derivadas do excedente e tag do Qobuz já gravada intacta.
    arquivo = _flac_minimo(tmp_path / "mista.flac")
    audio = FLAC(arquivo)
    audio["QOBUZ_TRACK_URL"] = ["https://open.qobuz.com/track/555"]
    audio.save()
    gravar_tags(
        arquivo,
        {"TITLE": "Faixa mista", "COMMENT": misto},
        vocabulario=vocabulario_tidal,
    )
    tags = ler_tags(arquivo, vocabulario_tidal)
    assert tags["COMMENT"] == [canonico]
    assert tags["TIDAL_TRACK_URL"] == ["https://tidal.com/track/777"]
    assert tags["TIDAL_ALBUM_URL"] == ["https://tidal.com/album/888"]
    assert tags["TIDAL_ARTIST_URL"] == ["https://tidal.com/artist/222"]
    assert tags["QOBUZ_TRACK_URL"] == ["https://open.qobuz.com/track/555"]
    # Depois, gravar com o vocabulário do Qobuz (sem COMMENT novo)
    # deriva as tags do Qobuz e preserva as do Tidal.
    gravar_tags(arquivo, {"TITLE": "Faixa mista 2"}, vocabulario=vocabulario_qobuz)
    tags = ler_tags(arquivo, vocabulario_qobuz)
    assert tags["COMMENT"] == [canonico]
    assert tags["QOBUZ_TRACK_URL"] == ["https://open.qobuz.com/track/555"]
    assert tags["QOBUZ_ALBUM_URL"] == ["https://open.qobuz.com/album/999"]
    assert tags["QOBUZ_ARTIST_URL"] == ["https://open.qobuz.com/artist/111"]
    assert tags["TIDAL_TRACK_URL"] == ["https://tidal.com/track/777"]
    # Invertido (Tidal ocupante, Qobuz excedente): a tag do Qobuz sai
    # do excedente na 08.
    invertido = (
        "Fonte: Tidal\n"
        "Faixa Tidal: https://tidal.com/track/777\n"
        "Faixa Qobuz: https://open.qobuz.com/track/555"
    )
    assert ordenar_comentario(invertido) == invertido
    assert urls_do_comentario(invertido, vocabulario_qobuz) == {
        "QOBUZ_TRACK_URL": "https://open.qobuz.com/track/555"
    }
    # Legado MP3 de linha única também preserva o excedente.
    legado = (
        "Qobuz | Faixa Qobuz: https://open.qobuz.com/track/555 | "
        "Faixa Tidal: https://tidal.com/track/777 | Trk ID: 555"
    )
    assert ordenar_comentario(legado) == (
        "Qobuz | Trk ID: 555 | Faixa Qobuz: https://open.qobuz.com/track/555 | "
        "Faixa Tidal: https://tidal.com/track/777"
    )
    # Excedente de rótulo pelado ("Faixa:") no legado: ordenar move o
    # link para depois da capa, onde o separador " | " o incorporaria
    # ao valor dela na releitura -- sai uma linha por item, capa
    # intacta e tags dos dois serviços derivadas (devin-ai).
    legado_pelado = (
        "Faixa Qobuz: https://open.qobuz.com/track/555 | "
        "Faixa: https://tidal.com/track/777 | Capa: Qobuz"
    )
    ordenado_pelado = (
        "Faixa Qobuz: https://open.qobuz.com/track/555\n"
        "Capa: Qobuz\n"
        "Faixa: https://tidal.com/track/777"
    )
    assert ordenar_comentario(legado_pelado) == ordenado_pelado
    assert ordenar_comentario(ordenado_pelado) == ordenado_pelado
    assert valor_do_slot_comentario(ordenado_pelado, "capa") == "Qobuz"
    assert precisa_canonicalizar_comentario(legado_pelado)
    assert not precisa_canonicalizar_comentario(ordenado_pelado)
    assert urls_do_comentario(ordenado_pelado, vocabulario_qobuz) == {
        "QOBUZ_TRACK_URL": "https://open.qobuz.com/track/555"
    }
    assert urls_do_comentario(ordenado_pelado, vocabulario_tidal) == {
        "TIDAL_TRACK_URL": "https://tidal.com/track/777"
    }
    # Rótulo nomeado inválido pulado não entrega o link pelado do
    # outro serviço à tag deste vocabulário: o host identifica o
    # dono (devin-ai).
    invalido = "Faixa Qobuz: indisponível\nFaixa: https://tidal.com/track/777"
    assert urls_do_comentario(invalido, vocabulario_qobuz) == {}
    assert urls_do_comentario(invalido, vocabulario_tidal) == {
        "TIDAL_TRACK_URL": "https://tidal.com/track/777"
    }
    invalido_invertido = (
        "Faixa Tidal: indisponível\nFaixa: https://open.qobuz.com/track/555"
    )
    assert urls_do_comentario(invalido_invertido, vocabulario_tidal) == {}
    assert urls_do_comentario(invalido_invertido, vocabulario_qobuz) == {
        "QOBUZ_TRACK_URL": "https://open.qobuz.com/track/555"
    }
