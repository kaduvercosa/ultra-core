"""Integração Deezer na fila única/Atalho do núcleo (contrato do deezer PR #3).

O dono falso fala o contrato real do deezer-dl-ultra: ``fila nome
LINK`` em texto puro (``Artista — Título``), ``dl LINK --atalho
--atalho-json`` devolvendo resumo em texto + uma linha JSON interna
(``programa``/``baixadas``/``existentes``/``falhas``/``itens`` por
faixa com ``estado``/``anel``) e sessão externa da fila única.
Nenhum teste toca rede nem baixa nada.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from ultra_core.fila import (
    FilaCompartilhada,
    chave_do_link,
    detalhe_do_resultado,
    diretorio_padrao,
    fontes_migracao,
    rotulo_com_nome,
)
from ultra_core.orquestrador import rotear
from ultra_core.orquestrador.cli import main
from ultra_core.orquestrador.exceptions import ErroRoteamento

D_ALBUM = "https://www.deezer.com/br/album/302127"
D_FAIXA = "https://www.deezer.com/track/3135556"
D_CURTO = "https://link.deezer.com/s/35l002wjQRD8ptN2sW1aN"
Q1 = "https://www.qobuz.com/br-pt/album/x/abc123"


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


@pytest.fixture()
def ambiente(tmp_path, monkeypatch):
    """Config/fila isoladas + qdl/dzdl falsos no contrato real."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    registro = tmp_path / "chamadas.jsonl"
    # qdl: JSON nomeado simples dos irmãos.
    _programa_falso(
        bin_dir,
        "qdl",
        "import json, os, sys\n"
        "sys.exit(0) if '--version' in sys.argv else None\n"
        "sys.exit(0) if sys.argv[1:3] == ['fila', 'nome'] else None\n"
        "with open(os.environ['UDL_REGISTRO'], 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps(['qdl', *sys.argv[1:]]) + '\\n')\n"
        "print('banner do qobuz')\n"
        "if '--atalho-json' in sys.argv:\n"
        "    print(json.dumps({'ok': True, 'novas': 2, 'prontas': 2, 'total': 2, 'itens': "
        "[{'artista': 'Artista Qobuz', 'titulo': 'Disco', 'tipo': 'Álbum', 'novas': 2, "
        "'prontas': 2, 'total': 2}]}))\n",
    )
    # dzdl: contrato do deezer PR #3 (nome puro, resumo texto + JSON
    # por faixa; parcial uma vez quando UDL_DEEZER_PARCIAL_UMA_VEZ
    # aponta p/ arquivo ainda inexistente).
    _programa_falso(
        bin_dir,
        "dzdl",
        "import json, os, sys\n"
        "if '--version' in sys.argv:\n"
        "    print('deezer-dl-ultra 0.1.0'); sys.exit(0)\n"
        "if sys.argv[1:3] == ['fila', 'nome']:\n"
        "    print('Artista Deezer — Disco'); sys.exit(0)\n"
        # Parser real: --perfil é global, só antes do subcomando.
        "if '--perfil' in sys.argv and sys.argv.index('--perfil') != 1:\n"
        "    print('unrecognized arguments: --perfil', file=sys.stderr); sys.exit(2)\n"
        "with open(os.environ['UDL_REGISTRO'], 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps(['dzdl', *sys.argv[1:], "
        "os.environ.get('ULTRA_DL_FILA_SESSAO', ''), "
        "os.environ.get('ULTRA_DL_FILA_POSICAO', ''), "
        "os.environ.get('ULTRA_DL_FILA_MODO', '')]) + '\\n')\n"
        "parcial = False\n"
        "marca = os.environ.get('UDL_DEEZER_PARCIAL_UMA_VEZ', '')\n"
        "if marca and not os.path.exists(marca):\n"
        "    open(marca, 'w').close(); parcial = True\n"
        "itens = [\n"
        "    {'nome': 'Artista Deezer — Faixa Um', 'estado': 'baixada', "
        "'qualidade_real': 'FLAC 16/44.1', 'erro': ''},\n"
        "    {'nome': 'Artista Deezer — Faixa Dois', "
        "'estado': 'falha' if parcial else 'existente', "
        "'qualidade_real': '', 'erro': 'rede caiu' if parcial else ''},\n"
        "]\n"
        "baixadas = 1\n"
        "existentes = 0 if parcial else 1\n"
        "falhas = 1 if parcial else 0\n"
        "if '--atalho' in sys.argv or '--atalho-json' in sys.argv:\n"
        "    print(f'Deezer: {baixadas} baixada(s), {existentes} existente(s), "
        "{falhas} falha(s) de 2.')\n"
        "    if parcial:\n"
        "        print('Falha: Artista Deezer — Faixa Dois — rede caiu')\n"
        "if '--atalho-json' in sys.argv:\n"
        "    print(json.dumps({'programa': 'deezer', 'baixadas': baixadas, "
        "'existentes': existentes, 'falhas': falhas, 'itens': itens, "
        "'anel': {'feito': baixadas + existentes, 'total': 2}}, ensure_ascii=False))\n"
        "sys.exit(1 if parcial else 0)\n",
    )
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    monkeypatch.setenv("DEEZER_DL_ULTRA_CONFIG_DIR", str(tmp_path / "config-deezer"))
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "casa"))
    for variavel in (
        "ULTRA_DL_FILA_DIR",
        "QOBUZ_DL_FILA_DIR",
        "TIDAL_DL_FILA_DIR",
        "DEEZER_DL_FILA_DIR",
        "ULTRA_DL_DEEZER_CMD",
        "UDL_DEEZER_PARCIAL_UMA_VEZ",
    ):
        monkeypatch.delenv(variavel, raising=False)
    monkeypatch.setenv("UDL_REGISTRO", str(registro))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    return registro


def chamadas(registro):
    if not registro.exists():
        return []
    return [json.loads(linha) for linha in registro.read_text(encoding="utf-8").splitlines()]


# --- roteamento -------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        D_ALBUM,
        D_FAIXA,
        "deezer.com/playlist/908622995",
        D_CURTO,
        "https://deezer.page.link/abc123",
        "dzr.page.link/abc123",
        "link.deezer.com/s/abc123",
    ],
)
def test_roteia_deezer_e_links_curtos(url):
    ref = rotear(url)
    assert ref.programa == "deezer"
    assert ref.tipo == "url"
    assert ref.valor.startswith("https://")


def test_deezer_app_link_normaliza_e_host_falso_nao_roteia():
    ref = rotear("deezer://track/3135556")
    assert (ref.programa, ref.tipo, ref.valor) == (
        "deezer",
        "url",
        "https://www.deezer.com/track/3135556",
    )
    with pytest.raises(ErroRoteamento, match="--em pediu"):
        rotear("deezer://track/3135556", em="qobuz")
    with pytest.raises(ErroRoteamento, match="só roteia esses três"):
        rotear("https://link.deezer.com.evil.com/s/abc")
    with pytest.raises(ErroRoteamento, match="três programas"):
        rotear("3135556")


def test_chave_do_link_deezer_tipos_e_curto():
    assert chave_do_link(D_ALBUM) == ("deezer", "album", "302127")
    assert chave_do_link(D_FAIXA) == ("deezer", "track", "3135556")
    assert chave_do_link("deezer.com/br/playlist/908622995") == ("deezer", "playlist", "908622995")
    assert chave_do_link("https://www.deezer.com/artist/27") == ("deezer", "artist", "27")
    assert chave_do_link(D_CURTO) == ("deezer", "link", "link.deezer.com/s/35l002wjQRD8ptN2sW1aN")
    assert chave_do_link("deezer.page.link/abc123/") == ("deezer", "link", "deezer.page.link/abc123")
    assert chave_do_link("deezer:3135556") == ("deezer", "id", "3135556")
    assert chave_do_link("deezer://album/302127") == ("deezer", "album", "302127")
    assert chave_do_link("https://link.deezer.com.evil.com/s/abc") is None
    assert chave_do_link("https://www.deezer.com/track/abc") is None
    assert rotulo_com_nome(D_ALBUM, "Artista — Disco") == "[ DEEZER · ÁLBUM ] Artista — Disco"
    assert rotulo_com_nome(D_CURTO) == "[ DEEZER · LINK ] link.deezer.com/s/35l002wjQRD8ptN2sW1aN"


def test_fila_dedup_grafias_deezer(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    primeira = fila.adicionar(D_ALBUM)
    repetida = fila.adicionar("deezer.com/album/302127")
    app = fila.adicionar("deezer://album/302127")
    assert primeira.resultado == "novo" and primeira.programa == "deezer"
    assert repetida.resultado == "repetido"
    assert app.resultado == "repetido"
    curto = fila.adicionar(D_CURTO)
    curto2 = fila.adicionar("link.deezer.com/s/35l002wjQRD8ptN2sW1aN")
    assert curto.resultado == "novo" and curto2.resultado == "repetido"
    assert len(fila.todos_sem_migrar()) == 2


# --- nome ao adicionar -------------------------------------------------


def test_adicionar_deezer_confirma_com_nome_e_lista(ambiente, capsys):
    assert main(["adicionar", D_ALBUM]) == 0
    saida = capsys.readouterr().out
    assert "[ DEEZER · ÁLBUM ] Artista Deezer — Disco" in saida
    assert main(["fila", "listar"]) == 0
    saida = capsys.readouterr().out
    assert "deezer: [ DEEZER · ÁLBUM ] Artista Deezer — Disco" in saida
    assert main(["fila", "nome", D_FAIXA]) == 0
    assert "[ DEEZER · FAIXA ] Artista Deezer — Disco" in capsys.readouterr().out


def test_nome_pelo_modulo_leve_deezer(tmp_path, monkeypatch):
    pacote = tmp_path / "deezer_dl"
    pacote.mkdir()
    (pacote / "__init__.py").write_text("", encoding="utf-8")
    (pacote / "fila.py").write_text(
        'def buscar_nome(link, timeout=4.0):\n    return "Artista Módulo — Título"\n'
        'def ultimo_erro():\n    return ""\n',
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    for nome in list(sys.modules):
        if nome == "deezer_dl" or nome.startswith("deezer_dl."):
            monkeypatch.delitem(sys.modules, nome)
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    try:
        assert fila.nomes_dos_links([D_ALBUM]) == ["Artista Módulo — Título"]
        assert fila.nome_cache(D_ALBUM) == "Artista Módulo — Título"
    finally:
        # O módulo falso não pode vazar p/ os próximos testes.
        for nome in list(sys.modules):
            if nome == "deezer_dl" or nome.startswith("deezer_dl."):
                del sys.modules[nome]


def test_adicionar_deezer_ausente_avisa_e_grava(ambiente, capsys, monkeypatch):
    monkeypatch.setenv("ULTRA_DL_DEEZER_CMD", "/nao/existe/dzdl")
    assert main(["fila", "adicionar", D_ALBUM]) == 0
    captura = capsys.readouterr()
    assert "deezer-dl-ultra" in captura.err
    assert "[ DEEZER · ÁLBUM ] 302127" in captura.out
    assert main(["fila", "listar"]) == 0
    assert "302127" in capsys.readouterr().out


# --- Atalho: direto, @fila, misto, parcial + retry ---------------------


def test_dl_atalho_deezer_direto_resumo_total_texto_puro(ambiente, capsys):
    assert main(["dl", "--atalho", D_ALBUM]) == 0
    captura = capsys.readouterr()
    assert "Download: 1 link(s) baixados" in captura.out
    assert "[ DEEZER · ÁLBUM ]" in captura.out
    assert "Artista Deezer — Faixa Um" in captura.out
    assert '"programa"' not in captura.out  # JSON interno não vaza
    assert "\x1b" not in captura.out and captura.err == ""
    feita = chamadas(ambiente)[-1]
    assert feita[:3] == ["dzdl", "dl", D_ALBUM]
    assert "--atalho" in feita and "--atalho-json" in feita
    assert feita[-3] == "1"  # ULTRA_DL_FILA_SESSAO
    assert feita[-1] == "direto"  # ULTRA_DL_FILA_MODO
    # Sucesso direto não enfileira.
    assert main(["fila", "listar"]) == 0
    assert "vazia" in capsys.readouterr().out


def test_dl_atalho_misto_qobuz_deezer_resumo_unico(ambiente, capsys):
    assert main(["dl", "--atalho", Q1, D_ALBUM]) == 0
    saida = capsys.readouterr().out
    assert saida.count("Download: 2 link(s) baixados") == 1
    assert "[ QOBUZ · ÁLBUM ] Artista Qobuz — Disco" in saida
    assert "[ DEEZER · ÁLBUM ]" in saida
    feitas = chamadas(ambiente)
    assert [c[0] for c in feitas] == ["qdl", "dzdl"]
    assert all("--atalho" in c and "--atalho-json" in c for c in feitas)


def test_fila_atalho_consome_deezer_e_retry_parcial(ambiente, capsys, tmp_path, monkeypatch):
    marca = tmp_path / "parcial-uma-vez"
    monkeypatch.setenv("UDL_DEEZER_PARCIAL_UMA_VEZ", str(marca))
    assert main(["fila", "adicionar", D_ALBUM]) == 0
    capsys.readouterr()
    codigo = main(["dl", "--atalho", "@fila"])
    saida = capsys.readouterr().out
    assert codigo != 0
    assert "Parcial" in saida
    assert "Artista Deezer — Faixa Dois" in saida
    assert "motivo:" in saida
    # Parcial fica .falhou p/ retry (não some, não volta pendente).
    assert main(["fila", "listar"]) == 0
    listagem = capsys.readouterr().out
    assert "falhou" in listagem and "Artista Deezer — Disco" in listagem
    # Retry baixa de novo só o que faltou e completa.
    assert main(["retry", "--atalho"]) == 0
    saida = capsys.readouterr().out
    assert "Retry" in saida and "1" in saida
    assert main(["fila", "listar"]) == 0
    assert "vazia" in capsys.readouterr().out
    feitas = [c for c in chamadas(ambiente) if c[0] == "dzdl"]
    assert len(feitas) == 2
    assert feitas[-1][-1] == "retry"


def test_dl_atalho_deezer_ausente_resumo_com_instrucao(ambiente, capsys, monkeypatch):
    monkeypatch.setenv("ULTRA_DL_DEEZER_CMD", "/nao/existe/dzdl")
    codigo = main(["dl", "--atalho", D_ALBUM])
    captura = capsys.readouterr()
    assert codigo != 0
    assert "deezer-dl-ultra" in captura.out
    assert "302127" in captura.out
    assert captura.err == ""


def test_detalhe_json_deezer_parcial_e_existente():
    parcial = detalhe_do_resultado(
        {
            "programa": "deezer",
            "baixadas": 1,
            "existentes": 1,
            "falhas": 1,
            "itens": [
                {"nome": "A — Um", "estado": "baixada", "qualidade_real": "FLAC", "erro": ""},
                {"nome": "A — Dois", "estado": "existente", "qualidade_real": "", "erro": ""},
                {"nome": "A — Três", "estado": "falha", "qualidade_real": "", "erro": "rede caiu"},
            ],
            "anel": {"feito": 2, "total": 3},
        },
        tipo_link="album",
    )
    assert parcial["novas"] == 1
    assert parcial["ja_estavam"] == 1
    assert parcial["prontas"] == 2
    assert parcial["falhas"] == 1
    assert parcial["incompleto"] is True
    assert parcial["faltaram"] == [{"nome": "A — Três", "rotulo": "A — Três", "motivo": "rede caiu"}]
    # Sem contagens na raiz, o estado por faixa conta (sem dobrar).
    so_itens = detalhe_do_resultado({"itens": [{"nome": "A — Um", "estado": "baixada", "erro": ""}]})
    assert so_itens["novas"] == 1 and so_itens["prontas"] == 1


# --- busca, doctor, config ----------------------------------------------


def test_busca_deezer_traduz_flags_e_termo_posicional(ambiente, capsys):
    assert main(["search", "artista", "--em", "deezer", "--type", "album", "-l", "5"]) == 0
    feita = chamadas(ambiente)[-1]
    assert feita[0] == "dzdl"
    assert feita[1:7] == ["search", "--tipo", "album", "--limit", "5", "artista"]
    # Comparar busca nos três; sem tdl falso, o Tidal ausente vira
    # erro agregado, mas Qobuz e Deezer são chamados com o termo.
    assert main(["comparar", "artista"]) != 0
    assert [c[0] for c in chamadas(ambiente)[-2:]] == ["qdl", "dzdl"]
    assert "artista" in chamadas(ambiente)[-1]
    capsys.readouterr()


def test_doctor_json_inclui_deezer(ambiente, capsys):
    assert main(["doctor", "--json"]) == 0
    dados = json.loads(capsys.readouterr().out)
    assert dados["programas"]["deezer"]["nome"] == "deezer-dl-ultra"
    assert dados["programas"]["deezer"]["estado"] == "instalado"


# --- migração da fila antiga do Deezer ----------------------------------


def test_fontes_migracao_inclui_deezer_sem_quebrar(tmp_path):
    fontes = fontes_migracao({"HOME": str(tmp_path / "casa")})
    deezer = [f for f in fontes if f["programa"] == "deezer"]
    base = tmp_path / "casa" / ".config" / "deezer-dl-ultra"
    assert deezer == [
        {"tipo": "udl", "caminho": str(base / "fila.json"), "programa": "deezer", "perfil": ""},
    ]
    destino = str(tmp_path / "fila-deezer")
    assert diretorio_padrao({"HOME": str(tmp_path), "DEEZER_DL_FILA_DIR": destino}) == destino


def test_migra_fila_json_deezer_com_perfil_falho_e_baixado(tmp_path, monkeypatch):
    casa = tmp_path / "casa"
    base = casa / ".config" / "deezer-dl-ultra"
    (base / "perfis" / "casa").mkdir(parents=True)
    (base / "fila.json").write_text(
        json.dumps(
            [
                D_ALBUM,
                {"link": D_FAIXA, "estado": "falhou", "erro": "rede caiu"},
                {"link": "https://www.deezer.com/track/999", "estado": "baixado"},
            ]
        ),
        encoding="utf-8",
    )
    (base / "perfis" / "casa" / "fila.json").write_text(
        json.dumps({"itens": [{"url": "https://www.deezer.com/playlist/908622995"}]}),
        encoding="utf-8",
    )
    # Ordem de chegada determinística em qualquer sistema: o
    # fila.json principal é mais antigo que o do perfil.
    os.utime(base / "fila.json", (1_700_000_000, 1_700_000_000))
    os.utime(base / "perfis" / "casa" / "fila.json", (1_700_000_100, 1_700_000_100))
    monkeypatch.setenv("HOME", str(casa))
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    monkeypatch.delenv("DEEZER_DL_ULTRA_CONFIG_DIR", raising=False)
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    fila = FilaCompartilhada()
    itens = fila.todos()
    assert [(i.programa, i.link, i.estado, i.perfil) for i in itens] == [
        ("deezer", D_ALBUM, "pendente", ""),
        ("deezer", D_FAIXA, "falhou", ""),
        ("deezer", "https://www.deezer.com/playlist/908622995", "pendente", "casa"),
    ]
    # Mesmo protocolo do deezer: fila.json arquivado p/ o cliente
    # não reimportar depois (item baixado/removido não ressuscita).
    assert not (base / "fila.json").exists()
    assert (base / "fila.json.migrada").exists()
    assert (base / "perfis" / "casa" / "fila.json.migrada").exists()
    # Idempotente: segunda leitura não duplica nem ressuscita baixado.
    assert len(FilaCompartilhada().todos()) == 3


def test_curto_distinto_por_host_e_caixa_nao_deduplica(tmp_path):
    # Devin PR #82: mesmo código em domínio curto diferente e
    # caixa diferente no caminho são links diferentes.
    fila = FilaCompartilhada(diretorio=str(tmp_path / "fila"), migrar_automatico=False)
    a = fila.adicionar("https://link.deezer.com/s/AbC123")
    b = fila.adicionar("https://deezer.page.link/s/AbC123")
    c = fila.adicionar("https://link.deezer.com/s/abc123")
    d = fila.adicionar("link.deezer.com/s/AbC123")  # mesma grafia sem esquema
    assert [a.resultado, b.resultado, c.resultado] == ["novo", "novo", "novo"]
    assert d.resultado == "repetido"
    assert len(fila.todos()) == 3


def test_migra_mesmo_album_dois_perfis_e_geracao_nova(tmp_path, monkeypatch):
    # Devin PR #82: mesmo álbum em dois perfis migra os dois; e um
    # fila.json novo (versão antiga pedindo de novo) é geração nova.
    casa = tmp_path / "casa"
    base = casa / ".config" / "deezer-dl-ultra"
    (base / "perfis" / "casa").mkdir(parents=True)
    (base / "fila.json").write_text(json.dumps([D_ALBUM]), encoding="utf-8")
    (base / "perfis" / "casa" / "fila.json").write_text(json.dumps([D_ALBUM]), encoding="utf-8")
    monkeypatch.setenv("HOME", str(casa))
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    monkeypatch.delenv("DEEZER_DL_ULTRA_CONFIG_DIR", raising=False)
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    itens = FilaCompartilhada().todos()
    assert sorted(i.perfil for i in itens) == ["", "casa"]
    # Baixou e saiu da fila única; versão antiga pede de novo:
    # fila.json novo importa o mesmo link outra vez.
    for item in itens:
        os.remove(item.caminho)
    (base / "fila.json").write_text(json.dumps([D_ALBUM]), encoding="utf-8")
    itens = FilaCompartilhada().todos()
    assert [(i.link, i.perfil) for i in itens] == [(D_ALBUM, "")]
    assert (base / "fila.json.migrada").exists()
    assert (base / "fila.json.migrada-2").exists()


def test_perfil_deezer_antes_do_subcomando_fila_e_login(ambiente, capsys):
    # Devin PR #82: no dzdl o --perfil é global. O dono falso
    # rejeita (código 2) se ele vier depois de dl/login.
    assert main(["config", "set", "--perfil", "casa", "accent_color", "1;2;3"]) == 0
    capsys.readouterr()
    assert main(["--perfil", "casa", "login", "--em", "deezer"]) == 0
    capsys.readouterr()
    feita = chamadas(ambiente)[-1]
    assert feita[1:4] == ["--perfil", "casa", "login"]
    # Item da fila com perfil delega --perfil antes do dl.
    assert main(["--perfil", "casa", "fila", "adicionar", D_ALBUM]) == 0
    capsys.readouterr()
    assert main(["dl", "@fila", "--atalho"]) == 0
    saida = capsys.readouterr().out
    assert "Deezer" in saida
    feita = chamadas(ambiente)[-1]
    assert feita[1:4] == ["--perfil", "casa", "dl"]


def _ambiente_migracao(tmp_path, monkeypatch):
    casa = tmp_path / "casa"
    base = casa / ".config" / "deezer-dl-ultra"
    base.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(casa))
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    monkeypatch.delenv("DEEZER_DL_ULTRA_CONFIG_DIR", raising=False)
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    return base


def test_migra_geracao_isolada_e_ativo_novo_depois(tmp_path, monkeypatch):
    # Devin PR #82: lote isolado (.migrando-<uuid>, crash no meio) e
    # fila.json ativo migram como lotes separados, na ordem; nenhum
    # vai p/ o backup sem importar.
    base = _ambiente_migracao(tmp_path, monkeypatch)
    (base / "fila.json.migrando-abc").write_text(json.dumps([D_ALBUM]), encoding="utf-8")
    (base / "fila.json").write_text(json.dumps([D_FAIXA]), encoding="utf-8")
    os.utime(base / "fila.json.migrando-abc", (1_700_000_000, 1_700_000_000))
    os.utime(base / "fila.json", (1_700_000_100, 1_700_000_100))
    itens = FilaCompartilhada().todos()
    assert [i.link for i in itens] == [D_ALBUM, D_FAIXA]
    assert (base / "fila.json.migrada").exists()
    assert (base / "fila.json.migrada-2").exists()
    assert len(FilaCompartilhada().todos()) == 2


def test_migra_lote_ilegivel_nao_bloqueia_ativo(tmp_path, monkeypatch):
    # Devin PR #82: lote ilegível preservado p/ recuperação, mas o
    # ativo válido importa normalmente, leitura após leitura.
    base = _ambiente_migracao(tmp_path, monkeypatch)
    (base / "fila.json.migrando-xyz").write_text("{truncado", encoding="utf-8")
    (base / "fila.json").write_text(json.dumps([D_ALBUM]), encoding="utf-8")
    assert [i.link for i in FilaCompartilhada().todos()] == [D_ALBUM]
    # Lote ilegível preservado (devolvido ao nome ativo quando ele
    # está livre), nunca arquivado nem apagado.
    assert (base / "fila.json").read_text(encoding="utf-8") == "{truncado"
    assert [i.link for i in FilaCompartilhada().todos()] == [D_ALBUM]


def test_migra_fila_json_quebrado_nao_arquiva_e_tenta_de_novo(tmp_path, monkeypatch):
    # Devin PR #82: leitura falhada não é fila vazia -- arquivo
    # continua ativo e, corrigido, importa na próxima leitura.
    base = _ambiente_migracao(tmp_path, monkeypatch)
    (base / "fila.json").write_text("{quebrado", encoding="utf-8")
    assert FilaCompartilhada().todos() == []
    assert (base / "fila.json").exists()
    assert not (base / "fila.json.migrada").exists()
    (base / "fila.json").write_text(json.dumps([D_ALBUM]), encoding="utf-8")
    assert [i.link for i in FilaCompartilhada().todos()] == [D_ALBUM]


def test_simular_nao_migra_nem_arquiva_fila_deezer(ambiente, tmp_path, capsys):
    # Devin PR #82: --simular é só leitura.
    base = tmp_path / "config-deezer"
    base.mkdir(parents=True, exist_ok=True)
    (base / "fila.json").write_text(json.dumps([D_ALBUM]), encoding="utf-8")
    assert main(["fila", "baixar", "--simular"]) == 0
    saida = capsys.readouterr().out
    assert "302127" in saida  # projeção inclui o legado, como a execução
    assert (base / "fila.json").exists()
    assert not (base / "fila.json.migrada").exists()
    assert FilaCompartilhada().todos_sem_migrar() == []


def test_migra_arquiva_sem_hard_link(tmp_path, monkeypatch):
    # Devin PR #82: volume sem hard link arquiva por rename único e
    # pedido novo idêntico migra de novo (marca não bloqueia).
    base = _ambiente_migracao(tmp_path, monkeypatch)
    (base / "fila.json").write_text(json.dumps([D_ALBUM]), encoding="utf-8")

    def sem_hard_link(origem, destino):
        raise OSError("sem hard link")

    monkeypatch.setattr(os, "link", sem_hard_link)
    itens = FilaCompartilhada().todos()
    assert [i.link for i in itens] == [D_ALBUM]
    assert list(base.glob("fila.json.migrada-*"))
    for item in itens:
        os.remove(item.caminho)
    (base / "fila.json").write_text(json.dumps([D_ALBUM]), encoding="utf-8")
    assert [i.link for i in FilaCompartilhada().todos()] == [D_ALBUM]
