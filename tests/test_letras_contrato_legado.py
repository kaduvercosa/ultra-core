"""Contrato dos hooks de letras com clones editáveis antigos e novos.

Erro real do Eduardo no qobuz: o núcleo passou a chamar
``_provedor_pode_melhorar(provider, teto, tipo, forcar, classe)``
(6 argumentos com o ``self``) e o override do clone antigo, com
4-5, derrubava a busca com TypeError. O mesmo furo valia para
``_candidata_melhor``/``_candidata_final_melhor`` (classe PT) e
para o ``_deliver`` do tidal (sem ``lyrics_separate_translation``/
``forcar``). Override legado é adaptado pelo núcleo: ganha a
assinatura nova, a classe PT decide antes dele e ele só recebe os
argumentos que declara. Override novo, que já declara o parâmetro,
recebe a classe e decide sozinho.
"""

from __future__ import annotations

import inspect
import struct
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ultra_core.letras.engine import LyricsCandidate, LyricsEngine
from ultra_core.letras.provedores import OpcoesLetra

pytestmark = pytest.mark.unit

PT = "[00:01.000]Eu amo você e quero você comigo\n[00:05.000]Você é quem eu esperei"
EN_PT = "[00:01.000]I love you and I want you with me\n[00:01.000]Eu amo você e quero você comigo"
ES_EN = "[00:01.000]Yo te quiero conmigo siempre\n[00:01.000]I love you and I want you with me"


def _cand(language="en+pt", *, bilingual=True, tipo="humana", texto=None, synchronized=True):
    return LyricsCandidate(
        texto or EN_PT,
        "Musixmatch",
        synchronized,
        language=language,
        bilingual=bilingual,
        translation_kind=tipo,
    )


def _instancia(classe):
    engine = classe.__new__(classe)
    engine.settings = SimpleNamespace(
        lyrics_translation_lang="pt-BR",
        lyrics_auto_translation=False,
    )
    return engine


class LegadoQobuz(LyricsEngine):
    """Override como o do qobuz atual: tem `forcar`, não tem classe."""

    def _provedor_pode_melhorar(self, provider_name, better_than, tipo_atual, forcar=False):
        return super()._provedor_pode_melhorar(provider_name, better_than, tipo_atual, forcar=forcar)

    def _candidata_melhor(self, candidate, provider_name, better_than, tipo_atual, forcar=False):
        return super()._candidata_melhor(candidate, provider_name, better_than, tipo_atual, forcar=forcar)

    def _candidata_final_melhor(self, candidate, better_than, tipo_atual, forcar=False):
        return super()._candidata_final_melhor(candidate, better_than, tipo_atual, forcar=forcar)

    def _deliver(
        self,
        _file_path,
        candidate,
        result,
        embed_lyrics=True,
        save_lrc=False,
        _dry_run=False,
        save_ttml=False,
        destinos=None,
    ):
        # Como o _EngineTidal: só captura, quem grava é o programa.
        self.capturada = (candidate, embed_lyrics, save_lrc, _dry_run, save_ttml, destinos)
        result["success"] = True
        return True


class LegadoAntigo(LyricsEngine):
    """Clone anterior ao `forcar`: 4-5 argumentos, decisão própria."""

    def _provedor_pode_melhorar(self, provider_name, better_than, tipo_atual):
        return False

    def _candidata_melhor(self, candidate, provider_name, better_than, tipo_atual):
        return False

    def _candidata_final_melhor(self, candidate, better_than, tipo_atual):
        return True

    def _deliver(self, file_path, candidate, result):
        return "antigo"


class Novo(LyricsEngine):
    """Override novo: declara a classe e decide sozinho."""

    def _provedor_pode_melhorar(
        self, provider_name, better_than, tipo_atual, forcar=False, classe_atual=None
    ):
        self.visto = ("provedor", forcar, classe_atual)
        return classe_atual == 2

    def _candidata_melhor(
        self, candidate, provider_name, better_than, tipo_atual, forcar=False, classe_atual=None
    ):
        self.visto = ("candidata", forcar, classe_atual)
        return False  # decisão do novo, mesmo com classe melhor

    def _candidata_final_melhor(self, candidate, better_than, tipo_atual, forcar=False, classe_atual=None):
        self.visto = ("final", forcar, classe_atual)
        return True

    def _deliver(
        self,
        file_path,
        candidate,
        result,
        embed_lyrics=True,
        save_lrc=False,
        dry_run=False,
        save_ttml=False,
        destinos=None,
        lyrics_separate_translation=None,
        forcar=False,
    ):
        self.visto = ("deliver", lyrics_separate_translation, forcar)
        return True


class NovoSoPalavraChave(LyricsEngine):
    """Override novo com os parâmetros novos só por palavra-chave."""

    def _provedor_pode_melhorar(
        self, provider_name, better_than, tipo_atual, *, forcar=False, classe_atual=None
    ):
        return classe_atual == 3


@pytest.mark.parametrize("classe", [LegadoQobuz, LegadoAntigo])
def test_legado_nao_quebra_com_classe_e_classe_pt_manda(classe):
    engine = _instancia(classe)
    pt = _cand("en+pt")
    es_en = _cand("es+en", texto=ES_EN)

    # Assinatura exposta é a nova, mesmo com override legado.
    parametros = inspect.signature(engine._provedor_pode_melhorar).parameters
    assert "classe_atual" in parametros

    # Gravada fora do alvo (classe 2): qualquer fonte vale consultar,
    # mesmo a de rank pior que o legado pularia.
    assert engine._provedor_pode_melhorar("_provider_lrclib", 1, "humana", False, 2)
    assert engine._provedor_pode_melhorar("_provider_lrclib", 1, "humana", forcar=False, classe_atual=3)
    # Gravada já no alvo (classe 0): quem decide é o legado/rank.
    assert not engine._provedor_pode_melhorar("_provider_lrclib", 1, "humana", False, 0)

    # PT humana sobre es+en sobe mesmo se o legado diria não pelo rank;
    # es+en sobre PT gravada nunca rebaixa, mesmo se o legado diria sim.
    assert engine._candidata_melhor(pt, "_provider_musixmatch", 1, "humana", False, 2)
    assert not engine._candidata_melhor(es_en, "_provider_musixmatch", 99, "nenhuma", False, 0)
    assert engine._candidata_final_melhor(pt, 1, "humana", False, 2)
    assert not engine._candidata_final_melhor(es_en, 99, "nenhuma", False, 0)

    # Mesma classe: decisão do legado (rank/tipo/forcar dele).
    assert engine._candidata_melhor(pt, "_provider_musixmatch", 99, "nenhuma", False, 0) == (
        classe is LegadoQobuz
    )


def test_legado_plana_nao_vence_pela_classe():
    engine = _instancia(LegadoAntigo)
    plana_pt = _cand("pt", bilingual=False, tipo="", texto="Eu amo você", synchronized=False)
    # Classe melhor não ressuscita plana: cai no legado, que recusa.
    assert not engine._candidata_melhor(plana_pt, "_provider_musixmatch", 99, "nenhuma", False, 3)
    assert engine._candidata_final_melhor(plana_pt, 99, "nenhuma", False, 3)  # legado decide


@pytest.mark.parametrize("classe", [LegadoQobuz, LegadoAntigo])
def test_legado_deliver_sem_kwargs_novos(classe):
    engine = _instancia(classe)
    resultado = {}
    entregue = engine._deliver(
        "faixa.flac",
        _cand(),
        resultado,
        True,
        False,
        False,
        save_ttml=True,
        destinos="destinos",
        lyrics_separate_translation=True,
        forcar=True,
    )
    assert entregue
    if classe is LegadoQobuz:
        # Recebeu pelo lugar no contrato, inclusive nome renomeado.
        assert engine.capturada[1:] == (True, False, False, True, "destinos")
        assert resultado["success"] is True


def test_novo_recebe_classe_e_decide_sozinho():
    engine = _instancia(Novo)
    assert engine._provedor_pode_melhorar("_provider_lrclib", 1, "humana", False, 2)
    assert engine.visto == ("provedor", False, 2)
    assert not engine._provedor_pode_melhorar("_provider_lrclib", 1, "humana", False, 0)
    # Classe melhor não passa por cima da decisão do override novo.
    assert not engine._candidata_melhor(_cand(), "_provider_musixmatch", 1, "humana", True, 2)
    assert engine.visto == ("candidata", True, 2)
    assert engine._candidata_final_melhor(_cand(), 1, "humana", False, 2)
    assert engine.visto == ("final", False, 2)
    assert engine._deliver(
        "faixa.flac",
        _cand(),
        {},
        lyrics_separate_translation=True,
        forcar=True,
    )
    assert engine.visto == ("deliver", True, True)


def test_novo_so_palavra_chave_recebe_pelas_chamadas_do_nucleo():
    engine = _instancia(NovoSoPalavraChave)
    # As chamadas internas do núcleo vão por palavra-chave.
    assert engine._provedor_pode_melhorar("_provider_lrclib", 1, "humana", forcar=False, classe_atual=3)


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


def test_cascata_completa_com_legado_sobe_para_pt(tmp_path):
    # O caminho real do erro: _provedor_vale -> _provedor_pode_melhorar
    # com classe, candidata PT sobre es+en gravada e entrega legada.
    arquivo = _flac_minimo(tmp_path / "faixa.flac")
    engine = LegadoQobuz(session=MagicMock(), settings=OpcoesLetra())
    for provider in engine.PROVIDERS:
        setattr(engine, provider, MagicMock(return_value=None))
    engine._provider_musixmatch = MagicMock(return_value=_cand("en+pt"))
    resultado = engine.fetch_and_inject(
        arquivo,
        "Artista",
        "Faixa",
        "Álbum",
        quiet=True,
        better_than=1,
        current_translation_kind="humana",
        current_language="es+en",
    )
    engine._provider_musixmatch.assert_called()
    assert resultado["success"] is True
    assert engine.capturada[0].language == "en+pt"
