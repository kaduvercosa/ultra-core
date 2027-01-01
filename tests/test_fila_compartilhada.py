"""Fila única compartilhada: armazenamento, migração, consumidor e portas.

Programas irmãos são scripts falsos que gravam argv/ambiente: nenhum
teste toca rede nem baixa nada.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
import time

import pytest

from ultra_core import fila as fila_core
from ultra_core.fila import (
    FilaCompartilhada,
    FilaOcupada,
    Item,
    chave_do_link,
    consumir,
    consumir_sincrono,
    detalhe_do_resultado,
    diretorio_padrao,
    eh_tipo_colecao,
    executar,
    fontes_migracao,
    rotulo_com_nome,
)
from ultra_core.orquestrador import fila as fila_compat
from ultra_core.orquestrador.cli import main

Q1 = "https://www.qobuz.com/br-pt/album/x/abc123"
Q2 = "https://play.qobuz.com/track/456"
T1 = "https://tidal.com/album/111/u"
T2 = "https://listen.tidal.com/playlist/uuid-222"


def _programa_falso(bin_dir, nome, corpo):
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
    """Config isolada + qdl/tdl falsos que gravam argv e ambiente da fila."""
    config_dir = tmp_path / "config"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    registro = tmp_path / "chamadas.jsonl"
    for nome in ("qdl", "tdl"):
        _programa_falso(
            bin_dir,
            nome,
            "import json, os, sys\n"
            "sys.exit(0) if '--version' in sys.argv else None\n"
            "sys.exit(0) if sys.argv[1:3] == ['fila', 'nome'] else None\n"
            "with open(os.environ['UDL_REGISTRO'], 'a', encoding='utf-8') as f:\n"
            f"    f.write(json.dumps(['{nome}', *sys.argv[1:], "
            "os.environ.get('ULTRA_DL_FILA_SESSAO', ''), "
            "os.environ.get('ULTRA_DL_FILA_POSICAO', '')]) + '\\n')\n"
            "print('resumo do link (deve ser suprimido no atalho)')\n"
            "if '--atalho-json' in sys.argv:\n"
            "    print(json.dumps({'ok': '--falhar' not in sys.argv, 'albuns': 1, "
            "'novas': 2, 'falhas': 1 if '--falhar' in sys.argv else 0}))\n"
            "sys.exit(3 if '--falhar' in sys.argv else 0)\n",
        )
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    monkeypatch.setenv("DEEZER_DL_ULTRA_CONFIG_DIR", str(tmp_path / "config-deezer"))
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    monkeypatch.setenv("UDL_REGISTRO", str(registro))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("NO_COLOR", "1")
    return registro


def chamadas(registro):
    if not registro.exists():
        return []
    return [json.loads(linha) for linha in registro.read_text(encoding="utf-8").splitlines()]


# --- roteamento e lugar -----------------------------------------------------


def test_chave_do_link_roteia_pelo_host_dos_dois():
    assert chave_do_link(Q1) == ("qobuz", "album", "abc123")
    assert chave_do_link(T1) == ("tidal", "album", "111")
    assert chave_do_link(T2) == ("tidal", "playlist", "uuid-222")
    assert chave_do_link("https://tidal.com/album/111/track/222") == ("tidal", "track", "222")
    assert chave_do_link("qobuz:abc") == ("qobuz", "id", "abc")
    assert chave_do_link("https://open.spotify.com/track/x") is None
    assert chave_do_link("BRXXX2600001") is None  # ISRC sem dono inequívoco
    assert rotulo_com_nome(Q1, "Artista — Título") == "[ QOBUZ · ÁLBUM ] Artista — Título"
    assert rotulo_com_nome(T1) == "[ TIDAL · ÁLBUM ] 111"


def test_mix_tidal_roteia_como_colecao_paridade_playlist(tmp_path):
    # /mix/ e /browse/mix/ (e listen/tidal://) são o mesmo tipo
    # próprio "mix": etiqueta MIX, id não numérico aceito, coleção
    # como a playlist -- mas identidade/cache próprios, sem mesclar
    # com playlist de mesmo id.
    for link in (
        "https://tidal.com/mix/uuid-333",
        "https://tidal.com/browse/mix/uuid-333",
        "https://listen.tidal.com/mix/uuid-333/u",
        "https://www.tidal.com/browse/mix/uuid-333?x=1",
        "tidal://mix/uuid-333",
        "https://tidal.com/MIX/uuid-333",
    ):
        assert chave_do_link(link) == ("tidal", "mix", "uuid-333"), link
    assert chave_do_link("https://play.qobuz.com/mix/abc123") is None  # mix é só do Tidal
    # Sem esquema (como a fila grava o digitado) e link do app: mesmo
    # reconhecimento, p/ nome/cache/coleção valerem no item gravado.
    for link in (
        "tidal.com/mix/uuid-333",
        "tidal.com/browse/mix/uuid-333",
        "listen.tidal.com/mix/uuid-333/u",
        "www.tidal.com/browse/mix/uuid-333",
    ):
        assert chave_do_link(link) == ("tidal", "mix", "uuid-333"), link
    assert chave_do_link("tidal.com/playlist/uuid-1") == ("tidal", "playlist", "uuid-1")
    assert chave_do_link("play.qobuz.com/album/abc123") == ("qobuz", "album", "abc123")
    assert chave_do_link("qobuz.com/album/abc123") == ("qobuz", "album", "abc123")
    assert eh_tipo_colecao("mix") and eh_tipo_colecao("Mix")
    assert rotulo_com_nome("https://tidal.com/browse/mix/uuid-333", "Meu Mix") == "[ TIDAL · MIX ] Meu Mix"
    assert rotulo_com_nome("https://tidal.com/mix/uuid-333") == "[ TIDAL · MIX ] uuid-333"
    # Detalhe do dono sem nome na raiz: álbum de dentro (mesmo único)
    # não vira nome do mix, igual à playlist.
    detalhe = detalhe_do_resultado(
        {"itens": [{"nome": "Artista — Álbum", "prontas": 10, "total": 10}]}, tipo_link="mix"
    )
    assert detalhe["nome_link"] == "" and detalhe["nomes"] == ["Artista — Álbum"]
    # Fila: grafias do mesmo mix deduplicam; playlist de mesmo id é
    # outro pedido, não o mesmo item.
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert fila.adicionar("https://tidal.com/mix/uuid-333").resultado == "novo"
    repetido = fila.adicionar("https://tidal.com/browse/mix/uuid-333/u")
    assert (repetido.resultado, repetido.posicao, repetido.programa) == ("repetido", 1, "tidal")
    assert fila.adicionar("https://tidal.com/playlist/uuid-333").resultado == "novo"
    assert len(fila.todos()) == 2
    # Link do app e sem esquema são o mesmo pedido que a forma HTTPS.
    assert fila.adicionar("tidal://mix/uuid-333").resultado == "repetido"
    assert fila.adicionar("tidal.com/browse/mix/uuid-333").resultado == "repetido"
    assert len(fila.todos()) == 2


def test_diretorio_padrao_overrides(tmp_path):
    base = {"ULTRA_DL_CONFIG_DIR": str(tmp_path / "ultra")}
    assert diretorio_padrao(base) == str(tmp_path / "ultra" / "fila")
    assert diretorio_padrao({**base, "ULTRA_DL_FILA_DIR": str(tmp_path / "x")}) == str(tmp_path / "x")
    # Variável antiga aponta para o mesmo lugar compartilhado.
    assert diretorio_padrao({**base, "TIDAL_DL_FILA_DIR": str(tmp_path / "velha")}) == str(tmp_path / "velha")
    assert diretorio_padrao(
        {**base, "QOBUZ_DL_FILA_DIR": str(tmp_path / "q"), "TIDAL_DL_FILA_DIR": str(tmp_path / "t")}
    ) == str(tmp_path / "q")


# --- armazenamento ------------------------------------------------------------


def test_adicionar_grava_json_completo_e_ordem_global(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    a1 = fila.adicionar(T1, perfil="casa", flags=["--multi-tags"])
    a2 = fila.adicionar(Q1)
    a3 = fila.adicionar(T2)
    assert (a1.resultado, a1.posicao, a1.programa) == ("novo", 1, "tidal")
    assert (a2.posicao, a3.posicao) == (2, 3)
    itens = fila.todos()
    assert [item.link for item in itens] == [T1, Q1, T2]  # intercalado, ordem global
    with open(itens[0].caminho, encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
    assert dados["link"] == T1
    assert dados["programa"] == "tidal"
    assert dados["perfil"] == "casa"
    assert dados["flags"] == ["--multi-tags"]
    assert dados["tentativas"] == 0
    assert dados["erro"] == ""
    assert dados["criado_em"] > 0
    assert itens[0].nome.endswith(".link")


def test_adicionar_repetido_andamento_falho_e_invalido(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(Q1)
    repetido = fila.adicionar("https://open.qobuz.com/album/abc123")  # mesmo álbum, outra grafia
    assert repetido.resultado == "repetido" and repetido.posicao == 1
    assert fila.adicionar("https://exemplo.com/x").resultado == "invalido"
    item = fila.reivindicar()
    assert item is not None and item.estado == "andamento"
    assert fila.adicionar(Q1).resultado == "andamento"
    fila.falhar(item, "rede caiu", codigo=3)
    assert [i.estado for i in fila.todos()] == ["falhou"]
    assert fila.todos()[0].erro == "rede caiu"
    assert fila.todos()[0].tentativas == 1
    # Adicionar de novo um falho é repetir: volta a pendente na posição.
    assert fila.adicionar(Q1).resultado == "novo"
    assert fila.todos()[0].estado == "pendente"
    assert fila.todos()[0].erro == ""


def test_item_legado_na_pasta_compartilhada_e_legivel(tmp_path):
    pasta = tmp_path / "fila"
    pasta.mkdir()
    (pasta / f"{1:020d}-{'a' * 32}.falhou").write_text(T1 + "\nmotivo antigo\n", encoding="utf-8")
    fila = FilaCompartilhada(str(pasta))
    item = fila.todos()[0]
    assert (item.link, item.programa, item.erro, item.estado) == (T1, "tidal", "motivo antigo", "falhou")


def test_repetir_limpar_remover(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar_varios([Q1, T1, Q2])
    primeiro = fila.reivindicar()
    fila.falhar(primeiro, "x")
    assert fila.repetir() == 1
    assert [i.estado for i in fila.todos()] == ["pendente"] * 3
    removido = fila.remover(2)
    assert removido.link == T1
    assert [i.link for i in fila.todos()] == [Q1, Q2]
    with pytest.raises(ValueError, match="não existe"):
        fila.remover(9)
    item = fila.reivindicar()
    with pytest.raises(ValueError, match="sendo baixado agora"):
        fila.remover(1)
    fila.falhar(item, "y")
    assert fila.limpar(pendentes=False, falhos=True) == 1
    assert fila.limpar() == 1
    assert fila.todos() == []


def test_ativo_vale_30_segundos(tmp_path):
    agora = [1000.0]
    fila = FilaCompartilhada(str(tmp_path / "fila"), relogio=lambda: agora[0])
    assert not fila.esta_ativo()
    fila.marcar_ativo()
    os.utime(fila._caminho_ativo, (1000.0, 1000.0))
    agora[0] = 1029.0
    assert fila.esta_ativo()
    agora[0] = 1031.0
    assert not fila.esta_ativo()
    fila.limpar_ativo()
    assert not fila.esta_ativo()


def test_nomes_cache_compartilhado_com_prefixo(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.guardar_nomes({"qobuz:album:abc123": "Artista — Título", "tidal:album:111": "Outro"})
    fila.guardar_nome("qobuz:album:abc123", "")  # vazio nunca apaga
    assert fila.nome_do_link(Q1) == "Artista — Título"
    assert fila.nome_do_link(T1) == "Outro"
    # Slug do Qobuz é o plano B sem rede; Tidal sem cache fica sem nome.
    assert fila.nome_do_link("https://www.qobuz.com/br-pt/album/esu-baixo/xyz") == "Esu Baixo"
    assert fila.nome_do_link(T2) == ""


def test_andamento_ao_vivo_expira(tmp_path):
    agora = [2000.0]
    fila = FilaCompartilhada(str(tmp_path / "fila"), relogio=lambda: agora[0])
    fila.gravar_andamento("Fila 1/3 · [ TIDAL · ÁLBUM ] 111", "Nome", programa="tidal", posicao="1/3")
    dados = fila.ler_andamento()
    assert dados["posicao"] == "1/3" and dados["programa"] == "tidal"
    agora[0] = 2031.0
    assert fila.ler_andamento() is None
    fila.limpar_andamento()


# --- consumidor síncrono --------------------------------------------------------


def test_consumidor_ordem_global_e_adicao_durante_a_rodada(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar_varios([T1, Q1])
    vistos = []

    def baixar(item, indice, total):
        vistos.append((item.link, indice, total))
        if indice == 1:
            fila.adicionar(Q2)  # entra na mesma rodada
        return 0

    resultado = consumir_sincrono(baixar, fila)
    assert [v[0] for v in vistos] == [T1, Q1, Q2]
    assert vistos[0][1:] == (1, 2)
    assert vistos[-1][1:] == (3, 3)
    assert resultado.ok and len(resultado.concluidos) == 3
    assert fila.todos() == []
    assert not fila.esta_ativo()


def test_consumidor_falha_motivo_repetir_e_segue(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar_varios([Q1, T1])

    def baixar(item, indice, total):
        return 3 if item.programa == "qobuz" else 0

    resultado = consumir_sincrono(baixar, fila, motivo_falha=lambda item, codigo: f"motivo {codigo}")
    assert resultado.codigo == 3
    assert [i.link for i in resultado.falharam] == [Q1]
    falho = fila.falhos()[0]
    assert falho.erro == "motivo 3" and falho.tentativas == 1
    assert fila.repetir() == 1
    assert consumir_sincrono(lambda i, a, b: 0, fila).ok


def test_consumidor_ocupado_e_ctrl_c_devolve(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar_varios([Q1, T1])
    outra = FilaCompartilhada(str(tmp_path / "fila"))
    outra.adquirir_ativo()  # outra rodada em execução
    with pytest.raises(FilaOcupada, match="Outro download da fila já está rodando"):
        consumir_sincrono(lambda i, a, b: 0, fila)
    outra.limpar_ativo()

    def interrompe(item, indice, total):
        raise KeyboardInterrupt

    resultado = consumir_sincrono(interrompe, fila)
    assert resultado.cancelado and resultado.codigo == 130
    assert [i.estado for i in fila.todos()] == ["pendente", "pendente"]
    assert not fila.esta_ativo()


def test_consumidor_recupera_andamento_orfao(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(Q1)
    fila.reivindicar()  # comando morreu no meio: .andamento órfão
    resultado = consumir_sincrono(lambda i, a, b: 0, fila)
    assert resultado.ok and fila.todos() == []


def test_consumidor_assincrono_problemas_e_cancelamento(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar_varios([Q1, T1])
    contador = [0]

    async def baixar(item, indice, total):
        if item.programa == "qobuz":
            contador[0] += 1  # faixa falhou dentro do link
        return 0

    resultado = asyncio.run(consumir(baixar, fila, problemas=lambda: contador[0], batimento=60))
    assert [i.link for i in resultado.falharam] == [Q1]
    assert fila.falhos()[0].erro == "faixas com falha ou álbum incompleto"

    fila.repetir()

    async def cancela(item, indice, total):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(consumir(cancela, fila, batimento=60))
    assert fila.todos()[0].estado == "pendente"


def test_consumidor_somente_iniciais_direto_sem_consumir_pendentes(tmp_path):
    # Download direto do Atalho: só os iniciais, na ordem dada;
    # pendente (inclusive o que entrar durante) nunca é reivindicado
    # nem contado no total i/N. Sucesso não enfileira, falha registra.
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(T2)  # pendente alheio
    vistos = []

    def baixar(item, indice, total):
        vistos.append((item.link, indice, total))
        if indice == 1:
            fila.adicionar(Q2)  # entra durante: fica p/ a fila, não p/ o direto
        return 1 if item.link == T1 else 0

    iniciais = [
        Item(nome="", caminho="", link=Q1, programa="qobuz"),
        Item(nome="", caminho="", link=T1, programa="tidal", flags=["--nomeado"]),
    ]
    resultado = consumir_sincrono(
        baixar, fila, iniciais=iniciais, somente_iniciais=True, motivo_falha=lambda i, c: "rede caiu"
    )
    assert vistos == [(Q1, 1, 2), (T1, 2, 2)]
    assert [i.link for i in resultado.concluidos] == [Q1]
    assert [i.link for i in resultado.falharam] == [T1]
    assert [i.link for i in fila.pendentes()] == [T2, Q2]  # intocados
    falhos = fila.falhos()
    assert len(falhos) == 1 and falhos[0].flags == ["--nomeado"] and falhos[0].erro == "rede caiu"
    assert not fila.esta_ativo()


def test_consumidor_assincrono_somente_iniciais_paridade(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(T2)
    vistos = []

    async def baixar(item, indice, total):
        vistos.append((item.link, indice, total))
        return 0

    iniciais = [Item(nome="", caminho="", link=Q1, programa="qobuz")]
    resultado = asyncio.run(consumir(baixar, fila, iniciais=iniciais, somente_iniciais=True, batimento=60))
    assert resultado.ok and vistos == [(Q1, 1, 1)]
    assert [i.link for i in fila.pendentes()] == [T2]
    assert fila.falhos() == []


def test_registrar_falho_sem_duplicar_e_instrucao_inteira(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    instrucao = "tidal-dl-ultra não instalado: rode `pip install -U tidal-dl-ultra` e depois `udl retry`"
    registrado = fila.registrar_falho(T1, instrucao, programa="tidal", nome="Artista — Disco")
    assert registrado is not None and registrado.estado == "falhou"
    assert "pip install -U tidal-dl-ultra" in registrado.erro
    # De novo: atualiza o mesmo item, tentativas somam, sem duplicata.
    de_novo = fila.registrar_falho(T1, "rede caiu", programa="tidal")
    assert de_novo is not None and de_novo.nome == registrado.nome
    assert len(fila.falhos()) == 1 and fila.falhos()[0].tentativas == 2
    assert fila.falhos()[0].nome_aprendido == "Artista — Disco"  # vazio não apaga
    # Já pendente: continua pendente, nenhum .falhou duplicado nasce.
    fila.adicionar(Q1)
    pendente = fila.registrar_falho(Q1, "rede caiu", programa="qobuz", nome="Artista Qobuz — Disco")
    assert pendente is not None and pendente.estado == "pendente"
    assert [i.link for i in fila.pendentes()] == [Q1]
    assert len(fila.falhos()) == 1


# --- migração -------------------------------------------------------------------


def _item_antigo(pasta, instante_ns, link, sufixo=".link", motivo=""):
    pasta.mkdir(parents=True, exist_ok=True)
    nome = f"{instante_ns:020d}-{'b' * 32}{sufixo}"
    (pasta / nome).write_text(link + ("\n" + motivo if motivo else "") + "\n", encoding="utf-8")
    return pasta / nome


def test_migracao_funde_tres_filas_na_ordem_de_chegada(tmp_path, monkeypatch):
    config = tmp_path / "config"
    irmaos = tmp_path / "irmaos"
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config))
    monkeypatch.setenv("CONFIG_DIR", str(irmaos))
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    base = 1_700_000_000_000_000_000
    # Tidal (perfil casa) chegou primeiro, depois Qobuz falho, depois udl.
    _item_antigo(irmaos / "tidal-dl" / "perfis" / "casa" / "fila", base, T1)
    _item_antigo(irmaos / "qobuz-dl" / "fila", base + 2_000_000_000, Q1, ".falhou", "rede caiu")
    _item_antigo(irmaos / "qobuz-dl" / "fila", base + 3_000_000_000, Q2, ".andamento")
    (irmaos / "qobuz-dl" / "fila" / "nomes.json").write_text(
        json.dumps({"album:abc123": "Artista — Título"}), encoding="utf-8"
    )
    config.mkdir(parents=True)
    fila_json = config / "fila.json"
    fila_json.write_text(
        json.dumps(
            [
                {
                    "id": "x1",
                    "referencia": T2,
                    "flags": ["--multi-tags"],
                    "tentativas": 2,
                    "ultimo_erro": 3,
                    "perfil": "trabalho",
                },
                {"id": "x2", "referencia": Q1, "flags": []},  # duplicado do Qobuz
            ]
        ),
        encoding="utf-8",
    )
    os.utime(fila_json, (base / 1e9 + 10, base / 1e9 + 10))

    fila = FilaCompartilhada()  # primeira execução: migra sozinha
    itens = fila.todos()
    assert [i.link for i in itens] == [T1, Q1, Q2, T2]
    assert itens[0].perfil == "casa" and itens[0].programa == "tidal"
    assert itens[1].estado == "falhou" and itens[1].erro == "rede caiu"
    assert itens[2].estado == "pendente"  # .andamento órfão voltou
    assert itens[3].flags == ["--multi-tags"] and itens[3].tentativas == 2
    assert itens[3].perfil == "trabalho" and itens[3].estado == "falhou"
    assert fila.nome_do_link(Q1) == "Artista — Título"
    # Backup marcado, nada apagado nas fontes.
    assert (irmaos / "qobuz-dl" / "fila" / "MIGRADA.txt").exists()
    assert (config / "fila.json.migracao.json.txt").exists()
    assert fila_json.exists()

    # Idempotente: rodar de novo não duplica nem ressuscita concluído.
    consumir_sincrono(lambda i, a, b: 0, FilaCompartilhada())
    assert [i.link for i in FilaCompartilhada().todos()] == [Q1, T2]  # só os falhos
    relatorio = FilaCompartilhada().migrar()
    assert relatorio["importados"] == 0
    assert [i.link for i in FilaCompartilhada().todos()] == [Q1, T2]

    # Versão antiga grava item novo na fila velha: próxima leitura importa.
    _item_antigo(irmaos / "tidal-dl" / "fila", base + 20_000_000_000, "https://tidal.com/track/999")
    itens = FilaCompartilhada().todos()
    assert itens[-1].link == "https://tidal.com/track/999"


def test_migracao_so_sem_consumidor_ativo(tmp_path, monkeypatch):
    config = tmp_path / "config"
    irmaos = tmp_path / "irmaos"
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config))
    monkeypatch.setenv("CONFIG_DIR", str(irmaos))
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    _item_antigo(irmaos / "qobuz-dl" / "fila", 1_700_000_000_000_000_000, Q1)
    fila = FilaCompartilhada()
    outra = FilaCompartilhada()
    outra.adquirir_ativo()  # consumidor rodando: migração espera
    assert fila.todos() == []
    outra.limpar_ativo()
    assert [i.link for i in FilaCompartilhada().todos()] == [Q1]


def test_fontes_migracao_descobre_perfis_e_variavel_antiga(tmp_path, monkeypatch):
    irmaos = tmp_path / "irmaos"
    (irmaos / "tidal-dl" / "perfis" / "casa" / "fila").mkdir(parents=True)
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CONFIG_DIR", str(irmaos))
    monkeypatch.delenv("ULTRA_DL_FILA_DIR", raising=False)
    monkeypatch.setenv("QOBUZ_DL_FILA_DIR", str(tmp_path / "qobuz-velha"))
    monkeypatch.delenv("TIDAL_DL_FILA_DIR", raising=False)
    fontes = fontes_migracao()
    caminhos = {(f["tipo"], f["caminho"], f["perfil"]) for f in fontes}
    # A variável antiga é o próprio destino compartilhado: não é fonte.
    assert diretorio_padrao() == str(tmp_path / "qobuz-velha")
    assert all(f["caminho"] != str(tmp_path / "qobuz-velha") for f in fontes)
    assert ("pasta", str(irmaos / "tidal-dl" / "perfis" / "casa" / "fila"), "casa") in caminhos
    assert any(f["tipo"] == "udl" and f["caminho"].endswith("fila.json") for f in fontes)


# --- porta leve (python3 -m ultra_core.fila) --------------------------------------


def test_porta_leve_acoes(tmp_path, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("adicionar", [Q1, T1], fila, perfil="casa") == 0
    saida = capsys.readouterr().out
    assert "Na fila: posição 1" in saida and "[ QOBUZ · ÁLBUM ]" in saida
    assert executar("adicionar", ["https://exemplo.com/x"], fila) == 2
    capsys.readouterr()
    assert executar("listar", (), fila) == 0
    saida = capsys.readouterr().out
    assert "Fila: 2 esperando" in saida and "perfil casa" in saida
    assert executar("nome", [T1], fila) == 0
    assert "[ TIDAL · ÁLBUM ] 111" in capsys.readouterr().out
    assert executar("remover", ["1"], fila) == 0
    capsys.readouterr()
    assert executar("limpar", ["pendentes"], fila) == 0
    assert fila.todos() == []
    assert executar("inventada", (), fila) == 2
    assert executar("listar", ["extra"], fila) == 2


def test_modulo_leve_main(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ULTRA_DL_FILA_DIR", str(tmp_path / "fila"))
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "irmaos"))
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    assert fila_core.main(["adicionar", Q1]) == 0
    assert fila_core.main(["listar"]) == 0
    assert "1 esperando" in capsys.readouterr().out
    assert fila_core.main(["limpar", "tudo"]) == 0


# --- udl: fila e @fila --------------------------------------------------------------


def test_udl_fila_completa(ambiente, capsys):
    assert main(["fila", "adicionar", Q1, T1]) == 0
    assert "fila compartilhada (total 2)" in capsys.readouterr().out
    assert main(["fila", "listar"]) == 0
    saida = capsys.readouterr().out
    assert "FILA COMPARTILHADA" in saida and "qobuz:" in saida and "tidal:" in saida
    assert main(["fila", "nome", Q1]) == 0
    assert "[ QOBUZ · ÁLBUM ]" in capsys.readouterr().out
    assert main(["fila", "baixar"]) == 0
    assert "2 link(s) baixados" in capsys.readouterr().out
    feitas = chamadas(ambiente)
    assert [c[0] for c in feitas] == ["qdl", "tdl"]
    assert feitas[0][-2:] == ["1", "1/2"]  # sessão externa + posição
    assert feitas[1][-2:] == ["1", "2/2"]
    assert main(["fila", "listar"]) == 0
    assert "vazia" in capsys.readouterr().out


def test_udl_dl_atalho_fila_agrega_json_e_resumo(ambiente, capsys):
    assert main(["fila", "adicionar", T1, Q1]) == 0
    capsys.readouterr()
    assert main(["dl", "--atalho", "--atalho-json", "@fila"]) == 0
    saida = capsys.readouterr().out
    assert "resumo do link" not in saida  # resumo do dono suprimido
    assert "✓ Fila: 2 link(s) baixados" in saida
    assert "[ TIDAL · ÁLBUM ]" in saida and "[ QOBUZ · ÁLBUM ]" in saida
    agregado = json.loads(saida.strip().splitlines()[-1])
    assert agregado["ok"] is True
    assert agregado["links"] == 2 and agregado["albuns"] == 2 and agregado["novas"] == 4
    feitas = chamadas(ambiente)
    assert all("--atalho" in c and "--atalho-json" in c for c in feitas)
    assert [c[-1] for c in feitas] == ["1/2", "2/2"]


def test_udl_dl_link_mais_fila_e_rodar_apelido(ambiente, capsys):
    assert main(["fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    assert main(["dl", T1, "@fila"]) == 0
    capsys.readouterr()
    assert [c[0] for c in chamadas(ambiente)] == ["tdl", "qdl"]  # direto, depois a fila
    assert main(["fila", "adicionar", T2]) == 0
    capsys.readouterr()
    assert main(["fila", "rodar"]) == 0  # apelido de baixar
    capsys.readouterr()
    assert chamadas(ambiente)[-1][0] == "tdl"


def test_udl_fila_perfil_gravado_vai_na_delegacao(ambiente, capsys):
    assert main(["config", "set", "--perfil", "casa", "accent_color", "1;2;3"]) == 0
    capsys.readouterr()
    assert main(["--perfil", "casa", "fila", "adicionar", T1]) == 0
    capsys.readouterr()
    assert main(["fila", "baixar"]) == 0
    capsys.readouterr()
    feita = chamadas(ambiente)[0]
    assert "--perfil" in feita and "casa" in feita


def test_udl_fila_programa_ausente_falha_e_segue(ambiente, capsys, monkeypatch):
    # Só o qdl existe: o item do Tidal falha com instrução e o do Qobuz baixa.
    monkeypatch.setenv("ULTRA_DL_TIDAL_CMD", "/nao/existe/tdl")
    assert main(["fila", "adicionar", T1, Q1]) == 0
    capsys.readouterr()
    assert main(["fila", "baixar"]) == 1
    saida = capsys.readouterr()
    assert "1 falharam" in saida.out
    assert [c[0] for c in chamadas(ambiente)] == ["qdl"]
    itens = fila_compat.ler()
    assert len(itens) == 1 and itens[0]["estado"] == "falhou"
    assert "pip install" in itens[0]["erro"] or "não está instalado" in itens[0]["erro"]
    assert main(["fila", "repetir"]) == 0
    assert "1 link(s) voltaram" in capsys.readouterr().out


def test_udl_fila_ocupada_avisa_e_sai(ambiente, capsys):
    assert main(["fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    rodando = FilaCompartilhada()
    rodando.adquirir_ativo()
    try:
        assert main(["fila", "baixar"]) == 0
        assert "Outro download da fila já está rodando" in capsys.readouterr().out
        assert chamadas(ambiente) == []
    finally:
        rodando.limpar_ativo()


def test_porta_leve_baixar_delega(ambiente, capsys, tmp_path):
    fila = FilaCompartilhada()
    fila.adicionar_varios([Q1, T1])
    assert executar("baixar", ["--atalho", "--atalho-json"], fila) == 0
    saida = capsys.readouterr().out
    assert "✓ Fila: 2 link(s) baixados" in saida
    assert [c[0] for c in chamadas(ambiente)] == ["qdl", "tdl"]


# --- compatibilidade orquestrador.fila ----------------------------------------------


def test_compat_sobre_fila_compartilhada(ambiente):
    assert fila_compat.adicionar([Q1, T1], ["--multi-tags"]) == 2
    itens = fila_compat.ler()
    assert [i["referencia"] for i in itens] == [Q1, T1]
    assert itens[0]["programa"] == "qobuz" and itens[0]["flags"] == ["--multi-tags"]
    fila_compat.adicionar([Q2], [])
    fila_compat.concluir(itens)  # adição concorrente sobrevive
    assert [i["referencia"] for i in fila_compat.ler()] == [Q2]
    totais = fila_compat.registrar_falhas([(fila_compat.ler()[0], 7)], quantidade=2)
    assert totais == [2]
    assert fila_compat.ler()[0]["estado"] == "falhou"
    assert fila_compat.remover(1)["referencia"] == Q2
    assert fila_compat.limpar() == 0


def test_compat_legado_caminho_json(tmp_path):
    caminho = str(tmp_path / "fila.json")
    assert fila_compat.adicionar([Q1], [], caminho, em="qobuz") == 1
    itens = fila_compat.ler(caminho)
    assert itens[0]["referencia"] == Q1 and itens[0]["em"] == "qobuz"
    assert fila_compat.registrar_falha(itens[0], 3, caminho) == 1
    fila_compat.concluir(itens, caminho)
    assert fila_compat.ler(caminho) == []


def test_doctor_mostra_fila_compartilhada(ambiente, capsys):
    assert main(["fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    assert main(["doctor", "--json"]) == 0
    dados = json.loads(capsys.readouterr().out)
    assert dados["fila"]["itens"] == 1
    assert dados["fila"]["pendentes"] == 1
    assert dados["fila"]["pasta"].endswith("fila")


def test_batimento_durante_delegacao(ambiente, monkeypatch):
    # Executor acorda para o batimento enquanto o filho roda (sem thread).
    from ultra_core.orquestrador import programas

    batidas = []
    codigo, saida, _erro = programas.executar_capturado(
        # Folga p/ o Windows/Python 3.10: communicate(timeout) pode
        # acordar tarde e o filho terminar antes da 2ª batida com
        # sono curto (falha real no CI cross-platform do #129).
        [sys.executable, "-c", "import time; time.sleep(1.2); print('ok')"],
        timeout=10,
        batimento=lambda: batidas.append(time.time()),
        intervalo_batimento=0.1,
    )
    assert codigo == 0 and "ok" in saida
    assert len(batidas) >= 2


# --- regressões do review (devin PR #50) ---------------------------------------


def test_dl_fila_help_nao_apaga_a_fila(ambiente, capsys):
    assert main(["fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    assert main(["dl", "@fila", "--help"]) == 0
    capsys.readouterr()
    assert chamadas(ambiente) == []  # nada foi delegado
    assert len(fila_compat.ler()) == 1  # item continua na fila


def test_flag_help_guardada_no_item_nao_conclui_sem_baixar(ambiente, capsys):
    assert main(["fila", "adicionar", Q1, "--help"]) == 0
    capsys.readouterr()
    assert main(["fila", "baixar"]) == 2
    capsys.readouterr()
    assert chamadas(ambiente) == []
    itens = fila_compat.ler()
    assert len(itens) == 1 and itens[0]["estado"] == "falhou"


def test_ultimo_orfao_nao_e_fila_vazia(ambiente, capsys):
    fila = FilaCompartilhada()
    fila.adicionar(Q1)
    fila.reivindicar()  # processo morreu no único download
    assert main(["fila", "baixar"]) == 0
    assert "1 link(s) baixados" in capsys.readouterr().out
    assert fila_compat.ler() == []


def test_posse_da_marca_ativo(tmp_path):
    pasta = str(tmp_path / "fila")
    uma, outra = FilaCompartilhada(pasta), FilaCompartilhada(pasta)
    uma.adquirir_ativo()
    with pytest.raises(FilaOcupada):
        outra.adquirir_ativo()
    outra.marcar_ativo()  # não rouba a marca da rodada alheia
    outra.limpar_ativo()  # nem limpa
    assert uma.esta_ativo() and uma._sou_dono_ativo()
    uma.limpar_ativo()
    assert not uma.esta_ativo()
    outra.adquirir_ativo()  # livre: outra rodada assume
    assert outra._sou_dono_ativo()


def test_segunda_rodada_durante_preparacao_nao_entra(tmp_path, monkeypatch):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(Q1)
    outra = FilaCompartilhada(str(tmp_path / "fila"))
    original = fila.recuperar_andamento

    def recuperar_e_tentar_entrar():
        with pytest.raises(FilaOcupada):
            consumir_sincrono(lambda i, a, b: 0, outra)
        return original()

    monkeypatch.setattr(fila, "recuperar_andamento", recuperar_e_tentar_entrar)
    assert consumir_sincrono(lambda i, a, b: 0, fila).ok


def test_backoff_renova_marca_ativo(ambiente, capsys, monkeypatch):
    assert main(["fila", "adicionar", Q1, "--falhar"]) == 0
    capsys.readouterr()
    marcas = []
    original = FilaCompartilhada.marcar_ativo

    def contar(self):
        marcas.append(1)
        return original(self)

    monkeypatch.setattr(FilaCompartilhada, "marcar_ativo", contar)
    monkeypatch.setattr("ultra_core.orquestrador.consumo.time.sleep", lambda _s: None)
    assert main(["fila", "baixar", "--tentativas", "2", "--espera", "60"]) == 3
    capsys.readouterr()
    # Espera de 60 s em pedaços de 5 s: marca renovada durante o backoff.
    assert len(marcas) >= 12


def test_migracao_id_e_isrc_com_padrao_do_config(tmp_path, monkeypatch):
    config = tmp_path / "config"
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "irmaos"))
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    config.mkdir(parents=True)
    (config / "config.ini").write_text("[geral]\nid_padrao = tidal\nisrc_padrao = qobuz\n", encoding="utf-8")
    (config / "fila.json").write_text(
        json.dumps(
            [
                {"id": "a1", "referencia": "417186058", "flags": []},
                {"id": "a2", "referencia": "BRXXX2600001", "flags": []},
                {"id": "a3", "referencia": "sem-dono!!", "flags": []},
            ]
        ),
        encoding="utf-8",
    )
    fila = FilaCompartilhada()
    itens = fila.todos()
    # Sem --em e sem perfil gravado: migra sem dono; o catálogo só
    # resolve na rodada de download, pelo padrão do perfil dela.
    assert [(i.link, i.programa) for i in itens] == [
        ("417186058", ""),
        ("BRXXX2600001", ""),
    ]
    from ultra_core.orquestrador.config import ler_config
    from ultra_core.orquestrador.consumo import resolver_dono

    config = ler_config()
    assert [resolver_dono(config, i) for i in itens] == ["tidal", "qobuz"]
    # Sem dono: pendência exposta e não marcada como importada.
    relatorio = FilaCompartilhada().migrar()
    assert relatorio["ignorados"] == 1


def test_migracao_pedido_novo_do_mesmo_link_importa(tmp_path, monkeypatch):
    config = tmp_path / "config"
    irmaos = tmp_path / "irmaos"
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config))
    monkeypatch.setenv("CONFIG_DIR", str(irmaos))
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    pasta_antiga = irmaos / "qobuz-dl" / "fila"
    _item_antigo(pasta_antiga, 1_700_000_000_000_000_000, Q1)
    assert [i.link for i in FilaCompartilhada().todos()] == [Q1]
    consumir_sincrono(lambda i, a, b: 0, FilaCompartilhada())
    assert FilaCompartilhada().todos() == []
    # Versão antiga pede o mesmo álbum de novo: entrada nova importa.
    _item_antigo(pasta_antiga, 1_700_000_100_000_000_000, Q1)
    assert [i.link for i in FilaCompartilhada().todos()] == [Q1]


def test_delegacao_normaliza_prefixo_e_url_sem_esquema(ambiente, capsys):
    assert main(["fila", "adicionar", "tidal:417186058", "qobuz.com/album/abc123"]) == 0
    capsys.readouterr()
    assert main(["fila", "baixar"]) == 0
    capsys.readouterr()
    feitas = chamadas(ambiente)
    assert feitas[0][1:3] == ["dl", "417186058"]  # prefixo sai
    assert feitas[1][1:3] == ["dl", "https://qobuz.com/album/abc123"]


def test_repetir_grava_antes_de_publicar_pendente(tmp_path, monkeypatch):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(Q1)
    item = fila.reivindicar()
    fila.falhar(item, "rede caiu")
    ordem = []
    gravar, mover = fila._gravar_item, fila._mover
    monkeypatch.setattr(fila, "_gravar_item", lambda i: (ordem.append("gravar"), gravar(i))[1])
    monkeypatch.setattr(fila, "_mover", lambda i, e: (ordem.append("mover"), mover(i, e))[1])
    assert fila.repetir() == 1
    assert ordem == ["gravar", "mover"]
    assert fila.todos()[0].erro == ""


def test_migracao_id_respeita_perfil_ativo(tmp_path, monkeypatch, capsys):
    config = tmp_path / "config"
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "irmaos"))
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    config.mkdir(parents=True)
    (config / "config.ini").write_text(
        "[geral]\nid_padrao = qobuz\n\n[perfil:viagem]\nid_padrao = tidal\n",
        encoding="utf-8",
    )
    (config / "fila.json").write_text(
        json.dumps([{"id": "a1", "referencia": "417186058", "flags": []}]),
        encoding="utf-8",
    )
    # Listar com perfil não fixa o catálogo: item migra sem dono e
    # cada rodada resolve pelo padrão do seu perfil.
    assert main(["--perfil", "viagem", "fila", "listar"]) == 0
    capsys.readouterr()
    itens = FilaCompartilhada().todos()
    assert [(i.link, i.programa) for i in itens] == [("417186058", "")]
    from ultra_core.orquestrador.config import ler_config
    from ultra_core.orquestrador.consumo import resolver_dono

    assert resolver_dono(ler_config("viagem"), itens[0]) == "tidal"
    assert resolver_dono(ler_config(), itens[0]) == "qobuz"
    # Simulação com viagem também não grava dono.
    assert main(["--perfil", "viagem", "fila", "baixar", "--simular"]) == 0
    capsys.readouterr()
    assert FilaCompartilhada().todos()[0].programa == ""
    # Módulo leve: --perfil explícito vence o ambiente na rodada.
    monkeypatch.setenv("ULTRA_DL_PERFIL", "viagem")
    from ultra_core.fila import main as fila_main

    assert fila_main(["--perfil", "viagem", "listar"]) == 0
    capsys.readouterr()
    assert FilaCompartilhada().todos()[0].programa == ""


def test_migracao_url_sem_esquema_mantem_dono_e_dedup(tmp_path, monkeypatch):
    config = tmp_path / "config"
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "irmaos"))
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    config.mkdir(parents=True)
    (config / "fila.json").write_text(
        json.dumps(
            [
                {"id": "a1", "referencia": "play.qobuz.com/album/abc123", "flags": []},
                {"id": "a2", "referencia": "play.qobuz.com/album/abc123", "em": "qobuz", "flags": []},
            ]
        ),
        encoding="utf-8",
    )
    itens = FilaCompartilhada().todos()
    assert len(itens) == 1 and itens[0].programa == "qobuz"


def test_rodada_dedup_id_sem_dono_com_em(ambiente, capsys, tmp_path):
    config_dir = tmp_path / "config"
    config_dir.mkdir(exist_ok=True)
    (config_dir / "config.ini").write_text("[geral]\nid_padrao = tidal\n", encoding="utf-8")
    (config_dir / "fila.json").write_text(
        json.dumps(
            [
                {"id": "a1", "referencia": "417186058", "flags": []},
                {"id": "a2", "referencia": "417186058", "em": "tidal", "flags": []},
            ]
        ),
        encoding="utf-8",
    )
    assert main(["fila", "baixar"]) == 0
    capsys.readouterr()
    feitas = chamadas(ambiente)
    assert len(feitas) == 1 and feitas[0][1:3] == ["dl", "417186058"]
    assert fila_compat.ler() == []


def test_rodada_dedup_respeita_perfil_e_flags(ambiente, capsys, tmp_path):
    config_dir = tmp_path / "config"
    config_dir.mkdir(exist_ok=True)
    (config_dir / "config.ini").write_text("[perfil:casa]\n\n[perfil:viagem]\n", encoding="utf-8")
    assert main(["--perfil", "casa", "fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    # Mesmo link direto com outro perfil: pedido da fila não some.
    assert main(["--perfil", "viagem", "dl", Q1, "@fila"]) == 0
    capsys.readouterr()
    assert len(chamadas(ambiente)) == 2
    # Mesmo perfil e mesmas opções: duplicata equivalente pula.
    assert main(["--perfil", "casa", "fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    assert main(["--perfil", "casa", "dl", Q1, "@fila"]) == 0
    capsys.readouterr()
    assert len(chamadas(ambiente)) == 3
    # Flags diferentes também são outro pedido.
    assert main(["fila", "adicionar", Q1, "--qualidade", "mp3"]) == 0
    capsys.readouterr()
    assert main(["dl", Q1, "@fila"]) == 0
    capsys.readouterr()
    assert len(chamadas(ambiente)) == 5


def test_rodada_perfil_sem_perfil_e_com_perfil_executa_no_perfil(ambiente, capsys, tmp_path):
    # Devin PR #65 rodada 2 (1): mesmo link enfileirado sem perfil e
    # com perfil casa; baixar com --perfil casa rodava o primeiro
    # SEM repassar o perfil ao dono e a dedup da rodada removia o
    # pedido casa como concluído sem executar no perfil dele.
    config_dir = tmp_path / "config"
    config_dir.mkdir(exist_ok=True)
    (config_dir / "config.ini").write_text("[perfil:casa]\n", encoding="utf-8")
    assert main(["fila", "adicionar", Q1]) == 0
    assert main(["--perfil", "casa", "fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    assert main(["--perfil", "casa", "fila", "baixar"]) == 0
    capsys.readouterr()
    feitas = chamadas(ambiente)
    # Um destino efetivo só (casa), executado uma vez NO perfil casa:
    # o segundo é duplicata do que realmente baixou, nada some sem
    # executar no perfil pedido.
    assert len(feitas) == 1
    assert feitas[0][feitas[0].index("--perfil") + 1] == "casa"
    assert FilaCompartilhada().todos() == []
    # Ordem inversa (casa primeiro, sem perfil depois): idem.
    assert main(["--perfil", "casa", "fila", "adicionar", Q1]) == 0
    assert main(["fila", "adicionar", Q1]) == 0
    capsys.readouterr()
    assert main(["--perfil", "casa", "fila", "baixar"]) == 0
    capsys.readouterr()
    feitas = chamadas(ambiente)
    assert len(feitas) == 2
    assert feitas[1][feitas[1].index("--perfil") + 1] == "casa"
    assert FilaCompartilhada().todos() == []


def test_pedido_mesmo_link_outro_perfil_ou_flags_nao_mescla(tmp_path):
    # Devin PR #65: identidade efetiva é catálogo+referência, perfil
    # e flags -- mesmo link com opções diferentes é outro pedido.
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    pendente = fila.adicionar(T1, perfil="casa", flags=["--qualidade", "alta"])
    assert pendente.resultado == "novo"
    # Direto sem perfil/flags falha: NÃO associa ao pendente casa
    # (incompatível impediria o retry / baixaria com opção errada);
    # cria o .falhou próprio, pendente intocado.
    registrado = fila.registrar_falho(T1, "rede caiu", programa="tidal")
    assert registrado is not None and registrado.estado == "falhou"
    assert registrado.perfil == "" and registrado.flags == []
    assert [(i.perfil, i.estado) for i in fila.todos()] == [("casa", "pendente"), ("", "falhou")]
    # Direto com outras flags também é pedido distinto do falho acima.
    outro = fila.registrar_falho(T1, "rede caiu", programa="tidal", flags=["--multi-tags"])
    assert outro is not None and outro.estado == "falhou" and outro.flags == ["--multi-tags"]
    assert len(fila.falhos()) == 2
    # Mesmo pedido de novo atualiza o mesmo falho, sem mesclar perfil.
    de_novo = fila.registrar_falho(T1, "rede caiu de novo", programa="tidal")
    assert de_novo is not None and de_novo.nome == registrado.nome and de_novo.perfil == ""
    assert len(fila.falhos()) == 2
    # Adicionar também dedup pela identidade: outro perfil entra,
    # mesmo pedido repete, falho compatível volta a pendente.
    assert fila.adicionar(T1, perfil="trabalho").resultado == "novo"
    assert fila.adicionar(T1, perfil="casa", flags=["--qualidade", "alta"]).resultado == "repetido"
    assert fila.adicionar(T1).resultado == "novo"  # falho sem perfil volta
    estados = {(i.perfil, tuple(i.flags)): i.estado for i in fila.todos()}
    assert estados[("", ())] == "pendente"
    assert estados[("", ("--multi-tags",))] == "falhou"  # distinto continua falho


def test_guardar_detalhe_playlist_um_item_preserva_nome_conhecido(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    playlist = "https://tidal.com/playlist/uuid-9"
    fila.guardar_nome("tidal:playlist:uuid-9", "Dona — Mix")
    fila.adicionar(playlist)
    item = fila.pendentes()[0]
    # Detalhe montado sem o tipo do link: nome_link é o álbum único.
    fila.guardar_detalhe(
        item,
        {
            "nome": "Artista — Álbum",
            "nomes": ["Artista — Álbum"],
            "nome_link": "Artista — Álbum",
            "prontas": 10,
            "total": 10,
        },
    )
    assert fila.nome_cache(playlist, "tidal") == "Dona — Mix"
    assert fila.pendentes()[0].nome_aprendido == ""
    # Nome próprio da playlist (raiz) aprende normalmente.
    fila.guardar_detalhe(
        item,
        {
            "nome": "Dona — Mix Novo",
            "nomes": ["Dona — Mix Novo", "Artista — Álbum"],
            "nome_link": "Dona — Mix Novo",
            "nome_link_origem": "raiz",
        },
    )
    assert fila.nome_cache(playlist, "tidal") == "Dona — Mix Novo"


def test_guardar_detalhe_mix_um_item_preserva_nome_conhecido(tmp_path):
    # Paridade playlist: mix sem nome na raiz não aprende o álbum de
    # dentro como nome do link; nome próprio (raiz) aprende.
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    mix = "https://tidal.com/browse/mix/uuid-9"
    fila.guardar_nome("tidal:mix:uuid-9", "Meu Mix Diário")
    fila.adicionar(mix)
    item = fila.pendentes()[0]
    fila.guardar_detalhe(
        item,
        {
            "nome": "Artista — Álbum",
            "nomes": ["Artista — Álbum"],
            "nome_link": "Artista — Álbum",
            "prontas": 10,
            "total": 10,
        },
    )
    assert fila.nome_cache(mix, "tidal") == "Meu Mix Diário"
    assert fila.pendentes()[0].nome_aprendido == ""
    fila.guardar_detalhe(
        item,
        {
            "nome": "Meu Mix Novo",
            "nomes": ["Meu Mix Novo", "Artista — Álbum"],
            "nome_link": "Meu Mix Novo",
            "nome_link_origem": "raiz",
        },
    )
    assert fila.nome_cache("https://tidal.com/mix/uuid-9", "tidal") == "Meu Mix Novo"
    # Item já gravado sem esquema: a proteção de coleção vale igual
    # (álbum único sem nome/tipo na raiz não vira nome do mix).
    fila.guardar_nome("tidal:mix:uuid-10", "Meu Mix")
    fila.adicionar("tidal.com/browse/mix/uuid-10")
    item_sem_esquema = next(i for i in fila.pendentes() if "uuid-10" in i.link)
    fila.guardar_detalhe(
        item_sem_esquema,
        {"nome": "Artista — Álbum", "nomes": ["Artista — Álbum"], "nome_link": "Artista — Álbum"},
    )
    assert fila.nome_cache("tidal.com/browse/mix/uuid-10", "tidal") == "Meu Mix"
    assert fila.nome_do_item(item_sem_esquema) == "Meu Mix"
