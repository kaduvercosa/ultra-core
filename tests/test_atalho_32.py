"""Desenho aprovado Atalho 32 caracteres (ultra-core, sem publicar).

Toda tela do banner ≤ 32 caracteres Unicode (propriedade, com nomes
longos/Unicode), sem ``Fila 1/1``/``Álbum 1/1``, rotação 2,5 s com
progresso como tela-casa, nome artista—título com corte no meio,
etapa de mapa curto, sequencial com faixa atual + %, paralelo com
agregado/em voo por fase/última pronta rotulada/falhas, nome nunca
só ID (JSON do dono mesmo com código 1 > nomes.json > nome gravado
no item > ID + motivo), parcial X/Y com faixa e motivo curto indo
para ``.falhou`` (repetir baixa só o que faltou) e resultado do
Atalho só texto puro.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from ultra_core.atalho import (
    ROTACAO_S,
    TITULO_MAX,
    EstadoBanner,
    cortar_meio,
    etapa_curta,
    motivo_curto,
    nome_curto,
    prefixo_download,
    prefixo_fila,
    tela_do_ciclo,
    tela_em_voo,
    tela_espera,
    tela_faixa_atual,
    tela_falha,
    tela_nome,
    tela_progresso,
    tela_ultima_pronta,
    tela_varios_albuns,
    telas_banner,
)
from ultra_core.fila import FilaCompartilhada, Item, Resultado, detalhe_incompleto, executar
from ultra_core.orquestrador.consumo import detalhe_do_json, eh_parcial, linhas_instrucao, resumo_texto

T1 = "https://tidal.com/album/152663613/u"
Q1 = "https://play.qobuz.com/album/abc123"

NOMES_LONGOS = [
    "Tyler, The Creator — Chromakopia (Edição Deluxe Remasterizada)",
    "Antônio Carlos Jobim & Elis Regina — Águas de Março Ao Vivo em Montreux 1979",
    "🎧 Artista Com Emoji Muito Longo Mesmo — Título Também Enormemente Longo 🎶",
    " Björk Guðmundsdóttir — Homogenic (Íslensk Útgáfa Með Aukalögum) ",
    "A" * 80 + " — " + "B" * 80,
    "Artista — " + "Título " * 20,
    "nome-sem-separador-" + "x" * 100,
    "日本語のアーティスト名がとても長いです — とても長いタイトルです追加情報",
    "",
    "—",
]


def assert_tela(texto: str) -> None:
    assert len(texto) <= TITULO_MAX, f"{len(texto)} caracteres: {texto!r}"
    assert "\n" not in texto and "\x1b" not in texto


# --- propriedade: toda tela ≤ 32 --------------------------------------------


@pytest.mark.parametrize("nome", NOMES_LONGOS)
def test_propriedade_telas_com_nomes_longos_unicode(nome):
    telas = [
        nome_curto(nome),
        tela_nome(nome),
        tela_nome(nome, indice_fila=2, total_fila=5),
        tela_progresso(feitas=12, total=13, nome=nome),
        tela_progresso(feitas=12, total=13, nome=nome, indice_fila=2, total_fila=5, paralelo=True),
        tela_progresso(feitas=1, total=1, nome=nome),
        tela_faixa_atual(7, 13, nome, 62),
        tela_ultima_pronta(7, nome, faltam=1),
        tela_falha(0, nome=nome),
        cortar_meio(nome),
    ]
    for ciclo in range(4):
        telas += telas_banner(
            EstadoBanner(
                feitas=12,
                total=13,
                nome=nome,
                faixa_atual=7,
                nome_faixa=nome,
                percentual_faixa=62,
                fase="letra",
                indice_fila=2,
                total_fila=5,
            ),
            ciclo=ciclo,
        )
        telas += telas_banner(
            EstadoBanner(
                feitas=12,
                total=13,
                falhas=1,
                nome=nome,
                em_voo=5,
                fases={"baixando": 4, "letra": 1},
                ultima_pronta=(7, nome),
                nomes_ativos=[nome, "Outro Artista — Outro Álbum Bem Longo Também"],
                indice_fila=2,
                total_fila=5,
            ),
            ciclo=ciclo,
        )
    for tela in telas:
        assert_tela(tela)


def test_propriedade_numeros_grandes_e_fases():
    for feitas, total in [(0, 0), (1, 1), (999, 1000), (12345, 99999)]:
        assert_tela(tela_progresso(feitas=feitas, total=total, falhas=99, paralelo=True))
        assert_tela(tela_varios_albuns(123, feitas, total))
        assert_tela(tela_faixa_atual(feitas, total, "Nome", 100))
    assert_tela(tela_em_voo({"baixando": 40, "letra": 30, "capa": 20, "tags": 10, "esperando": 5}))
    assert_tela(tela_em_voo({"fase-inventada-muito-longa": 3}))
    assert tela_em_voo({}) == "Baixando"
    assert tela_em_voo({"baixando": 0, "letra": 0}) == "Baixando"


# --- desenho: prefixo, nome, etapa -------------------------------------------


def test_sem_fila_1_1_nem_album_1_1():
    assert prefixo_fila(1, 1) == ""
    assert prefixo_fila(2, 5) == "Fila 2/5 · "
    assert tela_progresso(feitas=12, total=13, nome="KATSEYE — WILD") == "Álbum 12/13 · KATSEYE"
    assert tela_progresso(feitas=1, total=1, nome="KATSEYE — WILD") == "KATSEYE — WILD"
    assert "1/1" not in tela_nome("KATSEYE — WILD", indice_fila=1, total_fila=1)
    assert tela_nome("KATSEYE — WILD", indice_fila=2, total_fila=5).startswith("Fila 2/5 · ")


def test_nome_corte_no_meio_preserva_titulo():
    assert nome_curto("Tyler, The Creator — Chromakopia", 27) == "Tyler, The C… — Chromakopia"
    cortado = nome_curto("Artista Extremamente Longo Mesmo — Título Curto")
    assert cortado.endswith("Título Curto") and "…" in cortado
    cortado = nome_curto("Curto — Título Extremamente Longo Que Não Cabe Aqui")
    assert cortado.startswith("Curto — ") and "…" in cortado
    assert nome_curto("KATSEYE — WILD") == "KATSEYE — WILD"
    assert nome_curto("") == ""


def test_etapa_mapa_curto_nunca_linha_crua():
    assert etapa_curta("lendo_link") == "Lendo o link"
    assert etapa_curta("apple") == "Consultando Apple · capa"
    assert etapa_curta("letra", faixa=7) == "Buscando letra · faixa 07"
    assert etapa_curta("tags", feitas=12, total=13) == "Gravando tags · 12/13"
    # Mensagem crua conhecida cai na fase; desconhecida, na genérica.
    assert etapa_curta("  ├─ Buscando letra da faixa 07 no LRCLIB...") == "Buscando letra"
    assert etapa_curta("qualquer coisa estranha do terminal xyz") == "Baixando"
    assert etapa_curta("") == "Baixando"
    for fase in ("lendo", "consultando", "capa", "convertendo", "login", "replaygain"):
        assert_tela(etapa_curta(fase, faixa=123, total=999))


def test_espera_e_falha_preemptam():
    assert tela_espera(programa="tidal", tentativa=2, tentativas=5) == "⚠ Tidal lento · tenta 2/5"
    assert tela_espera(segundos=18) == "Nova tentativa em 18 s"
    assert tela_falha(7, proxima=8) == "⚠ 07 falhou · segue p/ 08"
    estado = EstadoBanner(feitas=3, total=13, nome="A — B", aviso=tela_falha(7, proxima=8))
    assert telas_banner(estado) == ["⚠ 07 falhou · segue p/ 08"]


# --- sequencial x paralelo, rotação ------------------------------------------


def test_sequencial_faixa_atual_com_percentual():
    assert tela_faixa_atual(7, 13, "Hootie Frutti", 62) == "07/13 · Hootie Frutti · 62%"
    estado = EstadoBanner(
        feitas=6,
        total=13,
        nome="KATSEYE — WILD",
        faixa_atual=7,
        nome_faixa="Hootie Frutti",
        percentual_faixa=62,
        fase="letra",
        em_voo=1,
    )
    telas = telas_banner(estado)
    assert telas[0] == "Álbum 6/13 · KATSEYE"  # progresso é a casa
    assert telas[1] == "07/13 · Hootie Frutti · 62%"
    assert telas[2] == telas[0]  # metade do tempo no progresso
    assert telas[3] == "Buscando letra · faixa 07"


def test_paralelo_agregado_em_voo_ultima_pronta_e_falhas():
    assert tela_progresso(feitas=12, total=13, indice_fila=2, total_fila=5, paralelo=True) == (
        "Fila 2/5 · 12/13 prontas"
    )
    assert tela_em_voo({"baixando": 4, "letra": 1, "capa": 0}) == "4 baixando · 1 na letra"
    assert tela_ultima_pronta(7, "Hootie Frutti", faltam=1) == "✓ 07 Hootie Frutti · falta 1"
    assert tela_progresso(feitas=12, total=13, falhas=1, paralelo=True) == "12/13 prontas · ⚠ 1 falha"
    assert tela_varios_albuns(2, 31, 48) == "2 álbuns · 31/48 faixas"
    estado = EstadoBanner(
        feitas=12,
        total=13,
        falhas=1,
        em_voo=5,
        fases={"baixando": 4, "letra": 1},
        ultima_pronta=(7, "Hootie Frutti"),
        nomes_ativos=["KATSEYE — WILD", "Outro — Álbum"],
    )
    telas = telas_banner(estado, ciclo=0)
    assert telas[0] == "12/13 prontas · ⚠ 1 falha"
    assert telas[1] == "KATSEYE — WILD"  # nome cicla em ordem estável
    assert telas_banner(estado, ciclo=1)[1] == "4 baixando · 1 na letra"
    assert telas[3] == "✓ 07 Hootie Frutti · falta 1"
    # % de uma faixa só não aparece no paralelo.
    assert "%" not in " ".join(telas)


def test_um_em_voo_e_sequencial_mesmo_com_paralelo_configurado():
    estado = EstadoBanner(feitas=1, total=3, em_voo=1, faixa_atual=2, nome_faixa="Faixa", percentual_faixa=10)
    assert not estado.paralelo
    assert telas_banner(estado)[1].endswith("10%")


def test_rotacao_2_5s_progresso_casa():
    assert ROTACAO_S == 2.5
    telas = ["progresso", "nome", "progresso", "etapa"]
    assert tela_do_ciclo(telas, 0) == "progresso"
    assert tela_do_ciclo(telas, 2.4) == "progresso"
    assert tela_do_ciclo(telas, 2.5) == "nome"
    assert tela_do_ciclo(telas, 5.0) == "progresso"
    assert tela_do_ciclo(telas, 7.5) == "etapa"
    assert tela_do_ciclo(telas, 10.0) == "progresso"
    assert tela_do_ciclo([], 3) == ""


# --- motivo curto -------------------------------------------------------------


def test_motivo_curto_nunca_saiu_com_codigo():
    assert motivo_curto("tidal-dl-ultra saiu com código 1", codigo=1) == "falha sem detalhe do programa"
    assert motivo_curto("HTTP 429 Too Many Requests") == "limite de requisições (429)"
    assert motivo_curto("ReadTimeout: tempo esgotado") == "tempo esgotado (rede)"
    assert motivo_curto("track not available in your region") == "indisponível na região"
    assert motivo_curto("401 Unauthorized") == "login expirado"
    assert motivo_curto("rede caiu") == "falha de rede"
    assert motivo_curto("") == "motivo não informado"
    assert len(motivo_curto("x " * 100)) <= 48


# --- JSON do dono: parcial mesmo com código 1 ---------------------------------


def test_detalhe_do_json_parcial_e_legado():
    detalhe = detalhe_do_json(
        {
            "ok": False,
            "itens": [
                {
                    "programa": "tidal",
                    "tipo": "Álbum",
                    "nome": "KATSEYE — WILD",
                    "novas": 12,
                    "falhas": 1,
                    "prontas": 12,
                    "total": 13,
                    "faltaram": [{"numero": 7, "titulo": "Hootie Frutti", "motivo": "timeout"}],
                }
            ],
        }
    )
    assert eh_parcial(detalhe)
    assert detalhe["nome"] == "KATSEYE — WILD"
    assert detalhe["faltaram"] == [
        {"nome": "07 Hootie Frutti", "rotulo": "07 Hootie Frutti", "motivo": "timeout"}
    ]
    legado = detalhe_do_json({"ok": False, "novas": 2, "falhas": 1})
    assert eh_parcial(legado) and legado["prontas"] == 2 and legado["total"] == 3
    assert not eh_parcial(detalhe_do_json({"ok": True, "novas": 13, "falhas": 0}))
    assert not eh_parcial(detalhe_do_json(None))
    assert not eh_parcial(detalhe_do_json({"ok": False, "novas": 0, "falhas": 1}))


def test_detalhe_todos_os_nomes_contagens_sem_dobrar_e_sanitizado():
    detalhe = detalhe_do_json(
        {
            "ok": False,
            "novas": 20,
            "prontas": 20,
            "total": 21,
            "duracao_s": 90,
            "itens": [
                {
                    "artista": "Artista Um",
                    "titulo": "Disco Um",
                    "novas": 10,
                    "prontas": 10,
                    "total": 10,
                    "faltaram": [{"numero": 7, "titulo": "Hootie", "motivo": "timeout"}],
                },
                {
                    "artista": "Artista Dois",
                    "nome": "Artista Dois — Disco Dois",
                    "novas": 10,
                    "ja_estavam": 0,
                    "prontas": 10,
                    "total": 11,
                    "falhas": 1,
                    "faltaram": [{"numero": "07", "titulo": "Hootie", "motivo": "timeout"}],
                },
            ],
            "faltaram": [{"numero": 7, "titulo": "Hootie", "motivo": "timeout"}],
        }
    )
    # Todos os nomes sobrevivem; artista já no nome não duplica.
    assert detalhe["nomes"] == ["Artista Um — Disco Um", "Artista Dois — Disco Dois"]
    assert detalhe["nome"] == "Artista Um — Disco Um"
    assert detalhe["nome_link"] == ""  # vários itens: 1º álbum não é a playlist
    # Raiz já é a soma: não dobra; faltaram duplicado entra uma vez.
    assert detalhe["novas"] == 20 and detalhe["prontas"] == 20 and detalhe["total"] == 21
    assert detalhe["falhas"] == 1 and len(detalhe["faltaram"]) == 1
    assert detalhe["ok"] is False and detalhe["duracao_s"] == 90
    # Raiz sem contagens + itens com contagens (e vice-versa) combina.
    so_itens = detalhe_do_json({"itens": [{"nome": "A — B", "novas": 3, "total": 3}]})
    assert so_itens["novas"] == 3 and so_itens["nome_link"] == "A — B"
    so_raiz = detalhe_do_json({"nome": "A — B", "novas": 3, "itens": [{"nome": "A — B"}]})
    assert so_raiz["novas"] == 3 and so_raiz["nomes"] == ["A — B"]
    # ANSI/token/query do JSON nunca vão p/ o resumo.
    sujo = detalhe_do_json(
        {
            "nome": "\x1b[31mArtista — Disco\x1b[0m",
            "motivo": "falhou https://exemplo.com/x?token=SEGREDO123 token=SEGREDO123",
            "itens": [{"nome": "Artista — Disco", "faltaram": ["\x1b[31m07 Hootie\x1b[0m"]}],
        }
    )
    assert "\x1b" not in str(sujo) and "SEGREDO123" not in str(sujo)


def test_resumo_concluido_detalhado_e_direto(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    item = Item(nome="", caminho="", link=T1, programa="tidal")
    detalhe = detalhe_do_json(
        {
            "ok": True,
            "duracao_s": 65,
            "itens": [
                {
                    "artista": "KATSEYE",
                    "titulo": "WILD",
                    "tipo": "Álbum",
                    "novas": 1,
                    "ja_estavam": 12,
                    "prontas": 13,
                    "total": 13,
                }
            ],
        }
    )
    texto = resumo_texto(Resultado(links=1, concluidos=[item]), fila, {id(item): detalhe}, direto=True)
    assert texto.splitlines()[0] == "✓ Download: 1 link(s) baixados"
    assert "✓ [ TIDAL · ÁLBUM ] KATSEYE — WILD · 13/13 prontas · 1 nova · 12 já estavam · 1 min 05 s" in texto
    # Prefixo do banner direto: posição só com mais de 1 link, ≤ 32.
    assert prefixo_download(1, 1) == ""
    assert prefixo_download(1, 2) == "Download 1/2 · "
    assert (
        len(
            prefixo_download(12, 99)
            + nome_curto("Artista — Título bem longo", 32 - len(prefixo_download(12, 99)))
        )
        <= 32
    )


def test_resumo_parcial_nome_motivo_texto_puro(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    item = Item(nome="", caminho="", link=T1, programa="tidal", estado="falhou", erro="parcial")
    detalhe = detalhe_do_json(
        {
            "ok": False,
            "duracao_s": 182,
            "itens": [
                {
                    "tipo": "Álbum",
                    "nome": "KATSEYE — WILD",
                    "novas": 12,
                    "falhas": 1,
                    "prontas": 12,
                    "total": 13,
                    "faltaram": [{"numero": "7", "titulo": "Hootie Frutti", "motivo": "timeout de rede"}],
                }
            ],
        }
    )
    texto = resumo_texto(Resultado(links=1, falharam=[item], codigo=1), fila, {id(item): detalhe})
    linhas = texto.splitlines()
    assert linhas[0] == "⚠ Parcial · 12/13 faixas"
    assert "[ TIDAL · ÁLBUM ]" in texto
    assert "⚠ KATSEYE — WILD" in texto
    assert "12/13 prontas · 12 novas · 1 falha · 3 min 02 s" in texto
    assert "falhou: 07 Hootie Frutti" in texto
    assert "motivo: tempo esgotado (rede)" in texto
    assert "rode `udl retry`" in texto
    assert "152663613" not in texto and "código 1" not in texto
    assert "{" not in texto and "\x1b" not in texto


def test_resumo_nome_ordem_json_cache_item_id(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    # nomes.json vence o nome gravado no item; JSON vence os dois.
    fila.guardar_nome("tidal:album:152663613", "Do Cache — Álbum")
    item = Item(
        nome="",
        caminho="",
        link=T1,
        programa="tidal",
        estado="falhou",
        erro="rede caiu",
        dados={"nome": "Aprendido — Álbum"},
    )
    resultado = Resultado(links=1, falharam=[item], codigo=1)
    texto = resumo_texto(resultado, fila)
    assert "Do Cache — Álbum" in texto and "Aprendido" not in texto
    assert "(falha de rede)" in texto
    detalhe = detalhe_do_json({"itens": [{"nome": "Do JSON — Álbum", "novas": 0, "falhas": 1}]})
    texto = resumo_texto(resultado, fila, {id(item): detalhe})
    assert "Do JSON — Álbum" in texto
    # Sem JSON nem cache: nome gravado no item.
    fila2 = FilaCompartilhada(str(tmp_path / "fila2"))
    texto = resumo_texto(resultado, fila2)
    assert "Aprendido — Álbum" in texto
    # Sem nome nenhum: ID com tipo/programa e motivo ao lado.
    item2 = Item(nome="", caminho="", link=T1, programa="tidal", estado="falhou", erro="timeout")
    texto = resumo_texto(Resultado(links=1, falharam=[item2], codigo=1), fila2)
    assert "[ TIDAL · ÁLBUM ] 152663613 (tempo esgotado (rede))" in texto


# --- consumidor: parcial vai para .falhou, nome gravado, repetir --------------


def _programa_parcial(bin_dir: Path) -> None:
    corpo = (
        "import json, os, sys\n"
        "sys.exit(0) if '--version' in sys.argv else None\n"
        "sys.exit(0) if sys.argv[1:3] == ['fila', 'nome'] else None\n"
        "with open(os.environ['UDL_REGISTRO'], 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "print('resumo do link (suprimido)')\n"
        "if '--atalho-json' in sys.argv:\n"
        "    print(json.dumps({'ok': False, 'novas': 12, 'falhas': 1, 'itens': ["
        "{'programa': 'tidal', 'tipo': 'Álbum', 'nome': 'KATSEYE — WILD', "
        "'novas': 12, 'falhas': 1, 'prontas': 12, 'total': 13, "
        "'faltaram': [{'numero': 7, 'titulo': 'Hootie Frutti', 'motivo': 'timeout'}]}]}))\n"
        "sys.exit(1)\n"
    )
    if sys.platform == "win32":
        (bin_dir / "tdl.py").write_text(corpo, encoding="utf-8")
        (bin_dir / "tdl.bat").write_text(
            f'@echo off\r\n"{sys.executable}" "%~dp0tdl.py" %*\r\nexit /b %ERRORLEVEL%\r\n',
            encoding="utf-8",
            newline="",
        )
    else:
        script = bin_dir / "tdl"
        script.write_text("#!/usr/bin/env python3\n" + corpo, encoding="utf-8")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)


@pytest.fixture()
def ambiente_parcial(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _programa_parcial(bin_dir)
    registro = tmp_path / "chamadas.jsonl"
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "irmaos"))
    monkeypatch.setenv("ULTRA_DL_FILA_DIR", str(tmp_path / "fila"))
    monkeypatch.setenv("ULTRA_DL_FILA_SEM_MIGRACAO", "1")
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "casa"))
    monkeypatch.setenv("UDL_REGISTRO", str(registro))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return registro


def test_consumidor_parcial_codigo1_texto_puro_e_falhou(ambiente_parcial, capsys):
    fila = FilaCompartilhada()
    fila.adicionar(T1)
    # --atalho sozinho: JSON é canal interno capturado, resultado é texto.
    assert executar("baixar", ["--atalho"], fila) == 1
    saida = capsys.readouterr()
    assert saida.out.splitlines()[0] == "⚠ Parcial · 12/13 faixas"
    assert "KATSEYE — WILD" in saida.out
    assert "falhou: 07 Hootie Frutti" in saida.out
    assert "motivo: tempo esgotado (rede)" in saida.out
    assert "152663613" not in saida.out and "código 1" not in saida.out
    assert "{" not in saida.out and "\x1b" not in saida.out
    assert "resumo do link" not in saida.out
    # O dono foi chamado com o JSON interno mesmo sem --atalho-json.
    feita = json.loads(ambiente_parcial.read_text(encoding="utf-8").splitlines()[0])
    assert "--atalho" in feita and "--atalho-json" in feita
    # Parcial fica .falhou com nome aprendido gravado: repetir traz de volta.
    falhos = fila.falhos()
    assert len(falhos) == 1
    assert falhos[0].nome_aprendido == "KATSEYE — WILD"
    assert "parcial: 12/13" in falhos[0].erro
    assert fila.nome_cache(T1) == "KATSEYE — WILD"
    assert executar("listar", (), fila) == 0
    assert "KATSEYE — WILD" in capsys.readouterr().out
    assert fila.repetir() == 1
    assert [item.estado for item in fila.todos()] == ["pendente"]


def test_andamento_titulo_32_sem_fila_1_1(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.gravar_andamento(
        "Fila 1/1 · Artista Extremamente Longo — Título Também Muito Longo",
        "Artista — Título",
        programa="tidal",
        posicao="1/1",
    )
    ao_vivo = fila.ler_andamento()
    assert ao_vivo is not None
    assert len(ao_vivo["titulo"]) <= 32
    assert not ao_vivo["titulo"].startswith("Fila 1/1")
    fila.gravar_andamento("Fila 2/5 · 12/13 prontas", "", programa="tidal", posicao="2/5")
    ao_vivo = fila.ler_andamento()
    assert ao_vivo is not None and ao_vivo["titulo"] == "Fila 2/5 · 12/13 prontas"


def test_falhar_grava_nome_aprendido_sem_apagar(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(Q1)
    item = fila.reivindicar()
    assert item is not None
    fila.falhar(item, "parcial: 1/2", codigo=1, nome="Artista — Álbum")
    falho = fila.falhos()[0]
    assert falho.nome_aprendido == "Artista — Álbum"
    assert fila.nome_do_item(falho) == "Artista — Álbum"
    # Nome vazio nunca apaga o gravado.
    fila.repetir()
    item = fila.reivindicar()
    assert item is not None
    fila.falhar(item, "rede caiu", codigo=1, nome="")
    assert fila.falhos()[0].nome_aprendido == "Artista — Álbum"


# --- regressões do review (devin PR #52) --------------------------------------


def test_link_direto_parcial_mantem_bloco_no_resumo(ambiente_parcial, capsys):
    # udl dl --atalho LINK @fila: o link direto (inicial) que falha
    # ganha objeto novo ao registrar; o bloco parcial não pode sumir.
    from ultra_core.orquestrador.cli import main

    assert main(["dl", "--atalho", T1, "@fila"]) == 1
    saida = capsys.readouterr()
    assert saida.out.splitlines()[0] == "⚠ Parcial · 12/13 faixas"
    assert "falhou: 07 Hootie Frutti" in saida.out
    assert "[ LINKS QUE FALHARAM ]" not in saida.out
    falhos = FilaCompartilhada().falhos()
    assert len(falhos) == 1 and falhos[0].nome_aprendido == "KATSEYE — WILD"
    # Motivo da faixa persiste no item (listar não perde o diagnóstico).
    assert "tempo esgotado (rede)" in falhos[0].erro
    assert "motivo não informado" not in falhos[0].erro


def test_nome_aprendido_id_isrc_sem_prefixo(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    item = Item(
        nome="",
        caminho="",
        link="BRXXX2600001",
        programa="tidal",
        estado="concluido",
        dados={"nome": "Artista — Faixa"},
    )
    texto = resumo_texto(Resultado(links=1, concluidos=[item]), fila)
    assert "Artista — Faixa" in texto and "BRXXX2600001" not in texto
    fila.guardar_nome("tidal:id:brxxx2600001", "Artista — Faixa")
    assert fila.nome_cache("BRXXX2600001", "tidal") == "Artista — Faixa"
    assert fila.nome_do_item(item) == "Artista — Faixa"


def test_parcial_antigo_nao_vaza_para_nova_tentativa_sem_json(ambiente_parcial, capsys, monkeypatch):
    fila = FilaCompartilhada()
    fila.adicionar(T1)
    assert executar("baixar", ["--atalho"], fila) == 1
    assert "Parcial · 12/13" in capsys.readouterr().out
    assert fila.repetir() == 1
    # Nova tentativa sem JSON (dono indisponível): a falha atual
    # manda, não o parcial antigo gravado no item.
    monkeypatch.setenv("ULTRA_DL_TIDAL_CMD", "/nao/existe/tdl")
    assert executar("baixar", ["--atalho"], fila) == 1
    saida = capsys.readouterr()
    assert "Parcial" not in saida.out
    assert "12/13" not in saida.out
    assert "[ LINKS QUE FALHARAM ]" in saida.out
    assert "KATSEYE — WILD" in saida.out  # nome aprendido preservado


# --- regressões do review (devin PR #65) --------------------------------------


def test_detalhe_incompleto_so_com_contagens_conhecidas():
    # Saída 0 com {"novas":12,"prontas":12,"total":13}: sem ok:false,
    # sem falhas, sem faltaram -- ainda assim é parcial registrável.
    detalhe = detalhe_do_json({"novas": 12, "prontas": 12, "total": 13})
    assert detalhe_incompleto(detalhe) and eh_parcial(detalhe)
    assert detalhe["ok"] is False and detalhe["falhas"] == 1
    # Novas+ja_estavam informadas também provam as prontas.
    assert detalhe_incompleto(detalhe_do_json({"novas": 12, "ja_estavam": 0, "total": 13}))
    # Só novas (ja_estavam desconhecido) não prova falta.
    so_novas = detalhe_do_json({"novas": 12, "total": 13})
    assert not detalhe_incompleto(so_novas) and not eh_parcial(so_novas)
    # Prontas 0 explícito com total conhecido: incompleto, não parcial.
    zero = detalhe_do_json({"prontas": 0, "total": 13})
    assert detalhe_incompleto(zero) and not eh_parcial(zero)
    # Completo e desconhecido não são incompletos.
    assert not detalhe_incompleto(detalhe_do_json({"prontas": 13, "total": 13, "ok": True}))
    assert not detalhe_incompleto(detalhe_do_json({"total": 13}))
    assert not detalhe_incompleto(detalhe_do_json(None))


def test_playlist_concluida_item_sem_contagem_nao_vira_falha(tmp_path):
    # Devin PR #65 rodada 2 (2): playlist concluída, um item sem
    # contagem valia zero na soma de prontas e a soma parcial abaixo
    # do total marcava falha/incompleto mesmo com sucesso do dono.
    detalhe = detalhe_do_json(
        {
            "ok": True,
            "tipo": "Playlist",
            "nome": "Dona Playlist — Mix",
            "total": 20,
            "itens": [
                {"artista": "Artista Um", "titulo": "Disco Um", "prontas": 10, "total": 10},
                {"artista": "Artista Dois", "titulo": "Disco Dois"},
            ],
        },
        tipo_link="playlist",
    )
    assert detalhe["ok"] is True
    assert detalhe["falhas"] == 0 and not detalhe_incompleto(detalhe) and not eh_parcial(detalhe)
    assert detalhe["contagem_completa"] is False
    # Novas+ja_estavam de parte dos itens também é soma parcial.
    parcial = detalhe_do_json(
        {
            "ok": True,
            "total": 20,
            "itens": [
                {"novas": 5, "ja_estavam": 5, "total": 10},
                {"total": 10},
            ],
        }
    )
    assert not detalhe_incompleto(parcial) and parcial["falhas"] == 0
    # Item com prontas + item com novas/ja_estavam: prontas somam os
    # dois jeitos de informar e a contagem é completa.
    misto = detalhe_do_json(
        {
            "ok": True,
            "total": 20,
            "itens": [
                {"prontas": 10, "total": 10},
                {"novas": 5, "ja_estavam": 5, "total": 10},
            ],
        }
    )
    assert misto["prontas"] == 20 and misto["contagem_completa"] is True
    assert not detalhe_incompleto(misto)
    # Todos os itens informando e soma abaixo do total: continua
    # provando falta (contagem completa), mesmo com ok do dono.
    falta = detalhe_do_json(
        {
            "ok": True,
            "total": 20,
            "itens": [
                {"prontas": 10, "total": 10},
                {"prontas": 9, "total": 10},
            ],
        }
    )
    assert detalhe_incompleto(falta) and falta["ok"] is False and falta["falhas"] == 1
    # Raiz informando prontas também é contagem completa, mesmo com
    # item sem contagem dentro.
    raiz = detalhe_do_json(
        {"ok": True, "prontas": 19, "total": 20, "itens": [{"prontas": 10}, {"nome": "Sem conta"}]}
    )
    assert detalhe_incompleto(raiz) and raiz["falhas"] == 1
    # Resumo da concluída não mostra a soma parcial como fração.
    item = Item(
        nome="",
        caminho="",
        link="https://tidal.com/playlist/uuid-222",
        programa="tidal",
    )
    texto = resumo_texto(
        Resultado(links=1, concluidos=[item]),
        FilaCompartilhada(str(tmp_path / "fila")),
        {id(item): detalhe},
    )
    assert "✓ Fila: 1 link(s) baixados" in texto
    assert "20 faixas" in texto and "10/20" not in texto


def test_playlist_falta_provada_num_album_entra_no_retry(tmp_path):
    # Devin PR #65 rodada 3 (1): playlist código 0, total 20, um
    # álbum 9/10 e outro só com total 10 -- a falta certa do
    # primeiro era ignorada porque a soma parcial (9) não prova
    # nada contra os 20 da raiz. Falta comprovada dentro do item
    # é incompleto registrável, sem fração falsa no resumo.
    detalhe = detalhe_do_json(
        {
            "ok": True,
            "tipo": "Playlist",
            "nome": "Dona Playlist — Mix",
            "total": 20,
            "itens": [
                {"artista": "Artista Um", "titulo": "Disco Um", "prontas": 9, "total": 10},
                {"artista": "Artista Dois", "titulo": "Disco Dois", "total": 10},
            ],
        },
        tipo_link="playlist",
    )
    assert detalhe_incompleto(detalhe) and eh_parcial(detalhe)
    assert detalhe["ok"] is False and detalhe["falhas"] == 1
    assert detalhe["prontas"] == 9 and detalhe["total"] == 20
    assert detalhe["contagem_completa"] is False
    # Novas+ja_estavam exatas do álbum também provam a falta dele.
    por_novas = detalhe_do_json(
        {
            "ok": True,
            "total": 20,
            "itens": [
                {"novas": 4, "ja_estavam": 5, "total": 10},
                {"total": 10},
            ],
        }
    )
    assert detalhe_incompleto(por_novas) and por_novas["falhas"] == 1
    # Só novas do álbum (ja_estavam desconhecido) NÃO prova falta:
    # o resto pode já estar no disco -- sem falso positivo.
    so_novas = detalhe_do_json(
        {
            "ok": True,
            "total": 20,
            "itens": [
                {"novas": 9, "total": 10},
                {"total": 10},
            ],
        }
    )
    assert not detalhe_incompleto(so_novas) and so_novas["falhas"] == 0
    # Resumo do baixar: parcial com limite inferior, sem 9/20 e
    # sem cair em falha total.
    item = Item(
        nome="",
        caminho="",
        link="https://tidal.com/playlist/uuid-333",
        programa="tidal",
        estado="falhou",
    )
    texto = resumo_texto(
        Resultado(links=1, falharam=[item], codigo=1),
        FilaCompartilhada(str(tmp_path / "fila")),
        {id(item): detalhe},
    )
    assert texto.splitlines()[0] == "⚠ Parcial · pelo menos 9 faixas prontas"
    assert "pelo menos 9 prontas" in texto and "9/20" not in texto
    assert "[ LINKS QUE FALHARAM ]" not in texto
    assert "rode `udl retry`" in texto


def test_parcial_so_novas_sem_prontas_nao_vira_falha_total(tmp_path):
    # Devin PR #65 rodada 3 (2): falha + item novas 12/total 13
    # sem prontas/ja_estavam zerava as prontas, eh_parcial falso e
    # o resumo punha em falhas totais ao lado de 12 novas. Novas
    # informadas são limite inferior de prontas mesmo com itens;
    # contagem_completa segue falsa (ja_estavam desconhecido).
    detalhe = detalhe_do_json(
        {
            "ok": False,
            "falhas": 1,
            "itens": [
                {
                    "artista": "KATSEYE",
                    "titulo": "WILD",
                    "tipo": "Álbum",
                    "novas": 12,
                    "total": 13,
                }
            ],
        }
    )
    assert detalhe["prontas"] == 12 and detalhe["total"] == 13
    assert detalhe["contagem_completa"] is False
    assert detalhe_incompleto(detalhe) and eh_parcial(detalhe)
    # Só ja_estavam informadas também é limite inferior.
    so_ja = detalhe_do_json({"ok": False, "falhas": 1, "itens": [{"ja_estavam": 12, "total": 13}]})
    assert so_ja["prontas"] == 12 and eh_parcial(so_ja)
    # Devin PR #65 rodada 4: prontas + falhas numéricas sem total
    # nem faltaram -- total não iguala as prontas; 12 prontas e 1
    # falha são parcial (total pelo menos 13), não falha total.
    sem_total = detalhe_do_json({"ok": False, "itens": [{"prontas": 12, "falhas": 1}]})
    assert sem_total["prontas"] == 12 and sem_total["total"] == 13
    # Total estimado é mínimo, não exato: sem fração falsa 12/13.
    assert sem_total["contagem_completa"] is False
    assert detalhe_incompleto(sem_total) and eh_parcial(sem_total)
    # Falha total sem prontas continua falha total, e sucesso sem
    # falha continua sucesso (sem total inventado além das prontas).
    total_falha = detalhe_do_json({"ok": False, "itens": [{"prontas": 0, "falhas": 1}]})
    assert not eh_parcial(total_falha)
    sucesso_sem_total = detalhe_do_json({"ok": True, "itens": [{"prontas": 12}]})
    assert sucesso_sem_total["total"] == 12 and not detalhe_incompleto(sucesso_sem_total)
    # Limite inferior sozinho, sem falha conhecida, não prova
    # falta: sucesso só com novas continua sucesso.
    sucesso = detalhe_do_json({"ok": True, "itens": [{"novas": 12, "total": 13}]})
    assert sucesso["prontas"] == 12 and not detalhe_incompleto(sucesso)
    assert not eh_parcial(sucesso)
    item = Item(
        nome="",
        caminho="",
        link="https://tidal.com/album/152663613/u",
        programa="tidal",
        estado="falhou",
    )
    texto = resumo_texto(
        Resultado(links=1, falharam=[item], codigo=1),
        FilaCompartilhada(str(tmp_path / "fila")),
        {id(item): detalhe},
    )
    assert texto.splitlines()[0] == "⚠ Parcial · pelo menos 12 faixas prontas"
    assert "pelo menos 12 prontas · 12 novas · 1 falha" in texto
    assert "12/13" not in texto
    assert "[ LINKS QUE FALHARAM ]" not in texto


def test_nome_link_playlist_artista_um_item_sem_raiz_nao_sobrescreve():
    dados = {
        "tipo": "Playlist",
        "prontas": 10,
        "total": 10,
        "itens": [{"nome": "Artista — Álbum", "tipo": "Álbum", "prontas": 10, "total": 10}],
    }
    # Um item só, sem nome na raiz: o álbum não é o nome da playlist.
    assert detalhe_do_json(dados, tipo_link="playlist")["nome_link"] == ""
    assert detalhe_do_json(dados)["nome_link"] == ""  # tipo da raiz confirma
    artista = dict(dados, tipo="Artista")
    assert detalhe_do_json(artista, tipo_link="artist")["nome_link"] == ""
    # Álbum/faixa de item único representa o link.
    album = detalhe_do_json(dados, tipo_link="album")
    assert album["nome_link"] == ""  # tipo da raiz Playlist ainda manda
    sem_tipo = {"itens": [{"nome": "Artista — Álbum", "prontas": 10, "total": 10}]}
    assert detalhe_do_json(sem_tipo, tipo_link="album")["nome_link"] == "Artista — Álbum"
    assert detalhe_do_json(sem_tipo, tipo_link="playlist")["nome_link"] == ""
    # Nome próprio da playlist na raiz é o nome do link.
    com_raiz = detalhe_do_json(dict(dados, nome="Dona — Mix"), tipo_link="playlist")
    assert com_raiz["nome_link"] == "Dona — Mix" and com_raiz["nome_link_origem"] == "raiz"


def test_resumo_playlist_preserva_nome_conhecido_e_login_antes_do_retry(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.guardar_nome("tidal:playlist:uuid-1", "Dona — Mix")
    item = Item(
        nome="x.falhou",
        caminho=str(tmp_path / "fila" / "x.falhou"),
        link="https://tidal.com/playlist/uuid-1",
        programa="tidal",
        estado="falhou",
        erro="login expirado no Tidal: rode `udl login --em tidal` e depois `udl retry`",
    )
    detalhe = detalhe_do_json(
        {
            "ok": False,
            "login_expirado": True,
            "motivo": "login expirado",
            "prontas": 0,
            "total": 10,
            "itens": [{"nome": "Artista — Álbum", "tipo": "Álbum", "prontas": 0, "total": 10}],
        },
        tipo_link="playlist",
    )
    texto = resumo_texto(Resultado(links=1, falharam=[item], codigo=1), fila, {id(item): detalhe})
    assert "[ TIDAL · PLAYLIST ] Dona — Mix" in texto  # conhecido, não o álbum
    assert "    Artista — Álbum" in texto  # álbum vira linha seguinte
    # Comando de login guardado no erro não some atrás do motivo curto
    # do JSON, não duplica e vem antes da recomendação de retry.
    assert texto.count("udl login --em tidal") == 1
    assert texto.index("udl login") < texto.index("Para baixar só o que faltou")


def test_linhas_instrucao_das_duas_fontes_sem_duplicar_login_antes():
    linhas = linhas_instrucao(
        "login expirado\nrode `udl retry` depois",
        "login expirado no Tidal: rode `udl login --em tidal` e depois `udl retry`\nrode `udl retry` depois",
    )
    assert linhas[0].startswith("login expirado no Tidal")
    assert linhas.count("rode `udl retry` depois") == 1


def test_atual_nunca_maior_que_total_nas_primitivas():
    # 08/01: faixa do álbum contra total da fila/link único.
    assert prefixo_fila(8, 1) == ""
    assert prefixo_fila(8, 5) == ""
    assert prefixo_download(8, 1) == ""
    assert tela_faixa_atual(8, 1, "Blue Moon") == "08 · Blue Moon"
    assert tela_faixa_atual(8, 12, "Blue Moon") == "08/12 · Blue Moon"
    assert tela_progresso(feitas=8, total=1, nome="Artista — Álbum") == "Álbum 8 · Artista"
    assert tela_progresso(feitas=8, total=1, paralelo=True) == "8 prontas"
    assert tela_progresso(feitas=8, total=1, falhas=1, paralelo=True) == "8 prontas · ⚠ 1 falha"
    assert tela_varios_albuns(2, 31, 1) == "2 álbuns · 31 faixas"
    assert tela_espera(programa="deezer", tentativa=8, tentativas=1) == "⚠ Deezer lento · esperando"
    # Banner sequencial com total da fila misturado: letra visível
    # como faixa 08, sem 08/01 em tela nenhuma.
    estado = EstadoBanner(
        feitas=7,
        total=1,
        nome="Artista — Álbum",
        faixa_atual=8,
        nome_faixa="Blue Moon",
        fase="letra",
        em_voo=1,
    )
    telas = telas_banner(estado)
    assert all("08/01" not in tela and "8/1" not in tela for tela in telas)
    assert "08 · Blue Moon" in telas
    assert "Buscando letra · faixa 08" in telas


def test_detalhe_incompleto_explicito_e_estado_parcial_do_pipeline():
    # Todas presentes, mas por completar: incompleto explícito do
    # dono não pode ser apagado pela normalização (prontas == total
    # virava sucesso e o retry perdia o item).
    detalhe = detalhe_do_json(
        {"total": 2, "prontas": 2, "ja_estavam": 2, "incompleto": True, "motivo": "tags por completar"}
    )
    assert detalhe_incompleto(detalhe) and eh_parcial(detalhe)
    assert detalhe["ok"] is False and detalhe["incompleto"] is True

    # Estados do pipeline por faixa: ja_existia/pronta contam e
    # parcial é lista própria (presente por completar), não falha
    # nem faixa faltando -- total não infla.
    detalhe = detalhe_do_json(
        {
            "total": 3,
            "itens": [
                {"nome": "Artista — Um", "estado": "ja_existia"},
                {"nome": "Artista — Dois", "estado": "parcial", "motivo": "letra não gravada"},
                {"nome": "Artista — Três", "estado": "pronta"},
            ],
        }
    )
    assert detalhe["novas"] == 1 and detalhe["ja_estavam"] == 1
    assert detalhe["prontas"] == 3 and detalhe["total"] == 3
    assert detalhe["falhas"] == 0 and detalhe["faltaram"] == []
    assert detalhe["parciais"] == [
        {"nome": "Artista — Dois", "rotulo": "Artista — Dois", "motivo": "letra não gravada"}
    ]
    assert detalhe_incompleto(detalhe) and eh_parcial(detalhe)


def test_parcial_com_agregado_nao_infla_total_devin_133(tmp_path):
    # Devin #133: agregado + estados das MESMAS faixas não somam.
    # novas já incluindo a parcial, ou prontas só das finalizadas:
    # nos dois formatos são 2 presentes, 1 por completar, 0 ausente.
    itens = [
        {"nome": "Artista — Um", "estado": "pronta"},
        {"nome": "Artista — Dois", "estado": "parcial", "motivo": "letra não gravada"},
    ]
    for agregado in ({"novas": 2}, {"prontas": 1}):
        detalhe = detalhe_do_json({"total": 2, "itens": itens, **agregado})
        assert detalhe["prontas"] == 2 and detalhe["total"] == 2
        assert detalhe["falhas"] == 0 and detalhe["faltaram"] == []
        assert len(detalhe["parciais"]) == 1 and eh_parcial(detalhe)
    # Com uma terceira ausente de verdade, ela continua falta.
    detalhe = detalhe_do_json({"total": 3, "prontas": 1, "itens": itens})
    assert detalhe["prontas"] == 2 and detalhe["total"] == 3 and detalhe["falhas"] == 1

    # Resumo do Atalho: bloco parcial com a incompleta nomeada,
    # sem cair em LINKS QUE FALHARAM.
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    item = Item(
        nome="",
        caminho="",
        link="https://tidal.com/album/152663613/u",
        programa="tidal",
        estado="falhou",
    )
    detalhe = detalhe_do_json({"total": 2, "prontas": 1, "itens": itens})
    texto = resumo_texto(Resultado(links=1, falharam=[item], codigo=1), fila, {id(item): detalhe})
    assert texto.splitlines()[0] == "⚠ Parcial · 2/2 faixas"
    assert "    incompleta: Artista — Dois" in texto
    assert "letra não gravada" in texto
    assert "[ LINKS QUE FALHARAM ]" not in texto


def test_completo_agregado_novas_e_estado_so_existentes_nao_vai_p_retry_devin_133():
    # Devin #133 (2ª rodada): agregado conta as novas e a lista por
    # estado detalha só a existente -- categorias distintas somam
    # como piso de presença; álbum completo não vira falta/retry.
    detalhe = detalhe_do_json(
        {
            "ok": True,
            "total": 3,
            "novas": 2,
            "itens": [{"nome": "Artista — Um", "estado": "ja_existia"}],
        }
    )
    assert detalhe["prontas"] == 3 and detalhe["total"] == 3
    assert detalhe["falhas"] == 0 and detalhe["ok"] is True
    assert not detalhe["incompleto"] and not eh_parcial(detalhe)
    # Falta de verdade continua falta: total 4, mesmas contagens.
    detalhe = detalhe_do_json(
        {
            "ok": True,
            "total": 4,
            "novas": 2,
            "itens": [{"nome": "Artista — Um", "estado": "ja_existia"}],
        }
    )
    assert detalhe["prontas"] == 3 and detalhe["total"] == 4 and detalhe["falhas"] == 1


def test_resumo_motivo_repetido_agrega_uma_vez(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    item = Item(
        nome="",
        caminho="",
        link="https://tidal.com/album/152663613/u",
        programa="tidal",
        estado="falhou",
    )
    detalhe = detalhe_do_json(
        {
            "total": 3,
            "itens": [
                {"nome": "Artista — Um", "estado": "parcial", "motivo": "letra não gravada"},
                {"nome": "Artista — Dois", "estado": "parcial", "motivo": "letra não gravada"},
                {"nome": "Artista — Três", "estado": "falha", "motivo": "rede caiu"},
            ],
        }
    )
    texto = resumo_texto(Resultado(links=1, falharam=[item], codigo=1), fila, {id(item): detalhe})
    assert texto.count("motivo: letra não gravada") == 1
    assert texto.count("motivo: falha de rede") == 1
    assert texto.index("incompleta: Artista — Um") < texto.index("incompleta: Artista — Dois")
