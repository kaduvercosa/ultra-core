"""Clone irmão de qobuz/tidal reconhecido igual ao deezer.

No a-Shell os clones editáveis ficam lado a lado, sem PATH e sem
módulo registrado: a fila compartilhada precisa enxergar e chamar
o programa dono também para qobuz/tidal, não só para o deezer.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

from ultra_core.fila import FilaCompartilhada
from ultra_core.orquestrador import clone as clone_mod
from ultra_core.orquestrador import programas
from ultra_core.orquestrador.cli import main
from ultra_core.orquestrador.config import Config

CASOS = {
    "qobuz": ("qobuz-dl-ultra", "qobuz_dl", "https://play.qobuz.com/album/abc123"),
    "tidal": ("tidal-dl-ultra", "tidal_dl", "https://tidal.com/album/417186058/u"),
}
NOME = "Artista Clone — Disco Clone"

_MAIN_FALSO = """
import json, os, sys
args = sys.argv[1:]
registro = os.environ.get("UDL_REGISTRO", "")
if registro:
    with open(registro, "a", encoding="utf-8") as f:
        f.write(json.dumps({"argv": args, "pythonpath": os.environ.get("PYTHONPATH", "")}) + "\\n")
if "--version" in args:
    print(os.environ.get("UDL_CLONE_VERSAO", "clone 0.0.0")); sys.exit(0)
if args[:1] == ["doctor"]:
    print("doctor do clone ok"); sys.exit(0)
if "dl" in args:
    if "--atalho-json" in args:
        print("Programa: 1 baixada(s), 0 existente(s), 0 falha(s) de 1.")
        print(json.dumps({
            "programa": "clone", "baixadas": 1, "existentes": 0, "falhas": 0,
            "itens": [{"nome": "Artista Clone — Faixa Clone", "estado": "baixada",
                       "qualidade_real": "FLAC 16/44.1", "erro": ""}],
            "anel": {"feito": 1, "total": 1},
        }, ensure_ascii=False))
    elif "--atalho" in args:
        print("Programa: 1 baixada(s), 0 existente(s), 0 falha(s) de 1.")
    else:
        print("baixou pelo clone")
    sys.exit(0)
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
        raise SystemExit(2)
"""


def _clone_falso(destino: Path, pacote: str, modulo: str) -> Path:
    raiz_pacote = destino / modulo
    (raiz_pacote / "auxiliares").mkdir(parents=True)
    (destino / "pyproject.toml").write_text(
        f'[project]\nname = "{pacote}"\nversion = "0.0.0"\n', encoding="utf-8"
    )
    (raiz_pacote / "__init__.py").write_text('__version__ = "0.0.0-clone"\n', encoding="utf-8")
    (raiz_pacote / "__main__.py").write_text(_MAIN_FALSO, encoding="utf-8")
    (raiz_pacote / "auxiliares" / "__init__.py").write_text("", encoding="utf-8")
    (raiz_pacote / "auxiliares" / "fila.py").write_text(_FILA_FALSA, encoding="utf-8")
    return destino


@pytest.fixture(params=sorted(CASOS))
def ambiente(request, tmp_path, monkeypatch):
    programa = request.param
    pacote, modulo, link = CASOS[programa]
    casa = tmp_path / "casa"
    casa.mkdir()
    clone = _clone_falso(casa / pacote, pacote, modulo)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    registro = tmp_path / "chamadas.jsonl"
    raiz = tmp_path / "site-packages"
    raiz.mkdir()
    monkeypatch.setattr(clone_mod, "raiz_ultra_core", lambda: str(raiz))
    spec_real = programas._spec_modulo
    monkeypatch.setattr(
        programas,
        "_spec_modulo",
        lambda nome: None if nome in {"qobuz_dl", "tidal_dl", "deezer_dl"} else spec_real(nome),
    )
    find_spec_real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda nome, *a, **k: (
            None
            if nome.split(".")[0] in {"qobuz_dl", "tidal_dl", "deezer_dl"}
            else find_spec_real(nome, *a, **k)
        ),
    )
    monkeypatch.setenv("HOME", str(casa))
    monkeypatch.setenv("USERPROFILE", str(casa))
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    monkeypatch.setenv("UDL_REGISTRO", str(registro))
    monkeypatch.setenv("UDL_CLONE_VERSAO", f"{pacote} 0.0.0-clone")
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("NO_COLOR", "1")
    for variavel in (
        "ULTRA_DL_FILA_DIR",
        "QOBUZ_DL_FILA_DIR",
        "TIDAL_DL_FILA_DIR",
        "DEEZER_DL_FILA_DIR",
        "ULTRA_DL_QOBUZ_CMD",
        "ULTRA_DL_TIDAL_CMD",
        "ULTRA_DL_DEEZER_CMD",
        "PYTHONPATH",
        "FORCE_COLOR",
    ):
        monkeypatch.delenv(variavel, raising=False)
    programas._IMPORT_OK.clear()
    return {
        "programa": programa,
        "pacote": pacote,
        "modulo": modulo,
        "link": link,
        "casa": casa,
        "clone": clone,
        "raiz": raiz,
        "registro": registro,
        "bin": bin_dir,
    }


def chamadas(ambiente) -> list[dict]:
    registro = ambiente["registro"]
    if not registro.exists():
        return []
    return [json.loads(linha) for linha in registro.read_text(encoding="utf-8").splitlines()]


def test_clone_da_casa_resolve_com_origem_e_pythonpath(ambiente):
    resolucao = programas.resolver_detalhado(ambiente["programa"], Config(valores={}))
    assert resolucao is not None
    assert resolucao.origem == "clone"
    assert resolucao.clone == str(ambiente["clone"])
    assert resolucao.comando == clone_mod.comando_clone(ambiente["modulo"])
    partes = resolucao.ambiente()["PYTHONPATH"].split(os.pathsep)
    assert partes[:2] == [str(ambiente["clone"]), str(ambiente["raiz"])]
    assert clone_mod.clone_programa(ambiente["programa"]) == str(ambiente["clone"])


def test_clone_irmao_vence_casa_e_cwd_nunca_vale(ambiente, tmp_path, monkeypatch):
    pai = tmp_path / "projetos"
    ultra = pai / "ultra-core"
    (ultra / "ultra_core").mkdir(parents=True)
    (ultra / "pyproject.toml").write_text('[project]\nname = "ultra-core"\n', encoding="utf-8")
    (ultra / "ultra_core" / "__init__.py").write_text("", encoding="utf-8")
    irmao = _clone_falso(pai / ambiente["pacote"], ambiente["pacote"], ambiente["modulo"])
    monkeypatch.setattr(clone_mod, "raiz_ultra_core", lambda: str(ultra))
    assert clone_mod.candidatos_clone(ambiente["programa"]) == [str(irmao), str(ambiente["clone"])]
    assert clone_mod.clone_programa(ambiente["programa"]) == str(irmao)

    trabalho = tmp_path / "trabalho"
    _clone_falso(trabalho / ambiente["pacote"], ambiente["pacote"], ambiente["modulo"])
    casa_vazia = tmp_path / "casa-vazia"
    casa_vazia.mkdir()
    monkeypatch.setattr(clone_mod, "raiz_ultra_core", lambda: str(ambiente["raiz"]))
    monkeypatch.setenv("HOME", str(casa_vazia))
    monkeypatch.setenv("USERPROFILE", str(casa_vazia))
    monkeypatch.chdir(trabalho)
    assert clone_mod.clone_programa(ambiente["programa"]) == ""
    assert programas.resolver(ambiente["programa"], Config(valores={})) is None


def test_clone_invalido_e_explicito_quebrado_nao_caem_para_clone(ambiente):
    (ambiente["clone"] / ambiente["modulo"] / "auxiliares" / "fila.py").unlink()
    assert clone_mod.clone_programa(ambiente["programa"]) == ""
    assert programas.resolver(ambiente["programa"], Config(valores={})) is None

    _clone_falso(ambiente["casa"] / "outro", ambiente["pacote"], ambiente["modulo"])
    config = Config(valores={f"executavel_{ambiente['programa']}": "/nao/existe/dono"})
    assert programas.resolver(ambiente["programa"], config) is None


def test_nome_fila_direto_atalho_e_baixar_pelo_clone(ambiente, capfd):
    assert FilaCompartilhada().nomes_dos_links([ambiente["link"]], reserva=True) == [NOME]
    assert main([ambiente["programa"], "--version"]) == 0
    assert f"{ambiente['pacote']} 0.0.0-clone" in capfd.readouterr().out
    assert main(["adicionar", ambiente["link"]]) == 0
    assert NOME in capfd.readouterr().out
    assert main(["fila", "baixar"]) == 0
    assert FilaCompartilhada().todos() == []
    registros = chamadas(ambiente)
    assert registros[0]["pythonpath"].split(os.pathsep)[0] == str(ambiente["clone"])
    assert any("dl" in registro["argv"] for registro in registros)


def test_doctor_home_rotear_mostram_clone(ambiente, capsys):
    assert main(["doctor", "--json"]) in (0, 1)
    dados = json.loads(capsys.readouterr().out)
    info = dados["programas"][ambiente["programa"]]
    assert info["origem"] == "clone"
    assert info["clone"] == str(ambiente["clone"])
    assert info["versao"] == f"{ambiente['pacote']} 0.0.0-clone"

    assert main([]) == 0
    assert f"clone em ~/{ambiente['pacote']}" in capsys.readouterr().out
    assert main(["rotear", ambiente["link"]]) == 0
    assert f"clone em ~/{ambiente['pacote']}" in capsys.readouterr().out


def test_aviso_ausente_menciona_clone_editavel(ambiente):
    aviso = programas.aviso_ausente(ambiente["programa"], "ios", em_venv=False)
    assert f"~/{ambiente['pacote']}" in aviso
    assert "clone editável" in aviso.lower()
    assert sys.executable  # interpretador da rota clone é o atual
