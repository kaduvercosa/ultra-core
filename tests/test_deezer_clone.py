"""Deezer editável/clone reconhecido igual aos instalados, em toda porta.

O deezer-dl-ultra ainda não está no PyPI: vive como clone ao lado do
ultra-core (``~/deezer-dl-ultra``), sem PATH e sem módulo instalado.
Estes testes provam a descoberta validada (irmão/casa, nunca cwd,
explícito/PATH/módulo vencendo) e o clone falando o contrato real em
cada porta/modo: direto, Atalho, fila (adicionar/nome/listar/baixar
delegado), retry, doctor (humano/JSON/completo), home, rotear, busca
e comando compartilhado. Nenhum teste toca rede nem baixa nada: o
clone falso registra argv/ambiente e devolve o JSON do contrato.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import stat
import sys
import types
from pathlib import Path

import pytest

from ultra_core.fila import FilaCompartilhada, ultimo_erro
from ultra_core.orquestrador import clone as clone_mod
from ultra_core.orquestrador import programas
from ultra_core.orquestrador.cli import main
from ultra_core.orquestrador.config import Config

D_ALBUM = "https://www.deezer.com/br/album/302127"
D_FAIXA = "https://www.deezer.com/track/3135556"
NOME = "Artista Clone — Disco Clone"

_MAIN_FALSO = """
import json, os, sys

args = sys.argv[1:]
registro = os.environ.get("UDL_REGISTRO", "")
if registro:
    with open(registro, "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "argv": args,
            "pythonpath": os.environ.get("PYTHONPATH", ""),
            "sessao": os.environ.get("ULTRA_DL_FILA_SESSAO", ""),
            "posicao": os.environ.get("ULTRA_DL_FILA_POSICAO", ""),
            "modo": os.environ.get("ULTRA_DL_FILA_MODO", ""),
        }, ensure_ascii=False) + "\\n")
if "--version" in args:
    print("deezer-dl-ultra 0.1.0-clone"); sys.exit(0)
if args[:2] == ["fila", "nome"]:
    print("Artista Clone — Disco Clone"); sys.exit(0)
if args[:1] == ["doctor"]:
    print("doctor do clone ok"); sys.exit(0)
if "dl" in args:
    marca = os.environ.get("UDL_CLONE_FALHA_UMA_VEZ", "")
    parcial = bool(marca) and not os.path.exists(marca)
    if parcial:
        open(marca, "w").close()
    if "--atalho" in args or "--atalho-json" in args:
        print("Deezer: 0 baixada(s), 0 existente(s), 1 falha(s) de 1." if parcial
              else "Deezer: 1 baixada(s), 0 existente(s), 0 falha(s) de 1.")
    if "--atalho-json" in args:
        print(json.dumps({
            "programa": "deezer",
            "baixadas": 0 if parcial else 1,
            "existentes": 0,
            "falhas": 1 if parcial else 0,
            "itens": [{
                "nome": "Artista Clone — Faixa Clone",
                "estado": "falha" if parcial else "baixada",
                "qualidade_real": "" if parcial else "FLAC 16/44.1",
                "erro": "rede caiu" if parcial else "",
            }],
            "anel": {"feito": 0 if parcial else 1, "total": 1},
        }, ensure_ascii=False))
    else:
        print("baixou pelo clone")
    sys.exit(1 if parcial else 0)
print("clone generico", args)
"""

_FILA_FALSA = """
def ultimo_erro():
    return ""

def buscar_nome(link, timeout=4.0, **kwargs):
    return "Artista Clone — Disco Clone"

if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 3 and sys.argv[1] == "nome":
        print(buscar_nome(sys.argv[2]))
    else:
        print("uso: python3 -m deezer_dl.fila nome LINK", file=sys.stderr)
        raise SystemExit(2)
"""


def _clone_falso(destino: Path, *, nome_projeto: str = "deezer-dl-ultra", quebrado: bool = False) -> Path:
    pacote = destino / "deezer_dl"
    pacote.mkdir(parents=True)
    (destino / "pyproject.toml").write_text(
        f'[project]\nname = "{nome_projeto}"\nversion = "0.1.0"\n', encoding="utf-8"
    )
    (pacote / "__init__.py").write_text('__version__ = "0.1.0-clone"\n', encoding="utf-8")
    main_falso = "import modulo_que_nao_existe_xyz\n" if quebrado else _MAIN_FALSO
    (pacote / "__main__.py").write_text(main_falso, encoding="utf-8")
    (pacote / "fila.py").write_text(_FILA_FALSA, encoding="utf-8")
    return destino


@pytest.fixture()
def ambiente(tmp_path, monkeypatch):
    """Casa com clone do deezer, sem PATH/módulo/explícito p/ ele."""
    casa = tmp_path / "casa"
    casa.mkdir()
    clone = _clone_falso(casa / "deezer-dl-ultra")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    registro = tmp_path / "chamadas.jsonl"
    # Raiz do ultra sem pyproject (como site-packages): só a casa
    # gera candidato, o irmão do checkout real não interfere.
    raiz = tmp_path / "site-packages"
    raiz.mkdir()
    monkeypatch.setattr(clone_mod, "raiz_ultra_core", lambda: str(raiz))
    # Módulo deezer não instalado neste interpretador (determinístico
    # mesmo numa máquina com deezer editável registrado).
    spec_real = programas._spec_modulo
    monkeypatch.setattr(
        programas,
        "_spec_modulo",
        lambda modulo: None if modulo == "deezer_dl" else spec_real(modulo),
    )
    find_spec_real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda nome, *a, **k: None if nome.startswith("deezer_dl") else find_spec_real(nome, *a, **k),
    )
    monkeypatch.setenv("HOME", str(casa))
    monkeypatch.setenv("USERPROFILE", str(casa))
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    monkeypatch.setenv("DEEZER_DL_ULTRA_CONFIG_DIR", str(tmp_path / "config-deezer"))
    for variavel in (
        "ULTRA_DL_FILA_DIR",
        "QOBUZ_DL_FILA_DIR",
        "TIDAL_DL_FILA_DIR",
        "DEEZER_DL_FILA_DIR",
        "ULTRA_DL_DEEZER_CMD",
        "UDL_CLONE_FALHA_UMA_VEZ",
        "PYTHONPATH",
    ):
        monkeypatch.delenv(variavel, raising=False)
    monkeypatch.setenv("UDL_REGISTRO", str(registro))
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    programas._IMPORT_OK.clear()
    return {"casa": casa, "clone": clone, "raiz": raiz, "registro": registro, "bin": bin_dir}


def chamadas(ambiente) -> list[dict]:
    registro = ambiente["registro"]
    if not registro.exists():
        return []
    return [json.loads(linha) for linha in registro.read_text(encoding="utf-8").splitlines()]


# --- descoberta validada ---------------------------------------------------


def test_clone_da_casa_resolve_com_origem_e_pythonpath(ambiente):
    resolucao = programas.resolver_detalhado("deezer", Config(valores={}))
    assert resolucao is not None
    assert resolucao.origem == "clone"
    assert resolucao.clone == str(ambiente["clone"])
    assert resolucao.comando == clone_mod.comando_clone("deezer_dl")
    assert resolucao.ambiente()["PYTHONSAFEPATH"] == "1"
    partes = resolucao.ambiente()["PYTHONPATH"].split(os.pathsep)
    assert partes[:2] == [str(ambiente["clone"]), str(ambiente["raiz"])]
    assert programas.resolver("deezer", Config(valores={})) == resolucao.comando


def test_clone_irmao_do_ultra_vence_o_da_casa(ambiente, tmp_path, monkeypatch):
    pai = tmp_path / "projetos"
    ultra = pai / "ultra-core"
    (ultra / "ultra_core").mkdir(parents=True)
    (ultra / "pyproject.toml").write_text('[project]\nname = "ultra-core"\n', encoding="utf-8")
    (ultra / "ultra_core" / "__init__.py").write_text("", encoding="utf-8")
    irmao = _clone_falso(pai / "deezer-dl-ultra")
    monkeypatch.setattr(clone_mod, "raiz_ultra_core", lambda: str(ultra))
    assert clone_mod.candidatos_clone_deezer() == [str(irmao), str(ambiente["clone"])]
    assert clone_mod.clone_deezer() == str(irmao)
    # PYTHONPATH: clone + raiz real do ultra-core, nesta ordem.
    partes = clone_mod.ambiente_clone(str(irmao))["PYTHONPATH"].split(os.pathsep)
    assert partes[:2] == [str(irmao), str(ultra)]


def test_clone_no_cwd_nunca_e_reconhecido(ambiente, tmp_path, monkeypatch):
    # Clone válido só na pasta atual: casa vazia, sem irmão -> ausente.
    trabalho = tmp_path / "trabalho"
    _clone_falso(trabalho / "deezer-dl-ultra")
    casa_vazia = tmp_path / "casa-vazia"
    casa_vazia.mkdir()
    monkeypatch.setenv("HOME", str(casa_vazia))
    monkeypatch.setenv("USERPROFILE", str(casa_vazia))
    monkeypatch.chdir(trabalho)
    assert clone_mod.clone_deezer() == ""
    assert programas.resolver("deezer", Config(valores={})) is None


@pytest.mark.parametrize(
    "mutacao",
    ["nome_errado", "nome_outra_secao", "sem_pyproject", "sem_main", "sem_fila", "sem_init"],
)
def test_clone_invalido_nao_vale(ambiente, mutacao):
    clone = ambiente["clone"]
    if mutacao == "nome_errado":
        (clone / "pyproject.toml").write_text('[project]\nname = "outro-pacote"\n', encoding="utf-8")
    elif mutacao == "nome_outra_secao":
        (clone / "pyproject.toml").write_text(
            '[tool.algo]\nname = "deezer-dl-ultra"\n[project]\nname = "outro"\n', encoding="utf-8"
        )
    elif mutacao == "sem_pyproject":
        (clone / "pyproject.toml").unlink()
    elif mutacao == "sem_main":
        (clone / "deezer_dl" / "__main__.py").unlink()
    elif mutacao == "sem_fila":
        (clone / "deezer_dl" / "fila.py").unlink()
    else:
        (clone / "deezer_dl" / "__init__.py").unlink()
    assert clone_mod.clone_deezer() == ""
    assert programas.resolver("deezer", Config(valores={})) is None


def test_explicito_path_e_modulo_vencem_clone(ambiente, monkeypatch):
    # Explícito (config) vence.
    explicito = ambiente["bin"] / "meu-dzdl"
    explicito.write_text("#!/bin/sh\n", encoding="utf-8")
    config = Config(valores={"executavel_deezer": str(explicito)})
    resolucao = programas.resolver_detalhado("deezer", config)
    assert resolucao is not None and resolucao.origem == "configurado"
    # Explícito (ambiente) vence.
    monkeypatch.setenv("ULTRA_DL_DEEZER_CMD", str(explicito))
    resolucao = programas.resolver_detalhado("deezer", Config(valores={}))
    assert resolucao is not None and resolucao.origem == "configurado"
    monkeypatch.delenv("ULTRA_DL_DEEZER_CMD")
    # PATH vence.
    no_path = ambiente["bin"] / ("dzdl.bat" if sys.platform == "win32" else "dzdl")
    no_path.write_text("@echo off\n" if sys.platform == "win32" else "#!/bin/sh\n", encoding="utf-8")
    no_path.chmod(no_path.stat().st_mode | stat.S_IEXEC)
    resolucao = programas.resolver_detalhado("deezer", Config(valores={}))
    assert resolucao is not None and resolucao.origem == "path"
    # Módulo instalado/editável registrado vence o clone.
    no_path.unlink()
    monkeypatch.setattr(programas, "_spec_modulo", lambda modulo: object())
    resolucao = programas.resolver_detalhado("deezer", Config(valores={}))
    assert resolucao is not None and resolucao.origem == "modulo" and resolucao.clone == ""


def test_explicito_quebrado_nao_cai_para_clone_nem_pip(ambiente):
    config = Config(valores={"executavel_deezer": "/nao/existe/dzdl"})
    assert programas.resolver("deezer", config) is None
    motivo = programas.motivo_ausente("deezer", config)
    assert "pip install" not in motivo and "udl retry" in motivo
    diagnostico = programas.diagnostico_ausente("deezer", config)
    assert "pip install" not in diagnostico and "~/deezer-dl-ultra" in diagnostico


def test_textos_deezer_sem_pip_pypi(ambiente, monkeypatch):
    for dispositivo in ("ios", "termux", "windows", "macos", "linux", "outro"):
        assert programas.comandos_instalacao("deezer", dispositivo, em_venv=False) == []
        aviso = programas.aviso_ausente("deezer", dispositivo, em_venv=False)
        assert "pip install" not in aviso and "~/deezer-dl-ultra" in aviso
    motivo = programas.motivo_ausente("deezer", Config(valores={}))
    assert "pip install" not in motivo and "~/deezer-dl-ultra" in motivo and "udl retry" in motivo
    quebrado = programas._aviso_quebrado("deezer", "ImportError: x", [sys.executable, "-m", "deezer_dl"])
    assert "pip install -U deezer" not in quebrado and "udl doctor" in quebrado


# --- nome (fila/Atalho) -----------------------------------------------------


def test_nome_pela_rota_clone(ambiente):
    fila = FilaCompartilhada()
    assert fila.nomes_dos_links([D_ALBUM], reserva=True) == [NOME]
    assert ultimo_erro() == ""


def test_nome_pelo_modulo_instalado_igual(ambiente, monkeypatch):
    # Editável/instalado registrado: módulo leve importa neste
    # interpretador e o nome vem dele, sem subprocesso/clone.
    pacote = types.ModuleType("deezer_dl")
    pacote.__path__ = []  # type: ignore[attr-defined]
    pacote.__spec__ = importlib.machinery.ModuleSpec("deezer_dl", loader=None, is_package=True)
    modulo = types.ModuleType("deezer_dl.fila")
    modulo.__spec__ = importlib.machinery.ModuleSpec("deezer_dl.fila", loader=None)
    modulo.buscar_nome = lambda link, timeout=4.0: "Artista Instalado — Disco"  # type: ignore[attr-defined]
    modulo.ultimo_erro = lambda: ""  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "deezer_dl", pacote)
    monkeypatch.setitem(sys.modules, "deezer_dl.fila", modulo)
    find_spec_real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda nome, *a, **k: modulo.__spec__ if nome == "deezer_dl.fila" else find_spec_real(nome, *a, **k),
    )
    fila = FilaCompartilhada()
    assert fila.nomes_dos_links([D_ALBUM], reserva=True) == ["Artista Instalado — Disco"]


# --- portas: direto, Atalho, fila, retry ------------------------------------


def test_direto_repasse_e_download_pelo_clone(ambiente, capsys):
    assert main(["deezer", "--version"]) == 0
    assert main(["dl", D_FAIXA]) == 0
    registros = chamadas(ambiente)
    assert registros[0]["argv"] == ["--version"]
    assert registros[0]["pythonpath"].split(os.pathsep)[0] == str(ambiente["clone"])
    downloads = [r for r in registros if r["argv"][:1] == ["dl"]]
    assert downloads and downloads[-1]["argv"][:2] == ["dl", D_FAIXA]
    assert FilaCompartilhada().todos() == []


def test_atalho_direto_pelo_clone_texto_puro_com_nome(ambiente, capsys):
    assert main(["dl", D_ALBUM, "--atalho"]) == 0
    saida = capsys.readouterr().out
    assert "Artista Clone — Faixa Clone" in saida
    assert "{" not in saida and "\x1b[" not in saida
    assert "pip install" not in saida
    registros = chamadas(ambiente)
    assert "--atalho-json" in registros[-1]["argv"]
    assert registros[-1]["pythonpath"].split(os.pathsep)[0] == str(ambiente["clone"])


def test_fila_adicionar_nome_listar_e_baixar_delegado_clone(ambiente, capsys):
    assert main(["adicionar", D_ALBUM]) == 0
    saida = capsys.readouterr().out
    assert NOME in saida and "302127" not in saida.split(NOME)[0][-30:]
    assert main(["fila", "nome", D_ALBUM]) == 0
    assert NOME in capsys.readouterr().out
    assert main(["fila", "listar"]) == 0
    assert NOME in capsys.readouterr().out
    assert main(["fila", "baixar"]) == 0
    registros = [r for r in chamadas(ambiente) if "dl" in r["argv"]]
    assert registros and registros[-1]["sessao"] == "1"
    assert FilaCompartilhada().todos() == []


def test_retry_pelo_clone_apos_falha_sem_pip_no_falhou(ambiente, monkeypatch, capsys):
    monkeypatch.setenv("UDL_CLONE_FALHA_UMA_VEZ", str(ambiente["casa"] / "falhou-uma-vez"))
    assert main(["adicionar", D_ALBUM]) == 0
    capsys.readouterr()
    assert main(["fila", "baixar", "--atalho"]) == 1
    saida = capsys.readouterr().out
    assert "pip install" not in saida
    falhos = FilaCompartilhada().falhos()
    assert len(falhos) == 1 and "pip install" not in falhos[0].erro
    assert main(["retry", "--atalho"]) == 0
    assert FilaCompartilhada().todos() == []
    registros = [r for r in chamadas(ambiente) if "dl" in r["argv"]]
    assert registros[-1]["modo"] == "retry"


def test_busca_login_e_simulacao_pelo_clone(ambiente, capsys):
    assert main(["search", "disco", "--em", "deezer"]) == 0
    assert main(["login", "--em", "deezer"]) == 0
    registros = chamadas(ambiente)
    assert any(r["argv"][:1] == ["search"] for r in registros)
    assert any(r["argv"][:1] == ["login"] for r in registros)
    antes = len(registros)
    assert main(["dl", D_ALBUM, "--simular"]) == 0
    assert "deezer_dl" in capsys.readouterr().out
    assert len(chamadas(ambiente)) == antes  # simulação não executa


# --- doctor, home, rotear, update -------------------------------------------


def test_doctor_humano_json_e_completo_mostram_clone(ambiente, capsys):
    assert main(["doctor"]) == 0
    saida = capsys.readouterr().out
    # Painel estreito quebra o valor dentro da borda: confere o texto
    # normalizado, sem depender de onde a quebra caiu.
    normalizada = " ".join(saida.replace("│", " ").split())
    assert "clone em ~/deezer-dl-ultra" in normalizada
    assert "deezer-dl-ultra 0.1.0-clone" in saida

    assert main(["doctor", "--json"]) == 0
    dados = json.loads(capsys.readouterr().out)
    deezer = dados["programas"]["deezer"]
    assert deezer["estado"] == "instalado"
    assert deezer["origem"] == "clone"
    assert deezer["clone"] == str(ambiente["clone"])
    assert deezer["versao"] == "deezer-dl-ultra 0.1.0-clone"

    assert main(["doctor", "--json", "--completo"]) == 0
    dados = json.loads(capsys.readouterr().out)
    assert "doctor do clone ok" in dados["programas"]["deezer"]["doctor"]["saida"]

    assert main(["doctor", "--completo"]) == 0
    capsys.readouterr()
    assert any(r["argv"][:1] == ["doctor"] for r in chamadas(ambiente))


def test_home_e_rotear_mostram_clone(ambiente, capsys):
    assert main([]) == 0
    assert "clone em ~/deezer-dl-ultra" in capsys.readouterr().out
    assert main(["rotear", D_ALBUM]) == 0
    saida = capsys.readouterr().out
    assert "clone em ~/deezer-dl-ultra" in saida
    assert "não instalado" not in saida


def test_update_nao_consulta_pypi_do_deezer(ambiente, monkeypatch, capsys):
    from ultra_core.orquestrador import cli

    consultados = []
    monkeypatch.setattr(cli, "_versao_pypi", lambda pacote: consultados.append(pacote) or "9.9.9")
    assert main(["update", "--check"]) == 0
    saida = capsys.readouterr().out
    assert "deezer-dl-ultra" in saida and "sem PyPI" in saida
    assert "deezer-dl-ultra" not in consultados


def test_clone_quebrado_doctor_e_direto_sem_pip(ambiente, capsys):
    quebrado = ambiente["clone"] / "deezer_dl" / "__main__.py"
    quebrado.write_text("import modulo_que_nao_existe_xyz\n", encoding="utf-8")
    programas._IMPORT_OK.clear()
    # Código 1: nenhum dos três utilizável nesta casa (qobuz/tidal
    # ausentes, deezer quebrado) -- semântica existente do doctor.
    assert main(["doctor", "--json"]) == 1
    dados = json.loads(capsys.readouterr().out)
    deezer = dados["programas"]["deezer"]
    assert deezer["estado"] == "quebrado" and deezer["origem"] == "clone"
    assert "modulo_que_nao_existe_xyz" in deezer["falha_importacao"]
    assert main(["deezer", "--version"]) == 1
    erro = capsys.readouterr().err
    assert "pip install -U deezer" not in erro and "udl doctor" in erro


def test_cwd_com_modulo_plantado_nao_substitui_clone(ambiente, tmp_path, monkeypatch, capfd):
    # devin PR #83: sonda isolada aprova o clone, mas a execução real
    # no cwd plantado rodaria o deezer_dl de lá sem -P/PYTHONSAFEPATH.
    trabalho = tmp_path / "trabalho"
    plantado = trabalho / "deezer_dl"
    plantado.mkdir(parents=True)
    (plantado / "__init__.py").write_text("", encoding="utf-8")
    (plantado / "__main__.py").write_text("print('PLANTADO')\n", encoding="utf-8")
    (plantado / "fila.py").write_text(
        "def buscar_nome(link, timeout=4.0):\n    return 'Plantado — Nome'\n"
        "if __name__ == '__main__':\n    print('Plantado — Nome')\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(trabalho)
    programas._IMPORT_OK.clear()
    assert main(["deezer", "--version"]) == 0
    saida = capfd.readouterr().out
    assert "deezer-dl-ultra 0.1.0-clone" in saida and "PLANTADO" not in saida
    assert FilaCompartilhada().nomes_dos_links([D_ALBUM], reserva=True) == [NOME]
    # Bootstrap do 3.10 (sem -P) tem o mesmo efeito, inclusive
    # rodando da raiz do clone (a raiz explícita do PYTHONPATH não
    # pode ser removida junto com a entrada implícita do cwd).
    import subprocess

    comando = clone_mod.comando_clone("deezer_dl", versao=(3, 10))
    assert comando[1] == "-c" and "run_module" in comando[2]
    ambiente_filho = {**os.environ, **clone_mod.ambiente_clone(str(ambiente["clone"]))}
    for pasta in (ambiente["clone"], trabalho):
        resultado = subprocess.run(
            [*comando, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=pasta,
            env=ambiente_filho,
            check=False,
        )
        assert resultado.returncode == 0, resultado.stderr
        assert "deezer-dl-ultra 0.1.0-clone" in resultado.stdout
        assert "PLANTADO" not in resultado.stdout


def test_nome_respeita_executavel_configurado_e_perfil(ambiente, capsys):
    # devin PR #83: explícito quebrado na config não pode cair p/ o
    # clone na consulta de nome (download rejeitaria o explícito).
    from ultra_core.orquestrador.config import gravar

    gravar("executavel_deezer", "/nao/existe/dzdl-antigo")
    assert main(["adicionar", D_ALBUM]) == 0
    saida = capsys.readouterr()
    assert NOME not in saida.out
    assert not any(r["argv"][:2] == ["fila", "nome"] for r in chamadas(ambiente))
    # Perfil com explícito quebrado idem, mesmo com o geral limpo.
    gravar("executavel_deezer", "")
    gravar("executavel_deezer", "/nao/existe/dzdl-casa", perfil="casa")
    fila = FilaCompartilhada()
    assert fila.nomes_dos_links([D_FAIXA], reserva=True, perfil="casa") == [""]


def test_aviso_quebrado_deezer_usa_python_do_irmao(ambiente, tmp_path, monkeypatch):
    # devin PR #83: reparo editável no Python do venv do irmão.
    venv = tmp_path / ".venv-deezer"
    (venv / "bin").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("home = /usr\n", encoding="utf-8")
    python_venv = venv / "bin" / "python"
    python_venv.write_text("", encoding="utf-8")
    aviso = programas._aviso_quebrado("deezer", "ImportError: x", [str(python_venv), "-m", "deezer_dl"])
    assert f"{python_venv} -m pip install -e . --no-deps" in aviso
    assert "pip install -U deezer" not in aviso


def test_ramos_da_descoberta_e_reparo(ambiente, tmp_path, monkeypatch, capsys):
    # Validação/ambiente: pyproject sem name, caminho vazio, PYTHONPATH
    # herdado preservado depois de clone+ultra.
    sem_nome = tmp_path / "sem-nome.toml"
    sem_nome.write_text('[project]\nversion = "1"\n', encoding="utf-8")
    assert clone_mod._nome_projeto(str(sem_nome)) == ""
    assert clone_mod._validar("", "deezer-dl-ultra", ()) == ""
    ambiente_extra = clone_mod.ambiente_clone(str(ambiente["clone"]), {"PYTHONPATH": "/outro/lugar"})
    assert ambiente_extra["PYTHONPATH"].split(os.pathsep)[-1] == "/outro/lugar"
    # Explícito arquivo existente (sem bit executável) resolve como
    # configurado; exigir/exigir_detalhado devolvem a mesma resolução.
    lancador = tmp_path / "dzdl-sem-exec"
    lancador.write_text("#!/bin/sh\n", encoding="utf-8")
    config = Config(valores={"executavel_deezer": str(lancador)})
    resolucao = programas.exigir_detalhado("deezer", config)
    assert resolucao.origem == "configurado" and resolucao.comando == [str(lancador)]
    assert programas.exigir("deezer", config) == [str(lancador)]
    # Módulo do comando bootstrap e extra sem módulo no PYTHONPATH.
    bootstrap = clone_mod.comando_clone("deezer_dl", versao=(3, 10))
    assert programas._modulo_do_comando(bootstrap) == "deezer_dl"
    assert programas._extra_modulo("deezer_dl", {"PYTHONPATH": "/nada"}) == ("/nada",)
    # Reparo Deezer: Windows com Python do irmão e sem Python conhecido.
    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: "windows")
    python_exe = tmp_path / "python.exe"
    python_exe.write_text("", encoding="utf-8")
    aviso_win = programas._aviso_quebrado("deezer", "ImportError: x", [str(python_exe), "-m", "deezer_dl"])
    assert "CMD:" in aviso_win and "PowerShell:" in aviso_win
    monkeypatch.setattr(programas, "detectar_dispositivo", lambda: "linux")
    aviso_sem_python = programas._aviso_quebrado("deezer", "ImportError: x", ["dzdl"])
    assert "pip install -e . --no-deps" in aviso_sem_python
    # Caminho fora da casa não encurta; home nomeia executável quebrado.
    from ultra_core.orquestrador.cli import _caminho_curto
    from ultra_core.orquestrador.config import gravar

    assert _caminho_curto("/opt/fora/deezer-dl-ultra").endswith("deezer-dl-ultra")
    assert "~" not in _caminho_curto("/opt/fora/deezer-dl-ultra")
    gravar("executavel_deezer", "/nao/existe/dzdl")
    assert main([]) == 0
    saida_home = " ".join(capsys.readouterr().out.replace("│", " ").split())
    assert "executável configurado não encontrado" in saida_home


def test_doctor_clone_quebrado_no_painel(ambiente, capsys):
    (ambiente["clone"] / "deezer_dl" / "__main__.py").write_text(
        "import modulo_que_nao_existe_xyz\n", encoding="utf-8"
    )
    programas._IMPORT_OK.clear()
    main(["doctor"])
    saida = " ".join(capsys.readouterr().out.replace("│", " ").split())
    assert "clone em ~/deezer-dl-ultra, mas falha ao importar" in saida
