"""Contrato ``--force`` da letra: sincronizada válida vence a plana.

Regra compartilhada (2026-12-27): no force, existente sem sincronia é
sobrescrita por sincronizada válida; sem sincronizada que sirva, a
existente fica; nunca apagar com vazio nem rebaixar sincronizada boa
(rank/tipo piores fora, empate renova só no force).
"""

from __future__ import annotations

import struct
from unittest.mock import MagicMock

import pytest

from ultra_core.letras import decidir_substituicao_letra, letra_sincronizada_valida
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine, lyrics_source_rank
from ultra_core.letras.provedores import OpcoesLetra
from ultra_core.tags.escrita import gravar_tags, ler_tags

pytestmark = pytest.mark.unit

SINCRONIZADA = "[00:01.000]Hello world\n[00:03.000]Again"
OUTRA = "[00:02.000]Hello world\n[00:04.000]Again"
PLANA = "Hello world\nAgain"


def flac_minimo(caminho):
    info = (
        struct.pack(">HH", 4096, 4096)
        + (0).to_bytes(3, "big")
        + (0).to_bytes(3, "big")
        + ((44100 << 44) | (1 << 41) | (15 << 36)).to_bytes(8, "big")
        + bytes(16)
    )
    caminho.write_bytes(b"fLaC" + bytes([0x80, 0, 0, 34]) + info)
    return str(caminho)


def gravar_existente(arquivo, tags):
    from mutagen.flac import FLAC

    audio = FLAC(arquivo)
    for chave, valor in tags.items():
        audio[chave] = valor
    audio.save()


def candidata(texto=SINCRONIZADA, source="LRCLIB", **kw):
    return LyricsCandidate(text=texto, source=source, synchronized=True, **kw)


# ------------------------------------------------------------- validade
def test_sincronizada_valida_exige_verso_e_duracao():
    assert letra_sincronizada_valida(SINCRONIZADA)
    assert not letra_sincronizada_valida(PLANA)
    assert not letra_sincronizada_valida("")
    assert not letra_sincronizada_valida("[00:01.000]\n[00:03.000]  ")
    assert not letra_sincronizada_valida("[09:59.000]Longe", duracao=180)
    assert letra_sincronizada_valida(SINCRONIZADA, duracao=180)


# --------------------------------------------------------------- matriz
@pytest.mark.parametrize("forcar", [False, True])
def test_plana_ou_vazia_aceita_sincronizada_valida(forcar):
    assert decidir_substituicao_letra(PLANA, candidata(), forcar=forcar)
    assert decidir_substituicao_letra("", candidata(), forcar=forcar)
    assert decidir_substituicao_letra(None, candidata(), forcar=forcar)


@pytest.mark.parametrize("forcar", [False, True])
@pytest.mark.parametrize("existente", [PLANA, SINCRONIZADA, ""])
def test_vazia_e_plana_nunca_apagam_nem_rebaixam(forcar, existente):
    assert not decidir_substituicao_letra(existente, "", forcar=forcar)
    assert not decidir_substituicao_letra(existente, None, forcar=forcar)
    assert not decidir_substituicao_letra(existente, PLANA, forcar=forcar)
    # Timestamp sem verso / além da duração também não serve.
    assert not decidir_substituicao_letra(existente, "[00:01.000]", forcar=forcar)
    assert not decidir_substituicao_letra(existente, "[09:59.000]Longe", forcar=forcar, duracao=180)


def test_boa_nao_rebaixa_e_empate_so_no_force():
    boa = candidata(source="Qobuz")  # rank 2
    pior = candidata(source="LRCLIB")  # rank 5
    igual = candidata(texto=OUTRA, source="Qobuz")
    melhor = candidata(source="Qobuz", bilingual=True)  # rank 1 humana
    assert not decidir_substituicao_letra(boa, pior, forcar=True)
    assert not decidir_substituicao_letra(boa, pior)
    assert not decidir_substituicao_letra(boa, igual)
    assert decidir_substituicao_letra(boa, igual, forcar=True)
    assert decidir_substituicao_letra(boa, melhor)


def test_humana_nao_vira_automatica_nem_sem_traducao():
    humana = candidata(source="Musixmatch", bilingual=True)  # rank 3
    automatica = candidata(source="Musixmatch", bilingual=True, translation_kind="automatica")
    sem = candidata(source="Qobuz")  # rank melhor, mas sem tradução
    assert not decidir_substituicao_letra(humana, automatica, forcar=True)
    assert not decidir_substituicao_letra(humana, sem, forcar=True)


def test_rank_desconhecido_conta_como_boa():
    assert not decidir_substituicao_letra(SINCRONIZADA, candidata(), forcar=True)
    assert not decidir_substituicao_letra(SINCRONIZADA, candidata(), forcar=True, rank_existente=None)


@pytest.mark.parametrize("fonte", ["Qobuz", "Tidal", "Deezer"])
def test_fontes_nativas_tem_rank_conhecido_para_force(fonte):
    assert lyrics_source_rank(fonte) == 2
    assert lyrics_source_rank(fonte, bilingual=True, translation_kind="humana") == 1
    assert lyrics_source_rank(fonte, bilingual=True, translation_kind="automatica") == 2


def test_plana_nunca_entra_mesmo_com_false_antigo():
    for existente in ("", PLANA, SINCRONIZADA):
        for forcar in (False, True):
            assert not decidir_substituicao_letra(existente, PLANA, forcar=forcar, only_synced_lyrics=False)


# ------------------------------------------------------------ integração
def _engine(candidata_lrclib):
    engine = LyricsEngine(session=MagicMock(), settings=OpcoesLetra(lyrics_providers=("lrclib",)))
    engine._provider_lrclib = MagicMock(return_value=candidata_lrclib)
    return engine


def test_force_sobrescreve_plana_com_sincronizada(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(arquivo, {"LYRICS": PLANA})
    resultado = _engine(candidata()).fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True
    )
    assert resultado["success"] is True
    assert resultado["kept_existing"] is False
    assert ler_tags(arquivo)["LYRICS"] == [SINCRONIZADA]


def test_force_sem_sincronizada_plana_nao_completa_e_fica_intacta(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(arquivo, {"LYRICS": PLANA})
    resultado = _engine(None).fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["success"] is False
    assert resultado["kept_existing"] is False  # plana não conta como completa
    assert resultado["synchronized"] is False
    assert ler_tags(arquivo)["LYRICS"] == [PLANA]  # sem substituto, intacta


def test_force_nao_rebaixa_boa(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {"LYRICS": SINCRONIZADA, "LYRICS_SOURCE": "Qobuz", "LYRICS_BILINGUAL": "0"},
    )
    engine = _engine(candidata(texto=OUTRA))  # LRCLIB, rank pior
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["kept_existing"] is True
    assert resultado["synchronized"] is True
    assert resultado["source"] == "Qobuz"
    assert ler_tags(arquivo)["LYRICS"] == [SINCRONIZADA]
    # Fonte pior nem é consultada: o teto vem da existente.
    engine._provider_lrclib.assert_not_called()


def test_force_empate_renova_e_sem_force_mantem(tmp_path):
    for forcar, esperado in ((False, SINCRONIZADA), (True, OUTRA)):
        arquivo = flac_minimo(tmp_path / f"faixa-{forcar}.flac")
        gravar_tags(
            arquivo,
            {"LYRICS": SINCRONIZADA, "LYRICS_SOURCE": "LRCLIB", "LYRICS_BILINGUAL": "0"},
        )
        resultado = _engine(candidata(texto=OUTRA)).fetch_and_inject(
            arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=forcar
        )
        assert ler_tags(arquivo)["LYRICS"] == [esperado]
        assert resultado["kept_existing"] is (not forcar)


def test_existente_desconhecida_nao_e_sobrescrita(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(arquivo, {"LYRICS": SINCRONIZADA})  # sem fonte: conta boa
    resultado = _engine(candidata(texto=OUTRA)).fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True
    )
    assert resultado["kept_existing"] is True
    assert ler_tags(arquivo)["LYRICS"] == [SINCRONIZADA]


def test_force_destino_arquivo_protege_sidecar_bom(tmp_path):
    # Embutida plana não esconde o .lrc sincronizado da Qobuz:
    # gravando só em arquivo, LRCLIB pior não sobrescreve o sidecar.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_existente(arquivo, {"LYRICS": PLANA})
    (tmp_path / "faixa.lrc").write_text(f"[by:Qobuz]\n[la:en]\n{SINCRONIZADA}\n", encoding="utf-8")
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(lyrics_providers=("lrclib",), lyrics_location="arquivo"),
    )
    engine._provider_lrclib = MagicMock(return_value=candidata(texto=OUTRA))
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["kept_existing"] is True
    assert SINCRONIZADA in (tmp_path / "faixa.lrc").read_text(encoding="utf-8")


def test_force_sidecar_bilingue_nao_perde_traducao(tmp_path):
    # [la:en+pt] no sidecar = bilíngue existente; monolíngue de
    # mesmo rank não sobrescreve no force.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    bilingue = "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again\n[00:03.000]De novo"
    (tmp_path / "faixa.lrc").write_text(f"[by:LRCLIB]\n[la:en+pt]\n{bilingue}\n", encoding="utf-8")
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(lyrics_providers=("lrclib",), lyrics_location="arquivo"),
    )
    engine._provider_lrclib = MagicMock(return_value=candidata(texto=OUTRA))
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["kept_existing"] is True
    assert resultado["bilingual"] is True
    assert "Olá mundo" in (tmp_path / "faixa.lrc").read_text(encoding="utf-8")


def test_sidecar_ttml_fonte_persistida_e_plano_sem_tempo_inventado(tmp_path):
    from ultra_core.letras.engine import letra_sincronizada_valida
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, gravar_sidecar_ttml

    arquivo = flac_minimo(tmp_path / "faixa.flac")
    estruturada = LetraEstruturada(
        linhas=(LinhaLetra(texto="Hello world", inicio_ms=1000),),
        idioma_original="en",
    )
    assert gravar_sidecar_ttml(arquivo, estruturada, fonte="LRCLIB")
    existente = LyricsEngine._letra_existente(arquivo, {"ttml_arquivo"})
    assert existente is not None and existente["source"] == "LRCLIB"
    # TTML plano nunca grava, nem com false antigo; o sincronizado fica.
    plano = LetraEstruturada(linhas=(LinhaLetra(texto="Hello world"),), idioma_original="en")
    assert gravar_sidecar_ttml(arquivo, plano, fonte="Qobuz", only_synced_lyrics=False) is False
    existente = LyricsEngine._letra_existente(arquivo, {"ttml_arquivo"})
    assert existente is not None and existente["source"] == "LRCLIB"
    assert letra_sincronizada_valida(existente["texto"])


def test_sidecar_lrc_tipo_automatica_nao_vira_humana(tmp_path):
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    bilingue = "[00:01.000]Hello world\n[00:01.000]Olá mundo"
    (tmp_path / "faixa.lrc").write_text(
        f"[by:LRCLIB]\n[la:en+pt]\n[tr:automatica]\n{bilingue}\n", encoding="utf-8"
    )
    existente = LyricsEngine._letra_existente(arquivo, {"lrc_arquivo"})
    assert existente is not None
    assert existente["bilingual"] is True
    assert existente["tipo"] == "automatica"


def _engine_destinos(candidata_lrclib, **opcoes):
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(lyrics_providers=("lrclib",), **opcoes),
    )
    engine._provider_lrclib = MagicMock(return_value=candidata_lrclib)
    return engine


def test_force_ambos_preenche_vazio_sem_rebaixar_destino_bom(tmp_path):
    # Embutida Qobuz boa + .lrc vazio, gravando nos dois: a LRCLIB
    # pior preenche o destino vazio e não sobrescreve a embutida.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {"LYRICS": SINCRONIZADA, "LYRICS_SOURCE": "Qobuz", "LYRICS_BILINGUAL": "0"},
    )
    engine = _engine_destinos(candidata(texto=OUTRA), lyrics_location="ambos")
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["success"] is True
    assert resultado["saved_external"] is True
    assert ler_tags(arquivo)["LYRICS"] == [SINCRONIZADA]  # destino bom preservado
    assert OUTRA in (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
    engine._provider_lrclib.assert_called()  # destino vazio não ganha teto


def test_force_ambos_sidecar_bom_preservado_e_embutida_plana_corrigida(tmp_path):
    # Inverso: .lrc Qobuz bom + embutida plana, gravando nos dois:
    # corrige a embutida sem tocar o sidecar.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(arquivo, {"LYRICS": PLANA})
    (tmp_path / "faixa.lrc").write_text(f"[by:Qobuz]\n[la:en]\n{SINCRONIZADA}\n", encoding="utf-8")
    engine = _engine_destinos(candidata(texto=OUTRA), lyrics_location="ambos")
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["success"] is True
    assert ler_tags(arquivo)["LYRICS"] == [OUTRA]
    sidecar = (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
    assert SINCRONIZADA in sidecar and OUTRA not in sidecar


def test_force_ttml_externo_so_arquivo_consulta_e_renova(tmp_path):
    # Prova da thread TTML: .ttml externo monolíngue gravado pelo
    # motor (fonte persistida no XML), sem letra embutida; no
    # --force só-TTML-arquivo a fonte é consultada e o empate renova.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    opcoes = {"lyrics_format": "ttml", "lyrics_location": "arquivo"}
    primeiro = _engine_destinos(candidata(), **opcoes).fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True
    )
    assert primeiro["success"] is True and primeiro["saved_ttml"] is True
    assert "ultra-core:fonte=LRCLIB" in (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
    engine = _engine_destinos(candidata(texto=OUTRA), **opcoes)
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    engine._provider_lrclib.assert_called()  # origem conhecida não bloqueia
    assert resultado["success"] is True and resultado["kept_existing"] is False
    assert "Hello world" in (tmp_path / "faixa.ttml").read_text(encoding="utf-8")
    existente = LyricsEngine._letra_existente(arquivo, {"ttml_arquivo"})
    assert existente is not None and existente["source"] == "LRCLIB"
    assert "[00:02.000]" in existente["texto"]  # renovou para a OUTRA


def test_force_ttml_externo_sem_fonte_continua_conservador(tmp_path):
    # .ttml de outro programa, sem marca de fonte: origem
    # desconhecida conta como boa e nada sobrescreve.
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, renderizar_ttml

    arquivo = flac_minimo(tmp_path / "faixa.flac")
    estruturada = LetraEstruturada(
        linhas=(LinhaLetra(texto="Hello world", inicio_ms=1000),),
        idioma_original="en",
    )
    (tmp_path / "faixa.ttml").write_text(renderizar_ttml(estruturada), encoding="utf-8")
    engine = _engine_destinos(candidata(texto=OUTRA), lyrics_format="ttml", lyrics_location="arquivo")
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["kept_existing"] is True
    # LRCLIB é consultado (original PT classe 0 venceria o mono EN),
    # mas candidata EN de rank pior não sobrescreve o desconhecido.
    engine._provider_lrclib.assert_called()


def test_ttml_embutido_antigo_preserva_fonte_ao_preencher_lrc(tmp_path):
    # TTML embutido antigo (sem marca, fonte só nas tags) + LRC
    # vazio, ambos/embutida: 1ª execução preenche o LRC com LRCLIB
    # e grava a fonte antiga no XML; 2ª não rebaixa o TTML Qobuz.
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, renderizar_ttml

    arquivo = flac_minimo(tmp_path / "faixa.flac")
    estruturada = LetraEstruturada(
        linhas=(LinhaLetra(texto="Hello world", inicio_ms=1000),),
        idioma_original="en",
    )
    ttml_antigo = renderizar_ttml(estruturada)  # sem marca de fonte
    gravar_tags(arquivo, {"LYRICS_TTML": ttml_antigo, "LYRICS_SOURCE": "Qobuz"})
    opcoes = {"lyrics_format": "ambos", "lyrics_location": "embutida"}
    primeiro = _engine_destinos(candidata(texto=OUTRA), **opcoes).fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True
    )
    assert primeiro["success"] is True
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [OUTRA]  # LRC vazio preenchido
    assert "ultra-core:fonte=Qobuz" in tags["LYRICS_TTML"][0]  # fonte preservada
    existente = LyricsEngine._letra_existente(arquivo, {"ttml_embutida"})
    assert existente is not None and existente["source"] == "Qobuz"
    # Segunda execução igual: TTML Qobuz não vira LRCLIB por empate.
    segundo = _engine_destinos(candidata(texto=SINCRONIZADA), **opcoes).fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True
    )
    assert segundo["success"] is True  # LRC renova no empate
    tags = ler_tags(arquivo)
    assert "ultra-core:fonte=Qobuz" in tags["LYRICS_TTML"][0]
    assert "[00:01.000]" in LyricsEngine._letra_existente(arquivo, {"ttml_embutida"})["texto"]


def test_reserva_so_do_arquivo_nao_bloqueia_melhora_da_embutida(tmp_path):
    # Embutida Musixmatch (rank 4) + .lrc vazio, ambos: Unison
    # monolíngue (rank 5) vira reserva só do arquivo; LyricsPlus
    # (rank 3, sem tradução) não é pulada e melhora a embutida.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {"LYRICS": SINCRONIZADA, "LYRICS_SOURCE": "Musixmatch", "LYRICS_BILINGUAL": "0"},
    )
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(
            lyrics_providers=("unison", "lyricsplus"),
            lyrics_location="ambos",
            lyrics_translation_lang="pt",
        ),
    )
    engine._provider_unison = MagicMock(return_value=candidata(texto=OUTRA, source="Unison"))
    engine._provider_lyricsplus = MagicMock(
        return_value=candidata(texto="[00:05.000]Hello world\n[00:07.000]Again", source="LyricsPlus")
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    engine._provider_lyricsplus.assert_called()  # não pulada pela reserva
    assert resultado["success"] is True
    assert "[00:05.000]" in ler_tags(arquivo)["LYRICS"][0]  # embutida melhorou
    assert (tmp_path / "faixa.lrc").exists()  # arquivo preenchido


def test_ttml_embutido_multivalor_preservado_ao_preencher_lrc(tmp_path):
    # Duas versões TTML em LYRICS_TTML: preencher o LRC marca a
    # fonte antiga nas duas e não apaga nenhuma.
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, renderizar_ttml

    arquivo = flac_minimo(tmp_path / "faixa.flac")
    versoes = [
        renderizar_ttml(
            LetraEstruturada(linhas=(LinhaLetra(texto=texto, inicio_ms=1000),), idioma_original="en")
        )
        for texto in ("Hello world", "Outra versão")
    ]
    gravar_tags(arquivo, {"LYRICS_TTML": versoes, "LYRICS_SOURCE": "Qobuz"})
    engine = _engine_destinos(candidata(texto=OUTRA), lyrics_format="ambos", lyrics_location="embutida")
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["success"] is True
    gravadas = ler_tags(arquivo)["LYRICS_TTML"]
    assert len(gravadas) == 2
    assert all("ultra-core:fonte=Qobuz" in valor for valor in gravadas)
    assert "Hello world" in gravadas[0] and "Outra versão" in gravadas[1]


def test_resultado_agrega_formatos_de_candidata_e_reserva(tmp_path):
    # LRC Qobuz monolíngue sem TTML, ambos/embutida: BiniLyrics
    # bilíngue preenche o TTML e a reserva Qobuz renova o LRC;
    # o resultado informa os dois formatos gravados.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {"LYRICS": SINCRONIZADA, "LYRICS_SOURCE": "Qobuz", "LYRICS_BILINGUAL": "0"},
    )
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(
            lyrics_providers=("qobuz", "binilyrics"),
            lyrics_format="ambos",
            lyrics_location="embutida",
            lyrics_translation_lang="pt",
        ),
    )
    engine._provider_qobuz = MagicMock(return_value=candidata(texto=OUTRA, source="Qobuz"))
    bilingue = "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again\n[00:03.000]De novo"
    engine._provider_binilyrics = MagicMock(
        return_value=candidata(texto=bilingue, source="BiniLyrics", bilingual=True, language="en+pt")
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["success"] is True
    assert resultado["embedded_lrc"] is True
    assert resultado["embedded_ttml"] is True
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [OUTRA]  # reserva renovou o LRC
    assert "ultra-core:fonte=BiniLyrics" in tags["LYRICS_TTML"][0]


def test_ttml_m4a_utf16_preservado_ao_marcar_utf8(tmp_path):
    # M4A com TTML vazio + UTF-16 + UTF-8 sem marca: preencher o
    # LRC marca só o UTF-8; o UTF-16 fica byte a byte intacto.
    from mutagen.mp4 import MP4, AtomDataType, MP4FreeForm

    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, renderizar_ttml

    def _box(tipo, payload):
        return struct.pack(">I", 8 + len(payload)) + tipo + payload

    caminho = tmp_path / "faixa.m4a"
    caminho.write_bytes(_box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42") + _box(b"moov", b""))
    arquivo = str(caminho)
    ttml_utf8 = renderizar_ttml(
        LetraEstruturada(linhas=(LinhaLetra(texto="Hello world", inicio_ms=1000),), idioma_original="en")
    )
    ttml_utf16 = renderizar_ttml(
        LetraEstruturada(linhas=(LinhaLetra(texto="Outra versão", inicio_ms=1000),), idioma_original="en")
    )
    audio = MP4(arquivo)
    audio.add_tags()
    audio["----:com.apple.iTunes:LYRICS_TTML"] = [
        MP4FreeForm(b""),
        MP4FreeForm(ttml_utf16.encode("utf-16"), dataformat=AtomDataType.UTF16),
        MP4FreeForm(ttml_utf8.encode("utf-8")),
    ]
    audio["----:com.apple.iTunes:LYRICS_SOURCE"] = [MP4FreeForm(b"Qobuz")]
    audio.save()

    engine = _engine_destinos(candidata(texto=OUTRA), lyrics_format="ambos", lyrics_location="embutida")
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["success"] is True
    valores = MP4(arquivo)["----:com.apple.iTunes:LYRICS_TTML"]
    assert len(valores) == 3
    assert bytes(valores[0]) == b""
    assert valores[1].dataformat == AtomDataType.UTF16
    texto_utf16 = bytes(valores[1]).decode("utf-16")  # codificação preservada
    assert "Outra versão" in texto_utf16 and "ultra-core:fonte=Qobuz" in texto_utf16
    assert b"ultra-core:fonte=Qobuz" in bytes(valores[2])  # UTF-8 marcado


def _ttml_marcado(texto, fonte, inicio_ms=1000, traducao=""):
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, renderizar_ttml

    estruturada = LetraEstruturada(
        linhas=(LinhaLetra(texto=texto, inicio_ms=inicio_ms, traducao=traducao),),
        idioma_original="en",
        idioma_traducao="pt" if traducao else "",
        tipo_traducao="humana" if traducao else "",
    )
    return renderizar_ttml(estruturada, fonte=fonte)


def test_ttml_multivalor_fora_da_duracao_nao_esconde_versao_boa(tmp_path):
    # BiniLyrics sincronizada + Qobuz com verso aos 3:30 numa faixa
    # de 2min: LRCLIB não apaga as duas; só preenche o LRC vazio.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    versoes = [
        _ttml_marcado("Hello world", "BiniLyrics"),
        _ttml_marcado("Hello world", "Qobuz", inicio_ms=210000),
    ]
    gravar_tags(arquivo, {"LYRICS_TTML": versoes, "LYRICS_SOURCE": "Qobuz"})
    engine = _engine_destinos(candidata(texto=OUTRA), lyrics_format="ambos", lyrics_location="embutida")
    resultado = engine.fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True, duration=120
    )
    assert resultado["success"] is True
    assert ler_tags(arquivo)["LYRICS"] == [OUTRA]
    assert len(ler_tags(arquivo)["LYRICS_TTML"]) == 2  # nenhuma apagada


def test_ttml_multivalor_humana_fora_da_primeira_protege(tmp_path):
    # Qobuz monolíngue + BiniLyrics com tradução humana: outra
    # Qobuz monolíngue não apaga as duas no force.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    versoes = [
        _ttml_marcado("Hello world", "Qobuz"),
        _ttml_marcado("Hello world", "BiniLyrics", traducao="Olá mundo"),
    ]
    gravar_tags(arquivo, {"LYRICS_TTML": versoes, "LYRICS_SOURCE": "Qobuz"})
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(lyrics_providers=("qobuz",), lyrics_format="ambos", lyrics_location="embutida"),
    )
    engine._provider_qobuz = MagicMock(return_value=candidata(texto=OUTRA, source="Qobuz"))
    resultado = engine.fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True, duration=180
    )
    assert resultado["success"] is True  # LRC vazio preenchido
    gravadas = ler_tags(arquivo)["LYRICS_TTML"]
    assert len(gravadas) == 2
    assert "Olá mundo" in gravadas[1]  # humana preservada


def test_ttml_m4a_utf16be_sem_bom_protegido(tmp_path):
    # Único TTML Qobuz em UTF-16BE sem BOM: leitura reconhece e
    # LRCLIB inferior não substitui no force.
    from mutagen.mp4 import MP4, AtomDataType, MP4FreeForm

    def _box(tipo, payload):
        return struct.pack(">I", 8 + len(payload)) + tipo + payload

    caminho = tmp_path / "faixa.m4a"
    caminho.write_bytes(_box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42") + _box(b"moov", b""))
    arquivo = str(caminho)
    ttml = _ttml_marcado("Hello world", "Qobuz")
    audio = MP4(arquivo)
    audio.add_tags()
    audio["----:com.apple.iTunes:LYRICS_TTML"] = [
        MP4FreeForm(ttml.encode("utf-16-be"), dataformat=AtomDataType.UTF16)
    ]
    audio["----:com.apple.iTunes:LYRICS_SOURCE"] = [MP4FreeForm(b"Qobuz")]
    audio.save()

    existente = LyricsEngine._letra_existente(arquivo, {"ttml_embutida"})
    assert existente is not None and existente["source"] == "Qobuz"
    engine = _engine_destinos(candidata(texto=OUTRA), lyrics_format="ambos", lyrics_location="embutida")
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["success"] is True  # só o LRC vazio
    valores = MP4(arquivo)["----:com.apple.iTunes:LYRICS_TTML"]
    assert len(valores) == 1
    assert valores[0].dataformat == AtomDataType.UTF16
    assert "Hello world" in bytes(valores[0]).decode("utf-16-be")


def test_parcial_sem_traducao_nao_encerra_cascata(tmp_path):
    # Sem idioma de tradução: Unison preenche o .lrc vazio como
    # parcial e LyricsPlus ainda é consultada p/ a embutida.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {"LYRICS": SINCRONIZADA, "LYRICS_SOURCE": "Musixmatch", "LYRICS_BILINGUAL": "0"},
    )
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(
            lyrics_providers=("unison", "lyricsplus"),
            lyrics_location="ambos",
            lyrics_translation_lang="",
        ),
    )
    engine._provider_unison = MagicMock(return_value=candidata(texto=OUTRA, source="Unison"))
    engine._provider_lyricsplus = MagicMock(
        return_value=candidata(texto="[00:05.000]Hello world\n[00:07.000]Again", source="LyricsPlus")
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    engine._provider_lyricsplus.assert_called()
    assert resultado["success"] is True
    assert "[00:05.000]" in ler_tags(arquivo)["LYRICS"][0]  # embutida atualizou
    assert (tmp_path / "faixa.lrc").exists()


def test_google_nao_chamado_apos_humana_na_reserva(tmp_path, monkeypatch):
    # BiniLyrics humana preenche o TTML; reserva Qobuz renova o
    # LRC sem consultar o Google (humana já encontrada).
    import ultra_core.letras.engine as modulo_engine

    tradutor = MagicMock(side_effect=AssertionError("Google não devia ser chamado"))
    monkeypatch.setattr(modulo_engine, "traduzir_lrc_automatico", tradutor)
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {"LYRICS": SINCRONIZADA, "LYRICS_SOURCE": "Qobuz", "LYRICS_BILINGUAL": "0"},
    )
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(
            lyrics_providers=("qobuz", "binilyrics"),
            lyrics_format="ambos",
            lyrics_location="embutida",
            lyrics_translation_lang="pt",
            lyrics_auto_translation=True,
        ),
    )
    engine._provider_qobuz = MagicMock(return_value=candidata(texto=OUTRA, source="Qobuz", language="en"))
    bilingue = "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again\n[00:03.000]De novo"
    engine._provider_binilyrics = MagicMock(
        return_value=candidata(texto=bilingue, source="BiniLyrics", bilingual=True, language="en+pt")
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    tradutor.assert_not_called()
    assert resultado["success"] is True
    assert resultado["embedded_lrc"] is True and resultado["embedded_ttml"] is True
    assert ler_tags(arquivo)["LYRICS"] == [OUTRA]  # reserva original, sem Google


def test_ttml_m4a_utf16_legado_duas_execucoes(tmp_path):
    # TTML legado UTF-16 Qobuz sem LRC: 1ª execução preenche o LRC
    # marcando a fonte no UTF-16; 2ª não substitui por LRCLIB.
    from mutagen.mp4 import MP4, AtomDataType, MP4FreeForm

    def _box(tipo, payload):
        return struct.pack(">I", 8 + len(payload)) + tipo + payload

    caminho = tmp_path / "faixa.m4a"
    caminho.write_bytes(_box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42") + _box(b"moov", b""))
    arquivo = str(caminho)
    from ultra_core.letras.ttml import LetraEstruturada, LinhaLetra, renderizar_ttml

    ttml = renderizar_ttml(
        LetraEstruturada(linhas=(LinhaLetra(texto="Hello world", inicio_ms=1000),), idioma_original="en")
    )  # legado, sem marca
    audio = MP4(arquivo)
    audio.add_tags()
    audio["----:com.apple.iTunes:LYRICS_TTML"] = [
        MP4FreeForm(ttml.encode("utf-16"), dataformat=AtomDataType.UTF16)
    ]
    audio["----:com.apple.iTunes:LYRICS_SOURCE"] = [MP4FreeForm(b"Qobuz")]
    audio.save()

    opcoes = {"lyrics_format": "ambos", "lyrics_location": "embutida"}
    primeiro = _engine_destinos(candidata(texto=OUTRA), **opcoes).fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True
    )
    assert primeiro["success"] is True
    valor = MP4(arquivo)["----:com.apple.iTunes:LYRICS_TTML"][0]
    assert valor.dataformat == AtomDataType.UTF16
    assert "ultra-core:fonte=Qobuz" in bytes(valor).decode("utf-16")
    segundo = _engine_destinos(candidata(texto=SINCRONIZADA), **opcoes).fetch_and_inject(
        arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True
    )
    assert segundo["success"] is True  # LRC renova no empate
    valor = MP4(arquivo)["----:com.apple.iTunes:LYRICS_TTML"][0]
    assert "Hello world" in bytes(valor).decode("utf-16")
    existente = LyricsEngine._letra_existente(arquivo, {"ttml_embutida"})
    assert existente is not None and existente["source"] == "Qobuz"


def test_parcial_incompativel_ttml_nao_faz_pular_fonte_capaz(tmp_path):
    # Unison com [offset:] não gera TTML: não cobre o destino nem
    # faz pular a LRCLIB conversível que preenche o TTML vazio.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    gravar_tags(
        arquivo,
        {"LYRICS": SINCRONIZADA, "LYRICS_SOURCE": "Musixmatch", "LYRICS_BILINGUAL": "0"},
    )
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(
            lyrics_providers=("unison", "lyricsplus", "lrclib"),
            lyrics_format="ambos",
            lyrics_location="embutida",
            lyrics_translation_lang="",
        ),
    )
    engine._provider_unison = MagicMock(
        return_value=candidata(texto=f"[offset:250]\n{OUTRA}", source="Unison")
    )
    engine._provider_lyricsplus = MagicMock(return_value=None)
    engine._provider_lrclib = MagicMock(return_value=candidata(texto=OUTRA))
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    engine._provider_lrclib.assert_called()
    assert resultado["success"] is True
    assert resultado["embedded_ttml"] is True
    assert "LYRICS_TTML" in ler_tags(arquivo)


def test_parcial_melhor_prioridade_ocupa_destino(tmp_path):
    # BiniLyrics (3) e Musixmatch (4) só atendem o .lrc vazio
    # (embutida humana protegida): grava a de melhor prioridade.
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    bilingue = "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again\n[00:03.000]De novo"
    gravar_tags(
        arquivo,
        {"LYRICS": bilingue, "LYRICS_SOURCE": "Musixmatch", "LYRICS_BILINGUAL": "1"},
    )
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(
            lyrics_providers=("binilyrics", "musixmatch"),
            lyrics_location="ambos",
            lyrics_translation_lang="",
        ),
    )
    engine._provider_binilyrics = MagicMock(return_value=candidata(texto=OUTRA, source="BiniLyrics"))
    engine._provider_musixmatch = MagicMock(return_value=candidata(texto=SINCRONIZADA, source="Musixmatch"))
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["success"] is True
    sidecar = (tmp_path / "faixa.lrc").read_text(encoding="utf-8")
    assert "[by:BiniLyrics]" in sidecar
    assert ler_tags(arquivo)["LYRICS"] == [bilingue]  # humana preservada


def test_reserva_presumida_rejeitada_devolve_destino_a_principal(tmp_path, monkeypatch):
    # Reserva Musixmatch contando com Google bloqueia o LRC da
    # LyricsPlus; Google não traduz (já português) e a reserva é
    # rejeitada: a principal atualiza LRC e TTML.
    import ultra_core.letras.engine as modulo_engine
    from ultra_core.letras import comentario as letra_comentario

    monkeypatch.setattr(modulo_engine, "traduzir_lrc_automatico", MagicMock(return_value=None))
    arquivo = flac_minimo(tmp_path / "faixa.flac")
    bilingue = "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again\n[00:03.000]De novo"
    linha = letra_comentario.build_line(
        "Musixmatch", bilingual=True, language="en+pt", translation_kind="automatica"
    )
    gravar_tags(
        arquivo,
        {
            "LYRICS": bilingue,
            "LYRICS_SOURCE": "Musixmatch",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_TTML": _ttml_marcado("Hello world", "LyricsPlus"),
            "COMMENT": linha,
        },
    )
    engine = LyricsEngine(
        session=MagicMock(),
        settings=OpcoesLetra(
            lyrics_providers=("musixmatch", "lyricsplus"),
            lyrics_format="ambos",
            lyrics_location="embutida",
            lyrics_translation_lang="pt",
            lyrics_auto_translation=True,
        ),
    )
    engine._provider_musixmatch = MagicMock(
        return_value=candidata(texto=OUTRA, source="Musixmatch", language="")
    )
    portugues = "[00:05.000]Olá mundo\n[00:07.000]De novo"
    engine._provider_lyricsplus = MagicMock(
        return_value=candidata(texto=portugues, source="LyricsPlus", language="pt")
    )
    resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
    assert resultado["success"] is True
    assert resultado["embedded_lrc"] is True and resultado["embedded_ttml"] is True
    tags = ler_tags(arquivo)
    assert tags["LYRICS"] == [portugues]  # principal recuperou o LRC
    assert "ultra-core:fonte=LyricsPlus" in tags["LYRICS_TTML"][0]
