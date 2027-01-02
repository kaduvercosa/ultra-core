"""Modo retry: baixar de novo só o que faltou/falhou na fila.

Desenho aprovado pelo Eduardo (2026-12-23): ``udl retry`` terminal,
``udl retry --atalho`` Long Command texto puro, ``udl retry 2`` só o
2º falho, ``udl retry --simular`` lista sem baixar. Só ``.falhou``
(parcial e falha total) na ordem original, um por vez, delegando ao
programa dono com o perfil do item; pendentes intocados; prontas
puladas pela verificação já-existe do dono; completou sai da fila;
faltou de novo continua falho com falta/motivo real em pt-BR e
tentativas incrementadas (JSON parcial lido mesmo com código 1,
nunca só ID nem "saiu com código 1"); uma passada por comando.

Programas irmãos são scripts falsos (argv/ambiente gravados, JSON
interno como os de verdade): nenhum teste toca rede nem baixa nada.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from ultra_core.fila import (
    FilaCompartilhada,
    consumir_falhos,
    consumir_falhos_sincrono,
    detalhe_do_resultado,
    encurtar_nome,
    executar,
    motivo_do_detalhe,
    titulo_falta,
    titulo_retry,
)
from ultra_core.orquestrador import programas
from ultra_core.orquestrador.cli import main
from ultra_core.orquestrador.config import gravar, ler_config
from ultra_core.orquestrador.home import COMANDOS, home_texto
from ultra_core.orquestrador.retry import SEM_FALHA, resumo_retry_texto, retry_fila

T_COMPLETA = "https://tidal.com/album/111/u"  # parcial que completa: 1 nova, 12 já estavam
T_PARCIAL = "https://tidal.com/album/222/u"  # parcial de novo: faltam 2
T_LOGIN = "https://tidal.com/album/333/u"  # login expirado
T_SEM_JSON = "https://tidal.com/album/444/u"  # falha sem JSON, motivo no stderr
Q_OK = "https://www.qobuz.com/br-pt/album/x/555"
T_ZERO_FALHA = "https://tidal.com/album/666/u"  # sai 0, JSON diz que faltou
T_CONTAGENS = "https://tidal.com/album/888/u"  # sai 0, só contagens 12/13
T_PLAYLIST_FALTA = "https://tidal.com/playlist/777/u"  # sai 0, álbum 9/10 + outro só total
Q_PENDENTE = "https://www.qobuz.com/br-pt/album/x/999"
MARCADOR = "marcador-interno-do-filho"


def _programa_falso(bin_dir: Path, nome: str, corpo: str) -> Path:
    if sys.platform == "win32":
        (bin_dir / f"{nome}.py").write_text(corpo, encoding="utf-8")
        lancador = bin_dir / f"{nome}.bat"
        lancador.write_text(
            f'@echo off\r\n"{sys.executable}" "%~dp0{nome}.py" %*\r\nexit /b %ERRORLEVEL%\r\n',
            encoding="utf-8",
            newline="",
        )
        return lancador
    script = bin_dir / nome
    script.write_text("#!/usr/bin/env python3\n" + corpo, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


_CORPO_DONO = """
import json, os, sys
if '--version' in sys.argv:
    print('falso 1.0')
    sys.exit(0)
registro = os.environ['UDL_REGISTRO']
andamento = {}
try:
    with open(os.path.join(os.environ['ULTRA_DL_FILA_DIR'], 'andamento.json'), encoding='utf-8') as f:
        andamento = json.load(f)
except Exception:
    pass
with open(registro, 'a', encoding='utf-8') as f:
    f.write(json.dumps({
        'argv': sys.argv[1:],
        'sessao': os.environ.get('ULTRA_DL_FILA_SESSAO', ''),
        'posicao': os.environ.get('ULTRA_DL_FILA_POSICAO', ''),
        'executados': os.environ.get('ULTRA_DL_FILA_EXECUTADOS', ''),
        'modo': os.environ.get('ULTRA_DL_FILA_MODO', ''),
        'andamento': andamento,
    }) + '\\n')
args = ' '.join(sys.argv[1:])
def sair(codigo, dados=None, erro=''):
    if erro:
        print(erro, file=sys.stderr)
    if dados is not None and '--atalho-json' in sys.argv:
        dados = dict(dados)
        dados['marcador'] = 'MARCADOR_INTERNO'
        print(json.dumps(dados, ensure_ascii=False))
    sys.exit(codigo)
if '111' in args:
    # Falho novo surgindo durante a rodada não entra nesta passada.
    if os.environ.get('UDL_CRIAR_FALHO'):
        pasta = os.environ['ULTRA_DL_FILA_DIR']
        nome = '99999999999999999999-novo.falhou'
        with open(os.path.join(pasta, nome), 'w', encoding='utf-8') as f:
            f.write(json.dumps({'link': 'https://tidal.com/album/777/u', 'programa': 'tidal'}))
    sair(0, {'ok': True, 'novas': 1, 'ja_estavam': 12, 'prontas': 13, 'total': 13,
             'itens': [{'nome': 'KATSEYE — WILD', 'novas': 1, 'ja_estavam': 12,
                        'prontas': 13, 'total': 13}]})
if '222' in args:
    sair(1, {'ok': False, 'novas': 0, 'ja_estavam': 10, 'prontas': 10, 'total': 12,
             'itens': [{'nome': 'Artista — Parcial', 'novas': 0, 'ja_estavam': 10,
                        'prontas': 10, 'total': 12,
                        'faltaram': [
                            {'numero': 7, 'titulo': 'Hootie Frutti',
                             'motivo': 'tempo esgotado (rede)'},
                            {'numero': 9, 'titulo': 'Outra Faixa',
                             'motivo': 'tempo esgotado (rede)'}]}]})
if '333' in args:
    sair(1, {'ok': False, 'login_expirado': True, 'motivo': 'login expirado',
             'itens': [{'nome': 'Artista — Login', 'motivo': 'login expirado'}]})
if '444' in args:
    sair(1, None, erro='[!] rede caiu no meio do download')
if '666' in args:
    sair(0, {'ok': False, 'novas': 12, 'falhas': 1, 'prontas': 12, 'total': 13,
             'itens': [{'nome': 'Artista — Zero', 'novas': 12, 'falhas': 1,
                        'prontas': 12, 'total': 13,
                        'faltaram': [{'numero': 7, 'titulo': 'Hootie Frutti',
                                      'motivo': 'timeout'}]}]})
if '888' in args:
    sair(0, {'novas': 12, 'prontas': 12, 'total': 13,
             'itens': [{'nome': 'Artista — Contagens', 'novas': 12,
                        'prontas': 12, 'total': 13}]})
if '777' in args:
    # Playlist código 0/total 20: álbum 9/10 + outro só total 10.
    sair(0, {'ok': True, 'tipo': 'Playlist', 'nome': 'Dona Playlist — Mix',
             'total': 20,
             'itens': [{'nome': 'Artista Um — Disco Um', 'prontas': 9, 'total': 10},
                       {'nome': 'Artista Dois — Disco Dois', 'total': 10}]})
if '555' in args:
    sair(0, {'ok': True, 'novas': 2, 'ja_estavam': 0, 'prontas': 2, 'total': 2,
             'itens': [{'nome': 'Artista Qobuz — Disco', 'novas': 2, 'prontas': 2, 'total': 2}]})
sair(0, {'ok': True, 'novas': 1, 'prontas': 1, 'total': 1})
""".replace("MARCADOR_INTERNO", MARCADOR)


@pytest.fixture()
def ambiente(tmp_path, monkeypatch):
    """Config isolada + qdl/tdl falsos no contrato real de delegação."""
    config_dir = tmp_path / "config"
    fila_dir = tmp_path / "fila"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    registro = tmp_path / "chamadas.jsonl"
    for nome in ("qdl", "tdl"):
        _programa_falso(bin_dir, nome, _CORPO_DONO)
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("ULTRA_DL_FILA_DIR", str(fila_dir))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    monkeypatch.setenv("DEEZER_DL_ULTRA_CONFIG_DIR", str(tmp_path / "config-deezer"))
    monkeypatch.setenv("ULTRA_DL_FILA_SEM_MIGRACAO", "1")
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "casa"))
    monkeypatch.setenv("UDL_REGISTRO", str(registro))
    monkeypatch.delenv("UDL_CRIAR_FALHO", raising=False)
    monkeypatch.delenv("ULTRA_DL_QOBUZ_CMD", raising=False)
    monkeypatch.delenv("ULTRA_DL_TIDAL_CMD", raising=False)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    return registro


def chamadas(registro: Path) -> list[dict]:
    if not registro.exists():
        return []
    return [json.loads(linha) for linha in registro.read_text(encoding="utf-8").splitlines()]


def falho(fila: FilaCompartilhada, link: str, *, perfil: str = "", tentativas: int = 1) -> None:
    """Coloca o link direto em .falhou, como um parcial anterior."""
    fila.adicionar(link, perfil=perfil)
    item = next(item for item in fila.pendentes() if item.link == link)
    fila._mover(item, "andamento")
    item.tentativas = tentativas - 1
    fila.falhar(item, "parcial anterior", codigo=1)


def assert_texto_puro(saida: str) -> None:
    assert "\x1b" not in saida
    assert "Traceback" not in saida
    assert MARCADOR not in saida
    for linha in saida.splitlines():
        texto = linha.strip()
        assert not (texto.startswith("{") and texto.endswith("}")), f"JSON cru: {linha!r}"


# --- títulos do banner (≤ 32) ---------------------------------------------------


def test_titulo_retry_exemplos_do_desenho():
    assert titulo_retry(1, 3, "KATSEYE — WILD") == "Retry 1/3 · KATSEYE — WILD"
    assert len(titulo_retry(1, 3, "KATSEYE — WILD")) <= 32
    assert titulo_falta(1) == "Retry · falta 1 faixa"
    assert titulo_falta(4) == "Retry · faltam 4 faixas"
    assert titulo_retry(2, 2) == "Retry 2/2"


def test_titulo_retry_nome_longo_nao_corta_so_no_fim():
    titulo = titulo_retry(1, 3, "Tyler, The Creator — Chromakopia Deluxe Edition")
    assert len(titulo) <= 32
    assert "Tyler" in titulo and "Chromakopia" in titulo
    nome = encurtar_nome("Artista Extremamente Longo Mesmo — Título Também Muito Longo", 24)
    assert len(nome) <= 24
    assert nome.startswith("Artista") and "Título" in nome
    assert encurtar_nome("Curto — Nome", 32) == "Curto — Nome"
    assert encurtar_nome("Sem separador mas bem longo mesmo assim", 10) == "Sem separ…"
    assert encurtar_nome("x", 0) == ""


# --- detalhe do JSON do dono ----------------------------------------------------


def test_detalhe_parcial_com_itens():
    detalhe = detalhe_do_resultado(
        {
            "ok": False,
            "itens": [
                {
                    "artista": "KATSEYE",
                    "titulo": "WILD",
                    "novas": 0,
                    "ja_estavam": 12,
                    "prontas": 12,
                    "total": 13,
                    "faltaram": [{"numero": 7, "titulo": "Hootie Frutti", "motivo": "rede"}],
                }
            ],
        }
    )
    assert detalhe["nome"] == "KATSEYE — WILD"
    assert detalhe["prontas"] == 12 and detalhe["total"] == 13
    assert detalhe["faltaram"] == [
        {"nome": "07 Hootie Frutti", "rotulo": "07 Hootie Frutti", "motivo": "rede"}
    ]
    motivo = motivo_do_detalhe(detalhe, "tidal-dl-ultra")
    assert "parcial: 12/13 faixas prontas" in motivo
    assert "falta 1 faixa (07 Hootie Frutti): rede" in motivo
    assert "código" not in motivo


def test_detalhe_sinonimos_e_vazio_nao_inventa():
    assert detalhe_do_resultado(None)["total"] == 0
    assert detalhe_do_resultado({})["nome"] == ""
    detalhe = detalhe_do_resultado({"nome": "A — B", "baixadas": 3, "puladas": 2, "faixas": 5})
    assert detalhe["novas"] == 3 and detalhe["ja_estavam"] == 2
    assert detalhe["prontas"] == 5 and detalhe["total"] == 5
    detalhe = detalhe_do_resultado({"motivo": "sessão expirada, entre de novo"})
    assert detalhe["login_expirado"] is True
    assert "udl retry" in motivo_do_detalhe(detalhe)
    assert motivo_do_detalhe(detalhe_do_resultado(None), "tidal-dl-ultra") == (
        "tidal-dl-ultra não baixou e não informou o motivo"
    )
    detalhe = detalhe_do_resultado({"faltaram": ["07 Hootie Frutti", "  "]})
    assert detalhe["faltaram"] == [{"nome": "07 Hootie Frutti", "rotulo": "07 Hootie Frutti", "motivo": ""}]


def test_guardar_detalhe_vazio_nunca_apaga(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    falho(fila, T_COMPLETA)
    item = fila.falhos()[0]
    fila.guardar_detalhe(item, detalhe_do_resultado({"nome": "KATSEYE — WILD", "total": 13}))
    assert fila.nome_do_item(fila.falhos()[0]) == "KATSEYE — WILD"
    assert fila.nomes()  # cache compartilhado também aprendeu
    fila.guardar_detalhe(fila.falhos()[0], detalhe_do_resultado(None))
    assert fila.nome_do_item(fila.falhos()[0]) == "KATSEYE — WILD"


# --- consumidor de falhos (contrato dos irmãos) ---------------------------------


def test_consumidor_falhos_ordem_pendente_intocado_e_tentativas(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    falho(fila, T_PARCIAL)
    fila.adicionar(Q_PENDENTE)
    falho(fila, T_COMPLETA)
    vistos = []

    def baixar(item, posicao, total):
        vistos.append((item.link, posicao, total))
        return 0 if "111" in item.link else 1

    resultado = consumir_falhos_sincrono(baixar, fila, motivo_falha=lambda item, codigo: "motivo real")
    assert [link for link, _, _ in vistos] == [T_PARCIAL, T_COMPLETA]
    assert [(posicao, total) for _, posicao, total in vistos] == [(1, 2), (2, 2)]
    assert len(resultado.concluidos) == 1 and len(resultado.falharam) == 1
    restantes = fila.todos()
    assert [(item.link, item.estado) for item in restantes] == [
        (T_PARCIAL, "falhou"),
        (Q_PENDENTE, "pendente"),
    ]
    assert restantes[0].tentativas == 2
    assert restantes[0].erro == "motivo real"


def test_consumidor_falhos_somente_e_ctrl_c(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    falho(fila, T_PARCIAL)
    falho(fila, T_COMPLETA)
    resultado = consumir_falhos_sincrono(lambda item, i, n: 0, fila, somente=2)
    assert resultado.links == 1
    assert [item.link for item in fila.falhos()] == [T_PARCIAL]

    def interrompe(item, posicao, total):
        raise KeyboardInterrupt

    resultado = consumir_falhos_sincrono(interrompe, fila)
    assert resultado.cancelado and resultado.codigo == 130
    falhos = fila.falhos()
    assert [item.link for item in falhos] == [T_PARCIAL]
    assert falhos[0].tentativas == 1  # Ctrl+C não soma tentativa
    assert falhos[0].erro == "parcial anterior"  # motivo preservado


def test_consumidor_falhos_excecao_e_cancelamento_codigo(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    falho(fila, T_PARCIAL)
    falho(fila, T_COMPLETA)

    def explode(item, posicao, total):
        raise RuntimeError("quebrou")

    resultado = consumir_falhos_sincrono(explode, fila)
    assert len(resultado.falharam) == 2
    assert all("quebrou" in item.erro for item in fila.falhos())

    resultado = consumir_falhos_sincrono(
        lambda item, i, n: 130, fila, eh_cancelamento=lambda codigo: codigo == 130
    )
    assert resultado.cancelado and resultado.links == 1
    assert len(fila.falhos()) == 2  # atual devolvido a falho, outro intocado


def test_consumidor_falhos_async_parcial_e_cancelamento(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    falho(fila, T_PARCIAL)
    problemas = {"n": 0}

    async def baixar(item, posicao, total):
        problemas["n"] += 1  # parcial: faixa falhou dentro do link
        item.erro = "parcial: 10/12 faixas prontas"
        return 0

    resultado = asyncio.run(consumir_falhos(baixar, fila, problemas=lambda: problemas["n"], batimento=60))
    assert len(resultado.falharam) == 1
    assert fila.falhos()[0].tentativas == 2

    async def cancela(item, posicao, total):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(consumir_falhos(cancela, fila, batimento=60))
    assert fila.falhos()[0].tentativas == 2  # devolvido sem somar


def test_reivindicar_falho_so_falho(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(Q_PENDENTE)
    assert fila.reivindicar_falho(fila.pendentes()[0]) is None
    falho(fila, T_COMPLETA)
    item = fila.falhos()[0]
    reivindicado = fila.reivindicar_falho(item)
    assert reivindicado is not None and reivindicado.estado == "andamento"
    assert fila.reivindicar_falho(item) is None  # já foi pego


# --- retry_fila: delegação ao dono ----------------------------------------------


def test_retry_sem_falha_texto_exato_codigo_0(ambiente, capsys):
    fila = FilaCompartilhada()
    fila.adicionar(Q_PENDENTE)  # pendente não é falha
    assert retry_fila(ler_config(), fila=fila) == 0
    assert capsys.readouterr().out.strip() == SEM_FALHA
    assert chamadas(ambiente) == []
    assert main(["retry", "--atalho"]) == 0
    assert capsys.readouterr().out.strip() == SEM_FALHA
    assert executar("retry", ["--atalho"], FilaCompartilhada()) == 0
    assert capsys.readouterr().out.strip() == SEM_FALHA


def test_retry_completa_parcial_e_sai_da_fila(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA, perfil="casa")
    fila.adicionar(Q_PENDENTE)
    assert main(["retry", "--atalho"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    linhas = saida.out.splitlines()
    assert linhas[0] == "✓ Retry · 13/13 faixas"
    assert "[ TIDAL · ÁLBUM ] ✓ KATSEYE — WILD · 1 nova · 12 já estavam" in saida.out
    assert fila.falhos() == []
    assert [item.link for item in fila.pendentes()] == [Q_PENDENTE]  # pendente intocado
    feita = chamadas(ambiente)
    assert len(feita) == 1
    assert feita[0]["modo"] == "retry" and feita[0]["posicao"] == "1/1"
    assert feita[0]["sessao"] == "1"
    assert "--perfil" in feita[0]["argv"] and "casa" in feita[0]["argv"]  # perfil do item
    assert "--atalho" in feita[0]["argv"] and "--atalho-json" in feita[0]["argv"]
    andamento = feita[0]["andamento"]
    assert andamento["modo"] == "retry"
    assert andamento["titulo"] == "Retry 1/1 · 111" or len(andamento["titulo"]) <= 32


def test_retry_mix_tidal_delega_e_resumo_mostra_mix_com_nome(ambiente, capsys):
    # Paridade playlist no retry: mix falho delega ao tidal com a URL
    # fiel, simulação lista MIX com nome e o resumo do Atalho mostra
    # o nome conhecido do mix (álbum de dentro vira linha seguinte).
    fila = FilaCompartilhada()
    mix = "https://tidal.com/browse/mix/111-uuid"
    fila.guardar_nome("tidal:mix:111-uuid", "Meu Mix Diário")
    falho(fila, mix)
    assert main(["retry", "--simular"]) == 0
    saida = capsys.readouterr().out
    assert "Meu Mix Diário" in saida and "browse/mix/111-uuid" in saida
    assert chamadas(ambiente) == []  # simular não delega
    assert main(["retry", "--atalho"]) == 0
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert "[ TIDAL · MIX ] ✓ Meu Mix Diário" in saida.out
    assert "    KATSEYE — WILD" in saida.out
    assert fila.todos() == []
    feita = chamadas(ambiente)
    assert len(feita) == 1 and feita[0]["modo"] == "retry"
    assert mix in feita[0]["argv"]


def test_retry_parcial_de_novo_atualiza_falta_e_motivo(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_PARCIAL)
    assert main(["retry", "--atalho"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert saida.out.splitlines()[0] == "⚠ Retry parcial · 10/12 faixas"
    assert "[ TIDAL · ÁLBUM ] ⚠ Artista — Parcial · 10/12 faixas · faltam 2 faixas" in saida.out
    assert "falhou: 07 Hootie Frutti — tempo esgotado (rede)" in saida.out
    assert "rode `udl retry` de novo depois" in saida.out
    assert "código 1" not in saida.out and "222" not in saida.out  # nome, não ID
    falhos = fila.falhos()
    assert len(falhos) == 1
    assert falhos[0].tentativas == 2
    assert "parcial: 10/12 faixas prontas" in falhos[0].erro
    assert "Hootie Frutti" in falhos[0].erro
    assert fila.nome_do_item(falhos[0]) == "Artista — Parcial"


def test_retry_zero_com_falha_no_json_continua_falho(ambiente, capsys):
    # Dono saiu 0 mas o JSON diz que faltou: vale o conteúdo, o item
    # continua .falhou p/ retry em vez de sair da fila como completo.
    fila = FilaCompartilhada()
    falho(fila, T_ZERO_FALHA)
    assert main(["retry", "--atalho"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert "Artista — Zero" in saida.out
    assert "12/13" in saida.out
    assert len(fila.falhos()) == 1


def test_retry_so_o_segundo_falho(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_PARCIAL)
    falho(fila, T_COMPLETA)
    assert main(["retry", "2", "--atalho"]) == 0
    saida = capsys.readouterr().out
    assert "✓ Retry · 13/13 faixas" in saida
    feita = chamadas(ambiente)
    assert len(feita) == 1 and feita[0]["posicao"] == "2/2"
    assert [item.link for item in fila.falhos()] == [T_PARCIAL]


def test_retry_numero_fora_da_lista_erro_de_uso(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    assert main(["retry", "2"]) == 2
    assert "retry 2 não existe" in capsys.readouterr().err
    assert main(["retry", "0"]) == 2
    capsys.readouterr()
    assert main(["retry", "abc"]) == 2
    assert "uso: udl retry" in capsys.readouterr().err
    assert main(["retry", "--em", "tidal"]) == 2
    assert "fila compartilhada" in capsys.readouterr().err
    assert chamadas(ambiente) == []
    assert len(fila.falhos()) == 1


def test_retry_simular_lista_sem_baixar(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_PARCIAL)
    item = fila.falhos()[0]
    fila.guardar_detalhe(
        item,
        detalhe_do_resultado(
            {
                "nome": "Artista — Parcial",
                "prontas": 10,
                "total": 12,
                "faltaram": [{"numero": 7, "titulo": "Hootie"}, {"numero": 9, "titulo": "Outra"}],
            }
        ),
    )
    falho(fila, T_COMPLETA)
    assert main(["retry", "--simular"]) == 0
    saida = capsys.readouterr().out
    assert "Retry 1/2 · Artista — Parcial · faltam 2 faixas" in saida
    assert "Retry 2/2" in saida
    assert chamadas(ambiente) == []  # nada baixou
    assert len(fila.falhos()) == 2
    assert main(["retry", "1", "--simular"]) == 0
    assert "Retry 2/2" not in capsys.readouterr().out


def test_retry_login_expirado_fica_falho_e_outros_seguem(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_LOGIN)
    falho(fila, Q_OK)
    assert main(["retry", "--atalho"]) == 1
    saida = capsys.readouterr().out
    assert "login expirado" in saida
    assert "udl login --em tidal" in saida
    assert "[ QOBUZ · ÁLBUM ] ✓ Artista Qobuz — Disco · 2 novas" in saida
    falhos = fila.falhos()
    assert [item.link for item in falhos] == [T_LOGIN]
    assert "login expirado" in falhos[0].erro and "udl retry" in falhos[0].erro


def test_retry_falha_sem_json_motivo_do_stderr(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_SEM_JSON)
    assert main(["retry", "--atalho"]) == 1
    saida = capsys.readouterr()
    assert "rede caiu no meio do download" in saida.out
    assert saida.err == ""
    assert "código 1" not in saida.out
    assert fila.falhos()[0].erro == "rede caiu no meio do download"


def test_retry_programa_ausente_fica_falho_e_outros_seguem(ambiente, capsys, monkeypatch):
    monkeypatch.setenv("ULTRA_DL_TIDAL_CMD", "/nao/existe/tdl")
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    falho(fila, Q_OK)
    assert main(["retry", "--atalho"]) == 1
    saida = capsys.readouterr()
    assert "pip install" in saida.out
    assert saida.err == ""
    assert "[ QOBUZ · ÁLBUM ] ✓" in saida.out
    assert [item.link for item in fila.falhos()] == [T_COMPLETA]
    assert "não encontrado" in fila.falhos()[0].erro  # instrução gravada, sem truncar
    assert "udl retry" in fila.falhos()[0].erro


def test_retry_outro_consumidor_ativo_avisa_sem_mexer(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    rodando = FilaCompartilhada()
    rodando.adquirir_ativo()
    try:
        assert main(["retry", "--atalho"]) == 0
        saida = capsys.readouterr().out
        assert "Outro download da fila já está rodando" in saida
        assert chamadas(ambiente) == []
        assert len(fila.falhos()) == 1
    finally:
        rodando.limpar_ativo()


def test_retry_ctrl_c_devolve_atual_a_falho(ambiente, capsys, monkeypatch):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    falho(fila, Q_OK)
    monkeypatch.setattr(programas, "cancelado_por_sinal", lambda: True)
    monkeypatch.setattr(programas, "executar_capturado", lambda *a, **k: (130, "", ""))
    assert retry_fila(ler_config(), fila=fila, atalho=True) == 130
    saida = capsys.readouterr().out
    assert "Retry interrompido" in saida
    falhos = fila.falhos()
    assert [item.link for item in falhos] == [T_COMPLETA, Q_OK]  # demais sem perder
    assert falhos[0].tentativas == 1  # interrompido não soma


def test_retry_uma_passada_sem_loop(ambiente, capsys, monkeypatch):
    monkeypatch.setenv("UDL_CRIAR_FALHO", "1")
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    assert main(["retry", "--atalho"]) == 0
    capsys.readouterr()
    assert len(chamadas(ambiente)) == 1  # falho novo fica para o próximo retry
    assert [item.link for item in fila.falhos()] == ["https://tidal.com/album/777/u"]


def test_retry_terminal_mostra_banner_e_resumo(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    item = fila.falhos()[0]
    fila.guardar_detalhe(
        item,
        detalhe_do_resultado(
            {
                "nome": "KATSEYE — WILD",
                "prontas": 12,
                "total": 13,
                "faltaram": [{"numero": 7, "titulo": "Hootie"}],
            }
        ),
    )
    assert main(["retry"]) == 0
    saida = capsys.readouterr().out
    assert "Retry · KATSEYE — WILD" in saida
    assert "Retry · falta 1 faixa" in saida
    assert "✓ Retry · 13/13 faixas" in saida
    feita = chamadas(ambiente)[0]
    assert "--atalho" not in feita["argv"]  # terminal não é modo Atalho
    assert "--atalho-json" in feita["argv"]  # JSON interno p/ o resumo
    assert feita["andamento"]["titulo"] == "Retry · KATSEYE — WILD"
    assert feita["andamento"]["nome"] == "Retry · falta 1 faixa"


def test_retry_atalho_json_so_para_o_pai(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    assert main(["retry", "--atalho", "--atalho-json"]) == 0
    linhas = [linha for linha in capsys.readouterr().out.splitlines() if linha.strip()]
    assert linhas[0] == "✓ Retry · 13/13 faixas"
    agregado = json.loads(linhas[-1])
    assert agregado["ok"] is True and agregado["novas"] == 1
    assert sum(1 for linha in linhas if linha.strip().startswith("{")) == 1


def test_retry_portas_fila_e_leve(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    assert main(["fila", "retry", "--atalho"]) == 0
    assert "✓ Retry · 13/13 faixas" in capsys.readouterr().out
    falho(fila, T_COMPLETA)
    assert executar("retry", ["--atalho"], FilaCompartilhada()) == 0
    assert "✓ Retry · 13/13 faixas" in capsys.readouterr().out
    assert executar("retry", ["xyz"], FilaCompartilhada()) == 2
    assert "Uso:" in capsys.readouterr().err


def test_retry_ajuda_abre_home_sem_baixar(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    assert main(["retry", "--help"]) == 0
    saida = " ".join(capsys.readouterr().out.replace("│", " ").split())
    assert "retry" in saida
    assert "baixa só o que faltou/falhou" in saida
    assert chamadas(ambiente) == []
    assert len(fila.falhos()) == 1


def test_home_tem_linha_retry(ambiente):
    entrada = next(comando for comando in COMANDOS if comando.nome == "retry")
    assert entrada.descricao == "baixa só o que faltou/falhou"
    texto = " ".join(home_texto(ler_config(), largura=80).replace("│", " ").split())
    assert "retry" in texto
    assert "baixa só o que faltou/falhou" in texto


def test_resumo_retry_sem_detalhe_e_cancelado(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    falho(fila, T_COMPLETA)
    item = fila.falhos()[0]
    from ultra_core.fila import Resultado

    texto = resumo_retry_texto(Resultado(links=1, falharam=[item], codigo=1), fila)
    assert texto.splitlines()[0] == "⚠ Retry · 0 de 1 link(s) completos"
    assert "parcial anterior" in texto
    texto = resumo_retry_texto(Resultado(links=1, falharam=[item], codigo=130, cancelado=True), fila)
    assert "Retry interrompido" in texto


# --- baixar parcial indica retry (não repetir) ----------------------------------


def test_baixar_parcial_resumo_indica_retry_e_grava_nome(ambiente, capsys):
    fila = FilaCompartilhada()
    fila.adicionar(T_PARCIAL)
    # Long Command: JSON interno capturado e lido mesmo com código 1,
    # resultado só texto puro com parcial nomeado.
    assert executar("baixar", ["--atalho"], fila) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert saida.out.splitlines()[0] == "⚠ Parcial · 10/12 faixas"
    assert "[ TIDAL · ÁLBUM ]" in saida.out
    assert "⚠ Artista — Parcial" in saida.out  # nome, não ID
    assert "Para baixar só o que faltou/falhou, rode `udl retry`." in saida.out
    assert "repetir" not in saida.out
    falhos = fila.falhos()
    assert len(falhos) == 1
    assert fila.nome_do_item(falhos[0]) == "Artista — Parcial"
    assert "Hootie Frutti" in falhos[0].erro
    # E o retry seguinte enxerga a falta conhecida no simular.
    assert main(["retry", "--simular"]) == 0
    assert "faltam 2 faixas" in capsys.readouterr().out


def test_baixar_atalho_falha_indica_retry_nao_repetir(ambiente, capsys):
    fila = FilaCompartilhada()
    fila.adicionar(T_SEM_JSON)
    assert executar("baixar", ["--atalho"], fila) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert "Para baixar só o que faltou/falhou, rode `udl retry`." in saida.out
    assert "repetir" not in saida.out
    assert "código 1" not in saida.out


def test_motivo_ausente_curto_com_instrucao(ambiente, monkeypatch):
    config = ler_config()
    motivo = programas.motivo_ausente("tidal", config)
    assert "não instalado" in motivo and "udl retry" in motivo
    assert len(motivo) <= 300
    monkeypatch.setenv("ULTRA_DL_TIDAL_CMD", "/nao/existe/tdl")
    motivo = programas.motivo_ausente("tidal", config)
    assert "não encontrado" in motivo and "executavel_tidal" in motivo


def test_repetir_continua_existindo_sem_baixar(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    assert main(["fila", "repetir"]) == 0
    assert "1 link(s) voltaram para a fila." in capsys.readouterr().out
    assert chamadas(ambiente) == []
    assert [item.estado for item in fila.todos()] == ["pendente"]


# --- portas de entrada reais (subprocesso) --------------------------------------


def test_entrada_python_m_ultra_core_e_fila_leve(ambiente, tmp_path):
    env = dict(os.environ)
    for comando in (
        [sys.executable, "-m", "ultra_core", "retry", "--atalho"],
        [sys.executable, "-m", "ultra_core.fila", "retry", "--atalho"],
        [sys.executable, "-m", "ultra_core.fila", "retry", "--simular"],
    ):
        feito = subprocess.run(
            comando, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, check=False
        )
        assert feito.returncode == 0, feito.stderr
        assert feito.stdout.strip() == SEM_FALHA
    feito = subprocess.run(
        [sys.executable, "-m", "ultra_core.fila", "retry", "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    assert feito.returncode == 0
    assert "baixa só o que faltou/falhou" in feito.stdout


def test_capturado_pede_utf8_ao_filho(monkeypatch):
    """Windows: pipe cp1252 corrompia o nome (—) do JSON interno."""
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    codigo, saida, _erro = programas.executar_capturado(
        [sys.executable, "-c", "print('KATSEYE — WILD · ÁLBUM')"]
    )
    assert codigo == 0
    assert saida.strip() == "KATSEYE — WILD · ÁLBUM"


def test_retry_flag_help_na_config_nao_conclui_sem_baixar(ambiente, capsys):
    """flags_tidal --help: dono sairia 0 sem baixar; item fica falho."""
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    config = ler_config()
    config.valores["flags_tidal"] = "--help"
    assert retry_fila(config, fila=fila) == 2
    saida = capsys.readouterr()
    assert "--help" in saida.out + saida.err
    falhos = fila.falhos()
    assert len(falhos) == 1  # não sumiu sem baixar
    assert "flags_tidal" in falhos[0].erro
    assert falhos[0].tentativas == 2
    assert chamadas(ambiente) == []  # dono nem foi chamado


def test_retry_orfao_de_retry_morto_e_retomado(ambiente, capsys):
    """Sistema matou o retry: órfão .andamento volta a falho e retoma."""
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    reivindicado = fila.reivindicar_falho(fila.falhos()[0])
    assert reivindicado is not None
    assert fila.falhos() == [] and len(fila.em_andamento()) == 1
    # Próximo retry (sem marca ativa): recupera e baixa o órfão.
    assert retry_fila(ler_config(), fila=fila) == 0
    saida = capsys.readouterr()
    assert "✓ Retry · 13/13 faixas" in saida.out
    assert fila.falhos() == [] and fila.em_andamento() == []


def test_retry_orfao_de_baixar_volta_pendente_e_sem_falha(ambiente, capsys):
    """Órfão de download normal não vira falho: retry diz sem falha."""
    fila = FilaCompartilhada()
    fila.adicionar(T_COMPLETA)
    assert fila.reivindicar() is not None
    assert retry_fila(ler_config(), fila=fila) == 0
    assert capsys.readouterr().out.strip() == "Nenhuma falha para repetir."
    assert len(fila.pendentes()) == 1 and fila.falhos() == []


def test_retry_simular_lista_orfao_de_retry_sem_mover(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    fila.guardar_nome("tidal:album:111", "KATSEYE — WILD")
    assert fila.reivindicar_falho(fila.falhos()[0]) is not None
    assert retry_fila(ler_config(), fila=fila, simular=True) == 0
    assert "Retry · KATSEYE — WILD" in capsys.readouterr().out
    assert len(fila.em_andamento()) == 1  # simular não move nada


def test_guardar_detalhe_item_sem_caminho_nao_deixa_temporario(tmp_path, monkeypatch):
    from ultra_core.fila import Item

    fila = FilaCompartilhada(str(tmp_path / "fila"))
    trabalho = tmp_path / "trabalho"
    trabalho.mkdir()
    monkeypatch.chdir(trabalho)
    item = Item(nome="", caminho="", link=T_COMPLETA, programa="tidal", estado="andamento")
    fila.guardar_detalhe(item, {"nome": "KATSEYE — WILD", "total": 13, "prontas": 12})
    assert item.dados["nome"] == "KATSEYE — WILD"  # memória/cache guardam
    assert list(tmp_path.rglob(".tmp-*")) == []  # nada gravado sem caminho


def test_motivo_ausente_termux_inclui_pip(monkeypatch):
    from ultra_core.orquestrador import programas

    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: "termux")
    motivo = programas.motivo_ausente("tidal", ler_config())
    assert "pkg install python" in motivo
    assert "pip install -U tidal-dl-ultra" in motivo
    assert "udl retry" in motivo


def test_retry_simular_com_consumidor_ativo_nao_conta_em_curso(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    falho(fila, T_PARCIAL)
    assert fila.reivindicar_falho(fila.falhos()[0]) is not None
    fila.marcar_ativo()  # retry em curso baixando o primeiro
    assert retry_fila(ler_config(), fila=fila, somente=1, simular=True) == 0
    saida = capsys.readouterr().out
    assert "222" in saida  # 1º falho restante é o parcial, não o em curso
    assert "111" not in saida


def test_retry_atalho_barra_aviso_e_log_so_resumo(ambiente, capsys, monkeypatch):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    original = programas.executar_capturado

    def barulhento(*args, **kwargs):
        codigo, saida, _erro = original(*args, **kwargs)
        return codigo, saida, "aviso intermediário\n100%|████| 30.0M/30.0M [00:01<00:00, 30MB/s]"

    monkeypatch.setattr(programas, "executar_capturado", barulhento)
    assert main(["retry", "--atalho"]) == 0
    saida = capsys.readouterr()
    assert saida.out.splitlines()[0] == "✓ Retry · 13/13 faixas"
    assert "aviso intermediário" not in saida.out and "%|" not in saida.out
    assert saida.err == ""


def test_retry_atalho_fatal_sem_resumo_texto_final(ambiente, capsys, monkeypatch):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)

    def explode(*_args, **_kwargs):
        raise RuntimeError("quebrou no meio")

    monkeypatch.setattr(programas, "executar_capturado", explode)
    assert retry_fila(ler_config(), fila=fila, atalho=True) == 1
    saida = capsys.readouterr()
    assert saida.out.startswith("⚠ Retry · 0 de 1 link(s) completos")
    assert "Traceback" not in saida.out
    assert saida.err == ""


def test_retry_incompleto_so_com_contagens_continua_falho(ambiente, capsys):
    # Devin PR #65: saída 0 com {"novas":12,"prontas":12,"total":13}
    # não completa nem remove -- continua .falhou p/ o próximo retry.
    fila = FilaCompartilhada()
    falho(fila, T_CONTAGENS)
    assert main(["retry", "--atalho"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert "12/13" in saida.out and "falta 1 faixa" in saida.out
    assert "Artista — Contagens" in saida.out
    falhos = fila.falhos()
    assert len(falhos) == 1 and "parcial: 12/13" in falhos[0].erro


def test_retry_playlist_falta_provada_num_album_continua_falho(ambiente, capsys):
    # Devin PR #65 rodada 3 (1) no retry: playlist código 0/total
    # 20, álbum 9/10 + outro só com total 10 não completa nem sai
    # da fila; resumo diz pelo menos 9 prontas/falta pelo menos 1,
    # sem fração falsa 9/20 nem "faltam 11".
    fila = FilaCompartilhada()
    falho(fila, T_PLAYLIST_FALTA)
    assert main(["retry", "--atalho"]) == 1
    saida = capsys.readouterr()
    assert_texto_puro(saida.out)
    assert "Dona Playlist — Mix" in saida.out
    assert "pelo menos 9 prontas" in saida.out
    assert "falta pelo menos 1 faixa" in saida.out
    assert "9/20" not in saida.out and "faltam 11" not in saida.out
    falhos = fila.falhos()
    assert len(falhos) == 1
    assert "pelo menos 9" in falhos[0].erro and "falta pelo menos 1 faixa" in falhos[0].erro
    parcial = falhos[0].dados.get("parcial") or {}
    assert parcial.get("falhas") == 1 and parcial.get("contagem_completa") is False
    # Banner/simulação seguinte já sabe que falta pelo menos 1.
    assert main(["retry", "--simular"]) == 0
    assert "falta 1 faixa" in capsys.readouterr().out


def test_retry_sem_perfil_usa_config_do_perfil_gravado(ambiente, capsys):
    # Direto --perfil casa falhou; udl retry sem --perfil delega com
    # executável/flags de casa (não os do padrão), na simulação e no
    # baixar, repassando --perfil casa ao dono.
    bin_tdl = ambiente.parent / "bin" / ("tdl.bat" if sys.platform == "win32" else "tdl")
    gravar("executavel_tidal", "/nao/existe-padrao/tdl")
    gravar("flags_tidal", "--do-padrao")
    gravar("executavel_tidal", str(bin_tdl), perfil="casa")
    gravar("flags_tidal", "--da-casa", perfil="casa")
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA, perfil="casa")
    assert main(["retry", "--simular"]) == 0
    simulacao = capsys.readouterr().out
    assert "--da-casa" in simulacao and "--do-padrao" not in simulacao
    assert "não instalado" not in simulacao
    assert main(["retry", "--atalho"]) == 0
    capsys.readouterr()
    feita = chamadas(ambiente)
    assert len(feita) == 1
    assert "--da-casa" in feita[0]["argv"] and "--do-padrao" not in feita[0]["argv"]
    assert feita[0]["argv"][feita[0]["argv"].index("--perfil") + 1] == "casa"
    assert fila.falhos() == []


def test_retry_validacao_e_diagnostico_pela_config_do_perfil(ambiente, capsys):
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA, perfil="casa")
    # Flag bloqueada só na config de casa: valida por ela mesmo sem
    # --perfil na rodada, sem chamar o dono.
    gravar("flags_tidal", "--help", perfil="casa")
    assert retry_fila(ler_config(), fila=fila, atalho=True) == 2
    saida = capsys.readouterr()
    assert "--help" in saida.out and "flags_tidal" in fila.falhos()[0].erro
    assert chamadas(ambiente) == []
    # Diagnóstico de ausente nomeia o executável de casa, não o padrão.
    gravar("flags_tidal", "", perfil="casa")
    gravar("executavel_tidal", "/nao/existe-padrao/tdl")
    gravar("executavel_tidal", "/nao/existe-casa/tdl", perfil="casa")
    assert main(["retry", "--atalho"]) == 1
    saida = capsys.readouterr()
    assert "existe-casa" in saida.out and "existe-padrao" not in saida.out
    assert "existe-casa" in fila.falhos()[0].erro


def test_resumo_retry_login_do_erro_gravado_sem_duplicar(tmp_path):
    from ultra_core.fila import Resultado

    fila = FilaCompartilhada(str(tmp_path / "fila"))
    falho(fila, T_LOGIN)
    item = fila.falhos()[0]
    item.erro = "login expirado no Tidal: rode `udl login --em tidal` e depois `udl retry`"
    detalhe = {"nome": "Artista — Login", "motivo": "login expirado", "login_expirado": True}
    texto = resumo_retry_texto(Resultado(links=1, falharam=[item], codigo=1), fila, {id(item): detalhe})
    assert texto.count("udl login --em tidal") == 1
    assert texto.index("udl login") < texto.index("rode `udl retry` de novo")


def test_retry_login_expirado_item_com_perfil_comando_do_perfil(ambiente, capsys):
    # Devin PR #65 rodada 2 (3): item falho do perfil casa, retry
    # sem --perfil delega pelo executável de casa; o login
    # recomendado/guardado tem que ser o de casa, não o padrão.
    gravar("accent_color", "1;2;3", perfil="casa")
    fila = FilaCompartilhada()
    falho(fila, T_LOGIN, perfil="casa")
    assert main(["retry", "--atalho"]) == 1
    saida = capsys.readouterr().out
    assert saida.count("udl --perfil casa login --em tidal") == 1
    assert "rode `udl login" not in saida
    falhos = fila.falhos()
    assert len(falhos) == 1 and falhos[0].perfil == "casa"
    assert "udl --perfil casa login --em tidal" in falhos[0].erro


def test_erro_persistido_perfil_com_espacos_windows_sem_duplicar(tmp_path, monkeypatch):
    # Devin PR #65 rodada 3 (3): perfil "Casa Principal" no
    # Windows -- o erro salvo duplicava o comando, a primeira
    # cópia sem aspas (inválida) e o retry imprimia as duas.
    # Salva diagnóstico curto sem comando embutido + instrução em
    # linha separada com aspas; resumo do retry mostra uma só.
    from ultra_core.fila import Resultado
    from ultra_core.plataforma import citar_argumento

    monkeypatch.setattr(sys, "platform", "win32")
    comando = f"udl --perfil {citar_argumento('Casa Principal', windows=True)} login --em tidal"
    assert comando == 'udl --perfil "Casa Principal" login --em tidal'
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(T_LOGIN, perfil="Casa Principal")
    item = fila.pendentes()[0]
    fila.falhar(item, f"login expirado no Tidal: rode `{comando}` e depois `udl retry`", codigo=1)
    # Erro persistido relido do disco: diagnóstico + instrução.
    relido = fila.falhos()[0]
    assert relido.perfil == "Casa Principal"
    assert relido.erro.splitlines() == [
        "login expirado no Tidal",
        f"rode `{comando}` e depois `udl retry`",
    ]
    assert relido.erro.count("login --em tidal") == 1
    assert "--perfil Casa Principal login" not in relido.erro
    detalhe = {"nome": "Artista — Login", "motivo": "login expirado", "login_expirado": True}
    texto = resumo_retry_texto(Resultado(links=1, falharam=[relido], codigo=1), fila, {id(relido): detalhe})
    assert texto.count(comando) == 1
    assert "--perfil Casa Principal login" not in texto
    assert "login expirado no Tidal" in texto
    # Erro legado já gravado com as duas cópias (cabeça sem aspas +
    # instrução com aspas) também imprime só a colável no retry.
    relido.erro = (
        "login expirado no Tidal: rode `udl --perfil Casa Principal login --em tidal` "
        f"e depois `udl retry`\nrode `{comando}` e depois `udl retry`"
    )
    legado = resumo_retry_texto(Resultado(links=1, falharam=[relido], codigo=1), fila, {id(relido): detalhe})
    assert legado.count(comando) == 1
    assert "--perfil Casa Principal login" not in legado


def test_retry_um_com_dois_falhos_envia_executados_um_de_um(ambiente, capsys):
    # `retry 1` com 2 falhas: POSICAO 1/2 é o título (`Retry 1/2`),
    # EXECUTADOS 1/1 é o contrato do `--done` -- dono novo sem
    # canal/SEM_DONE fecha no fim deste item, sem pendurar o banner
    # esperando um segundo que não roda.
    fila = FilaCompartilhada()
    falho(fila, T_COMPLETA)
    falho(fila, T_PARCIAL)
    assert retry_fila(ler_config(), fila=fila, somente=1, atalho=True) == 0
    regs = chamadas(ambiente)
    assert len(regs) == 1
    assert regs[0]["posicao"] == "1/2"
    assert regs[0]["executados"] == "1/1"
    assert regs[0]["modo"] == "retry"


def test_resumo_retry_incompleta_por_completar(tmp_path):
    from ultra_core.fila import Resultado

    fila = FilaCompartilhada(str(tmp_path / "fila"))
    falho(fila, T_PARCIAL)
    item = fila.falhos()[0]
    detalhe = detalhe_do_resultado(
        {
            "total": 2,
            "prontas": 1,
            "itens": [
                {"nome": "Artista — Um", "estado": "ja_existia"},
                {"nome": "Artista — Dois", "estado": "parcial", "motivo": "tags não gravadas"},
            ],
        }
    )
    assert detalhe["prontas"] == 2 and detalhe["total"] == 2 and detalhe["falhas"] == 0
    assert "falta completar 1 faixa" in motivo_do_detalhe(detalhe)
    texto = resumo_retry_texto(Resultado(links=1, falharam=[item], codigo=1), fila, {id(item): detalhe})
    assert "1 por completar" in texto
    assert "incompleta: Artista — Dois — tags não gravadas" in texto
