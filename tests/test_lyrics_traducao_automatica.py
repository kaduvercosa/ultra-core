"""Tradução automática opt-in (Google web não oficial), sempre com HTTP mockado.

Nenhum teste toca a rede real: a sessão falsa imita o endpoint
``translate_a/single`` (segmentos + idioma detectado) e traduz por um mapa
fixo, para o mapeamento linha a linha ser conferido de verdade.
"""

from __future__ import annotations

import re
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ultra_core.http_resiliente import _reset_state_for_tests, http_budget
from ultra_core.letras import engine as engine_mod
from ultra_core.letras import traducao_automatica as traducao_mod
from ultra_core.letras.engine import LyricsCandidate, LyricsEngine, lyrics_source_rank
from ultra_core.letras.provedores import OpcoesLetra
from ultra_core.letras.traducao_automatica import (
    limpar_cache_traducao_automatica,
    traduzir_lrc_automatico,
)

pytestmark = pytest.mark.unit

ORIGINAL = (
    "[00:01.00]I know that you are the one\n"
    "[00:05.00]And I will never let you go\n"
    "[00:09.00]You are all that I need tonight"
)
TRADUCOES = {
    "I know that you are the one": "Eu sei que você é a pessoa certa",
    "And I will never let you go": "E eu nunca vou deixar você ir",
    "You are all that I need tonight": "Você é tudo de que preciso esta noite",
    "Chorus": "Refrão",
    "Hello brave new world": "Olá, admirável mundo novo",
}


@pytest.fixture(autouse=True)
def _limpar_estado():
    limpar_cache_traducao_automatica()
    _reset_state_for_tests()
    yield
    limpar_cache_traducao_automatica()
    _reset_state_for_tests()


class _Resposta:
    def __init__(self, dados=None, status=200, headers=None):
        self.status_code = status
        self.headers = headers or {}
        self._dados = dados

    def json(self):
        return self._dados

    def close(self):
        pass


class SessaoGoogle:
    """Imita o translate_a/single: sentinelas voltam, linhas são traduzidas."""

    def __init__(self, traducoes=None, detectado="en", status=200, erro=None, adulterar=None):
        self.traducoes = TRADUCOES if traducoes is None else traducoes
        self.detectado = detectado
        self.status = status
        self.erro = erro
        self.adulterar = adulterar
        self.chamadas = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.chamadas.append((url, params or {}, headers or {}, timeout))
        if self.erro is not None:
            raise self.erro
        if self.status != 200:
            return _Resposta(status=self.status, headers={"Retry-After": "30"})
        linhas = (params or {})["q"].splitlines()
        saida = []
        for i in range(0, len(linhas), 2):
            sentinela, texto = linhas[i], linhas[i + 1]
            traduzido = self.traducoes.get(texto, f"PT: {texto}")
            saida.append(f"{sentinela}\n{traduzido}")
        texto_traduzido = "\n".join(saida)
        if self.adulterar is not None:
            texto_traduzido = self.adulterar(texto_traduzido)
        dados = [[[texto_traduzido, (params or {})["q"], None, None]], None, self.detectado]
        return _Resposta(dados=dados)


class SessaoMista(SessaoGoogle):
    """Detecta português quando o payload tem o verso em português."""

    def get(self, url, params=None, headers=None, timeout=None):
        self.detectado = "pt" if "Eu sei" in (params or {})["q"] else "en"
        return super().get(url, params=params, headers=headers, timeout=timeout)


def _engine(sessao, **opcoes):
    opcoes.setdefault("lyrics_translation_lang", "pt")
    opcoes.setdefault("lyrics_auto_translation", True)
    opcoes.setdefault("lyrics_location", "ambos")  # testes leem o .lrc gravado
    eng = LyricsEngine(session=sessao, settings=OpcoesLetra(**opcoes))
    eng._inject_metadata = MagicMock(return_value=True)
    eng._save_lrc_file = MagicMock(return_value=True)
    for provider in eng.PROVIDERS:
        setattr(eng, provider, MagicMock(return_value=None))
    return eng


def _candidata(source="LrcRed", text=ORIGINAL, language="en", **kw):
    return LyricsCandidate(text, source, True, language=language, **kw)


def _rodar(eng, **kw):
    return eng.fetch_and_inject("/m/a.flac", "Art", "Tit", "Alb", **kw)


def _texto_gravado(eng):
    return eng._save_lrc_file.call_args[0][1]


# ------------------------------------------------------------------ módulo
def test_modulo_traduz_linha_a_linha_com_os_mesmos_tempos():
    sessao = SessaoGoogle()
    resultado = traduzir_lrc_automatico(sessao, ORIGINAL, "pt", user_agent="teste/1")
    assert resultado is not None
    assert resultado.idioma_origem == "en"
    assert resultado.idioma_destino == "pt"
    assert resultado.lrc.splitlines() == [
        "[00:01.00]Eu sei que você é a pessoa certa",
        "[00:05.00]E eu nunca vou deixar você ir",
        "[00:09.00]Você é tudo de que preciso esta noite",
    ]
    url, params, headers, _timeout = sessao.chamadas[0]
    assert url == "https://translate.googleapis.com/translate_a/single"
    assert params["client"] == "dict-chrome-ex"
    assert params["sl"] == "auto" and params["tl"] == "pt" and params["dt"] == "t"
    assert headers == {"User-Agent": "teste/1"}


def test_mesmo_idioma_detectado_nao_traduz():
    sessao = SessaoGoogle(detectado="pt-BR")
    assert traduzir_lrc_automatico(sessao, ORIGINAL, "pt") is None
    assert len(sessao.chamadas) == 1  # detectou e desistiu, sem duplicar


@pytest.mark.parametrize("falha", ["429", "500", "erro", "timeout"])
def test_falha_e_fail_open_sem_insistir(falha):
    if falha in {"429", "500"}:
        sessao = SessaoGoogle(status=int(falha))
    elif falha == "timeout":
        sessao = SessaoGoogle(erro=TimeoutError("tempo esgotado"))
    else:
        sessao = SessaoGoogle(erro=RuntimeError("rede caiu"))
    assert traduzir_lrc_automatico(sessao, ORIGINAL, "pt") is None
    assert len(sessao.chamadas) == 1  # 429/erro: uma tentativa, original fica


@pytest.mark.parametrize(
    "adulterar",
    [
        lambda t: t.replace("[[ZXQ0002QXZ]]", ""),  # sentinela sumiu
        lambda t: t.replace("ZXQ0002", "ZXQ0007"),  # contagem/ordem errada
        lambda t: re.sub(r"Eu sei[^\n]*", "", t),  # trecho em branco
        lambda t: t + "\n[[ZXQ9999QXZ]] sobra",  # marcador vazado
        lambda t: "preâmbulo\n" + t,  # texto antes da primeira sentinela
    ],
)
def test_resposta_adulterada_descarta_tudo(adulterar):
    sessao = SessaoGoogle(adulterar=adulterar)
    assert traduzir_lrc_automatico(sessao, ORIGINAL, "pt") is None


def test_refrao_repetido_e_enviado_uma_vez_so():
    lrc = (
        "[00:01.00]I know that you are the one\n"
        "[00:05.00]And I will never let you go\n"
        "[00:09.00]I know that you are the one\n"
        "[00:13.00]I know that you are the one"
    )
    sessao = SessaoGoogle()
    resultado = traduzir_lrc_automatico(sessao, lrc, "pt")
    assert resultado is not None
    payload = sessao.chamadas[0][1]["q"]
    assert payload.count("I know that you are the one") == 1
    assert resultado.lrc.count("Eu sei que você é a pessoa certa") == 3


def test_secao_pausa_e_vocalizacao_nao_sao_enviadas():
    lrc = (
        "[00:01.00][Chorus]\n"
        "[00:02.00]♪ ♪ ♪\n"
        "[00:03.00]Oh oh oh, la la la\n"
        "[00:05.00]I know that you are the one"
    )
    sessao = SessaoGoogle()
    resultado = traduzir_lrc_automatico(sessao, lrc, "pt")
    assert resultado is not None
    payload = sessao.chamadas[0][1]["q"]
    assert "[Chorus]" not in payload and "Chorus" in payload
    assert "♪" not in payload and "Oh oh" not in payload
    assert resultado.lrc.splitlines() == [
        "[00:01.00][Refrão]",
        "[00:05.00]Eu sei que você é a pessoa certa",
    ]


def test_word_sync_sai_do_texto_enviado():
    lrc = "[00:01.000]<00:01.000>Hello <00:01.500>brave <00:02.000>new <00:02.500>world"
    sessao = SessaoGoogle()
    resultado = traduzir_lrc_automatico(sessao, lrc, "pt")
    assert resultado is not None
    assert "<00:" not in sessao.chamadas[0][1]["q"]
    assert resultado.lrc == "[00:01.000]Olá, admirável mundo novo"


def test_proporcao_inalterada_alta_descarta():
    linhas = [f"Linha numero {i} da cancao" for i in range(5)]
    lrc = "\n".join(f"[00:{i * 4:02d}.00]{linha}" for i, linha in enumerate(linhas))
    # O serviço devolve quase tudo igual: não é tradução de verdade.
    sessao = SessaoGoogle(traducoes={linha: linha for linha in linhas})
    assert traduzir_lrc_automatico(sessao, lrc, "pt") is None


def test_cache_em_memoria_nao_repete_consulta():
    sessao = SessaoGoogle()
    primeiro = traduzir_lrc_automatico(sessao, ORIGINAL, "pt")
    segundo = traduzir_lrc_automatico(sessao, ORIGINAL, "pt")
    assert primeiro is not None and segundo == primeiro
    assert len(sessao.chamadas) == 1


def test_lotes_de_3000_caracteres_mapeiam_tudo():
    linhas = [f"Verso longo numero {i} " + "palavra " * 8 for i in range(60)]
    lrc = "\n".join(f"[{i // 60:02d}:{i % 60:02d}.00]{linha.strip()}" for i, linha in enumerate(linhas))
    sessao = SessaoGoogle(traducoes={})
    resultado = traduzir_lrc_automatico(sessao, lrc, "pt")
    assert resultado is not None
    assert len(sessao.chamadas) > 1
    assert all(len(chamada[1]["q"]) <= 3000 for chamada in sessao.chamadas)
    assert len(resultado.lrc.splitlines()) == 60


def test_destino_invalido_ou_vazio_nao_toca_a_rede():
    sessao = SessaoGoogle()
    assert traduzir_lrc_automatico(sessao, ORIGINAL, "") is None
    assert traduzir_lrc_automatico(sessao, ORIGINAL, "português!") is None
    assert sessao.chamadas == []


# ------------------------------------------------------------------ cascata
def test_lrcred_sem_humana_ganha_traducao_automatica():
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    eng._provider_lrcred = MagicMock(return_value=_candidata("LrcRed"))
    resultado = _rodar(eng)
    assert resultado["source"] == "LrcRed"
    assert resultado["bilingual"] is True
    assert resultado["translation_kind"] == "automatica"
    assert resultado["language"] == "en+pt"
    linhas = _texto_gravado(eng).splitlines()
    # Original e tradução no MESMO timestamp, original primeiro.
    assert linhas[0] == "[00:01.00]I know that you are the one"
    assert linhas[1] == "[00:01.00]Eu sei que você é a pessoa certa"
    assert len(linhas) == 6
    # COMMENT gravado nomeia a tradução automática.
    assert eng._inject_metadata.call_args.kwargs["translation_kind"] == "automatica"


def test_desligado_por_padrao_nao_chama_a_rede():
    sessao = SessaoGoogle()
    eng = _engine(sessao, lyrics_auto_translation=False)
    eng._provider_lrcred = MagicMock(return_value=_candidata("LrcRed"))
    resultado = _rodar(eng)
    assert resultado["bilingual"] is False
    assert resultado["translation_kind"] == ""
    assert sessao.chamadas == []
    assert OpcoesLetra().lyrics_auto_translation is False


def test_sem_idioma_de_destino_nao_chama_a_rede():
    sessao = SessaoGoogle()
    eng = _engine(sessao, lyrics_translation_lang="")
    eng._provider_lrcred = MagicMock(return_value=_candidata("LrcRed"))
    resultado = _rodar(eng)
    assert resultado["bilingual"] is False
    assert sessao.chamadas == []


def test_humana_seguinte_vence_e_google_nao_e_chamado():
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    eng._provider_lrcred = MagicMock(return_value=_candidata("LrcRed"))
    humana = _candidata(
        "Musixmatch",
        text="[00:01.00]I know\n[00:01.00]Eu sei",
        language="en+pt",
        bilingual=True,
        translation_kind="humana",
    )
    eng._provider_musixmatch = MagicMock(return_value=humana)
    resultado = _rodar(eng)
    assert resultado["source"] == "Musixmatch"
    assert resultado["translation_kind"] == "humana"
    assert sessao.chamadas == []


def test_bilingue_automatica_do_ttml_espera_humana_e_nao_chama_google():
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    automatica = _candidata(
        "LrcRed",
        text="[00:01.00]I know\n[00:01.00]Eu sei (auto)",
        language="en+pt",
        bilingual=True,
        translation_kind="automatica",
    )
    eng._provider_lrcred = MagicMock(return_value=automatica)
    humana = _candidata(
        "Musixmatch",
        text="[00:01.00]I know\n[00:01.00]Eu sei",
        language="en+pt",
        bilingual=True,
        translation_kind="humana",
    )
    eng._provider_musixmatch = MagicMock(return_value=humana)
    resultado = _rodar(eng)
    assert resultado["source"] == "Musixmatch"
    assert resultado["translation_kind"] == "humana"
    assert sessao.chamadas == []


def test_bilingue_automatica_do_ttml_sem_humana_e_entregue_como_esta():
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    automatica = _candidata(
        "LrcRed",
        text="[00:01.00]I know\n[00:01.00]Eu sei (auto)",
        language="en+pt",
        bilingual=True,
        translation_kind="automatica",
    )
    eng._provider_lrcred = MagicMock(return_value=automatica)
    resultado = _rodar(eng)
    assert resultado["source"] == "LrcRed"
    assert resultado["translation_kind"] == "automatica"
    assert sessao.chamadas == []  # já traduzida: Google não entra


def test_fonte_que_nao_traduz_so_depois_da_cascata_humana():
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    ordem = []
    for provider in eng.PROVIDERS:
        nome = provider.removeprefix("_provider_")
        setattr(eng, provider, MagicMock(side_effect=lambda q, n=nome: ordem.append(n)))
    eng._provider_lyricsplus = MagicMock(
        side_effect=lambda q: ordem.append("lyricsplus") or _candidata("LyricsPlus")
    )
    resultado = _rodar(eng)
    assert resultado["source"] == "LyricsPlus"
    assert resultado["translation_kind"] == "automatica"
    # Musixmatch/Unison (humanas) foram tentadas antes da entrega automática.
    assert ordem.index("musixmatch") < ordem.index("lyricsplus")
    assert ordem.index("unison") < ordem.index("lyricsplus")


def test_429_na_cascata_mantem_original_e_entrega():
    sessao = SessaoGoogle(status=429)
    eng = _engine(sessao)
    eng._provider_lrcred = MagicMock(return_value=_candidata("LrcRed"))
    resultado = _rodar(eng)
    assert resultado["success"] is True
    assert resultado["bilingual"] is False
    assert _texto_gravado(eng) == ORIGINAL


def test_musica_ja_em_portugues_nao_duplica_nem_chama_google():
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    # Texto em português de verdade (rótulo pt-BR confere com o texto;
    # rótulo errado é corrigido pela reconciliação de idioma).
    texto_pt = (
        "[00:01.00]Eu sei que você é a pessoa certa para mim\n"
        "[00:05.00]E eu nunca vou deixar você ir embora\n"
        "[00:09.00]Você é tudo de que eu preciso aqui comigo"
    )
    eng._provider_lrcred = MagicMock(return_value=_candidata("LrcRed", text=texto_pt, language="pt-BR"))
    resultado = _rodar(eng)
    assert resultado["bilingual"] is False
    assert sessao.chamadas == []


def test_word_sync_original_preservado_na_entrega():
    sessao = SessaoGoogle()
    eng = _engine(sessao, lyrics_word_sync=True)
    texto = "[00:01.000]<00:01.000>Hello <00:01.500>brave <00:02.000>new <00:02.500>world"
    eng._provider_lrcred = MagicMock(return_value=_candidata("LrcRed", text=texto))
    resultado = _rodar(eng)
    assert resultado["translation_kind"] == "automatica"
    linhas = _texto_gravado(eng).splitlines()
    assert linhas[0] == texto
    assert linhas[1] == "[00:01.000]Olá, admirável mundo novo"


# ------------------------------------------------------------------ rank
@pytest.mark.parametrize(
    "fonte, humana, automatica",
    [
        ("Qobuz", 1, 2),
        ("Musixmatch", 3, 4),
        ("Unison", 3, 5),
        ("LrcRed", 3, 3),
        ("LRCLIB", 5, 5),
    ],
)
def test_rank_automatica_sem_impulso_de_humana(fonte, humana, automatica):
    assert lyrics_source_rank(fonte, bilingual=True, translation_kind="humana") == humana
    assert lyrics_source_rank(fonte, bilingual=True, translation_kind="automatica") == automatica
    # Sem tipo informado, o comportamento histórico (humana) continua.
    assert lyrics_source_rank(fonte, bilingual=True) == humana


def test_retroativo_automatica_pode_ser_trocada_por_humana():
    # Arquivo com Musixmatch automática vale 4: better_than=4 consulta quem
    # pode trazer humana melhor (BiniLyrics) e entrega a humana.
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    humana = _candidata(
        "BiniLyrics",
        text="[00:01.00]I know\n[00:01.00]Eu sei",
        language="en+pt",
        bilingual=True,
        translation_kind="humana",
    )
    eng._provider_binilyrics = MagicMock(return_value=humana)
    atual = lyrics_source_rank("Musixmatch", bilingual=True, translation_kind="automatica")
    resultado = _rodar(eng, better_than=atual, current_translation_kind="automatica")
    assert resultado["source"] == "BiniLyrics"
    assert resultado["translation_kind"] == "humana"


def test_retroativo_nunca_troca_humana_por_automatica():
    # Arquivo com Unison humana vale 3; candidata Unison automática vale 5
    # e não passa no better_than (nem chama o Google).
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    automatica = _candidata(
        "Unison",
        text="[00:01.00]I know\n[00:01.00]Eu sei (auto)",
        language="en+pt",
        bilingual=True,
        translation_kind="automatica",
    )
    eng._provider_unison = MagicMock(return_value=automatica)
    atual = lyrics_source_rank("Unison", bilingual=True, translation_kind="humana")
    resultado = _rodar(eng, better_than=atual, current_translation_kind="humana")
    assert resultado["success"] is False
    assert sessao.chamadas == []


def test_retroativo_humana_gravada_nao_perde_para_qobuz_com_google():
    # Unison humana vale 3; Qobuz sem tradução vale 2 e ganharia automática
    # na entrega -- humana gravada nunca é substituída por automática.
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    eng._provider_qobuz = MagicMock(return_value=_candidata("Qobuz"))
    resultado = _rodar(eng, better_than=3, current_translation_kind="humana")
    assert resultado["success"] is False  # arquivo não é tocado
    assert sessao.chamadas == []


def test_retroativo_lrcred_automatica_vira_humana_no_empate():
    # LrcRed automática e humana valem 3: o tipo desempata e a humana entra.
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    humana = _candidata(
        "LrcRed",
        text="[00:01.00]I know\n[00:01.00]Eu sei",
        language="en+pt",
        bilingual=True,
        translation_kind="humana",
    )
    eng._provider_lrcred = MagicMock(return_value=humana)
    resultado = _rodar(eng, better_than=3, current_translation_kind="automatica")
    assert resultado["source"] == "LrcRed"
    assert resultado["translation_kind"] == "humana"
    assert sessao.chamadas == []


def test_retroativo_automatica_vira_humana_do_musixmatch():
    # Musixmatch vale 4 sem tradução e 3 com a humana: é consultado mesmo
    # com better_than=3 quando a gravada é automática.
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    eng._provider_lrcred = MagicMock(return_value=_candidata("LrcRed"))
    humana = _candidata(
        "Musixmatch",
        text="[00:01.00]I know\n[00:01.00]Eu sei",
        language="en+pt",
        bilingual=True,
        translation_kind="humana",
    )
    eng._provider_musixmatch = MagicMock(return_value=humana)
    resultado = _rodar(eng, better_than=3, current_translation_kind="automatica")
    assert resultado["source"] == "Musixmatch"
    assert resultado["translation_kind"] == "humana"
    assert sessao.chamadas == []


def test_retroativo_empate_sem_traducao_nova_nao_sobrescreve():
    # Gravada LrcRed rank 3 sem tradução; candidata rank 3 em português sem
    # idioma declarado: o Google detecta pt, a automática assumida não
    # entra e o empate não sobrescreve a gravada.
    sessao = SessaoGoogle(detectado="pt")
    eng = _engine(sessao)
    portuguesa = _candidata(
        "BetterLyrics",
        text="[00:01.00]Eu sei que você é a pessoa certa",
        language="unknown",
    )
    eng._provider_betterlyrics = MagicMock(return_value=portuguesa)
    resultado = _rodar(eng, better_than=3, current_translation_kind="nenhuma")
    assert resultado["success"] is False
    eng._save_lrc_file.assert_not_called()
    eng._inject_metadata.assert_not_called()


def test_retroativo_empate_nao_confirmado_continua_a_busca():
    # LyricsPlus rank 3 em português não confirma o desempate; a busca
    # continua e o SimpMusic em inglês ganha a automática de verdade.
    sessao = SessaoMista()
    eng = _engine(sessao)
    eng._provider_lyricsplus = MagicMock(
        return_value=_candidata(
            "LyricsPlus",
            text="[00:01.00]Eu sei que você é a pessoa certa",
            language="unknown",
        )
    )
    eng._provider_simpmusic = MagicMock(return_value=_candidata("SimpMusic"))
    resultado = _rodar(eng, better_than=3, current_translation_kind="nenhuma")
    assert resultado["source"] == "SimpMusic"
    assert resultado["translation_kind"] == "automatica"


def test_reserva_rejeitada_retoma_fontes_puladas():
    # BetterLyrics de reserva (parcial, em português) não confirma o
    # desempate; a LyricsPlus, pulada por causa da reserva, é consultada
    # na retomada e a letra completa dela ganha a automática.
    sessao = SessaoMista()
    eng = _engine(sessao)
    eng._provider_betterlyrics = MagicMock(
        return_value=_candidata(
            "BetterLyrics",
            text="[00:01.00]Eu sei que você é a pessoa certa",
            language="unknown",
        )
    )
    eng._provider_lyricsplus = MagicMock(return_value=_candidata("LyricsPlus"))
    resultado = _rodar(eng, better_than=3, current_translation_kind="nenhuma")
    assert resultado["source"] == "LyricsPlus"
    assert resultado["translation_kind"] == "automatica"
    assert eng._provider_betterlyrics.call_count == 1  # sem repetir consulta


def test_reserva_rejeitada_retoma_candidata_descartada():
    # A candidata do BiniLyrics foi descartada porque havia reserva; com a
    # reserva rejeitada, ela entra sem nova consulta à fonte.
    sessao = SessaoMista()
    eng = _engine(sessao)
    eng._provider_betterlyrics = MagicMock(
        return_value=_candidata(
            "BetterLyrics",
            text="[00:01.00]Eu sei que você é a pessoa certa",
            language="unknown",
        )
    )
    eng._provider_binilyrics = MagicMock(return_value=_candidata("BiniLyrics"))
    resultado = _rodar(eng, better_than=3, current_translation_kind="nenhuma")
    assert resultado["source"] == "BiniLyrics"
    assert resultado["translation_kind"] == "automatica"
    assert eng._provider_binilyrics.call_count == 1


def test_offset_pausa_vazia_e_texto_igual_longe_sao_preservados():
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    texto = (
        "[offset:+500]\n"
        "[00:01.00]I know that you are the one\n"
        "[00:03.00]\n"
        "[00:05.00]Eu sei que você é a pessoa certa\n"
        "[00:09.00]And I will never let you go"
    )
    eng._provider_lrcred = MagicMock(return_value=_candidata("LrcRed", text=texto))
    resultado = _rodar(eng)
    assert resultado["translation_kind"] == "automatica"
    linhas = _texto_gravado(eng).splitlines()
    assert linhas[0] == "[offset:+500]"  # ajuste de sincronia preservado
    assert "[00:03.00]" in linhas  # pausa vazia não cancela nem some
    # Tradução igual a um verso original de outro horário fica no horário dela.
    assert "[00:01.00]Eu sei que você é a pessoa certa" in linhas
    assert "[00:05.00]Eu sei que você é a pessoa certa" in linhas


def test_traducao_igual_a_verso_proximo_nao_some():
    # Música que alterna idiomas: "Volte" já é verso original 0,7 s depois;
    # a tradução de "Come back" no horário dela não é duplicata dele.
    traducoes = dict(TRADUCOES, **{"Come back": "Volte"})
    sessao = SessaoGoogle(traducoes=traducoes)
    eng = _engine(sessao)
    texto = (
        "[00:01.00]Come back\n"
        "[00:01.70]Volte\n"
        "[00:05.00]I know that you are the one\n"
        "[00:09.00]And I will never let you go\n"
        "[00:13.00]You are all that I need tonight"
    )
    resultado = eng._com_traducao_automatica(_candidata(text=texto))
    linhas = resultado.text.splitlines()
    assert "[00:01.00]Volte" in linhas  # tradução no horário do verso dela
    assert "[00:01.70]Volte" in linhas  # verso original próximo fica


def test_verso_inalterado_com_word_sync_nao_duplica():
    # "Maria" volta igual; as marcas de sincronia por palavra da original
    # não podem esconder a duplicata do próprio verso.
    traducoes = dict(TRADUCOES, Maria="Maria")
    sessao = SessaoGoogle(traducoes=traducoes)
    eng = _engine(sessao)
    texto = (
        "[00:01.00]I know that you are the one\n"
        "[00:05.000]<00:05.000>Maria\n"
        "[00:09.00]And I will never let you go\n"
        "[00:13.00]You are all that I need tonight\n"
        "[00:17.00]Hello brave new world"
    )
    resultado = eng._com_traducao_automatica(_candidata(text=texto))
    linhas = resultado.text.splitlines()
    assert linhas.count("[00:05.000]<00:05.000>Maria") == 1
    assert "[00:05.000]Maria" not in linhas


def test_fila_do_semaforo_respeita_o_orcamento():
    # Duas vagas ocupadas: a terceira faixa desiste dentro do prazo do
    # http_budget, sem consultar o Google e sem segurar o download.
    sessao = SessaoGoogle()
    assert traducao_mod._semaforo.acquire(blocking=False)
    assert traducao_mod._semaforo.acquire(blocking=False)
    try:
        inicio = time.monotonic()
        with http_budget(0.2, max_cooldown_wait=0.2):
            resultado = traduzir_lrc_automatico(sessao, ORIGINAL, "pt")
        decorrido = time.monotonic() - inicio
    finally:
        traducao_mod._semaforo.release()
        traducao_mod._semaforo.release()
    assert resultado is None
    assert sessao.chamadas == []
    assert decorrido < 2.0


def test_on_provider_google_so_na_consulta_real():
    sessao = SessaoGoogle()
    eventos = []
    assert traduzir_lrc_automatico(sessao, ORIGINAL, "pt", on_provider=eventos.append) is not None
    assert eventos == ["Google Tradutor"]
    # Cache: sem consulta nova, sem anúncio novo.
    assert traduzir_lrc_automatico(sessao, ORIGINAL, "pt", on_provider=eventos.append) is not None
    assert eventos == ["Google Tradutor"]
    # Sem linha enviável: nada a consultar, nada a anunciar.
    vocalizacao = "[00:01.00]Oh oh oh, la la la"
    assert traduzir_lrc_automatico(sessao, vocalizacao, "pt", on_provider=eventos.append) is None
    assert eventos == ["Google Tradutor"]
    # Prazo vencido: original sozinha, sem anúncio e sem tocar a rede.
    limpar_cache_traducao_automatica()
    chamadas_antes = len(sessao.chamadas)
    with http_budget(0, limitar_timeout=True):
        assert traduzir_lrc_automatico(sessao, ORIGINAL, "pt", on_provider=eventos.append) is None
    assert eventos == ["Google Tradutor"]
    assert len(sessao.chamadas) == chamadas_antes
    # Callback quebrado não derruba a tradução.

    def evento_quebrado(rotulo):
        raise RuntimeError("tela quebrou")

    assert traduzir_lrc_automatico(sessao, ORIGINAL, "pt", on_provider=evento_quebrado) is not None


# ------------------------------------------------------------------ COMMENT
def test_comment_automatica_exato_flac_e_mp3(tmp_path, monkeypatch):
    sessao = SessaoGoogle()
    eng = _engine(sessao)
    texto = "[00:01.00]I know\n[00:01.00]Eu sei"
    esperado = "Letra: LrcRed (sincronizada, bilíngue EN+PT, tradução automática, campo LYRICS-PT)"

    class FakeFLAC(dict):
        def save(self):
            self.saved = True

    fake_flac = FakeFLAC()
    monkeypatch.setattr(engine_mod, "FLAC", lambda path: fake_flac)
    # _engine troca _inject_metadata por mock; aqui vale o método de verdade.
    injetar = LyricsEngine._inject_metadata.__get__(eng)
    assert injetar(
        str(tmp_path / "a.flac"),
        texto,
        source="LrcRed",
        language="en+pt",
        bilingual=True,
        translation_kind="automatica",
        lyrics_separate_translation=True,
    )
    assert fake_flac["COMMENT"] == esperado

    from mutagen.id3 import ID3

    mp3 = tmp_path / "a.mp3"
    ID3().save(str(mp3))
    assert injetar(
        str(mp3),
        texto,
        source="LrcRed",
        language="en+pt",
        bilingual=True,
        translation_kind="automatica",
        lyrics_separate_translation=True,
    )
    comentarios = ID3(str(mp3)).getall("COMM")
    assert [str(c.text[0]) for c in comentarios] == [esperado]


def test_candidata_bilingue_sem_tipo_conta_como_humana():
    candidata = LyricsCandidate("[00:01.00]x", "Qobuz", True, bilingual=True)
    assert candidata.translation_kind == "humana"
    simples = LyricsCandidate("[00:01.00]x", "Qobuz", True, bilingual=False, translation_kind="automatica")
    assert simples.translation_kind == ""


def test_settings_antigo_sem_o_atributo_continua_servindo():
    sessao = SessaoGoogle()
    eng = LyricsEngine(
        session=sessao,
        settings=SimpleNamespace(
            lyrics_providers=(),
            lyrics_word_sync=False,
            lyrics_translation_lang="pt",
        ),
    )
    eng._inject_metadata = MagicMock(return_value=True)
    eng._save_lrc_file = MagicMock(return_value=True)
    for provider in eng.PROVIDERS:
        setattr(eng, provider, MagicMock(return_value=None))
    eng._provider_lrcred = MagicMock(return_value=_candidata("LrcRed"))
    resultado = _rodar(eng)
    assert resultado["bilingual"] is False  # sem opt-in, sem Google
    assert sessao.chamadas == []


def test_cabecalhos_lentos_mantem_vaga_ate_thread_terminar():
    # Cabeçalhos que demoram além do prazo: quem chamou recebe a
    # original no vencimento, mas a vaga do semáforo continua ocupada
    # até a consulta realmente acabar -- traduções vencidas não furam
    # o limite de duas simultâneas.
    import contextlib

    class SessaoCabecalhoLento:
        def stream(self, method, url, **kwargs):
            @contextlib.contextmanager
            def _fluxo():
                time.sleep(0.6)  # cabeçalhos parcelados além do prazo
                yield _Resposta(dados=[[[], None, "en"]])

            return _fluxo()

    inicio = time.monotonic()
    with http_budget(0.2, limitar_timeout=True):
        resultado = traduzir_lrc_automatico(SessaoCabecalhoLento(), ORIGINAL, "pt")
    assert resultado is None
    assert time.monotonic() - inicio < 0.45  # original no vencimento
    # Uma vaga ocupada pela thread vencida: sobra só a outra.
    assert traducao_mod._semaforo.acquire(timeout=0.05) is True
    try:
        assert traducao_mod._semaforo.acquire(timeout=0.05) is False
    finally:
        traducao_mod._semaforo.release()
    # Terminada a consulta, a vaga volta.
    limite = time.monotonic() + 2
    while time.monotonic() < limite:
        if traducao_mod._semaforo.acquire(timeout=0.05):
            traducao_mod._semaforo.release()
            if traducao_mod._semaforo.acquire(timeout=0.05):
                traducao_mod._semaforo.release()
                break
        time.sleep(0.02)
    else:
        raise AssertionError("vaga do semáforo não voltou")


def test_faixa_vencida_nao_prende_a_outra_vaga():
    # A vence com cabeçalhos lentos e segue ocupando a vaga dela; B,
    # na outra vaga, recebe tradução válida e devolve a vaga sem
    # esperar a leitura abandonada de A terminar.
    import contextlib
    import json as json_mod

    class SessaoDuasFaixas:
        def stream(self, method, url, params=None, headers=None, timeout=None):
            payload = (params or {})["q"]

            @contextlib.contextmanager
            def _fluxo():
                if "Hello brave new world" not in payload:
                    time.sleep(0.8)  # cabeçalhos de A além do prazo
                    yield _Resposta(dados=[[[], None, "en"]])
                    return
                linhas = payload.splitlines()
                saida = []
                for i in range(0, len(linhas), 2):
                    saida.append(f"{linhas[i]}\nOlá, admirável mundo novo")
                dados = [[["\n".join(saida), payload, None, None]], None, "en"]
                corpo = json_mod.dumps(dados).encode()

                class _Resp:
                    status_code = 200

                    def __init__(self):
                        self.headers = {"content-type": "application/json"}

                    def iter_raw(self):
                        yield corpo

                    def json(self):
                        return dados

                    def close(self):
                        pass

                yield _Resp()

            return _fluxo()

    sessao = SessaoDuasFaixas()
    with http_budget(0.2, limitar_timeout=True):
        assert traduzir_lrc_automatico(sessao, ORIGINAL, "pt") is None
    inicio = time.monotonic()
    with http_budget(1.0, limitar_timeout=True):
        resultado_b = traduzir_lrc_automatico(sessao, "[00:01.00]Hello brave new world", "pt")
    assert resultado_b is not None
    assert "Olá, admirável mundo novo" in resultado_b.lrc
    assert time.monotonic() - inicio < 0.5  # B não esperou A
    # Vaga de B devolvida; a de A continua ocupada até a leitura acabar.
    assert traducao_mod._semaforo.acquire(timeout=0.05) is True
    try:
        assert traducao_mod._semaforo.acquire(timeout=0.05) is False
    finally:
        traducao_mod._semaforo.release()
    limite = time.monotonic() + 2
    while time.monotonic() < limite:
        if traducao_mod._semaforo.acquire(timeout=0.05):
            traducao_mod._semaforo.release()
            if traducao_mod._semaforo.acquire(timeout=0.05):
                traducao_mod._semaforo.release()
                break
        time.sleep(0.02)
    else:
        raise AssertionError("vaga de A não voltou")
