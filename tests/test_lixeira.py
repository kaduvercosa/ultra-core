"""Limpeza automática da lixeira do a-Shell/iOS (ultra_core.lixeira).

Tudo simulado em tmp_path (casa/sistema/agora injetáveis): nenhum
teste toca em lixeira real nem depende do sistema de quem roda.
"""

from __future__ import annotations

import json
import os
import sys

import pytest

from ultra_core import lixeira
from ultra_core.configuracao import completar, ler_config, ler_valores
from ultra_core.lixeira import ResultadoLimpezaLixeira, inspecionar_lixeira, limpar_lixeira_automatica
from ultra_core.orquestrador import cli
from ultra_core.orquestrador.config import gravar
from ultra_core.orquestrador.config import ler_config as ler_config_udl
from ultra_core.orquestrador.exceptions import ErroUso

pytestmark = pytest.mark.unit

AGORA = 1_800_000_000.0
DIA = 86400.0


def _casa(tmp_path):
    casa = tmp_path / "casa"
    trash = casa / "Documents" / ".Trash"
    trash.mkdir(parents=True)
    return casa, trash


def _arquivo(pasta, nome, *, idade_dias=0.0, tamanho=10, agora=AGORA):
    caminho = pasta / nome
    caminho.write_bytes(b"x" * tamanho)
    mtime = agora - idade_dias * DIA
    os.utime(caminho, (mtime, mtime))
    return caminho


def _limpar(casa, **kwargs):
    kwargs.setdefault("casa", str(casa))
    kwargs.setdefault("sistema", "ios")
    kwargs.setdefault("env", {})
    kwargs.setdefault("agora", AGORA)
    return limpar_lixeira_automatica(**kwargs)


def test_fora_do_ios_e_noop(tmp_path):
    casa, trash = _casa(tmp_path)
    velho = _arquivo(trash, "velho.flac", idade_dias=90)
    resultado = _limpar(casa, sistema="linux")
    assert resultado.executou is False
    assert resultado.motivo == "fora do iOS/a-Shell"
    assert velho.exists()


def test_retencao_apaga_so_o_vencido_e_mantem_a_pasta(tmp_path):
    casa, trash = _casa(tmp_path)
    velho = _arquivo(trash, "velho.flac", idade_dias=8, tamanho=100)
    novo = _arquivo(trash, "novo.flac", idade_dias=1, tamanho=50)
    pasta_velha = trash / "album"
    pasta_velha.mkdir()
    _arquivo(pasta_velha, "faixa.flac", idade_dias=0, tamanho=30)
    mtime = AGORA - 9 * DIA
    os.utime(pasta_velha, (mtime, mtime))
    resultado = _limpar(casa)
    assert resultado.executou is True
    assert not velho.exists() and not pasta_velha.exists()
    assert novo.exists() and trash.is_dir()
    assert resultado.itens_removidos == 2
    assert resultado.bytes_liberados == 130
    assert resultado.itens_restantes == 1
    assert resultado.bytes_restantes == 50
    assert resultado.pastas == [str(trash)]


def test_teto_apaga_mais_antigas_com_graca_de_uma_hora(tmp_path):
    casa, trash = _casa(tmp_path)
    antiga = _arquivo(trash, "antiga.bin", idade_dias=3 / 24, tamanho=600_000)
    media = _arquivo(trash, "media.bin", idade_dias=2 / 24, tamanho=600_000)
    recente = _arquivo(trash, "recente.bin", idade_dias=10 / 1440, tamanho=600_000)
    resultado = _limpar(casa, retention_days=365, max_size_mb=1)
    assert not antiga.exists() and not media.exists()
    assert recente.exists()  # graça de 1 hora, mesmo acima do teto
    assert resultado.bytes_restantes == 600_000


def test_teto_nao_apaga_nada_dentro_da_graca(tmp_path):
    casa, trash = _casa(tmp_path)
    um = _arquivo(trash, "um.bin", idade_dias=30 / 1440, tamanho=600_000)
    dois = _arquivo(trash, "dois.bin", idade_dias=10 / 1440, tamanho=600_000)
    resultado = _limpar(casa, retention_days=365, max_size_mb=1)
    assert um.exists() and dois.exists()
    assert resultado.itens_removidos == 0


def test_teto_zero_e_sem_teto(tmp_path):
    casa, trash = _casa(tmp_path)
    grande = _arquivo(trash, "grande.bin", idade_dias=2 / 24, tamanho=2_000_000)
    resultado = _limpar(casa, retention_days=365, max_size_mb=0)
    assert grande.exists()
    assert resultado.itens_removidos == 0


def test_dry_run_nao_apaga_nem_grava_marcador(tmp_path):
    casa, trash = _casa(tmp_path)
    velho = _arquivo(trash, "velho.flac", idade_dias=30, tamanho=100)
    resultado = _limpar(casa, dry_run=True)
    assert resultado.simulado is True and resultado.dry_run is True
    assert resultado.itens_removidos == 1
    assert resultado.bytes_liberados == 100
    assert velho.exists()
    assert not (casa / "Documents" / ".ultra-dl" / ".trash-auto-clean").exists()


def test_throttle_24h_e_bypass_por_forca_e_espaco_baixo(tmp_path):
    casa, trash = _casa(tmp_path)
    _arquivo(trash, "um.flac", idade_dias=30)
    assert _limpar(casa).itens_removidos == 1
    dois = _arquivo(trash, "dois.flac", idade_dias=30)
    segurada = _limpar(casa, agora=AGORA + 3600, espaco_livre=100 * 1024**3)
    assert segurada.executou is False
    assert "24h" in segurada.motivo
    assert dois.exists()
    # Espaço livre baixo destrava mesmo dentro das 24h.
    assert _limpar(casa, agora=AGORA + 3600, espaco_livre=1).itens_removidos == 1
    tres = _arquivo(trash, "tres.flac", idade_dias=30)
    forcada = _limpar(casa, agora=AGORA + 3700, forcar=True)
    assert forcada.itens_removidos == 1
    assert not tres.exists()


def test_desligada_e_env_sobrescreve(tmp_path):
    casa, trash = _casa(tmp_path)
    velho = _arquivo(trash, "velho.flac", idade_dias=30)
    desligada = _limpar(casa, habilitado=False, forcar=True)
    assert desligada.executou is False
    assert velho.exists()
    opt_out = _limpar(casa, env={"ULTRA_TRASH_AUTO_CLEAN": "0"}, forcar=True)
    assert opt_out.executou is False
    assert velho.exists()
    opt_in = _limpar(casa, habilitado=False, env={"ULTRA_TRASH_AUTO_CLEAN": "1"})
    assert opt_in.itens_removidos == 1
    assert not velho.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="symlink sem privilégio no Windows")
def test_trash_symlink_e_recusada(tmp_path):
    casa = tmp_path / "casa"
    (casa / "Documents").mkdir(parents=True)
    fora = tmp_path / "fora"
    fora.mkdir()
    velho = _arquivo(fora, "velho.flac", idade_dias=90)
    (casa / "Documents" / ".Trash").symlink_to(fora, target_is_directory=True)
    resultado = _limpar(casa)
    assert resultado.pastas == []
    assert velho.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="symlink sem privilégio no Windows")
def test_symlink_interno_apaga_so_o_link(tmp_path):
    casa, trash = _casa(tmp_path)
    alvo = tmp_path / "alvo.flac"
    alvo.write_bytes(b"x" * 100)
    link = trash / "link.flac"
    link.symlink_to(alvo)
    mtime = AGORA - 30 * DIA
    os.utime(link, (mtime, mtime), follow_symlinks=False)
    resultado = _limpar(casa)
    assert resultado.itens_removidos == 1
    assert not link.exists() and not link.is_symlink()
    assert alvo.exists()  # alvo fora da lixeira intocado


def test_erro_por_entrada_nao_derruba(tmp_path, monkeypatch):
    casa, trash = _casa(tmp_path)
    ruim = _arquivo(trash, "ruim.flac", idade_dias=30)
    bom = _arquivo(trash, "bom.flac", idade_dias=30)
    apagar_real = lixeira._apagar

    def apagar_falho(entrada):
        if entrada.caminho.endswith("ruim.flac"):
            raise OSError("sem permissão")
        apagar_real(entrada)

    monkeypatch.setattr(lixeira, "_apagar", apagar_falho)
    resultado = _limpar(casa)
    assert resultado.itens_removidos == 1
    assert len(resultado.erros) == 1
    assert ruim.exists() and not bom.exists()
    assert resultado.itens_restantes == 1


def test_marcador_que_nao_grava_nao_quebra(tmp_path):
    casa, trash = _casa(tmp_path)
    # .ultra-dl como arquivo: makedirs do marcador falha.
    (casa / "Documents" / ".ultra-dl").write_text("x", encoding="utf-8")
    velho = _arquivo(trash, "velho.flac", idade_dias=30)
    resultado = _limpar(casa)
    assert resultado.itens_removidos == 1
    assert not velho.exists()


def test_inspecionar_so_mede(tmp_path):
    casa, trash = _casa(tmp_path)
    velho = _arquivo(trash, "velho.flac", idade_dias=30, tamanho=123)
    resultado = inspecionar_lixeira(casa=str(casa), sistema="ios", env={})
    assert resultado.itens_restantes == 1
    assert resultado.bytes_restantes == 123
    assert velho.exists()


def test_aviso_antes_quando_volume_grande(tmp_path):
    casa, trash = _casa(tmp_path)
    grande = trash / "grande.bin"
    with open(grande, "wb") as arquivo:
        arquivo.truncate(65 * 1024**2)
    mtime = AGORA - 30 * DIA
    os.utime(grande, (mtime, mtime))
    avisos = []
    _limpar(casa, aviso=lambda itens, total: avisos.append((itens, total)))
    assert avisos == [(1, 65 * 1024**2)]


def test_config_defaults_e_completar_sem_sobrescrever(tmp_path):
    caminho = tmp_path / "config.ini"
    caminho.write_text("[qobuz]\ntrash_retention_days = 30\n", encoding="utf-8")
    valores = ler_valores(ler_config(str(caminho)), "qobuz")
    assert valores["trash_auto_clean"] is True
    assert valores["trash_retention_days"] == 30
    assert valores["trash_max_size_mb"] == 1024
    acrescentadas = completar(str(caminho), "qobuz")
    assert "trash_auto_clean" in acrescentadas
    assert "trash_max_size_mb" in acrescentadas
    assert "trash_retention_days" not in acrescentadas
    texto = caminho.read_text(encoding="utf-8")
    assert "trash_retention_days = 30" in texto  # escolha preservada


def test_config_udl_chaves_da_lixeira(tmp_path):
    caminho = str(tmp_path / "config.ini")
    gravar("trash_auto_clean", "false", caminho=caminho)
    gravar("trash_retention_days", "14", caminho=caminho)
    config = ler_config_udl(caminho=caminho)
    assert cli._config_lixeira(config) == (False, 14, 1024)
    with pytest.raises(ErroUso):
        gravar("trash_retention_days", "999", caminho=caminho)
    with pytest.raises(ErroUso):
        gravar("trash_auto_clean", "talvez", caminho=caminho)


def _doctor_falso(monkeypatch, tmp_path, resultado):
    chamadas = []

    def falso(**kwargs):
        chamadas.append(kwargs)
        return resultado

    monkeypatch.setattr(cli, "limpar_lixeira_automatica", falso)
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setenv("NO_COLOR", "1")
    return chamadas


def test_doctor_humano_mostra_lixeira_e_fix_forca(tmp_path, monkeypatch, capsys):
    resultado = ResultadoLimpezaLixeira(
        executou=True,
        motivo="forçada",
        itens_removidos=2,
        bytes_liberados=13_000_000_000,
        bytes_restantes=500_000,
        itens_restantes=1,
        pastas=["/casa/Documents/.Trash"],
    )
    chamadas = _doctor_falso(monkeypatch, tmp_path, resultado)
    cli.main(["doctor", "--fix"])
    saida = capsys.readouterr().out
    assert "Lixeira" in saida
    assert "liberou" in saida
    assert "automática ligada" in saida
    assert "retenção 7" in saida
    assert "teto 1024 MB" in saida
    assert chamadas[0]["forcar"] is True
    assert chamadas[0]["dry_run"] is False


def test_doctor_json_objeto_trash_e_dry_run(tmp_path, monkeypatch, capsys):
    resultado = ResultadoLimpezaLixeira(
        executou=True,
        motivo="automática",
        itens_removidos=1,
        bytes_liberados=100,
        simulado=True,
    )
    chamadas = _doctor_falso(monkeypatch, tmp_path, resultado)
    cli.main(["doctor", "--json", "--dry-run"])
    dados = json.loads(capsys.readouterr().out)
    assert dados["trash"]["dry_run"] is True
    assert dados["trash"]["bytes_liberados"] == 100
    assert dados["trash"]["automatica"] is True
    assert dados["trash"]["retention_days"] == 7
    assert dados["trash"]["max_size_mb"] == 1024
    assert chamadas[0]["dry_run"] is True
    assert chamadas[0]["aviso"] is None  # JSON sem linha humana solta


def test_doctor_quiet_sem_aviso_humano(tmp_path, monkeypatch, capsys):
    resultado = ResultadoLimpezaLixeira(executou=True, motivo="automática")
    chamadas = _doctor_falso(monkeypatch, tmp_path, resultado)
    cli.main(["doctor", "--quiet"])
    assert "Lixeira" in capsys.readouterr().out
    assert chamadas[0]["aviso"] is None


def test_download_varre_antes_e_atalho_sem_linha(tmp_path, monkeypatch, capsys):
    chamadas = []

    def falso(**kwargs):
        chamadas.append(kwargs)
        return ResultadoLimpezaLixeira(
            executou=True, itens_removidos=1, bytes_liberados=2_000_000, bytes_restantes=0
        )

    monkeypatch.setattr(cli, "limpar_lixeira_automatica", falso)
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(cli, "_rodar", lambda *a, **k: 0)
    assert cli.main(["dl", "https://tidal.com/album/123"]) == 0
    assert "Lixeira" in capsys.readouterr().out  # terminal humano anuncia
    assert chamadas[-1]["aviso"] is not None

    monkeypatch.setattr(cli, "baixar_fila", lambda *a, **k: 0)
    assert cli.main(["dl", "--atalho", "https://tidal.com/album/123"]) == 0
    assert "Lixeira" not in capsys.readouterr().out  # nunca vaza p/ Atalho
    assert chamadas[-1]["aviso"] is None


def test_recem_movido_para_lixeira_tem_graca_de_uma_hora(tmp_path):
    # Mover preserva o mtime antigo e atualiza o ctime: arquivo
    # antigo recém-jogado na lixeira não some na primeira varredura.
    import time

    casa, trash = _casa(tmp_path)
    agora_real = time.time()
    caminho = _arquivo(trash, "antiga.flac", idade_dias=30, agora=agora_real)
    resultado = _limpar(casa, agora=agora_real)
    assert resultado.itens_removidos == 0
    assert caminho.exists()
    depois = _limpar(casa, agora=agora_real + 2 * 3600, forcar=True)
    assert depois.itens_removidos == 1
    assert not caminho.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="symlink sem privilégio no Windows")
def test_documents_symlink_recusa_lixeira_externa(tmp_path):
    casa = tmp_path / "casa"
    casa.mkdir()
    compartilhada = tmp_path / "compartilhada"
    trash_externa = compartilhada / ".Trash"
    trash_externa.mkdir(parents=True)
    velho = _arquivo(trash_externa, "velho.flac", idade_dias=90)
    (casa / "Documents").symlink_to(compartilhada, target_is_directory=True)
    resultado = _limpar(casa)
    assert resultado.pastas == []
    assert velho.exists()
    # Marcador também não atravessa o link.
    assert not (compartilhada / ".ultra-dl").exists()


def test_retencao_invalida_no_config_cai_no_padrao(tmp_path):
    caminho = str(tmp_path / "config.ini")
    gravar("trash_retention_days", "7", caminho=caminho)
    texto = (tmp_path / "config.ini").read_text(encoding="utf-8")
    (tmp_path / "config.ini").write_text(
        texto.replace("trash_retention_days = 7", "trash_retention_days = -3"), encoding="utf-8"
    )
    config = ler_config_udl(caminho=caminho)
    assert cli._config_lixeira(config) == (True, 7, 1024)


def test_ajuda_e_erro_de_uso_nao_varrem(tmp_path, monkeypatch, capsys):
    chamadas = []
    monkeypatch.setattr(
        cli, "limpar_lixeira_automatica", lambda **k: chamadas.append(k) or ResultadoLimpezaLixeira()
    )
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(cli, "_rodar", lambda *a, **k: 0)
    assert cli.main(["tidal", "cleanup", "--help"]) == 0
    assert cli.main(["dl", "https://tidal.com/album/123", "--help"]) == 0
    assert chamadas == []
    # cleanup sem destino: erro de uso antes de qualquer varredura.
    assert cli.main(["cleanup"]) == 2
    assert chamadas == []


def test_dry_run_do_perfil_segura_a_varredura(tmp_path, monkeypatch):
    chamadas = []

    def falso(**kwargs):
        chamadas.append(kwargs)
        return ResultadoLimpezaLixeira(executou=True, simulado=kwargs["dry_run"])

    monkeypatch.setattr(cli, "limpar_lixeira_automatica", falso)
    config_dir = tmp_path / "config"
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(cli, "_rodar", lambda *a, **k: 0)
    gravar("flags_tidal", "--dry-run", caminho=str(config_dir / "config.ini"))
    assert cli.main(["cleanup", "--em", "tidal"]) == 0
    assert chamadas[-1]["dry_run"] is True
    assert chamadas[-1]["forcar"] is True


def test_dry_run_de_outro_servico_nao_segura_atalho_direto(tmp_path, monkeypatch):
    chamadas = []

    def falso(**kwargs):
        chamadas.append(kwargs)
        return ResultadoLimpezaLixeira(executou=True, simulado=kwargs["dry_run"])

    monkeypatch.setattr(cli, "limpar_lixeira_automatica", falso)
    config_dir = tmp_path / "config"
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(cli, "baixar_fila", lambda *a, **k: 0)
    gravar("flags_qobuz", "--dry-run", caminho=str(config_dir / "config.ini"))
    assert cli.main(["dl", "--atalho", "https://tidal.com/album/123"]) == 0
    assert chamadas[-1]["dry_run"] is False  # simulação é do Qobuz, download é do Tidal
