"""Tradução juntas ou separadas, sem duplicar.

``lyrics_separate_translation=false`` (padrão, juntas): original e
tradução intercalados em ``LYRICS`` com timestamps iguais (Neutron),
sem campo. ``true`` (separadas): original só em ``LYRICS`` e tradução
só em ``LYRICS-PT``/``LYRICS-EN``, só com LRC embutida na matriz
``lyrics_format`` x ``lyrics_location``. Migração de representação
existente é só com ``--force`` nos dois sentidos, preservando
alternativa diferente (download/lyrics/tags/existente/sidecar/TTML,
FLAC/MP3/M4A).
"""

import struct
from types import SimpleNamespace
from unittest.mock import MagicMock

import mutagen.id3 as id3
import pytest

from ultra_core.configuracao import CHAVES_COMUNS, completar, definir, ler_config, ler_valores, obter
from ultra_core.letras import destinos_letra
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine
from ultra_core.letras.provedores import OpcoesLetra
from ultra_core.letras.ttml import (
    LetraEstruturada,
    LinhaLetra,
    aplicar_derivados_letra,
    campo_eh_traducao_exata_da_principal,
    letra_de_lrcs,
    plano_remocao_campo_exato,
    renderizar_ttml,
    separar_principal_intercalada,
)
from ultra_core.tags import LetraEmbutida, OpcoesTags, gravar_tags, gravar_tags_e_letra, ler_tags

pytestmark = pytest.mark.unit

PRINCIPAL = "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again\n[00:03.000]De novo"
ORIGINAL = "[00:01.000]Hello world\n[00:03.000]Again"
TRADUCAO = "[00:01.000]Olá mundo\n[00:03.000]De novo"
ALTERNATIVA = "[00:01.000]Oi mundo\n[00:03.000]Outra vez"
COMENTARIO_CAMPO = "Letra: Qobuz (sincronizada, bilíngue EN+PT, campo LYRICS-PT)"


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


def mp3_minimo(caminho):
    id3.ID3().save(str(caminho))
    return str(caminho)


def _box(tipo, payload):
    return struct.pack(">I", 8 + len(payload)) + tipo + payload


def m4a_minimo(caminho):
    caminho.write_bytes(_box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42") + _box(b"moov", b""))
    return str(caminho)


CRIADORES = {"flac": flac_minimo, "mp3": mp3_minimo, "m4a": m4a_minimo}


@pytest.fixture(params=["flac", "mp3", "m4a"])
def arquivo(request, tmp_path):
    return CRIADORES[request.param](tmp_path / f"faixa.{request.param}")


def estruturada():
    return letra_de_lrcs(
        ORIGINAL, TRADUCAO, idioma_original="en", idioma_traducao="pt", tipo_traducao="humana"
    )


def candidata():
    return LyricsCandidate(
        PRINCIPAL,
        "Qobuz",
        True,
        language="en+pt",
        bilingual=True,
        translation_kind="humana",
        estruturada=estruturada(),
    )


def engine_com(candidata_ou_none, **settings):
    base = {"lyrics_translation_lang": "pt", "lyrics_providers": ("qobuz",)}
    base.update(settings)
    engine = LyricsEngine(session=MagicMock(), settings=SimpleNamespace(**base))
    for provider in engine.PROVIDERS:
        setattr(engine, provider, MagicMock(return_value=None))
    engine._provider_qobuz = MagicMock(return_value=candidata_ou_none)
    return engine


# ------------------------------------------------------------------ config
class TestConfig:
    def test_padrao_desligado_na_tabela_e_nas_opcoes(self):
        chave = next(c for c in CHAVES_COMUNS if c.nome == "lyrics_separate_translation")
        assert (chave.tipo, chave.padrao) == ("bool", "false")
        assert "LYRICS-<LANG>" in chave.descricao
        assert "juntas" in chave.descricao and "separadas" in chave.descricao
        assert "sem duplicar" in chave.descricao
        assert "nenhum player comum lê" in chave.descricao
        assert OpcoesLetra().lyrics_separate_translation is False
        assert OpcoesLetra().destinos.campo_traducao_embutido is False
        assert destinos_letra("lrc", "embutida").campo_traducao_embutido is False
        assert (
            destinos_letra("lrc", "embutida", lyrics_separate_translation=True).campo_traducao_embutido
            is True
        )
        # Opt-in não cria destino fora da matriz.
        assert (
            destinos_letra("ttml", "embutida", lyrics_separate_translation=True).campo_traducao_embutido
            is False
        )
        assert (
            destinos_letra("lrc", "arquivo", lyrics_separate_translation=True).campo_traducao_embutido
            is False
        )

    def test_completar_definir_e_ler(self, tmp_path):
        caminho = tmp_path / "config.ini"
        caminho.write_text("[qobuz]\n", encoding="utf-8")
        assert ler_valores(ler_config(str(caminho)), "qobuz")["lyrics_separate_translation"] is False
        acrescentadas = completar(str(caminho), "qobuz")
        assert "lyrics_separate_translation" in acrescentadas
        texto = caminho.read_text(encoding="utf-8")
        assert "lyrics_separate_translation = false" in texto
        assert "# lyrics_separate_translation:" in texto  # ajuda no próprio config
        definir(str(caminho), "qobuz", "lyrics_separate_translation", True)
        assert obter(str(caminho), "qobuz", "lyrics_separate_translation") == "true"
        assert ler_valores(ler_config(str(caminho)), "qobuz")["lyrics_separate_translation"] is True


# ------------------------------------------------------------------ exato
class TestExato:
    def test_exato_e_alternativa(self):
        assert campo_eh_traducao_exata_da_principal(PRINCIPAL, "LYRICS-PT", TRADUCAO, "en+pt")
        assert not campo_eh_traducao_exata_da_principal(PRINCIPAL, "LYRICS-PT", ALTERNATIVA, "en+pt")
        # Outro idioma declarado: campo PT não é a tradução EN da principal.
        assert not campo_eh_traducao_exata_da_principal(PRINCIPAL, "LYRICS-PT", TRADUCAO, "en+en")
        # Timestamp diferente, metadado, pausa a mais e principal ambígua: fica.
        assert not campo_eh_traducao_exata_da_principal(
            PRINCIPAL, "LYRICS-PT", "[00:02.000]Olá mundo\n[00:03.000]De novo", "en+pt"
        )
        assert not campo_eh_traducao_exata_da_principal(
            PRINCIPAL, "LYRICS-PT", f"[by:Qobuz]\n{TRADUCAO}", "en+pt"
        )
        assert not campo_eh_traducao_exata_da_principal(
            PRINCIPAL + "\n[00:01.000]terceira", "LYRICS-PT", TRADUCAO, "en+pt"
        )

    def test_word_tags_fazem_parte_do_exato(self):
        principal_word = (
            "[00:01.000]Hello world\n[00:01.000]<00:01.000>Olá <00:01.300>mundo\n"
            "[00:03.000]Again\n[00:03.000]De novo"
        )
        campo_word = "[00:01.000]<00:01.000>Olá <00:01.300>mundo\n[00:03.000]De novo"
        assert campo_eh_traducao_exata_da_principal(principal_word, "LYRICS-PT", campo_word, "en+pt")
        # Campo por palavra com principal só por linha guarda informação
        # que a principal não tem: não é duplicata exata, preserva.
        assert not campo_eh_traducao_exata_da_principal(PRINCIPAL, "LYRICS-PT", campo_word, "en+pt")

    def test_plano_preserva_alternativa_multivalor_e_outro_idioma(self):
        plano = plano_remocao_campo_exato(
            {"LYRICS-PT": [TRADUCAO, ALTERNATIVA], "LYRICS-EN": [ORIGINAL]},
            PRINCIPAL,
            "en+pt",
        )
        assert plano == {"LYRICS-PT": [ALTERNATIVA]}


# ------------------------------------------------------------------ matriz
class TestMatrizRetroativo:
    @pytest.mark.parametrize("formato", ["lrc", "ttml", "ambos"])
    @pytest.mark.parametrize("local", ["embutida", "arquivo", "ambos"])
    @pytest.mark.parametrize("separada", [False, True])
    def test_matriz_formato_local_x_representacao(self, tmp_path, formato, local, separada):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {
                "LYRICS": PRINCIPAL,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
            },
        )
        resultado = aplicar_derivados_letra(
            arquivo, formato=formato, local=local, lyrics_separate_translation=separada
        )
        tags = ler_tags(arquivo)
        assert tags["LYRICS"] == [PRINCIPAL]  # principal intacta em toda a matriz
        # Juntas já gravada sem --force fica juntas nos dois valores:
        # campo novo duplicaria a tradução da principal.
        assert "LYRICS-PT" not in tags
        assert resultado.campo_acrescentado is False
        assert ("LYRICS_TTML" in tags) is (formato in ("ttml", "ambos") and local in ("embutida", "ambos"))
        assert (tmp_path / "faixa.lrc").exists() is (
            formato in ("lrc", "ambos") and local in ("arquivo", "ambos")
        )
        assert (tmp_path / "faixa.ttml").exists() is (
            formato in ("ttml", "ambos") and local in ("arquivo", "ambos")
        )
        if (tmp_path / "faixa.lrc").exists():
            assert PRINCIPAL in (tmp_path / "faixa.lrc").read_text(encoding="utf-8")

    @pytest.mark.parametrize("formato", ["lrc", "ttml", "ambos"])
    @pytest.mark.parametrize("local", ["embutida", "arquivo", "ambos"])
    def test_matriz_entrega_juntas_sem_campo(self, tmp_path, formato, local):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        engine = LyricsEngine(
            session=MagicMock(),
            settings=OpcoesLetra(lyrics_format=formato, lyrics_location=local),
        )
        result = {"success": False, "embedded": False, "saved_external": False, "saved_ttml": False}
        assert engine._deliver(arquivo, candidata(), result, destinos=destinos_letra(formato, local))
        tags = ler_tags(arquivo)
        assert "LYRICS-PT" not in tags
        assert result["translation_field"] is None
        assert result["lyrics_separate_translation"] is False
        if formato in ("lrc", "ambos") and local in ("embutida", "ambos"):
            assert tags["LYRICS"] == [PRINCIPAL]


# ------------------------------------------------------------------ retroativo force
class TestRetroativoForce:
    def _com_campo(self, arquivo, campo_valores, comentario=COMENTARIO_CAMPO):
        tags = {
            "LYRICS": PRINCIPAL,
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_SOURCE": "Qobuz",
            "COMMENT": comentario,
        }
        tags.update(campo_valores)
        gravar_tags(arquivo, tags)
        return arquivo

    def test_force_remove_exato_nos_tres_formatos(self, arquivo):
        self._com_campo(arquivo, {"LYRICS-PT": TRADUCAO})
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", forcar=True)
        assert resultado.campo_removido is True
        assert resultado.campo_traducao is None
        assert resultado.alterou is True
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas
        assert "campo LYRICS-PT" not in lidas["COMMENT"][0]
        # Idempotente: segunda vez não altera nada.
        de_novo = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", forcar=True)
        assert de_novo.alterou is False
        assert ler_tags(arquivo) == lidas

    def test_sem_force_preserva_e_force_separadas_migra(self, arquivo):
        self._com_campo(arquivo, {"LYRICS-PT": TRADUCAO})
        sem_force = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
        assert sem_force.campo_removido is False
        assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO]
        com_opt_in = aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", forcar=True, lyrics_separate_translation=True
        )
        assert com_opt_in.campo_removido is False
        assert com_opt_in.principal_atualizada is True
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]  # separadas: sem duplicar
        assert lidas["LYRICS-PT"] == [TRADUCAO]

    def test_force_preserva_alternativa_e_outro_idioma(self, arquivo):
        self._com_campo(arquivo, {"LYRICS-PT": ALTERNATIVA, "LYRICS-EN": ORIGINAL})
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", forcar=True)
        assert resultado.campo_removido is False
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS-PT"] == [ALTERNATIVA]
        assert lidas["LYRICS-EN"] == [ORIGINAL]

    def test_force_multivalor_tira_so_o_exato(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        self._com_campo(arquivo, {"LYRICS-PT": [TRADUCAO, ALTERNATIVA]})
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", forcar=True)
        assert resultado.campo_removido is True
        assert resultado.campo_traducao == "LYRICS-PT"  # alternativa resta
        assert ler_tags(arquivo)["LYRICS-PT"] == [ALTERNATIVA]

    @pytest.mark.parametrize(
        ("formato", "local"),
        [("lrc", "arquivo"), ("ttml", "embutida"), ("ttml", "arquivo"), ("ambos", "arquivo")],
    )
    def test_force_fora_da_matriz_lrc_embutida_preserva(self, tmp_path, formato, local):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        self._com_campo(arquivo, {"LYRICS-PT": TRADUCAO})
        resultado = aplicar_derivados_letra(arquivo, formato=formato, local=local, forcar=True)
        assert resultado.campo_removido is False
        assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO]

    def test_monolingue_mais_campo_force_intercala_e_remove_exato(self, arquivo):
        gravar_tags(
            arquivo,
            {
                "LYRICS": ORIGINAL,
                "LYRICS-PT": TRADUCAO,
                "LYRICS_LANG": "en",
                "LYRICS_SOURCE": "Qobuz",
                "COMMENT": COMENTARIO_CAMPO,
            },
        )
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", forcar=True)
        assert resultado.principal_atualizada is True
        assert resultado.campo_removido is True
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas

    def test_monolingue_mais_campo_sem_force_intercala_e_preserva(self, arquivo):
        gravar_tags(
            arquivo,
            {"LYRICS": ORIGINAL, "LYRICS-PT": TRADUCAO, "LYRICS_LANG": "en", "LYRICS_SOURCE": "Qobuz"},
        )
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
        assert resultado.principal_atualizada is True
        assert resultado.campo_removido is False
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]

    def test_ttml_embutido_gera_principal_sem_campo_padrao(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {"LYRICS_TTML": renderizar_ttml(estruturada()), "LYRICS_LANG": "en+pt", "LYRICS_SOURCE": "Qobuz"},
        )
        resultado = aplicar_derivados_letra(arquivo, formato="ambos", local="ambos")
        assert resultado.principal_acrescentada is True
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas
        assert 'xml:lang="pt-BR"' in lidas["LYRICS_TTML"][0]
        assert (tmp_path / "faixa.ttml").exists()

    def test_sidecar_completa_principal_sem_campo_padrao(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        sidecar = tmp_path / "faixa.lrc"
        conteudo = f"[by:Qobuz]\n[la:en+pt]\n{PRINCIPAL}\n"
        sidecar.write_text(conteudo, encoding="utf-8")
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
        assert resultado.principal_acrescentada is True
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas
        assert sidecar.read_text(encoding="utf-8") == conteudo


# ------------------------------------------------------------------ motor/download/lyrics
class TestMotor:
    def test_download_padrao_so_principal(self, arquivo):
        engine = engine_com(candidata())
        resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
        assert resultado["success"] is True
        assert resultado["translation_field"] is None
        assert resultado["lyrics_separate_translation"] is False
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas
        assert "campo LYRICS-PT" not in lidas["COMMENT"][0]

    def test_download_separadas_original_e_campo_sem_duplicar(self, arquivo):
        engine = engine_com(candidata(), lyrics_separate_translation=True)
        resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
        assert resultado["translation_field"] == "LYRICS-PT"
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]
        assert "campo LYRICS-PT" in lidas["COMMENT"][0]

    def test_chamada_vence_settings(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        engine = engine_com(candidata(), lyrics_separate_translation=True)
        resultado = engine.fetch_and_inject(
            arquivo, "Artista", "Faixa", "Álbum", quiet=True, lyrics_separate_translation=False
        )
        assert resultado["translation_field"] is None
        assert "LYRICS-PT" not in ler_tags(arquivo)

    def test_dry_run_sem_campo_padrao(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        resultado = engine_com(candidata()).fetch_and_inject(
            arquivo, "Artista", "Faixa", "Álbum", quiet=True, dry_run=True
        )
        assert resultado["translation_field"] is None
        assert "LYRICS" not in ler_tags(arquivo)

    def test_lyrics_force_sem_candidata_remove_exato(self, arquivo):
        gravar_tags(
            arquivo,
            {
                "LYRICS": PRINCIPAL,
                "LYRICS-PT": TRADUCAO,
                "LYRICS_LANG": "en+pt",
                "LYRICS_SOURCE": "Qobuz",
                "COMMENT": COMENTARIO_CAMPO,
            },
        )
        resultado = engine_com(None).fetch_and_inject(
            arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True
        )
        assert resultado["success"] is True
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas
        assert "campo LYRICS-PT" not in lidas["COMMENT"][0]

    def test_download_force_preserva_alternativa_existente(self, arquivo):
        gravar_tags(arquivo, {"LYRICS-PT": ALTERNATIVA})
        resultado = engine_com(candidata()).fetch_and_inject(
            arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True
        )
        assert resultado["success"] is True
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert lidas["LYRICS-PT"] == [ALTERNATIVA]

    def test_download_sem_force_preserva_exato_existente(self, arquivo):
        gravar_tags(arquivo, {"LYRICS-PT": TRADUCAO})
        engine_com(candidata()).fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True)
        assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO]


# ------------------------------------------------------------------ tags/sessão
class TestTagsSessao:
    def _letra(self, **extra):
        base = {
            "texto": PRINCIPAL,
            "fonte": "Qobuz",
            "idioma": "en+pt",
            "bilingue": True,
            "tipo_traducao": "humana",
            "campo_traducao": "LYRICS-PT",
            "texto_traducao": TRADUCAO,
        }
        base.update(extra)
        return LetraEmbutida(**base)

    def test_sessao_padrao_ignora_campo_explicito_e_derivado(self, arquivo):
        gravar_tags_e_letra(arquivo, letra=self._letra())
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas
        assert "campo LYRICS-PT" not in lidas["COMMENT"][0]

    def test_sessao_separadas_original_e_campo_sem_duplicar(self, arquivo):
        gravar_tags_e_letra(arquivo, letra=self._letra(lyrics_separate_translation=True))
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]

    def test_sessao_separadas_pelas_opcoes(self, arquivo):
        gravar_tags_e_letra(arquivo, letra=self._letra(), opcoes=OpcoesTags(lyrics_separate_translation=True))
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]

    def test_sessao_force_remove_exato_preserva_alternativa(self, arquivo):
        gravar_tags(arquivo, {"LYRICS-PT": TRADUCAO, "LYRICS-EN": ALTERNATIVA})
        gravar_tags_e_letra(arquivo, letra=self._letra(forcar=True))
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas
        assert lidas["LYRICS-EN"] == [ALTERNATIVA]

    def test_gravar_tags_force_remove_exato(self, arquivo):
        gravar_tags(
            arquivo,
            {"LYRICS": PRINCIPAL, "LYRICS-PT": TRADUCAO, "LYRICS_LANG": "en+pt", "COMMENT": COMENTARIO_CAMPO},
        )
        gravar_tags(arquivo, {"TITLE": "X"}, opcoes=OpcoesTags(forcar_letra=True))
        lidas = ler_tags(arquivo)
        assert "LYRICS-PT" not in lidas
        assert "campo LYRICS-PT" not in lidas["COMMENT"][0]
        assert lidas["TITLE"] == ["X"]

    def test_gravar_tags_campo_explicito_e_pedido_explicito(self, arquivo):
        # Dicionário explícito continua valendo; derivação automática é
        # que só entra com opt-in.
        gravar_tags(arquivo, {"LYRICS": PRINCIPAL, "LYRICS-PT": TRADUCAO})
        assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO]

    def test_mp3_uslt_alternativa_preservada_e_exata_removida_no_force(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "faixa.mp3")
        tag = id3.ID3(arquivo)
        tag.add(id3.USLT(encoding=3, lang="eng", desc="Qobuz", text=ORIGINAL))
        tag.add(id3.USLT(encoding=3, lang="por", desc="", text=ALTERNATIVA))
        tag.save(arquivo, v2_version=4)
        gravar_tags_e_letra(arquivo, letra=self._letra(forcar=True))
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert lidas["LYRICS-PT"] == [ALTERNATIVA]

        arquivo2 = mp3_minimo(tmp_path / "faixa2.mp3")
        tag = id3.ID3(arquivo2)
        tag.add(id3.USLT(encoding=3, lang="eng", desc="Qobuz", text=ORIGINAL))
        tag.add(id3.USLT(encoding=3, lang="por", desc="", text=TRADUCAO))
        tag.save(arquivo2, v2_version=4)
        gravar_tags_e_letra(arquivo2, letra=self._letra(forcar=True))
        lidas2 = ler_tags(arquivo2)
        assert lidas2["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas2


class TestCaminhosAdicionais:
    def test_inject_opt_in_e_force_nos_tres_formatos(self, arquivo):
        engine = engine_com(None)
        engine._inject_metadata(
            arquivo,
            PRINCIPAL,
            "Qobuz",
            language="en+pt",
            bilingual=True,
            campo_traducao="LYRICS-PT",
            texto_traducao=TRADUCAO,
            lyrics_separate_translation=True,
        )
        assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO]
        # Force sem opt-in na mesma principal: duplicata exata sai.
        engine._inject_metadata(
            arquivo,
            PRINCIPAL,
            "Qobuz",
            language="en+pt",
            bilingual=True,
            forcar=True,
        )
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas
        # Alternativa existente sobrevive ao inject com force.
        gravar_tags(arquivo, {"LYRICS-PT": ALTERNATIVA})
        engine._inject_metadata(
            arquivo,
            PRINCIPAL,
            "Qobuz",
            language="en+pt",
            bilingual=True,
            forcar=True,
        )
        assert ler_tags(arquivo)["LYRICS-PT"] == [ALTERNATIVA]

    def test_legado_campo_traducao_padrao_e_precedencia(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {"LYRICS": PRINCIPAL, "LYRICS_LANG": "en+pt", "LYRICS_SOURCE": "Qobuz"},
        )
        # Nome legado explícito continua sendo separadas; juntas
        # existente só migra com --force, sem duplicar.
        aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", campo_traducao_padrao=True)
        assert "LYRICS-PT" not in ler_tags(arquivo)
        aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", campo_traducao_padrao=True, forcar=True
        )
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]
        # Nome novo vence o legado nos dois sentidos.
        arquivo2 = flac_minimo(tmp_path / "faixa2.flac")
        gravar_tags(
            arquivo2,
            {"LYRICS": PRINCIPAL, "LYRICS_LANG": "en+pt", "LYRICS_SOURCE": "Qobuz"},
        )
        aplicar_derivados_letra(
            arquivo2,
            formato="lrc",
            local="embutida",
            campo_traducao_padrao=True,
            lyrics_separate_translation=False,
        )
        assert "LYRICS-PT" not in ler_tags(arquivo2)

    def test_sessao_separadas_mescla_alternativa_existente(self, arquivo):
        gravar_tags(arquivo, {"LYRICS-PT": ALTERNATIVA})
        letra = LetraEmbutida(
            texto=PRINCIPAL,
            fonte="Qobuz",
            idioma="en+pt",
            bilingue=True,
            tipo_traducao="humana",
            campo_traducao="LYRICS-PT",
            texto_traducao=TRADUCAO,
            lyrics_separate_translation=True,
        )
        gravar_tags_e_letra(arquivo, letra=letra)
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert TRADUCAO in lidas["LYRICS-PT"]
        assert ALTERNATIVA in lidas["LYRICS-PT"]


class TestDevin123:
    def test_force_tags_word_sync_nao_apaga_campo_com_palavras(self, arquivo):
        principal_word = (
            "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
            "[00:01.000]<00:01.000>Olá <00:01.300>mundo\n"
            "[00:03.000]Again\n[00:03.000]De novo"
        )
        campo_word = "[00:01.000]<00:01.000>Olá <00:01.300>mundo\n[00:03.000]De novo"
        gravar_tags(arquivo, {"LYRICS-PT": campo_word}, opcoes=OpcoesTags(lyrics_word_sync=True))
        gravar_tags(
            arquivo,
            {"LYRICS": principal_word, "LYRICS_LANG": "en+pt"},
            opcoes=OpcoesTags(forcar_letra=True),
        )
        lidas = ler_tags(arquivo)
        assert "<00:01.000>" not in lidas["LYRICS"][0]  # principal por linha
        assert lidas["LYRICS-PT"] == [campo_word]  # palavras só no campo: fica

    def test_exato_exige_idioma_confirmado_e_sem_verso_plano(self):
        assert not campo_eh_traducao_exata_da_principal(PRINCIPAL, "LYRICS-PT", TRADUCAO, "en+unknown")
        assert not campo_eh_traducao_exata_da_principal(PRINCIPAL, "LYRICS-PT", TRADUCAO, "")
        assert not campo_eh_traducao_exata_da_principal(
            PRINCIPAL, "LYRICS-PT", f"Minha introdução\n{TRADUCAO}", "en+pt"
        )
        assert not campo_eh_traducao_exata_da_principal(PRINCIPAL, "LYRICS-ES", TRADUCAO, "en+unknown")

    def test_mp3_marcador_principal_fonte_do_comment(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "faixa.mp3")
        tag = id3.ID3(arquivo)
        tag.add(id3.USLT(encoding=3, lang="por", desc="", text=ALTERNATIVA))
        tag.save(arquivo, v2_version=4)
        gravar_tags_e_letra(
            arquivo,
            letra=LetraEmbutida(
                texto=PRINCIPAL,
                fonte="Qobuz",
                idioma="en+pt",
                bilingue=True,
                tipo_traducao="humana",
            ),
        )
        existentes = LyricsEngine._letras_existentes(arquivo)
        assert existentes["lrc_embutida"]["texto"] == PRINCIPAL
        assert existentes["lrc_embutida"]["source"] == "Qobuz"

    def test_m4a_alternativa_utf16_preservada_no_force(self, tmp_path):
        from mutagen.mp4 import MP4, AtomDataType, MP4FreeForm

        arquivo = m4a_minimo(tmp_path / "faixa.m4a")
        audio = MP4(arquivo)
        audio.add_tags()
        audio["----:com.apple.iTunes:LYRICS-PT"] = [
            MP4FreeForm(TRADUCAO.encode("utf-8")),
            MP4FreeForm(ALTERNATIVA.encode("utf-16-be"), dataformat=AtomDataType.UTF16),
        ]
        audio.save()
        gravar_tags(
            arquivo,
            {"LYRICS": PRINCIPAL, "LYRICS_LANG": "en+pt"},
            opcoes=OpcoesTags(forcar_letra=True),
        )
        assert ler_tags(arquivo)["LYRICS-PT"] == [ALTERNATIVA]
        objetos = MP4(arquivo)["----:com.apple.iTunes:LYRICS-PT"]
        assert len(objetos) == 1
        assert objetos[0].dataformat == AtomDataType.UTF16
        assert bytes(objetos[0]) == ALTERNATIVA.encode("utf-16-be")

    def test_entrega_parcial_force_limpa_duplicata_exata(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {
                "LYRICS": PRINCIPAL,
                "LYRICS-PT": TRADUCAO,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "COMMENT": COMENTARIO_CAMPO,
            },
        )
        monolingue = LyricsCandidate(
            ORIGINAL,
            "LrcRed",
            True,
            language="en",
            estruturada=letra_de_lrcs(ORIGINAL, None, idioma_original="en"),
        )
        engine = LyricsEngine(
            session=MagicMock(),
            settings=OpcoesLetra(lyrics_format="ambos", lyrics_location="embutida"),
        )
        for provider in engine.PROVIDERS:
            setattr(engine, provider, MagicMock(return_value=None))
        engine._provider_qobuz = MagicMock(return_value=monolingue)
        resultado = engine.fetch_and_inject(arquivo, "Artista", "Faixa", "Álbum", quiet=True, forcar=True)
        assert resultado["success"] is True
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]  # principal protegida intacta
        assert "LYRICS_TTML" in lidas  # destino parcial preenchido
        assert "LYRICS-PT" not in lidas  # duplicata exata limpa no force


class TestDevin123Rodada2:
    def test_mp3_uslt_alternativa_e_txxx_exato_force(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "faixa.mp3")
        gravar_tags_e_letra(
            arquivo,
            letra=LetraEmbutida(
                texto=PRINCIPAL, fonte="Qobuz", idioma="en+pt", bilingue=True, tipo_traducao="humana"
            ),
        )
        tag = id3.ID3(arquivo)
        tag.add(id3.USLT(encoding=3, lang="por", desc="", text=ALTERNATIVA))
        tag.add(id3.TXXX(encoding=3, desc="LYRICS-PT", text=[TRADUCAO]))
        tag.save(arquivo, v2_version=4)
        assert set(ler_tags(arquivo)["LYRICS-PT"]) == {TRADUCAO, ALTERNATIVA}
        gravar_tags(arquivo, {}, opcoes=OpcoesTags(forcar_letra=True))
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert lidas["LYRICS-PT"] == [ALTERNATIVA]

    def test_m4a_traducao_escolhida_primeiro(self, tmp_path):
        from mutagen.mp4 import MP4, MP4FreeForm

        arquivo = m4a_minimo(tmp_path / "faixa.m4a")
        audio = MP4(arquivo)
        audio.add_tags()
        audio["----:com.apple.iTunes:LYRICS-PT"] = [
            MP4FreeForm(ALTERNATIVA.encode("utf-8")),
            MP4FreeForm(TRADUCAO.encode("utf-8")),
        ]
        audio.save()
        gravar_tags_e_letra(
            arquivo,
            letra=LetraEmbutida(
                texto=PRINCIPAL,
                fonte="Qobuz",
                idioma="en+pt",
                bilingue=True,
                tipo_traducao="humana",
                campo_traducao="LYRICS-PT",
                texto_traducao=TRADUCAO,
                lyrics_separate_translation=True,
            ),
        )
        assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO, ALTERNATIVA]


class TestDevin123Rodada3:
    def test_mp3_descricao_com_espaco_alternativa_preservada(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "faixa.mp3")
        gravar_tags_e_letra(
            arquivo,
            letra=LetraEmbutida(
                texto=PRINCIPAL, fonte="Qobuz", idioma="en+pt", bilingue=True, tipo_traducao="humana"
            ),
        )
        tag = id3.ID3(arquivo)
        tag.add(id3.TXXX(encoding=3, desc="LYRICS-PT", text=[TRADUCAO]))
        tag.add(id3.TXXX(encoding=3, desc="LYRICS-PT ", text=[ALTERNATIVA]))
        tag.save(arquivo, v2_version=4)
        gravar_tags(arquivo, {}, opcoes=OpcoesTags(forcar_letra=True))
        assert ler_tags(arquivo)["LYRICS-PT"] == [ALTERNATIVA]

    def test_retroativo_opt_in_txxx_mesmo_com_uslt_igual(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "faixa.mp3")
        gravar_tags_e_letra(
            arquivo,
            letra=LetraEmbutida(
                texto=PRINCIPAL, fonte="Qobuz", idioma="en+pt", bilingue=True, tipo_traducao="humana"
            ),
        )
        tag = id3.ID3(arquivo)
        tag.add(id3.TXXX(encoding=3, desc="LYRICS-PT", text=["Olá mundo"]))
        tag.add(id3.USLT(encoding=3, lang="por", desc="", text=TRADUCAO))
        tag.save(arquivo, v2_version=4)
        aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True)
        frames = [f for f in id3.ID3(arquivo).getall("TXXX") if str(f.desc).strip().upper() == "LYRICS-PT"]
        assert frames and [str(v) for v in frames[0].text] == [TRADUCAO, "Olá mundo"]


class TestDevin123Rodada4:
    def test_plana_alternativa_diferente_preservada_opt_in(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {
                "LYRICS": PRINCIPAL,
                "LYRICS-PT": [TRADUCAO, "Saudações\nMundo"],
                "LYRICS_LANG": "en+pt",
                "LYRICS_SOURCE": "Qobuz",
            },
            opcoes=OpcoesTags(lyrics_preserve_field_values=True),
        )
        aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True)
        assert ler_tags(arquivo)["LYRICS-PT"] == [TRADUCAO, "Saudações\nMundo"]

    def test_ttml_campo_plano_que_confirma_vence_sync_divergente(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {
                "LYRICS": PRINCIPAL,
                "LYRICS-PT": ["Olá mundo\nDe novo", "[00:01.000]Salve\n[00:03.000]Planeta"],
                "LYRICS_LANG": "en+pt",
                "LYRICS_SOURCE": "Qobuz",
            },
            opcoes=OpcoesTags(lyrics_preserve_field_values=True),
        )
        resultado = aplicar_derivados_letra(arquivo, formato="ttml", local="embutida")
        assert resultado.ttml_embutido_acrescentado is True
        assert "LYRICS_TTML" in ler_tags(arquivo)


class TestDevin123Rodada5:
    def test_monolingue_sync_alinhada_vence_plana_alternativa(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {
                "LYRICS": ORIGINAL,
                "LYRICS-PT": ["Saudações\nPlaneta", TRADUCAO],
                "LYRICS_LANG": "en",
                "LYRICS_SOURCE": "Qobuz",
            },
            opcoes=OpcoesTags(lyrics_preserve_field_values=True),
        )
        aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
        assert ler_tags(arquivo)["LYRICS"] == [PRINCIPAL]

    def test_mp3_opt_in_cria_txxx_quando_so_uslt(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "faixa.mp3")
        gravar_tags_e_letra(
            arquivo,
            letra=LetraEmbutida(
                texto=PRINCIPAL, fonte="Qobuz", idioma="en+pt", bilingue=True, tipo_traducao="humana"
            ),
        )
        tag = id3.ID3(arquivo)
        tag.add(id3.USLT(encoding=3, lang="por", desc="LYRICS-PT", text=TRADUCAO))
        tag.add(id3.USLT(encoding=3, lang="por", desc="", text="Saudações\nPlaneta"))
        tag.save(arquivo, v2_version=4)
        aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True)
        frames = [f for f in id3.ID3(arquivo).getall("TXXX") if str(f.desc).strip().upper() == "LYRICS-PT"]
        assert frames and str(frames[0].text[0]) == TRADUCAO
        assert "Saudações\nPlaneta" in ler_tags(arquivo)["LYRICS-PT"]


class TestDevin123Rodada6:
    def test_opt_in_preserva_uslt_e_cria_txxx(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "faixa.mp3")
        gravar_tags_e_letra(
            arquivo,
            letra=LetraEmbutida(
                texto=PRINCIPAL, fonte="Qobuz", idioma="en+pt", bilingue=True, tipo_traducao="humana"
            ),
        )
        tag = id3.ID3(arquivo)
        tag.add(id3.USLT(encoding=3, lang="por", desc="LYRICS-PT", text=TRADUCAO))
        tag.add(id3.USLT(encoding=3, lang="por", desc="", text="Saudações\nPlaneta"))
        tag.save(arquivo, v2_version=4)
        aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True)
        frames = id3.ID3(arquivo)
        assert any(
            str(f.desc).strip().upper() == "LYRICS-PT" and str(f.text[0]) == TRADUCAO
            for f in frames.getall("TXXX")
        )
        assert any(str(f.text) == TRADUCAO for f in frames.getall("USLT"))
        assert ler_tags(arquivo)["LYRICS-PT"].count(TRADUCAO) == 1

    def test_pausa_traducao_completa_vence_parcial(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        original = "[00:01.000]Hello world\n[00:02.000]♪ ♪ ♪\n[00:03.000]Again"
        completa = "[00:01.000]Olá mundo\n[00:02.000]♪ ♪ ♪\n[00:03.000]De novo"
        parcial = "[00:01.000]Olá mundo"
        gravar_tags(
            arquivo,
            {
                "LYRICS": original,
                "LYRICS-PT": [completa, parcial],
                "LYRICS_LANG": "en",
                "LYRICS_SOURCE": "Qobuz",
            },
        )
        aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
        principal = ler_tags(arquivo)["LYRICS"][0]
        assert "De novo" in principal


class TestDevin123Rodada7:
    def test_force_preserva_alternativa_em_txxx_e_uslt(self, tmp_path):
        arquivo = mp3_minimo(tmp_path / "faixa.mp3")
        gravar_tags_e_letra(
            arquivo,
            letra=LetraEmbutida(
                texto=PRINCIPAL, fonte="Qobuz", idioma="en+pt", bilingue=True, tipo_traducao="humana"
            ),
        )
        tag = id3.ID3(arquivo)
        tag.add(id3.TXXX(encoding=3, desc="LYRICS-PT", text=[TRADUCAO, ALTERNATIVA]))
        tag.add(id3.USLT(encoding=3, lang="por", desc="", text=ALTERNATIVA))
        tag.save(arquivo, v2_version=4)
        gravar_tags(arquivo, {}, opcoes=OpcoesTags(forcar_letra=True))
        frames = id3.ID3(arquivo)
        txxx = [f for f in frames.getall("TXXX") if str(f.desc).strip().upper() == "LYRICS-PT"]
        assert txxx and [str(v) for v in txxx[0].text] == [ALTERNATIVA]
        assert any(str(f.text) == ALTERNATIVA for f in frames.getall("USLT"))
        assert ler_tags(arquivo)["LYRICS-PT"] == [ALTERNATIVA]


# ------------------------------------------------------------------ juntas x separadas
class TestJuntasSeparadas:
    def _juntas(self, arquivo, **extra):
        tags = {
            "LYRICS": PRINCIPAL,
            "LYRICS_LANG": "en+pt",
            "LYRICS_BILINGUAL": "1",
            "LYRICS_SOURCE": "Qobuz",
            "COMMENT": COMENTARIO_CAMPO,
        }
        tags.update(extra)
        gravar_tags(arquivo, tags)
        return arquivo

    def test_helper_separa_preservando_word_e_alternativa_nao(self):
        principal_word = (
            "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
            "[00:01.000]<00:01.000>Olá <00:01.300>mundo\n"
            "[00:03.000]Again\n[00:03.000]De novo"
        )
        separada = separar_principal_intercalada(principal_word, idioma="en+pt")
        assert separada is not None
        original, campo, traducao = separada
        assert original == "[00:01.000]<00:01.000>Hello <00:01.300>world\n[00:03.000]Again"
        assert campo == "LYRICS-PT"
        assert traducao == "[00:01.000]<00:01.000>Olá <00:01.300>mundo\n[00:03.000]De novo"
        # Alternativa diferente não separa (preserva as duas).
        assert (
            separar_principal_intercalada(
                PRINCIPAL,
                idioma="en+pt",
                campo_explicito="LYRICS-PT",
                texto_traducao_explicito=ALTERNATIVA,
            )
            is None
        )
        # Já separada volta como está; sem idioma/campo não adivinha.
        assert separar_principal_intercalada(
            ORIGINAL, campo_explicito="LYRICS-PT", texto_traducao_explicito=TRADUCAO
        ) == (ORIGINAL, "LYRICS-PT", TRADUCAO)
        assert separar_principal_intercalada(PRINCIPAL) is None

    def test_retroativo_force_juntas_para_separadas_idempotente(self, arquivo):
        self._juntas(arquivo)
        resultado = aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", forcar=True, lyrics_separate_translation=True
        )
        assert resultado.principal_atualizada is True
        assert resultado.campo_acrescentado is True
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]
        assert lidas["LYRICS_LANG"] == ["en+pt"]
        assert lidas["LYRICS_BILINGUAL"] == ["1"]
        de_novo = aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", forcar=True, lyrics_separate_translation=True
        )
        assert de_novo.alterou is False
        assert ler_tags(arquivo) == lidas

    def test_retroativo_sem_force_juntas_fica_juntas(self, arquivo):
        self._juntas(arquivo)
        resultado = aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True
        )
        assert resultado.campo_acrescentado is False
        assert "migra" in resultado.motivo
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas

    def test_retroativo_separadas_sem_force_fica_separada(self, arquivo):
        gravar_tags(
            arquivo,
            {
                "LYRICS": ORIGINAL,
                "LYRICS-PT": TRADUCAO,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "COMMENT": COMENTARIO_CAMPO,
            },
        )
        resultado = aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True
        )
        assert resultado.alterou is False
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]

    def test_retroativo_force_separadas_para_juntas(self, arquivo):
        gravar_tags(
            arquivo,
            {
                "LYRICS": ORIGINAL,
                "LYRICS-PT": TRADUCAO,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "COMMENT": COMENTARIO_CAMPO,
            },
        )
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", forcar=True)
        assert resultado.principal_atualizada is True
        assert resultado.campo_removido is True
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert "LYRICS-PT" not in lidas

    def test_retroativo_force_alternativa_bloqueia_migracao(self, arquivo):
        self._juntas(arquivo, **{"LYRICS-PT": ALTERNATIVA})
        resultado = aplicar_derivados_letra(
            arquivo, formato="lrc", local="embutida", forcar=True, lyrics_separate_translation=True
        )
        assert resultado.principal_atualizada is False
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]
        assert lidas["LYRICS-PT"] == [ALTERNATIVA]

    @pytest.mark.parametrize("formato", ["lrc", "ambos"])
    @pytest.mark.parametrize("local", ["embutida", "ambos"])
    def test_entrega_separadas_matriz_sidecar_juntas(self, tmp_path, formato, local):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        engine = LyricsEngine(
            session=MagicMock(),
            settings=OpcoesLetra(
                lyrics_format=formato, lyrics_location=local, lyrics_separate_translation=True
            ),
        )
        result = {"success": False, "embedded": False, "saved_external": False, "saved_ttml": False}
        assert engine._deliver(
            arquivo,
            candidata(),
            result,
            destinos=destinos_letra(formato, local, lyrics_separate_translation=True),
        )
        tags = ler_tags(arquivo)
        assert tags["LYRICS"] == [ORIGINAL]
        assert tags["LYRICS-PT"] == [TRADUCAO]
        assert result["translation_field"] == "LYRICS-PT"
        if local == "ambos":
            # Sidecar .lrc é arquivo único: segue juntas.
            assert PRINCIPAL in (tmp_path / "faixa.lrc").read_text(encoding="utf-8")


class TestDevin127:
    def test_separadas_volta_juntas_sem_force_nao_duplica(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        gravar_tags(
            arquivo,
            {
                "LYRICS": ORIGINAL,
                "LYRICS-PT": TRADUCAO,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "COMMENT": COMENTARIO_CAMPO,
            },
        )
        resultado = aplicar_derivados_letra(arquivo, formato="lrc", local="embutida")
        assert resultado.alterou is False
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]

    def test_alternativa_sem_force_conversao_linha_nao_perde_intercalada(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        principal_word = (
            "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
            "[00:01.000]<00:01.000>Olá <00:01.300>mundo\n"
            "[00:03.000]Again\n[00:03.000]De novo"
        )
        ttml_alternativa = renderizar_ttml(
            LetraEstruturada(
                linhas=(
                    LinhaLetra(texto="Hello world", inicio_ms=1000, traducao="Oi mundo"),
                    LinhaLetra(texto="Again", inicio_ms=3000, traducao="Outra vez"),
                ),
                idioma_original="en",
                idioma_traducao="pt",
                tipo_traducao="humana",
            )
        )
        gravar_tags(
            arquivo,
            {
                "LYRICS": principal_word,
                "LYRICS-PT": ALTERNATIVA,
                "LYRICS_TTML": ttml_alternativa,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "COMMENT": COMENTARIO_CAMPO,
            },
            opcoes=OpcoesTags(lyrics_word_sync=True),
        )
        aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True)
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [PRINCIPAL]  # juntas por linha, sem perder
        assert lidas["LYRICS-PT"] == [ALTERNATIVA]

    def test_force_separadas_word_preserva_tempos_palavra_traducao(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        principal_word = (
            "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
            "[00:01.000]<00:01.000>Olá <00:01.300>mundo\n"
            "[00:03.000]Again\n[00:03.000]De novo"
        )
        gravar_tags(
            arquivo,
            {
                "LYRICS": principal_word,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "COMMENT": COMENTARIO_CAMPO,
            },
            opcoes=OpcoesTags(lyrics_word_sync=True),
        )
        aplicar_derivados_letra(
            arquivo,
            formato="lrc",
            local="embutida",
            forcar=True,
            lyrics_word_sync=True,
            lyrics_separate_translation=True,
        )
        lidas = ler_tags(arquivo)
        assert "<00:01.300>world" in lidas["LYRICS"][0]
        assert lidas["LYRICS-PT"] == ["[00:01.000]<00:01.000>Olá <00:01.300>mundo\n[00:03.000]De novo"]

    def test_campo_novo_tempos_da_principal_final_corrigida(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        ttml = renderizar_ttml(
            LetraEstruturada(
                linhas=(
                    LinhaLetra(texto="Hello world", inicio_ms=1000),
                    LinhaLetra(texto="Again", inicio_ms=110000),
                ),
                idioma_original="en",
            )
        )
        gravar_tags(
            arquivo,
            {
                "LYRICS": (
                    "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[02:07.000]Again\n[02:07.000]De novo"
                ),
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "LRCLIB",
                "LYRICS_TTML": ttml,
            },
        )
        aplicar_derivados_letra(
            arquivo,
            formato="lrc",
            local="embutida",
            duracao=120,
            lyrics_separate_translation=True,
        )
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == ["[00:01.000]Hello world\n[01:50.000]Again"]
        assert lidas["LYRICS-PT"] == ["[00:01.000]Olá mundo\n[01:50.000]De novo"]


class TestDevin127Rodada2:
    def test_precisao_timestamp_nao_apaga_word_original(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        principal_word = (
            "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
            "[00:01.000]<00:01.000>Olá <00:01.300>mundo\n"
            "[00:03.000]Again\n[00:03.000]De novo"
        )
        gravar_tags(
            arquivo,
            {
                "LYRICS": principal_word,
                "LYRICS-PT": "[00:01.00]<00:01.00>Olá <00:01.30>mundo\n[00:03.00]De novo",
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "COMMENT": COMENTARIO_CAMPO,
            },
            opcoes=OpcoesTags(lyrics_word_sync=True),
        )
        aplicar_derivados_letra(
            arquivo,
            formato="lrc",
            local="embutida",
            forcar=True,
            lyrics_word_sync=True,
            lyrics_separate_translation=True,
        )
        lidas = ler_tags(arquivo)
        assert "<00:01.300>world" in lidas["LYRICS"][0]
        assert "Olá" not in lidas["LYRICS"][0]

    def test_conversao_linha_separadas_nao_duplica(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        principal_word = (
            "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
            "[00:01.000]<00:01.000>Olá <00:01.300>mundo\n"
            "[00:03.000]Again\n[00:03.000]De novo"
        )
        gravar_tags(
            arquivo,
            {
                "LYRICS": principal_word,
                "LYRICS-PT": TRADUCAO,
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "COMMENT": COMENTARIO_CAMPO,
            },
            opcoes=OpcoesTags(lyrics_word_sync=True),
        )
        aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True)
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]

    def test_intercalada_parcial_campo_completo_do_ttml(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        ttml = renderizar_ttml(
            LetraEstruturada(
                linhas=(
                    LinhaLetra(texto="Hello world", inicio_ms=1000, traducao="Olá mundo"),
                    LinhaLetra(texto="Again", inicio_ms=3000, traducao="De novo"),
                ),
                idioma_original="en",
                idioma_traducao="pt",
                tipo_traducao="humana",
            )
        )
        gravar_tags(
            arquivo,
            {
                "LYRICS": "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again",
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "LYRICS_TTML": ttml,
            },
        )
        aplicar_derivados_letra(
            arquivo,
            formato="lrc",
            local="embutida",
            forcar=True,
            lyrics_separate_translation=True,
        )
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]


class TestDevin127Rodada3:
    def test_parcial_local_preservada_lacuna_ttml_tempo_final(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        ttml = renderizar_ttml(
            LetraEstruturada(
                linhas=(
                    LinhaLetra(texto="Hello world", inicio_ms=2000, traducao="Oi mundo"),
                    LinhaLetra(texto="Again", inicio_ms=4000, traducao="De novo"),
                ),
                idioma_original="en",
                idioma_traducao="pt",
                tipo_traducao="humana",
            )
        )
        gravar_tags(
            arquivo,
            {
                "LYRICS": "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again",
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "LYRICS_TTML": ttml,
            },
        )
        aplicar_derivados_letra(
            arquivo,
            formato="lrc",
            local="embutida",
            forcar=True,
            lyrics_separate_translation=True,
        )
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]  # local fica; lacuna no tempo final

    def test_word_divergente_conversao_linha_tempos_gravados(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        principal_word = (
            "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
            "[00:01.000]<00:01.000>Olá <00:01.100>mundo\n"
            "[00:03.000]Again\n[00:03.000]De novo"
        )
        ttml = renderizar_ttml(
            LetraEstruturada(
                linhas=(
                    LinhaLetra(texto="Hello world", inicio_ms=2000, traducao="Olá mundo"),
                    LinhaLetra(texto="Again", inicio_ms=4000, traducao="De novo"),
                ),
                idioma_original="en",
                idioma_traducao="pt",
                tipo_traducao="humana",
            )
        )
        gravar_tags(
            arquivo,
            {
                "LYRICS": principal_word,
                "LYRICS-PT": "[00:01.000]<00:01.000>Olá <00:01.200>mundo\n[00:03.000]De novo",
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "LYRICS_TTML": ttml,
                "COMMENT": COMENTARIO_CAMPO,
            },
            opcoes=OpcoesTags(lyrics_word_sync=True),
        )
        aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True)
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]


class TestDevin127Rodada4:
    def test_parcial_local_outro_idioma_nao_mistura(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        (tmp_path / "faixa.lrc").write_text(
            "[by:Qobuz]\n[la:en+es]\n"
            "[00:01.000]Hello world\n[00:01.000]Hola mundo\n"
            "[00:03.000]Again\n[00:03.000]Otra vez\n",
            encoding="utf-8",
        )
        gravar_tags(
            arquivo,
            {
                "LYRICS": "[00:01.000]Hello world\n[00:01.000]Olá mundo\n[00:03.000]Again",
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
            },
        )
        aplicar_derivados_letra(
            arquivo,
            formato="lrc",
            local="embutida",
            forcar=True,
            lyrics_separate_translation=True,
        )
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == ["[00:01.000]Olá mundo"]
        assert "LYRICS-ES" not in lidas
        assert lidas["LYRICS_LANG"] == ["en+pt"]

    def test_espacos_extras_conversao_linha_separa(self, tmp_path):
        arquivo = flac_minimo(tmp_path / "faixa.flac")
        principal_word = (
            "[00:01.000]<00:01.000>Hello <00:01.300>world\n"
            "[00:01.000]<00:01.000>Olá  <00:01.300>mundo\n"
            "[00:03.000]Again\n[00:03.000]De novo"
        )
        gravar_tags(
            arquivo,
            {
                "LYRICS": principal_word,
                "LYRICS-PT": "[00:01.000]<00:01.000>Olá <00:01.300>mundo\n[00:03.000]De novo",
                "LYRICS_LANG": "en+pt",
                "LYRICS_BILINGUAL": "1",
                "LYRICS_SOURCE": "Qobuz",
                "COMMENT": COMENTARIO_CAMPO,
            },
            opcoes=OpcoesTags(lyrics_word_sync=True),
        )
        aplicar_derivados_letra(arquivo, formato="lrc", local="embutida", lyrics_separate_translation=True)
        lidas = ler_tags(arquivo)
        assert lidas["LYRICS"] == [ORIGINAL]
        assert lidas["LYRICS-PT"] == [TRADUCAO]
