"""Nome ao adicionar/listar/nomear por qualquer porta (ultra-core).

Link sem trecho legível (``play.qobuz.com/album/<id>``) e cache vazio
não pode mostrar só o ID: o núcleo pergunta ao módulo leve do dono
(``buscar_nome`` do qobuz/tidal), grava o nome real em ``nomes.json``
compartilhado e degrada com motivo curto em texto puro pt-BR quando
não dá -- sem travar a fila, inventar nome ou vazar query/token/JSON.
Nenhum teste toca rede: o dono é falso/injetado.
"""

from __future__ import annotations

import importlib.machinery
import json
import sys
import time
import types

import pytest

from ultra_core import fila as fila_core
from ultra_core.fila import FilaCompartilhada, executar, ultimo_erro
from ultra_core.orquestrador.cli import main

Q_SEM_SLUG = "https://play.qobuz.com/album/abc123"
Q_COM_SLUG = "https://www.qobuz.com/br-pt/album/esu-baixo/xyz789"
T_SEM_NOME = "https://tidal.com/album/111"


@pytest.fixture(autouse=True)
def _isolamento(tmp_path, monkeypatch):
    monkeypatch.setenv("ULTRA_DL_FILA_SEM_MIGRACAO", "1")
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "casa"))
    for variavel in ("ULTRA_DL_FILA_REDE", "QOBUZ_DL_FILA_REDE", "TIDAL_DL_FILA_REDE"):
        monkeypatch.delenv(variavel, raising=False)


def _dono_falso(monkeypatch, programa, buscar, erro=""):
    """Instala um módulo leve falso do dono (como qobuz_dl.fila)."""
    nome_modulo = f"dono_falso_{programa}.fila"
    modulo = types.ModuleType(nome_modulo)
    modulo.__spec__ = importlib.machinery.ModuleSpec(nome_modulo, loader=None)
    modulo.buscar_nome = buscar  # type: ignore[attr-defined]
    modulo.ultimo_erro = lambda: erro  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, nome_modulo, modulo)
    monkeypatch.setitem(fila_core._MODULOS_DONO, programa, (nome_modulo,))
    return modulo


def test_adicionar_sem_slug_pergunta_ao_dono_e_grava_nomes(tmp_path, monkeypatch, capsys):
    chamadas = []

    def buscar(link, prazo):
        chamadas.append((link, prazo))
        return "Artista — Título"

    _dono_falso(monkeypatch, "qobuz", buscar)
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("adicionar", [Q_SEM_SLUG], fila) == 0
    saida = capsys.readouterr().out
    assert "[ QOBUZ · ÁLBUM ] Artista — Título" in saida
    assert "Sem o nome" not in saida
    assert chamadas and chamadas[0][0] == Q_SEM_SLUG and 0 < chamadas[0][1] <= 4.0
    gravado = json.loads((tmp_path / "fila" / "nomes.json").read_text(encoding="utf-8"))
    assert gravado == {"qobuz:album:abc123": "Artista — Título"}
    # Listar/nome seguintes reusam o cache, sem consultar de novo.
    assert executar("listar", (), fila) == 0
    assert "Artista — Título" in capsys.readouterr().out
    assert executar("nome", [Q_SEM_SLUG], fila) == 0
    assert "Artista — Título" in capsys.readouterr().out
    assert len(chamadas) == 1


def test_busca_nome_nao_excede_prazo_por_arredondamento(monkeypatch):
    """O deadline não pode crescer alguns ULPs ao subtrair monotonic."""
    instante = 252.3266819495178
    monkeypatch.setattr(fila_core.time, "monotonic", lambda: instante)
    prazos = []

    resultado = fila_core._buscar_nome_do_dono(
        Q_SEM_SLUG,
        4.0,
        lambda _link, prazo: prazos.append(prazo) or "Artista — Título",
    )

    assert resultado == "Artista — Título"
    assert prazos == [4.0]


def test_nome_tidal_sem_slug_pergunta_ao_dono(tmp_path, monkeypatch, capsys):
    _dono_falso(monkeypatch, "tidal", lambda link, prazo: "Outro — Álbum")
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("nome", [T_SEM_NOME], fila) == 0
    assert "[ TIDAL · ÁLBUM ] Outro — Álbum" in capsys.readouterr().out
    assert fila.nomes() == {"tidal:album:111": "Outro — Álbum"}


def test_nome_mix_tidal_pergunta_ao_dono_e_grava_cache_proprio(tmp_path, monkeypatch, capsys):
    # Mix (/mix/ e /browse/mix/): nome vem do dono tidal, etiqueta
    # MIX e cache tidal:mix:<id> -- adicionar/listar/nome iguais à
    # playlist, sem cair para só o ID.
    chamadas = []

    def buscar(link, prazo):
        chamadas.append(link)
        return "Meu Mix Diário"

    _dono_falso(monkeypatch, "tidal", buscar)
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("adicionar", ["https://tidal.com/browse/mix/uuid-333"], fila) == 0
    saida = capsys.readouterr().out
    assert "[ TIDAL · MIX ] Meu Mix Diário" in saida
    assert "Sem o nome" not in saida
    assert fila.nomes() == {"tidal:mix:uuid-333": "Meu Mix Diário"}
    # Outra grafia do mesmo mix reusa o cache, sem consultar de novo.
    assert executar("nome", ["https://tidal.com/mix/uuid-333"], fila) == 0
    assert "[ TIDAL · MIX ] Meu Mix Diário" in capsys.readouterr().out
    assert executar("listar", (), fila) == 0
    assert "[ TIDAL · MIX ] Meu Mix Diário" in capsys.readouterr().out
    assert len(chamadas) == 1


def test_dono_ausente_degrada_com_motivo_curto_sem_travar(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(fila_core._MODULOS_DONO, "qobuz", ("modulo_que_nao_existe_xyz.fila",))
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("adicionar", [Q_SEM_SLUG], fila) == 0
    saida = capsys.readouterr().out
    assert "[ QOBUZ · ÁLBUM ] abc123" in saida
    assert "Sem o nome: módulo do Qobuz indisponível" in saida
    assert len(fila.todos()) == 1  # a fila não travou nem perdeu o item
    assert fila.nomes() == {}


def test_falha_do_dono_motivo_sanitizado_sem_query_token_json(tmp_path, monkeypatch, capsys):
    erro = '\x1b[31mHTTP 400 {"token": "SEGREDO"} https://x.test/a?code=SEGREDO\n'
    _dono_falso(monkeypatch, "qobuz", lambda link, prazo: None, erro=erro)
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("nome", [Q_SEM_SLUG], fila) == 0
    saida = capsys.readouterr().out
    assert "Sem o nome: HTTP 400" in saida
    assert "SEGREDO" not in saida and "\x1b" not in saida and "{" not in saida


def test_dono_quebrado_e_nome_sujo_sanitizado(tmp_path, monkeypatch):
    fila = FilaCompartilhada(str(tmp_path / "fila"))

    def quebrado(link, prazo):
        raise RuntimeError("boom ?token=SEGREDO")

    assert fila.nome_do_link(Q_SEM_SLUG, buscar=quebrado) == ""
    assert "SEGREDO" not in ultimo_erro()
    nome = fila.nome_do_link(Q_SEM_SLUG, buscar=lambda link, prazo: "\x1b[31mA — B\n")
    assert nome == "A — B"
    assert fila.nomes() == {"qobuz:album:abc123": "A — B"}


def test_slug_e_so_exibicao_e_nao_bloqueia_nome_real(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    # Sem dono (buscar devolve None), slug aparece mas não vai ao cache.
    assert fila.nome_do_link(Q_COM_SLUG, buscar=lambda link, prazo: None) == "Esu Baixo"
    assert fila.nomes() == {}
    # Com dono, o nome real vence o slug e é o que fica gravado.
    assert fila.nome_do_link(Q_COM_SLUG, buscar=lambda link, prazo: "Real — Nome") == "Real — Nome"
    assert fila.nomes() == {"qobuz:album:xyz789": "Real — Nome"}


def test_nome_numerico_vale_mas_id_nao(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    playlist = "https://tidal.com/playlist/uuid-222"
    assert fila.nome_do_link(playlist, buscar=lambda link, prazo: "2026") == "2026"
    assert fila.nome_do_link(T_SEM_NOME, buscar=lambda link, prazo: "111") == ""


def test_prazo_total_curto_nao_trava(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))

    def lento(link, prazo):
        time.sleep(2)
        return "Tarde — Demais"

    inicio = time.monotonic()
    assert fila.nome_do_link(Q_SEM_SLUG, timeout=0.2, buscar=lento) == ""
    assert time.monotonic() - inicio < 1.0
    assert "tempo esgotado" in ultimo_erro()
    assert fila.nomes() == {}  # resultado tardio não é gravado


def test_orcamento_total_e_dedup_da_consulta(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    chamadas = []

    def buscar(link, prazo):
        chamadas.append(link)
        return "Artista — Título"

    nomes = fila.nomes_dos_links([Q_SEM_SLUG, Q_SEM_SLUG, T_SEM_NOME], buscar=buscar)
    assert nomes == ["Artista — Título", "Artista — Título", "Artista — Título"]
    assert len(chamadas) == 2  # repetido consulta uma vez só
    # Orçamento estourado: degrada com motivo, sem consultar.
    outra = FilaCompartilhada(str(tmp_path / "outra"))
    assert outra.nomes_dos_links([Q_SEM_SLUG], orcamento_s=0, buscar=buscar) == [""]
    assert "tempo esgotado" in ultimo_erro()


def test_rede_desligada_nao_consulta(tmp_path, monkeypatch):
    monkeypatch.setenv("ULTRA_DL_FILA_REDE", "0")
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    chamadas = []
    nome = fila.nome_do_link(Q_SEM_SLUG, buscar=lambda link, prazo: chamadas.append(link) or "X")
    assert nome == "" and chamadas == []


def test_cache_legado_sem_programa_so_vale_para_qobuz(tmp_path):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.guardar_nomes({"album:111": "Nome do Qobuz"})
    assert fila.nome_do_link("https://play.qobuz.com/album/111", rede=False) == "Nome do Qobuz"
    # O mesmo id no Tidal não herda o nome do outro serviço.
    assert fila.nome_do_link(T_SEM_NOME, rede=False) == ""


def test_listar_usa_aprendido_e_alimenta_cache(tmp_path, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(Q_SEM_SLUG)
    item = fila.todos()[0]
    fila.guardar_detalhe(item, {"nome": "Aprendido — Álbum"})
    (tmp_path / "fila" / "nomes.json").unlink(missing_ok=True)
    assert executar("listar", (), fila) == 0
    assert "Aprendido — Álbum" in capsys.readouterr().out
    assert fila.nomes() == {"qobuz:album:abc123": "Aprendido — Álbum"}


def test_udl_fila_adicionar_listar_nome_com_nome(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("ULTRA_DL_FILA_DIR", str(tmp_path / "fila"))
    monkeypatch.setenv("NO_COLOR", "1")
    _dono_falso(monkeypatch, "qobuz", lambda link, prazo: "Artista — Título")
    assert main(["fila", "adicionar", Q_SEM_SLUG]) == 0
    saida = capsys.readouterr().out
    assert "[ QOBUZ · ÁLBUM ] Artista — Título" in saida
    assert main(["fila", "listar"]) == 0
    assert "Artista — Título" in capsys.readouterr().out
    assert main(["fila", "nome", Q_SEM_SLUG]) == 0
    assert "Artista — Título" in capsys.readouterr().out


def _executavel_falso(tmp_path, corpo):
    script = tmp_path / "dono_falso.py"
    script.write_text(corpo, encoding="utf-8")
    return f'"{sys.executable}" "{script}"'


def test_reserva_executavel_quando_modulo_fora_do_interpretador(tmp_path, monkeypatch, capsys):
    # pipx em ambiente separado (devin PR #54): módulo não importa aqui,
    # mas o executável do dono responde `fila nome` em texto puro.
    monkeypatch.setitem(fila_core._MODULOS_DONO, "tidal", ("modulo_que_nao_existe_xyz.fila",))
    monkeypatch.setenv(
        "ULTRA_DL_TIDAL_CMD",
        _executavel_falso(
            tmp_path,
            "import os, sys\n"
            "assert sys.argv[1:3] == ['fila', 'nome'], sys.argv\n"
            "assert os.environ.get('ULTRA_DL_FILA_NOME_DELEGADO') == '1'\n"
            "print('[ TIDAL · ÁLBUM ] Outro — Álbum')\n",
        ),
    )
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("adicionar", [T_SEM_NOME], fila) == 0
    assert "[ TIDAL · ÁLBUM ] Outro — Álbum" in capsys.readouterr().out
    assert fila.nomes() == {"tidal:album:111": "Outro — Álbum"}


def test_reserva_executavel_degrada_com_motivo_do_dono(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(fila_core._MODULOS_DONO, "qobuz", ("modulo_que_nao_existe_xyz.fila",))
    monkeypatch.setenv(
        "ULTRA_DL_QOBUZ_CMD",
        _executavel_falso(
            tmp_path,
            "print('[ QOBUZ · ÁLBUM ] abc123')\nprint()\nprint('Sem o nome: HTTP 400 ?token=SEGREDO')\n",
        ),
    )
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("nome", [Q_SEM_SLUG], fila) == 0
    saida = capsys.readouterr().out
    assert "Sem o nome: HTTP 400" in saida and "SEGREDO" not in saida
    assert fila.nomes() == {}


def test_reserva_executavel_sem_delegacao_em_circulo(tmp_path, monkeypatch):
    monkeypatch.setitem(fila_core._MODULOS_DONO, "qobuz", ("modulo_que_nao_existe_xyz.fila",))
    monkeypatch.setenv("ULTRA_DL_FILA_NOME_DELEGADO", "1")
    monkeypatch.setenv(
        "ULTRA_DL_QOBUZ_CMD",
        _executavel_falso(tmp_path, "print('[ QOBUZ · ÁLBUM ] Não — Deve')\n"),
    )
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert fila.nome_do_link(Q_SEM_SLUG) == ""
    assert "indisponível" in ultimo_erro()


def test_item_id_sem_prefixo_usa_cache_com_programa(tmp_path, capsys):
    # Devin PR #54: ID/ISRC sem prefixo não pode perder o nome em cache.
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar("BRXXX2600001", programa="qobuz")
    fila.guardar_nome("qobuz:id:brxxx2600001", "Artista — Faixa")
    item = fila.todos()[0]
    assert fila.nome_do_item(item, rede=True, reserva=True) == "Artista — Faixa"
    assert fila.nomes_dos_itens([item], reserva=True) == ["Artista — Faixa"]
    assert executar("listar", (), fila) == 0
    assert "Artista — Faixa" in capsys.readouterr().out


def test_udl_adicionar_link_sem_esquema_usa_nome_do_cache(tmp_path, monkeypatch, capsys):
    # Devin PR #54: nome é procurado na referência normalizada.
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("ULTRA_DL_FILA_DIR", str(tmp_path / "fila"))
    monkeypatch.setenv("NO_COLOR", "1")
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.guardar_nome("qobuz:album:abc123", "Artista — Título")
    assert main(["fila", "adicionar", "play.qobuz.com/album/abc123"]) == 0
    assert "[ QOBUZ · ÁLBUM ] Artista — Título" in capsys.readouterr().out


def test_udl_remover_mostra_motivo_sem_nome(tmp_path, monkeypatch, capsys):
    # Devin PR #54: remover pelo udl também explica o nome que faltou.
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("ULTRA_DL_FILA_DIR", str(tmp_path / "fila"))
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setitem(fila_core._MODULOS_DONO, "qobuz", ("modulo_que_nao_existe_xyz.fila",))
    monkeypatch.setenv("ULTRA_DL_QOBUZ_CMD", "comando_que_nao_existe_xyz")
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar(Q_SEM_SLUG)
    assert main(["fila", "remover", "1"]) == 0
    saida = capsys.readouterr().out
    assert "Removido da fila: [ QOBUZ · ÁLBUM ] abc123" in saida
    assert "Sem o nome:" in saida


@pytest.mark.skipif(sys.platform == "win32", reason="pid/órfão é observação POSIX")
def test_reserva_timeout_nao_deixa_filho_orfao(tmp_path, monkeypatch):
    # Devin PR #54: prazo absoluto; filho morto e recolhido no prazo.
    import os as _os

    pid_arquivo = tmp_path / "pid.txt"
    monkeypatch.setitem(fila_core._MODULOS_DONO, "qobuz", ("modulo_que_nao_existe_xyz.fila",))
    monkeypatch.setenv(
        "ULTRA_DL_QOBUZ_CMD",
        _executavel_falso(
            tmp_path,
            f"import os, time\nopen({str(pid_arquivo)!r}, 'w').write(str(os.getpid()))\ntime.sleep(30)\n",
        ),
    )
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    inicio = time.monotonic()
    assert fila.nome_do_link(Q_SEM_SLUG, timeout=0.8, reserva=True) == ""
    assert time.monotonic() - inicio < 2.0
    assert "tempo esgotado" in ultimo_erro()
    pid = int(pid_arquivo.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        _os.kill(pid, 0)


def test_reserva_nome_perto_do_prazo_e_aceito(tmp_path, monkeypatch):
    # Devin PR #54: janela de resposta inteira, sem desconto fixo.
    monkeypatch.setitem(fila_core._MODULOS_DONO, "qobuz", ("modulo_que_nao_existe_xyz.fila",))
    monkeypatch.setenv(
        "ULTRA_DL_QOBUZ_CMD",
        _executavel_falso(
            tmp_path,
            "import time\ntime.sleep(0.85)\nprint('[ QOBUZ · ÁLBUM ] Artista — Título')\n",
        ),
    )
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert fila.nome_do_link(Q_SEM_SLUG, timeout=1.2, reserva=True) == "Artista — Título"


def test_reserva_nome_tardio_e_descartado(tmp_path, monkeypatch):
    # Devin PR #54: graça é só limpeza; nome após o prazo não grava.
    monkeypatch.setitem(fila_core._MODULOS_DONO, "qobuz", ("modulo_que_nao_existe_xyz.fila",))
    monkeypatch.setenv(
        "ULTRA_DL_QOBUZ_CMD",
        _executavel_falso(
            tmp_path,
            "import time\ntime.sleep(1.4)\nprint('[ QOBUZ · ÁLBUM ] Tarde — Demais')\n",
        ),
    )
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    inicio = time.monotonic()
    assert fila.nome_do_link(Q_SEM_SLUG, timeout=1.0, reserva=True) == ""
    assert time.monotonic() - inicio < 2.0
    assert fila.nomes() == {}


# --- Porta solta `python3 -m ultra_core adicionar "LINK"` (uso real) ---
# Eduardo usa exatamente essa forma: ela é alias de `fila adicionar`
# em todas as portas do orquestrador (udl/ultra-dl/módulo), mesma
# fila única, mesmo nome/confirmação, --perfil e flags guardadas.


def _ambiente_udl(tmp_path, monkeypatch, rotulo):
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / rotulo / "config"))
    monkeypatch.setenv("ULTRA_DL_FILA_DIR", str(tmp_path / rotulo / "fila"))
    monkeypatch.setenv("NO_COLOR", "1")
    return tmp_path / rotulo / "fila"


@pytest.mark.parametrize(
    "porta",
    [
        ["adicionar"],
        ["add"],
        ["fila", "adicionar"],
        ["fila", "add"],
        ["queue", "adicionar"],
        ["queue", "add"],
    ],
)
def test_adicionar_solto_todas_as_portas_mesma_fila_e_nome(tmp_path, monkeypatch, capsys, porta):
    pasta = _ambiente_udl(tmp_path, monkeypatch, "-".join(porta))
    _dono_falso(monkeypatch, "qobuz", lambda link, prazo: "Artista — Título")
    assert main([*porta, Q_SEM_SLUG]) == 0
    saida = capsys.readouterr().out
    assert "[ QOBUZ · ÁLBUM ] Artista — Título" in saida
    assert "Sem o nome" not in saida and "\x1b" not in saida and "{" not in saida
    itens = FilaCompartilhada(str(pasta)).todos()
    assert len(itens) == 1 and itens[0].programa == "qobuz"


def test_adicionar_solto_perfil_flags_e_em_preservados(tmp_path, monkeypatch, capsys):
    pasta = _ambiente_udl(tmp_path, monkeypatch, "perfil")
    _dono_falso(monkeypatch, "tidal", lambda link, prazo: "Outro — Álbum")
    assert main(["config", "set", "--perfil", "casa", "accent_color", "azul"]) == 0
    capsys.readouterr()
    assert main(["--perfil", "casa", "adicionar", T_SEM_NOME, "--multi-tags"]) == 0
    assert "[ TIDAL · ÁLBUM ] Outro — Álbum" in capsys.readouterr().out
    item = FilaCompartilhada(str(pasta)).todos()[0]
    assert item.perfil == "casa" and item.flags == ["--multi-tags"]
    # --em continua valendo na porta solta (ID pelado).
    assert main(["adicionar", "--em", "tidal", "222"]) == 0
    capsys.readouterr()
    assert len(FilaCompartilhada(str(pasta)).todos()) == 2


def test_adicionar_solto_help_nao_adiciona_e_flag_guardada(tmp_path, monkeypatch, capsys):
    pasta = _ambiente_udl(tmp_path, monkeypatch, "help")
    for argv in (["adicionar", "--help"], ["add", "-h"], ["adicionar", "--em", "tidal", "--help"]):
        assert main(argv) == 0
        assert "adicionar" in capsys.readouterr().out
    assert FilaCompartilhada(str(pasta)).todos() == []
    # Depois do link, --help é flag guardada do dono (como em fila).
    _dono_falso(monkeypatch, "qobuz", lambda link, prazo: "Artista — Título")
    assert main(["adicionar", Q_SEM_SLUG, "--help"]) == 0
    capsys.readouterr()
    assert FilaCompartilhada(str(pasta)).todos()[0].flags == ["--help"]
    # Sem link: erro de uso, nada entra.
    assert main(["adicionar"]) == 2
    assert len(FilaCompartilhada(str(pasta)).todos()) == 1


def test_adicionar_solto_sem_nome_degrada_com_motivo(tmp_path, monkeypatch, capsys):
    _ambiente_udl(tmp_path, monkeypatch, "sem-nome")
    monkeypatch.setenv("ULTRA_DL_FILA_REDE", "0")
    assert main(["adicionar", T_SEM_NOME + "?token=<redacted>"]) == 0
    saida = capsys.readouterr().out
    assert "[ TIDAL · ÁLBUM ] 111" in saida
    assert "Sem o nome: consulta de nome desligada" in saida
    assert "SEGREDO" not in saida and "?" not in saida and "\x1b" not in saida


def test_fila_leve_add_eh_alias_de_adicionar(tmp_path, monkeypatch, capsys):
    from ultra_core.fila import main as fila_main

    _dono_falso(monkeypatch, "qobuz", lambda link, prazo: "Artista — Título")
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    assert executar("add", [Q_SEM_SLUG], fila) == 0
    assert "[ QOBUZ · ÁLBUM ] Artista — Título" in capsys.readouterr().out
    assert fila_main(["--dir", str(tmp_path / "fila2"), "add", Q_SEM_SLUG]) == 0
    assert "[ QOBUZ · ÁLBUM ] Artista — Título" in capsys.readouterr().out


def test_porta_exata_modulo_adicionar_subprocesso(tmp_path):
    # A forma exata do Eduardo, em processo novo: nome na confirmação,
    # texto puro, sem query/token, item na fila única.
    import os
    import subprocess

    ambiente = {
        **os.environ,
        "ULTRA_DL_CONFIG_DIR": str(tmp_path / "config"),
        "ULTRA_DL_FILA_DIR": str(tmp_path / "fila"),
        "ULTRA_DL_FILA_SEM_MIGRACAO": "1",
        "NO_COLOR": "1",
        "HOME": str(tmp_path / "casa"),
    }
    resultado = subprocess.run(
        [sys.executable, "-m", "ultra_core", "adicionar", Q_COM_SLUG + "?token=<redacted>"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=ambiente,
        timeout=30,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stderr
    assert "Esu Baixo" in resultado.stdout
    assert "SEGREDO" not in resultado.stdout and "\x1b" not in resultado.stdout
    assert len(FilaCompartilhada(str(tmp_path / "fila")).todos()) == 1


def test_completion_e_home_anunciam_adicionar(tmp_path, monkeypatch, capsys):
    _ambiente_udl(tmp_path, monkeypatch, "completion")
    assert main(["completion", "bash"]) == 0
    assert "adicionar" in capsys.readouterr().out
    assert main(["--help"]) == 0
    assert "adicionar" in capsys.readouterr().out


def test_adicionar_simular_nao_grava_nem_consulta(tmp_path, monkeypatch, capsys):
    # Devin PR #56: --simular era descartado e gravava na fila.
    pasta = _ambiente_udl(tmp_path, monkeypatch, "simular")
    chamadas = []
    _dono_falso(monkeypatch, "qobuz", lambda link, prazo: chamadas.append(link) or "Artista — Título")
    for porta in (["adicionar"], ["fila", "adicionar"]):
        assert main([*porta, "--simular", Q_SEM_SLUG]) == 0
        saida = capsys.readouterr().out
        assert "Simulação" in saida and "nada foi gravado" in saida
    assert FilaCompartilhada(str(pasta)).todos() == []
    assert chamadas == []


def test_erro_roteamento_longo_trunca_sem_query(tmp_path, monkeypatch, capsys):
    _ambiente_udl(tmp_path, monkeypatch, "longo")
    longo = "https://exemplo.com/" + "a" * 200 + "?token=<redacted>"
    assert main(["adicionar", longo]) == 2
    erro = capsys.readouterr().err
    assert "SEGREDO" not in erro and "…" in erro and len(erro) < 300


def test_erro_isrc_invalido_sem_query(tmp_path, monkeypatch, capsys):
    _ambiente_udl(tmp_path, monkeypatch, "isrc")
    assert main(["adicionar", "isrc:XYZ?token=<redacted>"]) == 2
    assert "SEGREDO" not in capsys.readouterr().err
