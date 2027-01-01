"""Fatia 🅴: parsing, dedup do título/arquivo e advisory canônico.

Regressões auditadas: template ``{explicit}`` duplicava com título
já marcado (``"01. X 🅴 🅴"``), ``explicit="false"``/``"0"`` em texto
virava 🅴 e ``ITUNESADVISORY="0"`` gravava ``rtng=1`` no M4A.
Decisão do dono (2027-01-01): o 🅴 vai **sempre no final**,
independente do que estiver ativado -- ``{explicit}`` no meio do
template, sufixo de versão/ISRC/qualidade/ano depois do título e
marcador existente em qualquer posição movem para o fim (último
token do nome, antes da extensão; último token do TITLE/
TITLESORT); faixa limpa não tem marcador em posição nenhuma.
Escopo do núcleo: arquivo/pasta/playlist, TITLE/TITLESORT/
ALBUM/ALBUMSORT, advisory e Tracklist; busca/terminal/inspect/
organize/retroativos dos programas usam os mesmos helpers.
"""

import pathlib

import pytest
from mutagen.mp4 import MP4

from tests.test_tags_escrita import CRIADORES
from ultra_core.auxiliares.tracklist import anexar_letras, caminho_tracklist, gerar_tracklist
from ultra_core.biblioteca import (
    caminho_playlist,
    nome_com_marcador_explicito,
    nome_faixa,
    nome_faixa_playlist,
    nome_pasta_album,
    truncar_nome_faixa,
)
from ultra_core.explicito import (
    advisory_canonico,
    advisory_itunes,
    eh_explicito,
    tem_marcador_explicito,
    titulo_com_marcador_explicito,
    titulo_sem_marcador_explicito,
)
from ultra_core.tags import OpcoesTags, SessaoArquivo, gravar_tags, ler_tags

pytestmark = pytest.mark.unit


@pytest.fixture(params=["flac", "mp3", "m4a"])
def arquivo(request, tmp_path):
    return CRIADORES[request.param](tmp_path / f"faixa.{request.param}")


class TestParsing:
    @pytest.mark.parametrize(
        "valor",
        [True, 1, "1", "true", "True", "yes", "sim", "on", "explicit", "(Explicit)", "🅴", "[E]"],
    )
    def test_explicito(self, valor):
        assert eh_explicito(valor) is True
        assert advisory_itunes(valor) == 1

    @pytest.mark.parametrize(
        "valor",
        [False, 0, "0", "false", "False", "no", "não", "nao", "off", "", None],
    )
    def test_limpo_ou_nenhum_nao_vira_marcador(self, valor):
        assert eh_explicito(valor) is False

    @pytest.mark.parametrize("valor", [2, "2", "clean", "limpo"])
    def test_itunes_clean_e_limpo(self, valor):
        assert eh_explicito(valor) is False
        assert advisory_itunes(valor) == 2

    def test_formatos_alternativos_do_estado(self):
        assert eh_explicito(1.0) is True
        assert eh_explicito(3) is True
        assert eh_explicito(-1) is False
        assert eh_explicito("1.0") is True
        assert eh_explicito(b"sim") is True
        assert eh_explicito([None, "", "sim"]) is True
        assert eh_explicito([]) is False
        assert advisory_canonico("RATING", [None, "clean"]) == "Clean"
        assert advisory_canonico("EXPLICIT", b"false") == "0"
        assert advisory_canonico("ITUNESADVISORY", "4") == "4"
        assert advisory_canonico("ITUNESADVISORY", "rótulo legado") == "1"
        assert advisory_canonico("OUTRA", "sim") is None
        assert advisory_canonico("RATING", "") is None
        assert titulo_com_marcador_explicito("🅴", True) == "🅴"
        assert titulo_com_marcador_explicito("🅴", False) == ""

    def test_advisory_nenhum_e_vazio(self):
        assert advisory_itunes("0") == 0
        assert advisory_itunes("false") == 0
        assert advisory_itunes(False) == 0
        # Vazio/sem informação não inventa advisory.
        assert advisory_itunes("") is None
        assert advisory_itunes(None) is None
        # Advisory lido de tag chega como lista.
        assert advisory_itunes(["1"]) == 1
        assert advisory_itunes(["0"]) == 0


class TestTituloCanonico:
    @pytest.mark.parametrize(
        ("titulo", "explicito", "esperado"),
        [
            ("X", True, "X 🅴"),
            ("X 🅴", True, "X 🅴"),
            ("X 🅴 🅴", True, "X 🅴"),
            ("X🅴🅴", True, "X 🅴"),
            ("X [E]", True, "X 🅴"),
            ("X [E] 🅴 [e]", "sim", "X 🅴"),
            ("X 🅴", False, "X"),
            ("X 🅴", "false", "X"),
            ("X [E]", "0", "X"),
            ("X 🅴", 2, "X"),
            ("X", None, "X"),
            ("X 🅴 🅴", None, "X 🅴"),
            ("X [E]", None, "X 🅴"),
            # Marcador no meio move para o fim; limpo tira de lá.
            ("X 🅴 Y", True, "X Y 🅴"),
            ("X 🅴 Y", False, "X Y"),
            ("X 🅴 (Remix)", True, "X (Remix) 🅴"),
            ("X [E] - Live", True, "X - Live 🅴"),
            ("X [E] - Live", "false", "X - Live"),
            ("🅴 X", None, "X 🅴"),
            ("X 🅴 (Remix) [E]", None, "X (Remix) 🅴"),
            ("X ［Ｅ］ (Remix)", True, "X (Remix) 🅴"),
            # "[Encore]" é texto, não marcador.
            ("X [Encore] 🅴", True, "X [Encore] 🅴"),
        ],
    )
    def test_forma_canonica(self, titulo, explicito, esperado):
        assert titulo_com_marcador_explicito(titulo, explicito) == esperado

    def test_sem_marcador_e_deteccao(self):
        assert titulo_sem_marcador_explicito("X 🅴 [E]") == "X"
        assert titulo_sem_marcador_explicito("X 🅴 (Remix) [E]") == "X (Remix)"
        assert tem_marcador_explicito("X [E]") is True
        assert tem_marcador_explicito("X 🅴 (Remix)") is True
        assert tem_marcador_explicito("X") is False
        assert tem_marcador_explicito("X [Encore]") is False
        # Pontuação independente do marcador fica intacta (devin #129).
        assert titulo_sem_marcador_explicito("X -- Y 🅴") == "X -- Y"
        assert titulo_sem_marcador_explicito("X() 🅴") == "X()"
        assert titulo_com_marcador_explicito("X -- Y", True) == "X -- Y 🅴"
        # Marcador colado entre palavras não cola o título ao sair
        # (devin #129): entra um espaço no lugar dele.
        assert titulo_com_marcador_explicito("Faixa🅴Ao Vivo") == "Faixa Ao Vivo 🅴"
        assert titulo_com_marcador_explicito("Faixa[E]Ao Vivo", False) == "Faixa Ao Vivo"
        assert titulo_sem_marcador_explicito("X🅴Y") == "X Y"


class TestNomeArquivo:
    def test_template_nao_duplica_marcador_do_titulo(self):
        valores = {"track_number": 1, "track_title_base": "X 🅴", "explicit": True}
        assert nome_faixa(valores) == "01. X 🅴"
        valores["track_title_base"] = "X 🅴 🅴"
        assert nome_faixa(valores) == "01. X 🅴"
        valores["track_title_base"] = "X [E]"
        assert nome_faixa(valores) == "01. X 🅴"

    @pytest.mark.parametrize("explicit", ["false", "0", "não", 2, False, None, ""])
    def test_explicit_limpo_em_texto_nao_marca(self, explicit):
        valores = {"track_number": 1, "track_title_base": "X 🅴", "explicit": explicit}
        assert nome_faixa(valores) == "01. X"

    def test_sem_explicit_marcador_do_titulo_manda_uma_vez(self):
        assert nome_faixa({"track_number": 1, "track_title_base": "X 🅴 🅴"}) == "01. X 🅴"
        assert nome_faixa({"track_number": 1, "track_title_base": "X"}) == "01. X"

    def test_template_sem_placeholder_recoloca_no_titulo(self):
        template = "{track_number}. {track_title_base}"
        valores = {"track_number": 1, "track_title_base": "X", "explicit": "sim"}
        assert nome_faixa(valores, template) == "01. X 🅴"
        valores = {"track_number": 1, "track_title_base": "X [E] [E]"}
        assert nome_faixa(valores, template) == "01. X 🅴"

    def test_titulo_com_versao_e_marcador(self):
        valores = {
            "track_number": 1,
            "track_title": "X (Remix) 🅴",
            "version": "Remix",
            "explicit": True,
        }
        assert nome_faixa(valores) == "01. X 🅴"

    def test_playlist_dedup_e_limpo(self):
        valores = {"artist": "A", "track_title": "X 🅴 🅴", "explicit": True}
        assert nome_faixa_playlist(valores) == "A - X 🅴"
        valores["explicit"] = "false"
        assert nome_faixa_playlist(valores) == "A - X"

    def test_base_derivada_herda_marcador_do_titulo_completo(self):
        # Sem {explicit} e sem estado: marcador só no título completo
        # não some ao derivar a base (devin #122).
        template = "{track_number}. {track_title_base}"
        valores = {"track_number": 1, "track_title": "X 🅴"}
        assert nome_faixa(valores, template) == "01. X 🅴"
        valores = {"track_number": 1, "track_title": "X (Remix) [E]", "version": "Remix"}
        assert nome_faixa(valores, template) == "01. X 🅴"

    def test_marcador_antes_da_versao_inferido_da_base(self):
        # "X 🅴 (Remix)": marcador só aparece no fim da base derivada;
        # {explicit} recebe o inferido sem cair no reserva (devin #122).
        template = "{track_number}. {track_title_base} ({version}) {explicit}"
        valores = {"track_number": 1, "track_title": "X 🅴 (Remix)", "version": "Remix"}
        assert nome_faixa(valores, template) == "01. X (Remix) 🅴"
        # E depois da versão continua igual.
        valores = {"track_number": 1, "track_title": "X (Remix) 🅴", "version": "Remix"}
        assert nome_faixa(valores, template) == "01. X (Remix) 🅴"

    def test_marcador_antes_da_versao_nao_duplica_no_titulo_completo(self):
        # Playlist padrão e template com título completo: o marcador
        # antes da versão sai e volta uma vez no fim (devin #122).
        valores = {"artist": "A", "track_title": "X 🅴 (Remix)", "version": "Remix"}
        assert nome_faixa_playlist(valores) == "A - X (Remix) 🅴"
        template = "{track_number}. {track_title} {explicit}"
        valores = {"track_number": 1, "track_title": "X [E] (Remix)", "version": "Remix"}
        assert nome_faixa(valores, template) == "01. X (Remix) 🅴"
        # Limpo informado também tira o marcador antes da versão.
        valores["explicit"] = "false"
        assert nome_faixa(valores, template) == "01. X (Remix)"

    def test_dois_campos_de_titulo_um_marcador_so(self):
        # Template com base + completo sem {explicit}: só o último
        # campo de título marca, o outro sai limpo (devin #125).
        valores = {
            "track_number": 1,
            "track_title": "X (Remix)",
            "track_title_base": "X",
            "explicit": True,
        }
        template = "{track_number}. {track_title_base} - {track_title}"
        assert nome_faixa(valores, template) == "01. X - X (Remix) 🅴"
        template = "{track_number}. {track_title} - {track_title_base}"
        assert nome_faixa(valores, template) == "01. X (Remix) - X 🅴"
        # Sem estado: marcador vindo num título só volta uma vez.
        valores = {"track_number": 1, "track_title": "X (Remix) 🅴", "track_title_base": "X 🅴"}
        template = "{track_number}. {track_title_base} - {track_title}"
        assert nome_faixa(valores, template) == "01. X - X (Remix) 🅴"
        # Limpo: nenhum dos dois marca.
        valores["explicit"] = "false"
        assert nome_faixa(valores, template) == "01. X - X (Remix)"

    def test_dois_aliases_de_explicito_um_marcador_so(self):
        # {explicit} e {ExplicitFlag} juntos: só o primeiro marca
        # (devin #125), em qualquer ordem.
        valores = {"track_number": 1, "track_title_base": "X", "explicit": True}
        template = "{track_number}. {track_title_base} {explicit} {ExplicitFlag}"
        assert nome_faixa(valores, template) == "01. X 🅴"
        template = "{track_number}. {track_title_base} {ExplicitFlag} {explicit}"
        assert nome_faixa(valores, template) == "01. X 🅴"

    def test_alias_vazio_nao_apaga_marcador_do_outro(self):
        # Primeiro alias vazio com a informação no outro: o
        # marcador do estado escolhido entra no primeiro e não
        # some (devin #125), nas duas ordens e com um alias só.
        valores = {"track_number": 1, "track_title_base": "X", "explicit": True, "ExplicitFlag": ""}
        template = "{track_number}. {track_title_base} {ExplicitFlag} {explicit}"
        assert nome_faixa(valores, template) == "01. X 🅴"
        valores = {"track_number": 1, "track_title_base": "X", "explicit": "", "ExplicitFlag": True}
        template = "{track_number}. {track_title_base} {explicit} {ExplicitFlag}"
        assert nome_faixa(valores, template) == "01. X 🅴"
        valores = {"track_number": 1, "track_title_base": "X", "explicit": True, "ExplicitFlag": ""}
        assert nome_faixa(valores, "{track_number}. {track_title_base} {ExplicitFlag}") == "01. X 🅴"
        # Divergente com informação nos dois: explicit manda, como
        # sempre, e o primeiro alias reflete esse estado.
        valores = {"track_number": 1, "track_title_base": "X", "explicit": False, "ExplicitFlag": True}
        template = "{track_number}. {track_title_base} {ExplicitFlag} {explicit}"
        assert nome_faixa(valores, template) == "01. X"

    def test_sem_estado_alias_ausente_aciona_reserva(self):
        # Sem alias entregue e sem marcador no título, o campo de
        # explícito continua ausente e o template de reserva manda
        # (devin #125); com marcador, o estado inferido mantém o
        # template principal.
        template = "{track_number}. {track_title} {explicit}"
        valores = {"track_number": 1, "track_title": "X (Remix)", "version": "Remix"}
        assert nome_faixa(valores, template) == "01. X"
        valores["track_title"] = "X (Remix) 🅴"
        assert nome_faixa(valores, template) == "01. X (Remix) 🅴"

    def test_marcador_antes_da_versao_repetido_largura_cheia_e_dois_lados(self):
        # Playlist: repetido, largura cheia e dos dois lados da
        # versão colapsam num 🅴 só no fim; limpo tira todos
        # (devin #125).
        for titulo in ("X ［Ｅ］ (Remix)", "X 🅴 🅴 (Remix)", "X 🅴 (Remix) 🅴", "X [E] ［Ｅ］ (Remix) [E]"):
            valores = {"artist": "A", "track_title": titulo, "version": "Remix"}
            assert nome_faixa_playlist(valores) == "A - X (Remix) 🅴", titulo
            valores["explicit"] = "false"
            assert nome_faixa_playlist(valores) == "A - X (Remix)", titulo

    def test_fallback_do_template_nao_perde_marcador(self):
        # Campo faltando no template principal: o reserva reprepara
        # os valores e mantém o 🅴 (devin #122), faixa e playlist.
        template = "{track_number}. {track_title_base} ({version}) {explicit}"
        valores = {"track_number": 1, "track_title_base": "X 🅴", "explicit": True}
        assert nome_faixa(valores, template) == "01. X 🅴"
        valores = {"artist": "A", "track_title": "X 🅴", "explicit": True}
        assert nome_faixa_playlist(valores, "{artist} - {track_title} ({version}) {explicit}") == ("A - X 🅴")

    def test_pasta_marcador_sempre_no_fim_e_limpo_sem(self):
        # Pasta segue a mesma regra: {explicit} no meio e sufixo de
        # ano/qualidade depois não tiram o 🅴 do fim do componente;
        # limpo não tem marcador em posição nenhuma, nunca [E].
        valores = {
            "album_artist": "A",
            "album_title": "Álbum [E] (Deluxe)",
            "year": 2024,
            "quality_tag": "FLAC 24",
            "explicit": True,
        }
        template = "{album_artist} - {explicit} {album_title} ({year}) [{quality_tag}]"
        assert nome_pasta_album(valores, template) == "A - Álbum (Deluxe) (2024) [FLAC 24] 🅴"
        valores["explicit"] = "false"
        assert nome_pasta_album(valores, template) == "A - Álbum (Deluxe) (2024) [FLAC 24]"
        # Sem estado, marcador do título do álbum manda e move.
        del valores["explicit"]
        assert nome_pasta_album(valores, template).endswith("[FLAC 24] 🅴")
        # Template sem {explicit} e sem marcador de entrada não
        # ganha 🅴 inventado na pasta.
        valores = {"album_artist": "A", "album_title": "Álbum", "explicit": True}
        assert nome_pasta_album(valores, "{album_artist} - {album_title}") == "A - Álbum"
        # Pasta de playlist idem, nunca [E].
        assert caminho_playlist("Mix [E] 2024").replace("\\", "/") == "Playlist/Mix 2024 🅴"


class TestMarcadorSempreNoFinal:
    """🅴 último token do nome, independente do template/sufixos."""

    @pytest.mark.parametrize(
        "template",
        [
            "{explicit} {track_number}. {track_title}",
            "{track_number}. {explicit} {track_title} ({year})",
            "{track_number}. {track_title} {explicit} [{isrc}]",
            "{track_number}. {track_title} [{isrc}] {explicit} ({year})",
            "{track_number}. {track_title_base} ({version}) [{bit_depth}/{sampling_rate}]",
            "{track_number}. {track_title} - {artist} [{album_title}]",
            "{track_number}. {ExplicitFlag} {track_title} {explicit}",
        ],
    )
    def test_template_customizado_marcador_no_fim(self, template):
        valores = {
            "track_number": 1,
            "track_title": "X (Remix)",
            "track_title_base": "X",
            "version": "Remix",
            "artist": "A",
            "album_title": "Alb",
            "year": 2024,
            "isrc": "ABC123",
            "bit_depth": 24,
            "sampling_rate": 96,
            "explicit": True,
        }
        nome = nome_faixa(valores, template)
        assert nome.endswith(" 🅴"), nome
        assert nome.count("🅴") == 1, nome
        assert "[E]" not in nome

    def test_sufixos_depois_do_titulo_sem_placeholder(self):
        # Versão/ISRC/ano/qualidade ativados depois do título: o 🅴
        # continua depois de todos eles, antes da extensão.
        valores = {
            "track_number": 1,
            "track_title_base": "X",
            "version": "Remix",
            "isrc": "ABC123",
            "year": 2024,
            "explicit": True,
        }
        template = "{track_number}. {track_title_base} ({version}) [{isrc}] ({year}) [FLAC 24/96]"
        nome = nome_faixa(valores, template, extensao=".flac")
        assert nome == "01. X (Remix) [ABC123] (2024) [FLAC 24／96] 🅴"  # "/" vira fullwidth
        assert f"{nome}.flac".endswith(" 🅴.flac")

    def test_marcador_existente_no_meio_move_e_limpo_some(self):
        for titulo in ("X 🅴 (Remix)", "X [E] (Remix)", "X 🅴 (Remix) 🅴", "🅴 X (Remix)"):
            valores = {"track_number": 1, "track_title": titulo, "explicit": True}
            assert nome_faixa(valores, "{track_number}. {track_title}") == "01. X (Remix) 🅴", titulo
            valores["explicit"] = "false"
            assert nome_faixa(valores, "{track_number}. {track_title}") == "01. X (Remix)", titulo
            # Sem estado entregue, o marcador do título manda e move.
            del valores["explicit"]
            assert nome_faixa(valores, "{track_number}. {track_title}") == "01. X (Remix) 🅴", titulo

    def test_playlist_sufixo_depois_do_titulo(self):
        valores = {
            "artist": "A",
            "track_title": "X 🅴 (Remix)",
            "album_title": "Alb",
            "explicit": True,
        }
        nome = nome_faixa_playlist(valores, "{artist} - {track_title} [{album_title}]")
        assert nome == "A - X (Remix) [Alb] 🅴"
        valores["explicit"] = False
        nome = nome_faixa_playlist(valores, "{artist} - {track_title} [{album_title}]")
        assert nome == "A - X (Remix) [Alb]"

    def test_marcador_em_outro_campo_e_estado_desconhecido(self):
        # Sem estado entregue, marcador em qualquer campo do nome
        # renderizado move para o fim; limpo informado tira de lá.
        valores = {"artist": "A 🅴", "track_title": "X (Remix)"}
        assert nome_faixa_playlist(valores) == "A - X (Remix) 🅴"
        valores["explicit"] = False
        assert nome_faixa_playlist(valores) == "A - X (Remix)"

    def test_nome_montado_organize_retroativo(self):
        # Helper do organize sobre o nome já montado (sem extensão).
        assert nome_com_marcador_explicito("01. X 🅴 [ABC123]", True) == "01. X [ABC123] 🅴"
        assert nome_com_marcador_explicito("01. X [E] (2024)") == "01. X (2024) 🅴"
        assert nome_com_marcador_explicito("01. X 🅴 [ABC123]", False) == "01. X [ABC123]"
        assert nome_com_marcador_explicito("01. X [ABC123]", True) == "01. X [ABC123] 🅴"

    def test_legado_nao_recria_marcador_em_faixa_limpa(self):
        # Sanitização legada transforma <E> em [E] literal: não é
        # marcador, faixa limpa não ganha 🅴 (devin #129).
        valores = {"track_number": 1, "track_title": "E", "explicit": False}
        nome = nome_faixa(valores, "<{track_title}>", legacy_charmap=True)
        assert nome == "[E]"
        valores["explicit"] = True
        nome = nome_faixa(valores, "<{track_title}>", legacy_charmap=True)
        assert nome.endswith(" 🅴")

    def test_truncamento_preserva_marcador_final(self):
        longo = "01. " + "X" * 300 + " 🅴"
        truncado = truncar_nome_faixa(longo, extensao=".flac")
        assert truncado.endswith(" 🅴")
        assert len(truncado) + len(".flac") <= 180
        # Marcador no meio de nome longo também move antes de truncar.
        meio = "01. X 🅴 " + "Y" * 300
        assert truncar_nome_faixa(meio).endswith(" 🅴")
        # Título longo explícito pelo template padrão idem.
        valores = {"track_number": 1, "track_title_base": "Z" * 300, "explicit": True}
        assert nome_faixa(valores, extensao=".flac").endswith(" 🅴")


class TestAdvisoryTags:
    @pytest.mark.parametrize(
        ("advisory", "titulo", "esperado_titulo", "esperado_advisory"),
        [
            # Advisory canônico manda no TITLE: explícito põe o 🅴
            # no fim mesmo se o título veio sem; limpo/nenhum tira.
            ("1", "X", "X 🅴", "1"),
            ("1", "X 🅴 🅴", "X 🅴", "1"),
            ("1", "X 🅴 (Remix)", "X (Remix) 🅴", "1"),
            ("true", "X [E]", "X 🅴", "1"),
            ("0", "X 🅴", "X", "0"),
            ("0", "X [E] (Remix)", "X (Remix)", "0"),
            ("false", "X", "X", "0"),
            ("2", "X", "X", "2"),
            ("clean", "X", "X", "2"),
        ],
    )
    def test_consistente_nos_tres_formatos(
        self, arquivo, advisory, titulo, esperado_titulo, esperado_advisory
    ):
        gravar_tags(
            arquivo,
            {"TITLE": titulo, "TITLESORT": titulo, "ITUNESADVISORY": advisory},
        )
        lidas = ler_tags(arquivo)
        assert lidas["TITLE"] == [esperado_titulo]
        assert lidas["TITLESORT"] == [esperado_titulo]
        assert lidas["ITUNESADVISORY"] == [esperado_advisory]

    def test_trio_advisory_canonico_nos_tres_formatos(self, arquivo):
        gravar_tags(
            arquivo,
            {"TITLE": "X 🅴", "EXPLICIT": "true", "ITUNESADVISORY": "sim", "RATING": "1"},
        )
        lidas = ler_tags(arquivo)
        assert lidas["EXPLICIT"] == ["1"]
        assert lidas["ITUNESADVISORY"] == ["1"]
        assert lidas["RATING"] == ["Explicit"]
        gravar_tags(
            arquivo,
            {"EXPLICIT": "false", "ITUNESADVISORY": "clean", "RATING": "0"},
        )
        lidas = ler_tags(arquivo)
        assert lidas["EXPLICIT"] == ["0"]
        assert lidas["ITUNESADVISORY"] == ["2"]
        assert lidas["RATING"] == ["Not Explicit"]
        # RATING fora do vocabulário (nota de outro programa) fica.
        gravar_tags(arquivo, {"RATING": "5"})
        assert ler_tags(arquivo)["RATING"] == ["5"]

    def test_rtng_m4a_limpo_e_zero_nunca_viram_um(self, tmp_path):
        for advisory, esperado in [("0", 0), ("false", 0), ("2", 2), ("1", 1)]:
            arquivo = CRIADORES["m4a"](tmp_path / f"a{esperado}-{advisory}.m4a")
            gravar_tags(arquivo, {"TITLE": "X", "ITUNESADVISORY": advisory})
            assert MP4(arquivo)["rtng"] == [esperado]

    def test_title_sem_advisory_so_colapsa_repetidos(self, arquivo):
        gravar_tags(arquivo, {"TITLE": "X 🅴 🅴"})
        assert ler_tags(arquivo)["TITLE"] == ["X 🅴"]
        # Sem advisory, marcador no meio move para o fim do TITLE.
        gravar_tags(arquivo, {"TITLE": "X [E] (Remix)", "TITLESORT": "X [E] (Remix)"})
        lidas = ler_tags(arquivo)
        assert lidas["TITLE"] == ["X (Remix) 🅴"]
        assert lidas["TITLESORT"] == ["X (Remix) 🅴"]
        gravar_tags(arquivo, {"TITLE": "X"})
        assert ler_tags(arquivo)["TITLE"] == ["X"]

    def test_advisory_conflitante_explicito_vence_e_desconhecido_nao_decide(self, arquivo):
        # Evidência explícita em qualquer chave nunca rebaixa.
        gravar_tags(arquivo, {"TITLE": "X (Remix)", "EXPLICIT": "0", "RATING": "Explicit"})
        assert ler_tags(arquivo)["TITLE"] == ["X (Remix) 🅴"]
        # RATING fora do vocabulário (nota) não decide: o marcador do
        # título move para o fim e a nota fica como entregue.
        gravar_tags(arquivo, {"TITLE": "X 🅴 (Remix)", "RATING": "5"})
        lidas = ler_tags(arquivo)
        assert lidas["TITLE"] == ["X (Remix) 🅴"]
        assert lidas["RATING"] == ["5"]

    def test_remover_advisory_so_remove_advisory(self, arquivo):
        # no_explicit_tag dos programas: apaga só o advisory, não
        # tira o 🅴 do TITLE nem mexe nas outras tags.
        gravar_tags(
            arquivo,
            {
                "TITLE": "X 🅴",
                "GENRE": "Rock",
                "EXPLICIT": "1",
                "ITUNESADVISORY": "1",
                "RATING": "Explicit",
            },
        )
        gravar_tags(
            arquivo,
            {"TITLE": "X 🅴"},
            opcoes=OpcoesTags(remover_chaves={"EXPLICIT", "ITUNESADVISORY", "RATING"}),
        )
        lidas = ler_tags(arquivo)
        assert "EXPLICIT" not in lidas
        assert "ITUNESADVISORY" not in lidas
        assert "RATING" not in lidas
        assert lidas["TITLE"] == ["X 🅴"]
        assert lidas["GENRE"] == ["Rock"]

    def test_codigo_advisory_desconhecido_preservado(self, arquivo):
        # rtng=4 de outro programa não vira 1 (devin #122).
        gravar_tags(arquivo, {"TITLE": "X", "ITUNESADVISORY": "4"})
        assert ler_tags(arquivo)["ITUNESADVISORY"] == ["4"]
        if arquivo.endswith(".m4a"):
            assert MP4(arquivo)["rtng"] == [4]

    def test_lista_advisory_nao_perde_valores(self, arquivo):
        # Sequência entregue é a lista exata (devin #122): canonicaliza
        # valor a valor, sem descartar os demais.
        gravar_tags(arquivo, {"RATING": ["true", "5"], "EXPLICIT": ["sim", "0"]})
        lidas = ler_tags(arquivo)
        assert lidas["RATING"] == ["Explicit", "5"]
        assert lidas["EXPLICIT"] == ["1", "0"]

    def test_sessao_mesma_regra(self, arquivo):
        sessao = SessaoArquivo(arquivo)
        sessao.gravar({"TITLE": "X 🅴 🅴", "ITUNESADVISORY": "0"})
        lidas = sessao.leitura().tags
        # Advisory nenhum entregue: faixa limpa, sem marcador.
        assert lidas["TITLE"] == ["X"]
        assert lidas["ITUNESADVISORY"] == ["0"]


class TestTracklist:
    def test_e_unico_e_parsing_robusto(self, tmp_path):
        album = {
            "titulo": "Álbum 🅴",
            "explicito": "false",
            "faixas": [
                {"numero": 1, "titulo": "X 🅴 🅴", "explicito": True},
                {"numero": 2, "titulo": "Y [E]", "explicito": "0"},
                {"numero": 3, "titulo": "Z 🅴"},
                {"numero": 4, "titulo": "W 🅴 (Remix)", "explicito": True},
                {"numero": 5, "titulo": "V [E] (Remix)", "explicito": False},
            ],
        }
        caminho = gerar_tracklist(str(tmp_path), album)
        texto = pathlib.Path(caminho).read_text(encoding="utf-8")
        assert "ÁLBUM : Álbum\n" in texto
        assert "X 🅴" in texto
        assert "[E]" not in texto  # saída é 🅴, nunca [E]
        assert "Y [E]" not in texto
        assert "Z 🅴" in texto
        assert "W (Remix) 🅴" in texto
        assert "V (Remix)" in texto
        assert "V [E]" not in texto

    def test_nome_do_arquivo_tracklist_nunca_e_legado(self, tmp_path):
        caminho = caminho_tracklist(str(tmp_path), "Álbum [E] (Deluxe)")
        assert caminho.endswith("Álbum (Deluxe) 🅴 - Tracklist.txt")
        assert "[E]" not in caminho


class TestAlbumTags:
    def test_album_e_albumsort_marcador_no_fim_sem_inventar(self, arquivo):
        gravar_tags(
            arquivo,
            {"TITLE": "X", "ALBUM": "Álbum [E] (Deluxe)", "ALBUMSORT": "Álbum 🅴 (Deluxe)"},
        )
        lidas = ler_tags(arquivo)
        assert lidas["ALBUM"] == ["Álbum (Deluxe) 🅴"]
        assert lidas["ALBUMSORT"] == ["Álbum (Deluxe) 🅴"]
        # Advisory explícito da faixa não inventa marcador no álbum.
        gravar_tags(arquivo, {"TITLE": "X", "ALBUM": "Álbum", "ITUNESADVISORY": "1"})
        assert ler_tags(arquivo)["ALBUM"] == ["Álbum"]

    def test_marcador_literal_no_template_de_pasta(self):
        # Marcador escrito no template não posiciona: sai do literal
        # e um 🅴 só volta no fim; limpo não mantém [E] (devin #129).
        valores = {"album_artist": "A", "album_title": "Favoritas", "explicit": True}
        nome = nome_pasta_album(valores, "{album_artist}/[E]/{album_title} {explicit}")
        assert nome.replace("\\", "/") == "A/Favoritas 🅴"
        valores["explicit"] = False
        nome = nome_pasta_album(valores, "{album_artist}/[E]/{album_title} {explicit}")
        assert nome.replace("\\", "/") == "A/Favoritas"
        # Sem estado, o marcador literal manda e move para o fim.
        del valores["explicit"]
        nome = nome_pasta_album(valores, "{album_artist}/[E]/{album_title}")
        assert nome.replace("\\", "/") == "A/Favoritas 🅴"
        assert caminho_playlist("Mix", "Playlist/[E] {playlist_title}").replace("\\", "/") == "Playlist/Mix 🅴"

    def test_tracklist_legado_reconhecido_e_teto_bytes(self, tmp_path):
        # Arquivo antigo com [E] continua sendo o Tracklist: gerar
        # não cria outro e anexar letras usa o existente.
        legado = tmp_path / "Álbum [E] (Deluxe) - Tracklist.txt"
        legado.write_text("conteúdo antigo\n", encoding="utf-8")
        (tmp_path / "01. X.flac").write_bytes(b"")
        (tmp_path / "01. X.lrc").write_text("[00:01.00] letra\n", encoding="utf-8")
        album = {"titulo": "Álbum [E] (Deluxe)", "faixas": []}
        assert gerar_tracklist(str(tmp_path), album) is None
        assert anexar_letras(str(tmp_path), "Álbum [E] (Deluxe)") is True
        assert "letra" in legado.read_text(encoding="utf-8")
        assert not (tmp_path / "Álbum (Deluxe) 🅴 - Tracklist.txt").exists()
        # Nome no teto de 255 bytes: [E] -> 🅴 não estoura o nome.
        titulo_longo = "漢" * 78 + "A [E]"
        nome = pathlib.Path(caminho_tracklist(str(tmp_path), titulo_longo)).name
        assert len(nome.encode("utf-8")) <= 255
        assert nome.endswith(" 🅴 - Tracklist.txt")

        # Literal entre campos não cola artista e título, e chave
        # escapada {{[E]}} é marcador literal (devin #129).
        valores = {"album_artist": "A", "album_title": "Favoritas", "explicit": True}
        assert nome_pasta_album(valores, "{album_artist} - [E] {album_title}") == "A - Favoritas 🅴"
        assert nome_pasta_album(valores, "{album_artist} [E] {album_title}") == "A Favoritas 🅴"
        valores["explicit"] = False
        assert nome_pasta_album(valores, "{album_artist} - [E] {album_title}") == "A - Favoritas"
        nome = caminho_playlist("Mix", "Playlist/{{[E]}}/{playlist_title}")
        assert nome.replace("\\", "/") == "Playlist/Mix 🅴"

        # Campo vazio depois do literal não deixa hífen órfão;
        # preenchido mantém o separador (devin #129).
        valores = {"album_artist": "A", "album_title": "Favoritas", "explicit": True}
        nome = nome_pasta_album(valores, "{album_artist} - {album_title} - [E] {explicit}")
        assert nome == "A - Favoritas 🅴"
        nome = caminho_playlist("Mix", "Playlist/{playlist_title} - [E] {creator}")
        assert nome.replace("\\", "/") == "Playlist/Mix 🅴"
        nome = caminho_playlist("Mix", "Playlist/{playlist_title} - [E] {creator}", creator="Eu")
        assert nome.replace("\\", "/") == "Playlist/Mix - Eu 🅴"

        nome = caminho_playlist("Mix", "Playlist/{playlist_title}{creator:^10}Arquivo [E]")
        assert nome.replace("\\", "/") == "Playlist/Mix Arquivo 🅴"

        # Marcador em campo renderizado (artista) sem estado não cai
        # no reserva nem descarta sufixo (devin #130).
        valores = {
            "track_number": 1,
            "artist": "Artista [E]",
            "track_title": "Faixa",
            "isrc": "USAAA2600001",
        }
        nome = nome_faixa(valores, "{track_number}. {artist} - {track_title} {explicit} [{isrc}]")
        assert nome == "01. Artista - Faixa [USAAA2600001] 🅴"
        # Literal/placeholder colado entre campos não cola valores.
        valores = {"album_artist": "Artista", "album_title": "Álbum"}
        assert nome_pasta_album(valores, "{album_artist}[E]{album_title}") == "Artista Álbum 🅴"
        valores = {"artist": "Artista", "track_title": "Faixa", "explicit": True}
        assert nome_faixa(valores, "{artist}{explicit}{track_title}") == "Artista Faixa 🅴"
        # Literais separados por campo não fabricam [E].
        nome = caminho_playlist("Mix", "Playlist/{playlist_title} [{creator}E]", creator="DJ")
        assert nome.replace("\\", "/") == "Playlist/Mix [DJE]"
        # Traço colado ao título fica; separador órfão sai.
        assert titulo_com_marcador_explicito("No-- 🅴", True) == "No-- 🅴"
        assert titulo_com_marcador_explicito("Faixa - 🅴", True) == "Faixa 🅴"
        assert titulo_com_marcador_explicito("🅴 - Faixa", True) == "Faixa 🅴"

        # Campo vazio formando [E] é marcador; preenchido não é;
        # limpo remove sem recolocar (devin #130).
        nome = caminho_playlist("Mix", "Playlist/{playlist_title} [{creator}E]")
        assert nome.replace("\\", "/") == "Playlist/Mix 🅴"
        valores = {"album_artist": "A", "album_title": "Álbum", "creator": "", "explicit": False}
        assert nome_pasta_album(valores, "Album/{album_title} [{creator}E]").replace("\\", "/") == (
            "Album/Álbum"
        )
        # Placeholder colado em pontuação não ganha espaço.
        valores = {"track_number": 1, "track_title": "Faixa", "explicit": True}
        assert nome_faixa(valores, "{track_number}{explicit}. {track_title}") == "01. Faixa 🅴"
        # Sequência de traços isolada é separador órfão.
        valores = {"album_artist": "A", "album_title": "Álbum", "explicit": False}
        assert nome_pasta_album(valores, "Album/{album_title} -- [E]").replace("\\", "/") == ("Album/Álbum")

        # quality_tag derivado preenche antes da inferência:
        # [{quality_tag}E] calculado não é [E]; vazio de verdade é.
        valores = {
            "album_artist": "A",
            "album_title": "Álbum",
            "quality_tag": "",
            "format": "FLAC",
            "bit_depth": 24,
        }
        nome = nome_pasta_album(valores, "Album/{album_title} [{quality_tag}E]")
        assert nome.replace("\\", "/") == "Album/Álbum [FLAC 24E]"
        del valores["format"], valores["bit_depth"]
        nome = nome_pasta_album(valores, "Album/{album_title} [{quality_tag}E]")
        assert nome.replace("\\", "/") == "Album/Álbum 🅴"
