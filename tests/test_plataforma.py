"""Cross-platform: Windows/macOS/Linux/iOS/Termux simulados no Linux."""

from __future__ import annotations

import json
import os
import pathlib
import signal
import stat
import sys
import unicodedata

import pytest

from ultra_core import plataforma
from ultra_core.cache import CacheCompartilhado
from ultra_core.configuracao import backup_sem_segredos, caminho_config_nativo, texto_sem_segredos
from ultra_core.orquestrador import fila as fila_mod
from ultra_core.orquestrador.cli import main
from ultra_core.orquestrador.config import Config, ler_config
from ultra_core.plataforma import (
    ajustar_caminho_total,
    aplicar_permissao_privada,
    chave_colisao,
    citar_argumento,
    comando_notificacao,
    detectar_dispositivo,
    dividir_comando,
    estado_terminal,
    exemplos_hooks,
    expandir_caminho,
    juntar_comando,
    migrar_arquivo_sem_perda,
    notificar,
    pasta_cache_nativa,
    pasta_config_nativa,
    pasta_dados_nativa,
    pasta_downloads_padrao,
    preparar_terminal,
    resolver_colisao,
    resolver_executavel,
    sinais_encerramento,
    truncar_componente_bytes,
)
from ultra_core.ui import TerminalUI, extrair_links, hiperlink, link_arquivo, remover_osc8

# --- comando em texto: shlex Windows ------------------------------------


def test_dividir_comando_windows_preserva_barras_e_aspas():
    assert dividir_comando(r"C:\Users\Eduardo\qdl.exe dl", windows=True) == [
        r"C:\Users\Eduardo\qdl.exe",
        "dl",
    ]
    assert dividir_comando(r'"C:\Program Files\qdl.exe" --pasta "D:\Música Nova"', windows=True) == [
        r"C:\Program Files\qdl.exe",
        "--pasta",
        r"D:\Música Nova",
    ]
    # Barra antes de aspa escapa a aspa; barra comum fica.
    assert dividir_comando(r'prog "a\"b" c\\d', windows=True) == ["prog", 'a"b', r"c\\d"]
    assert dividir_comando("", windows=True) == []
    assert dividir_comando("prog 'a b'", windows=False) == ["prog", "a b"]


def test_juntar_e_citar_por_sistema():
    partes = [r"C:\Program Files\qdl.exe", "--pasta", "D:\\Música Nova"]
    linha = juntar_comando(partes, windows=True)
    assert "'" not in linha
    assert dividir_comando(linha, windows=True) == partes
    assert citar_argumento("sem-espaco", windows=True) == "sem-espaco"
    assert citar_argumento("com espaco", windows=True) == '"com espaco"'
    assert juntar_comando(["qdl", "a b"], windows=False) == "qdl 'a b'"


def test_expandir_caminho_variaveis_e_til():
    env = {"USERPROFILE": r"C:\Users\Eduardo", "HOME": "/home/edu"}
    assert expandir_caminho(r"%USERPROFILE%\Music", env=env) == r"C:\Users\Eduardo\Music"
    assert expandir_caminho("$HOME/Music", env=env) == "/home/edu/Music"
    assert expandir_caminho("${HOME}/Music", env=env) == "/home/edu/Music"
    assert expandir_caminho("~/Music", env=env, casa="/home/edu") == "/home/edu/Music"
    # Variável desconhecida não apaga meio caminho.
    assert expandir_caminho("%NAO_EXISTE%\\Music", env=env) == "%NAO_EXISTE%\\Music"


def test_resolver_executavel_pathext_e_caminho(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for nome in ("qdl.exe", "tdl.bat"):
        (bin_dir / nome).write_text("x", encoding="utf-8")
    env = {"PATH": str(bin_dir), "PATHEXT": ".EXE;.BAT;.CMD"}
    assert resolver_executavel("qdl", env=env, windows=True) == str(bin_dir / "qdl.exe")
    assert resolver_executavel("tdl", env=env, windows=True) == str(bin_dir / "tdl.bat")
    assert resolver_executavel("nada", env=env, windows=True) is None
    assert resolver_executavel(str(bin_dir / "qdl"), env=env, windows=True) == str(bin_dir / "qdl.exe")
    assert resolver_executavel("", env=env, windows=True) is None
    # Ordem do PATHEXT manda: .EXE antes de .BAT mesmo com as duas
    # grafias no disco (FS sensível a caixa na simulação).
    (bin_dir / "ambos.EXE").write_text("x", encoding="utf-8")
    (bin_dir / "ambos.bat").write_text("x", encoding="utf-8")
    escolhido = resolver_executavel("ambos", env=env, windows=True)
    assert escolhido is not None and escolhido.lower().endswith(".exe")
    # Arquivo pelado (sobra de clone/shebang) não sombreia o .exe no
    # Windows: sem extensão ele nem executaria pelo cmd/CreateProcess.
    (bin_dir / "qdl").write_text("x", encoding="utf-8")
    assert resolver_executavel("qdl", env=env, windows=True) == str(bin_dir / "qdl.exe")
    assert resolver_executavel(str(bin_dir / "qdl"), env=env, windows=True) == str(bin_dir / "qdl.exe")
    (bin_dir / "so-pelado").write_text("x", encoding="utf-8")
    assert resolver_executavel("so-pelado", env=env, windows=True) is None


def test_flags_config_regra_do_sistema(monkeypatch):
    config = Config(valores={"flags_qobuz": r'--pasta "D:\Música Nova"'})
    monkeypatch.setattr(plataforma.sys, "platform", "win32")
    assert config.flags("qobuz") == ["--pasta", r"D:\Música Nova"]


# --- pastas nativas, migração, downloads ---------------------------------


@pytest.mark.parametrize(
    ("dispositivo", "env", "esperado"),
    [
        ("windows", {"APPDATA": r"C:\Users\E\AppData\Roaming"}, r"C:\Users\E\AppData\Roaming/ultra-dl"),
        ("macos", {}, "/home/e/Library/Application Support/ultra-dl"),
        ("linux", {"XDG_CONFIG_HOME": "/xdg/config"}, "/xdg/config/ultra-dl"),
        ("linux", {}, "/home/e/.config/ultra-dl"),
        ("termux", {}, "/home/e/.config/ultra-dl"),
        ("ios", {}, "/home/e/Documents/.ultra-dl"),
    ],
)
def test_pasta_config_nativa(dispositivo, env, esperado):
    caminho = pasta_config_nativa("ultra-dl", env=env, casa="/home/e", dispositivo=dispositivo)
    assert caminho.replace("\\", "/") == esperado.replace("\\", "/")


def test_pastas_cache_dados_e_downloads(tmp_path):
    assert (
        pasta_cache_nativa(
            "ultra-dl", env={"LOCALAPPDATA": r"C:\Local"}, casa="/h", dispositivo="windows"
        ).replace("\\", "/")
        == "C:/Local/ultra-dl/Cache"
    )
    assert (
        pasta_cache_nativa("ultra-dl", env={}, casa="/h", dispositivo="macos").replace("\\", "/")
        == "/h/Library/Caches/ultra-dl"
    )
    assert (
        pasta_dados_nativa("ultra-dl", env={}, casa="/h", dispositivo="linux").replace("\\", "/")
        == "/h/.local/share/ultra-dl"
    )
    assert pasta_downloads_padrao(env={}, casa="/h", dispositivo="ios").replace("\\", "/") == "/h/Documents"
    assert pasta_downloads_padrao(env={}, casa=str(tmp_path), dispositivo="termux") == str(
        tmp_path / "Downloads"
    )
    (tmp_path / "storage").mkdir()
    assert pasta_downloads_padrao(env={}, casa=str(tmp_path), dispositivo="termux") == str(
        tmp_path / "storage" / "shared" / "Download"
    )
    assert (
        pasta_downloads_padrao(env={"XDG_DOWNLOAD_DIR": "/midia"}, casa="/h", dispositivo="linux") == "/midia"
    )


def test_detectar_termux_e_outros():
    assert detectar_dispositivo({"TERMUX_VERSION": "0.118"}, "linux", "/h") == "termux"
    assert detectar_dispositivo({"PREFIX": "/data/data/com.termux/files/usr"}, "linux", "/h") == "termux"
    assert detectar_dispositivo({}, "android", "/h") == "termux"
    assert detectar_dispositivo({}, "win32", "/h") == "windows"
    assert detectar_dispositivo({}, "darwin", "/Users/e") == "macos"
    assert detectar_dispositivo({}, "freebsd", "/h") == "outro"


def test_migrar_sem_perda(tmp_path):
    origem = tmp_path / "legado" / "config.ini"
    origem.parent.mkdir()
    origem.write_text("[geral]\naccent_color = red\n", encoding="utf-8")
    destino = tmp_path / "nativo" / "config.ini"
    assert migrar_arquivo_sem_perda(str(origem), str(destino)) is True
    assert destino.read_text(encoding="utf-8") == origem.read_text(encoding="utf-8")
    assert origem.exists()  # origem fica
    if os.name == "posix":
        assert stat.S_IMODE(destino.stat().st_mode) == 0o600
    # Destino existente manda; segunda migração não sobrescreve.
    destino.write_text("novo\n", encoding="utf-8")
    assert migrar_arquivo_sem_perda(str(origem), str(destino)) is False
    assert destino.read_text(encoding="utf-8") == "novo\n"
    assert migrar_arquivo_sem_perda(str(tmp_path / "nada.ini"), str(tmp_path / "x.ini")) is False


def test_config_nativa_e_backup_sem_segredos(tmp_path):
    caminho = caminho_config_nativo(
        "qobuz-dl-ultra", env={"APPDATA": r"C:\Roaming"}, casa="/h", dispositivo="windows"
    )
    assert caminho.replace("\\", "/") == "C:/Roaming/qobuz-dl-ultra/config.ini"
    texto = (
        "[qobuz]\nemail = e@x\npassword = segredo\n\tcontinuacao-secreta\n"
        "user_token = abc\naccent_color = red\n"
    )
    limpo = texto_sem_segredos(texto)
    assert "segredo" not in limpo and "continuacao" not in limpo
    assert "abc" not in limpo and "e@x" not in limpo
    assert "accent_color = red" in limpo
    config = tmp_path / "config.ini"
    config.write_text(texto, encoding="utf-8")
    destino = backup_sem_segredos(str(config))
    # Contrato dos programas: ao lado do config, sem carimbo.
    assert destino.endswith("config.ini.backup.ini")
    assert os.path.isfile(destino)
    assert "segredo" not in pathlib.Path(destino).read_text(encoding="utf-8")
    outro = backup_sem_segredos(str(config))
    assert outro.endswith("config.ini.backup (2).ini")
    assert outro != destino  # nunca sobrescreve backup anterior


def test_permissao_privada_posix_e_acl_windows(tmp_path):
    arquivo = tmp_path / "config.ini"
    arquivo.write_text("x", encoding="utf-8")
    if os.name == "posix":
        assert aplicar_permissao_privada(str(arquivo)) is True
        assert stat.S_IMODE(arquivo.stat().st_mode) == 0o600
    chamadas = []

    class Resultado:
        returncode = 0

    def runner(comando, **kwargs):
        chamadas.append(comando)
        return Resultado()

    assert (
        aplicar_permissao_privada(str(arquivo), sistema="win32", env={"USERNAME": "Eduardo"}, runner=runner)
        is True
    )
    assert chamadas[0][0] == "icacls" and "Eduardo:F" in chamadas[0]
    assert aplicar_permissao_privada(str(arquivo), sistema="win32", env={}, runner=runner) is False


# --- orçamento de caminho e colisão ---------------------------------------


def test_truncar_componente_bytes_preserva_extensao():
    nome = "Ｍ" * 100 + ".flac"  # fullwidth: 3 bytes cada
    truncado = truncar_componente_bytes(nome)
    assert len(truncado.encode("utf-8")) <= 255
    assert truncado.endswith(".flac") and "..." in truncado
    assert truncar_componente_bytes("curto.flac") == "curto.flac"


def test_ajustar_caminho_total_windows_260():
    base = r"C:\Users\Eduardo\Music"
    relativo = "Album/Artista - " + "Álbum Longo " * 20 + "[FLAC 24/96]/01. " + "Faixa " * 30 + ".flac"
    final = ajustar_caminho_total(base, relativo, sistema="win32")
    assert len(final) <= 260
    assert final.endswith(".flac")
    assert final.startswith(base)
    with pytest.raises(ValueError, match="base longa demais"):
        ajustar_caminho_total("C:\\" + "pasta\\" * 60, "a.flac", sistema="win32")
    # Fora do Windows, só o componente limita.
    assert (
        ajustar_caminho_total("/home/e/Music", "Album/01. Faixa.flac", sistema="linux").replace("\\", "/")
        == "/home/e/Music/Album/01. Faixa.flac"
    )


def test_ajustar_caminho_multibyte_nao_trava():
    # Regressão: base longa + componente multibyte com ponto. O corte
    # forçado preservava a "extensão" longa, o componente saía igual
    # ou maior e o laço nunca terminava (travou o CI do qobuz).
    base = "C:\\" + "x" * 246
    caminho = ajustar_caminho_total(base, "夜に駆ける.完全生産限定盤", sistema="win32")
    assert len(caminho) <= 260
    assert caminho.startswith(base)


def test_ajustar_caminho_componentes_curtos_e_impossivel():
    # Componentes de 8 caracteres ainda podem ceder: erro só quando
    # nem 1 caractere por componente cabe no orçamento.
    base = "C:\\" + "x" * 246
    caminho = ajustar_caminho_total(base, "aaaaaaaa/bbbbbbbb", sistema="win32")
    assert len(caminho) <= 260
    with pytest.raises(ValueError, match="não cabe"):
        ajustar_caminho_total("C:\\" + "x" * 254, "a/b", sistema="win32")


def test_ajustar_caminho_pasta_pontuada_nao_rejeita():
    # Pasta curta pontuada (raiz de 1 caractere): preservar o sufixo
    # como "extensão" não encolhe; o corte genérico resolve e a
    # faixa mantém a extensão (devin-ai).
    base = "C:\\" + "x" * 245
    caminho = ajustar_caminho_total(base, "A.1234567890/faixa.flac", sistema="win32")
    assert len(caminho) <= 260
    assert caminho.endswith(".flac")


def test_truncar_componente_bytes_limite_zero():
    assert truncar_componente_bytes("abc", 0) == ""
    assert len(truncar_componente_bytes("Ｍ" * 10, 8).encode("utf-8")) <= 8


def test_colisao_componente_longo_respeita_bytes():
    # O sufixo " (2)" não pode estourar os 255 bytes do componente,
    # com ou sem pasta no caminho.
    nome = "Ｍ" * 100 + ".flac"
    resolvido = resolver_colisao(nome, existentes=[nome])
    assert len(resolvido.encode("utf-8")) <= 255
    assert resolvido.endswith(" (2).flac")
    com_pasta = resolver_colisao(f"pasta/{nome}", existentes=[f"pasta/{nome}"])
    # No Windows o separador volta como barra invertida.
    normalizado = com_pasta.replace("\\", "/")
    assert normalizado.startswith("pasta/")
    assert len(normalizado.split("/")[-1].encode("utf-8")) <= 255
    assert normalizado.endswith(" (2).flac")


def test_backup_contrato_proxy_webhook_ntfy_e_continuacao(tmp_path):
    # Contrato que o qobuz contornava com reserva local: proxy com
    # senha, webhook/ntfy e continuação multilinha redigidos.
    config = tmp_path / "config.ini"
    config.write_text(
        "[qobuz]\nproxy = http://user:pass@host:8080\n"
        "webhook_url = https://hooks.example/segredo\n"
        "ntfy = topico-secreto\n"
        "user_auth_token = parte1\n    parte2-secreta\n"
        "quality = 27\n",
        encoding="utf-8",
    )
    destino = backup_sem_segredos(str(config))
    texto = pathlib.Path(destino).read_text(encoding="utf-8")
    for segredo in ("pass@host", "hooks.example", "topico-secreto", "parte1", "parte2"):
        assert segredo not in texto
    assert "quality = 27" in texto


def test_backup_continuacao_chave_recuada_continua_legivel(tmp_path):
    # Chave sensível recuada 4 espaços + continuação: o backup tem de
    # continuar um INI legível (recuo da continuação > o da chave).
    import configparser

    config = tmp_path / "config.ini"
    config.write_text(
        "[qobuz]\n    user_auth_token = parte1\n        parte2\nquality = 27\n",
        encoding="utf-8",
    )
    destino = backup_sem_segredos(str(config))
    texto = pathlib.Path(destino).read_text(encoding="utf-8")
    assert "parte1" not in texto and "parte2" not in texto
    leitor = configparser.ConfigParser()
    leitor.read(destino, encoding="utf-8")
    assert leitor.get("qobuz", "quality") == "27"


def test_backup_redige_segredo_com_dois_pontos_e_apos_branco(tmp_path):
    # INI aceita ":" como separador; e linha em branco/comentário no
    # meio não encerra a continuação do segredo (ConfigParser).
    texto = (
        "[qobuz]\nuser_auth_token: segredo\n\n    parte2-secreta\n"
        "# comentário\n    parte3-secreta\nquality: 27\n"
    )
    limpo = texto_sem_segredos(texto)
    for segredo in ("segredo", "parte2", "parte3"):
        assert segredo not in limpo
    assert "quality: 27" in limpo


def test_backup_continuacao_parecendo_opcao_nao_vaza():
    # Recuo maior é continuação mesmo parecendo opção conhecida: o
    # trecho da credencial não pode ficar no backup (devin-ai).
    # Opção com o mesmo recuo da chave não é continuação e fica.
    texto = (
        "[qobuz]\n    user_auth_token = segredo\n    quality = 27\n"
        "password = outro\n        accent_color = red\n"
    )
    limpo = texto_sem_segredos(texto)
    assert "segredo" not in limpo and "outro" not in limpo
    assert "quality = 27" in limpo
    assert "accent_color" not in limpo


def test_ajustar_caminho_preserva_extensao_cortando_pasta():
    # Base de 248: Album/A.flac estoura por 1; quem cede é a pasta,
    # nunca a extensão da faixa (devin-ai).
    base = "C:\\" + "x" * 245
    caminho = ajustar_caminho_total(base, "Album/A.flac", sistema="win32")
    assert len(caminho) <= 260
    assert caminho.endswith("A.flac")


def test_backup_falha_de_gravacao_nao_deixa_parcial(tmp_path, monkeypatch):
    # Falha ao gravar não deixa backup incompleto ocupando o nome:
    # repetir o comando depois de liberar espaço funciona.
    config = tmp_path / "config.ini"
    config.write_text("[qobuz]\npassword = segredo\n", encoding="utf-8")
    fdopen_real = os.fdopen

    def fdopen_quebrado(*args, **kwargs):
        raise OSError("disco cheio simulado")

    monkeypatch.setattr(os, "fdopen", fdopen_quebrado)
    with pytest.raises(OSError, match="disco cheio"):
        backup_sem_segredos(str(config))
    monkeypatch.setattr(os, "fdopen", fdopen_real)
    assert list(tmp_path.glob("config.ini.backup*")) == []
    assert list(tmp_path.glob(".backup-*")) == []
    destino = backup_sem_segredos(str(config))
    assert destino.endswith("config.ini.backup.ini")


def test_backup_sem_hard_link_usa_exclusivo_direto(tmp_path, monkeypatch):
    # Sistema de arquivos sem hard link: reserva exclusiva direta,
    # sem sobrescrever e sem deixar temporário para trás.
    config = tmp_path / "config.ini"
    config.write_text("[qobuz]\npassword = segredo\n", encoding="utf-8")

    def link_quebrado(*args, **kwargs):
        raise PermissionError("sem hard link simulado")

    monkeypatch.setattr(os, "link", link_quebrado)
    destino = backup_sem_segredos(str(config))
    assert destino.endswith("config.ini.backup.ini")
    assert "segredo" not in pathlib.Path(destino).read_text(encoding="utf-8")
    assert list(tmp_path.glob(".backup-*")) == []


def test_colisao_case_insensitive_nfc_nfd(tmp_path):
    nfc = unicodedata.normalize("NFC", "Álbum.flac")
    nfd = unicodedata.normalize("NFD", "Álbum.flac")
    assert chave_colisao(nfc) == chave_colisao(nfd) == chave_colisao("álbum.FLAC")
    assert resolver_colisao(nfd, existentes=[nfc]) == "Álbum (2).flac"
    assert resolver_colisao("Outro.flac", existentes=[nfc]) == "Outro.flac"
    (tmp_path / nfc).write_text("x", encoding="utf-8")
    resolvido = resolver_colisao(str(tmp_path / "álbum.flac"))
    assert resolvido.endswith("álbum (2).flac")


# --- terminal, notificação, sinais, hooks ---------------------------------


def test_preparar_terminal_utf8_e_vt_simulado():
    class Fluxo:
        def __init__(self):
            self.chamadas = []

        def reconfigure(self, **kwargs):
            self.chamadas.append(kwargs)

    fluxo = Fluxo()
    estado = preparar_terminal(sistema="win32", fluxos=[fluxo], habilitar_vt=lambda: True)
    assert estado == {"windows": True, "vt": True, "utf8": True}
    assert fluxo.chamadas == [{"encoding": "utf-8", "errors": "replace"}]
    estado = estado_terminal(env={"NO_COLOR": "1", "WT_SESSION": "x"}, sistema="win32")
    assert estado["no_color"] is True and estado["vt"] is True


def test_notificacao_so_opt_in():
    chamadas = []

    class Resultado:
        returncode = 0

    def runner(comando, **kwargs):
        chamadas.append(comando)
        return Resultado()

    assert notificar("t", "m", habilitado=False, dispositivo="linux", runner=runner) is False
    assert chamadas == []
    assert notificar("t", "m", habilitado=True, dispositivo="termux", runner=runner) is True
    assert chamadas[0][0] == "termux-notification"
    assert comando_notificacao("t", "m", dispositivo="windows")[0] == "powershell"
    assert comando_notificacao("t", "m", dispositivo="ios") is None


def test_sinais_encerramento_e_hooks():
    recebidos = []
    if sys.platform != "win32":
        # No Windows os.kill(SIGTERM) é TerminateProcess: matava o
        # próprio pytest no meio da suíte (CI 2026-12-21). Lá o
        # encerramento gracioso é Ctrl+C/console, sem SIGTERM real.
        with sinais_encerramento(recebidos.append, sinais=[signal.SIGTERM]):
            os.kill(os.getpid(), signal.SIGTERM)
        assert recebidos == [signal.SIGTERM]
    exemplos = exemplos_hooks()
    assert "PowerShell" in exemplos and "Termux" in exemplos and "ULTRA_CAMINHO" in exemplos


@pytest.mark.parametrize("anterior", [signal.SIG_DFL, signal.SIG_IGN])
def test_sinais_encerramento_restaura_anterior_dfl_ign(anterior):
    original = signal.getsignal(signal.SIGTERM)
    recebidos = []
    try:
        signal.signal(signal.SIGTERM, anterior)
        with sinais_encerramento(recebidos.append, sinais=[signal.SIGTERM]):
            instalado = signal.getsignal(signal.SIGTERM)
            assert instalado not in (signal.SIG_DFL, signal.SIG_IGN)
            instalado(signal.SIGTERM, None)  # dispara sem matar o processo
        assert recebidos == [signal.SIGTERM]
        assert signal.getsignal(signal.SIGTERM) == anterior
    finally:
        signal.signal(signal.SIGTERM, original)


def test_sinais_encerramento_restaura_callable_e_com_excecao():
    original = signal.getsignal(signal.SIGTERM)

    def anterior(numero, frame):
        pass

    try:
        signal.signal(signal.SIGTERM, anterior)
        with (
            pytest.raises(RuntimeError, match="boom"),
            sinais_encerramento(lambda numero: None, sinais=[signal.SIGTERM, signal.SIGTERM]),
        ):
            assert signal.getsignal(signal.SIGTERM) is not anterior
            raise RuntimeError("boom")
        # Duplicata na lista não vaza o handler do bloco como anterior.
        assert signal.getsignal(signal.SIGTERM) is anterior
    finally:
        signal.signal(signal.SIGTERM, original)


@pytest.mark.parametrize("troca", ["callable", signal.SIG_DFL, signal.SIG_IGN])
def test_sinais_encerramento_nao_atropela_troca_feita_dentro(troca):
    original = signal.getsignal(signal.SIGTERM)

    def trocado(numero, frame):
        pass

    novo = trocado if troca == "callable" else troca
    try:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        with sinais_encerramento(lambda numero: None, sinais=[signal.SIGTERM]):
            signal.signal(signal.SIGTERM, novo)
        # A troca de dentro vence: restauração não volta ao anterior.
        assert signal.getsignal(signal.SIGTERM) == novo
    finally:
        signal.signal(signal.SIGTERM, original)


def test_sinais_encerramento_aninhado_restaura_em_cascata():
    original = signal.getsignal(signal.SIGTERM)
    try:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        with sinais_encerramento(lambda numero: None, sinais=[signal.SIGTERM]):
            externo = signal.getsignal(signal.SIGTERM)
            with sinais_encerramento(lambda numero: None, sinais=[signal.SIGTERM]):
                assert signal.getsignal(signal.SIGTERM) is not externo
            assert signal.getsignal(signal.SIGTERM) is externo
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
    finally:
        signal.signal(signal.SIGTERM, original)


def test_sinais_encerramento_anterior_none_nao_vaza_handler(monkeypatch):
    # Handler posto fora do Python (C): signal() devolve None como
    # anterior e não há como repô-lo; a saída cai para SIG_DFL em
    # vez de deixar o handler do bloco engolindo o sinal depois.
    class SinalFalso:
        SIG_DFL = signal.SIG_DFL
        SIG_IGN = signal.SIG_IGN

        def __init__(self):
            self.atual = None

        def signal(self, numero, handler):
            anterior, self.atual = self.atual, handler
            return anterior

        def getsignal(self, numero):
            return self.atual

    falso = SinalFalso()
    monkeypatch.setattr(plataforma, "signal", falso)
    with sinais_encerramento(lambda numero: None, sinais=[15]):
        assert falso.atual is not None
    assert falso.atual == signal.SIG_DFL


# --- OSC 8 completo ---------------------------------------------------------


def test_osc8_esquemas_arquivo_e_parser():
    ui = TerminalUI(cor=True)
    assert hiperlink("javascript:alert(1)", "clique", terminal=ui) == "clique"
    assert hiperlink("https://exemplo.com/a b", terminal=ui).startswith("\x1b]8;;https://exemplo.com/a%20b")
    bel = hiperlink("https://exemplo.com", "x", terminal=ui, terminador="bel")
    assert "\x07" in bel
    arquivo = link_arquivo("/home/e/Música Nova/01.flac", terminal=ui)
    assert "M%C3%BAsica%20Nova/01.flac" in arquivo
    links = extrair_links(hiperlink("https://exemplo.com", "x", terminal=ui, identificador="a1"))
    assert links == [("https://exemplo.com", "a1")]
    assert remover_osc8(arquivo) == "/home/e/Música Nova/01.flac"


# --- cache compartilhado ----------------------------------------------------


def test_cache_compartilhado_ttl_e_segredo(tmp_path):
    cache = CacheCompartilhado(str(tmp_path / "cache"))
    cache.gravar("capa:album-1", {"url": "https://x"}, ttl_segundos=60, agora=1000)
    assert cache.obter("capa:album-1", agora=1030) == {"url": "https://x"}
    assert cache.obter("capa:album-1", agora=2000) is None
    assert cache.obter("ausente") is None
    with pytest.raises(ValueError, match="credencial"):
        cache.gravar("user_token", "abc")
    cache.gravar("velho", 1, ttl_segundos=1, agora=1000)
    assert cache.limpar_expirados(agora=2000) == 1
    assert cache.apagar("velho") is False


# --- udl: doctor --json, completion, hooks, backup, fila retry -------------


@pytest.fixture()
def ambiente_udl(tmp_path, monkeypatch):
    config_dir = tmp_path / "config"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for nome in ("qdl", "tdl"):
        corpo = (
            "import sys\n"
            "print('falso 1.0') if '--version' in sys.argv else None\n"
            "sys.exit(0 if '--version' in sys.argv or 'doctor' in sys.argv else 3)\n"
        )
        if sys.platform == "win32":
            (bin_dir / f"{nome}.py").write_text(corpo, encoding="utf-8")
            (bin_dir / f"{nome}.bat").write_text(
                f'@echo off\r\n"{sys.executable}" "%~dp0{nome}.py" %*\r\nexit /b %ERRORLEVEL%\r\n',
                encoding="utf-8",
                newline="",
            )
        else:
            script = bin_dir / nome
            script.write_text("#!/usr/bin/env python3\n" + corpo, encoding="utf-8")
            script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(config_dir))
    # Fila compartilhada isolada: migração não enxerga filas reais.
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config-irmaos"))
    monkeypatch.setenv("DEEZER_DL_ULTRA_CONFIG_DIR", str(tmp_path / "config-deezer"))
    for variavel in ("ULTRA_DL_FILA_DIR", "QOBUZ_DL_FILA_DIR", "TIDAL_DL_FILA_DIR", "DEEZER_DL_FILA_DIR"):
        monkeypatch.delenv(variavel, raising=False)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("NO_COLOR", "1")
    return config_dir


def test_doctor_json_expandido(ambiente_udl, capsys):
    assert main(["doctor", "--json"]) == 0
    dados = json.loads(capsys.readouterr().out)
    assert dados["ok"] is True
    assert dados["sistema"]["python"]
    assert dados["pastas"]["downloads_padrao"]
    assert dados["pastas"]["cache"]
    assert dados["terminal"]["no_color"] is True
    assert dados["programas"]["qobuz"]["estado"] == "instalado"
    assert dados["programas"]["tidal"]["versao"]
    assert main(["doctor", "--json", "--completo"]) == 0
    dados = json.loads(capsys.readouterr().out)
    assert dados["programas"]["qobuz"]["doctor"]["codigo"] == 0
    assert main(["doctor", "--inventado"]) == 2


def test_completion_powershell_hooks_e_backup(ambiente_udl, capsys):
    assert main(["completion", "powershell"]) == 0
    saida = capsys.readouterr().out
    assert "Register-ArgumentCompleter" in saida and "doctor" in saida
    assert main(["hooks", "exemplos"]) == 0
    assert "PowerShell" in capsys.readouterr().out
    assert main(["config", "set", "notificar", "true"]) == 0
    capsys.readouterr()
    assert ler_config().notificar is True
    assert main(["config", "backup"]) == 0
    assert "Backup sem segredos" in capsys.readouterr().out


def test_fila_retry_registra_tentativas(ambiente_udl, capsys, monkeypatch):
    assert main(["fila", "adicionar", "https://tidal.com/album/1"]) == 0
    capsys.readouterr()
    # Programa falso sai 3 fora de --version/doctor: retry esgota e o
    # item fica na fila com tentativas/erro registrados.
    monkeypatch.setattr("ultra_core.orquestrador.consumo.time.sleep", lambda _s: None)
    assert main(["fila", "rodar", "--tentativas", "2", "--espera", "0"]) == 3
    itens = fila_mod.ler()
    assert len(itens) == 1
    assert itens[0]["tentativas"] == 2
    assert itens[0]["ultimo_erro"] == 3
    assert main(["fila", "listar"]) == 0
    assert "tentativas: 2" in capsys.readouterr().out


def test_workflow_colavel_existe_e_nao_finge_ci():
    import hashlib

    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    caminho = os.path.join(raiz, "docs", "ci-colavel", "tests-crossplatform.yml")
    texto = pathlib.Path(caminho).read_text(encoding="utf-8")
    for trecho in ("windows-latest", "macos-latest", '"3.10"', '"3.13"'):
        assert trecho in texto
    # Ativo desde 2026-12-21: o cabeçalho do modelo não finge mais que
    # o workflow ainda não foi colado.
    assert "ATIVO desde 2026-12-21" in texto
    # Decisão de 2026-12-22: macOS fora do CI de PR/push (fila do
    # GitHub cancelava sem rodar), só semanal/manual; Windows segue
    # em push/PR. O modelo tem de dizer isso nos gatilhos e nos `if`.
    assert "schedule:" in texto and 'cron: "0 6 * * 1"' in texto
    assert "github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'" in texto
    # Nenhuma perna macOS na matriz de PR/push.
    assert "- os: macos" not in texto
    colado = os.path.join(raiz, ".github", "workflows", "tests-crossplatform.yml")
    if os.path.exists(colado):
        # Eduardo colou em 2026-12-21: o CI existe de verdade. O app
        # do GitHub não grava em .github/workflows/, então o modelo
        # novo (macOS semanal/manual) só vira ativo quando Eduardo
        # colar. Até lá, a divergência aceita é exatamente o arquivo
        # antigo conhecido (hash abaixo, macOS ainda em PR) -- nem um
        # byte a mais: qualquer outra divergência derruba o teste, e
        # depois da colagem modelo e ativo voltam a ser idênticos.
        # Checkout no Windows pode converter para CRLF (autocrlf):
        # normaliza a quebra antes de comparar/hash, senão o teste
        # quebra só lá mesmo com o arquivo certo.
        ativo = pathlib.Path(colado).read_bytes().replace(b"\r\n", b"\n")
        hash_antigo = "33e3df2235642e1c3dab6c8cc0bfb1c5682393b702ab5972b7c65feb41715cc5"
        assert ativo == texto.encode("utf-8") or (hashlib.sha256(ativo).hexdigest() == hash_antigo)


# --- regressões do devin-ai no PR #34 ---------------------------------------


def test_migracao_leva_fila_junto(tmp_path, monkeypatch):
    from ultra_core.orquestrador import config as config_mod

    legado = tmp_path / "legado"
    legado.mkdir()
    (legado / "fila.json").write_text('[{"referencia": "https://tidal.com/album/1"}]', encoding="utf-8")
    nativo = tmp_path / "nativo"
    monkeypatch.delenv("ULTRA_DL_CONFIG_DIR", raising=False)
    monkeypatch.setattr(config_mod, "pasta_config", lambda: str(nativo))
    monkeypatch.setattr(config_mod, "pasta_config_legada", lambda: str(legado))
    assert config_mod.migrar_config_legada() is True
    assert (nativo / "fila.json").exists() and (legado / "fila.json").exists()


def test_backup_destino_explicito_nao_sobrescreve(tmp_path):
    config = tmp_path / "config.ini"
    config.write_text("[geral]\naccent_color = red\n", encoding="utf-8")
    with pytest.raises(FileExistsError):
        backup_sem_segredos(str(config), str(config))
    destino = tmp_path / "backup.ini"
    destino.write_text("anterior\n", encoding="utf-8")
    with pytest.raises(FileExistsError):
        backup_sem_segredos(str(config), str(destino))
    assert destino.read_text(encoding="utf-8") == "anterior\n"


def test_lote_para_em_143_sem_chamar_o_segundo(ambiente_udl, monkeypatch):
    from ultra_core.orquestrador import cli as cli_mod
    from ultra_core.orquestrador import programas

    chamadas = []

    def falso_rodar(config, programa, args, *, simular=False):
        # SIGTERM chegou no próprio udl: executar() marca o
        # cancelamento e entrega 143; o lote para sem chamar o segundo.
        chamadas.append(programa)
        programas._CANCELADO_POR_SINAL = True
        return 143

    monkeypatch.setattr(cli_mod, "_rodar", falso_rodar)
    codigo = main(["dl", "https://tidal.com/album/1", "https://qobuz.com/album/a"])
    assert codigo == 143
    assert chamadas == ["tidal"]


def test_batch_windows_linha_unica_e_url_citada():
    from ultra_core.orquestrador.programas import _argv_executavel

    linha = _argv_executavel([r"C:\Program Files\qdl.bat", "dl", "a b"], windows=True)
    interpretador = os.environ.get("COMSPEC", "cmd.exe")
    assert linha == f'{interpretador} /d /s /c ""C:\\Program Files\\qdl.bat" dl "a b""'
    simulado = juntar_comando(["qdl", "dl", "https://tidal.com/album/1?a=1&b=2"], windows=True)
    assert simulado == 'qdl dl "https://tidal.com/album/1?a=1&b=2"'
    assert dividir_comando(simulado, windows=True)[2].endswith("b=2")


def test_capturado_tolera_bytes_invalidos():
    import sys as _sys

    from ultra_core.orquestrador.programas import executar_capturado

    codigo, saida, _erro = executar_capturado(
        [_sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xff\\xfe ok')"]
    )
    assert codigo == 0 and "ok" in saida


def test_migracao_nao_sobrescreve_destino_nascido_no_meio(tmp_path, monkeypatch):
    origem = tmp_path / "fila.json"
    origem.write_text('[{"referencia": "A"}]', encoding="utf-8")
    destino = tmp_path / "novo" / "fila.json"
    link_real = os.link

    def link_com_corrida(tmp, dest):
        # Outra sessão publica e atualiza a fila antes da publicação.
        pathlib.Path(dest).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(dest).write_text('[{"referencia": "A"}, {"referencia": "B"}]', encoding="utf-8")
        return link_real(tmp, dest)

    monkeypatch.setattr(plataforma.os, "link", link_com_corrida)
    assert migrar_arquivo_sem_perda(str(origem), str(destino)) is False
    assert '"B"' in destino.read_text(encoding="utf-8")


def test_citar_windows_barra_final_e_unc():
    linha = juntar_comando(["qdl", "tags", "C:\\Minha Música\\", "--flag"], windows=True)
    assert dividir_comando(linha, windows=True) == ["qdl", "tags", "C:\\Minha Música\\", "--flag"]
    ui = TerminalUI(cor=True)
    unc = link_arquivo(r"\\servidor\musica\01.flac", terminal=ui)
    assert "file://servidor/musica/01.flac" in unc


def test_citar_windows_metacaractere_com_aspa_literal():
    linha = juntar_comando(["tdl", "search", 'R&B"90s"'], windows=True)
    assert linha == 'tdl search "R&B\\"90s\\""'
    assert dividir_comando(linha, windows=True) == ["tdl", "search", 'R&B"90s"']


def test_link_arquivo_prefixo_estendido_windows():
    ui = TerminalUI(cor=True)
    local = link_arquivo(r"\\?\C:\Musica\01.flac", terminal=ui)
    assert "file:///C:/Musica/01.flac" in local
    unc = link_arquivo(r"\\?\UNC\servidor\musica\01.flac", terminal=ui)
    assert "file://servidor/musica/01.flac" in unc


def test_link_arquivo_percentual_literal():
    ui = TerminalUI(cor=True)
    assert "file:///C:/Musica/100%2520.flac" in link_arquivo(r"C:\Musica\100%20.flac", terminal=ui)
    assert "file://servidor/musica/100%2520.flac" in link_arquivo(
        r"\\servidor\musica\100%20.flac", terminal=ui
    )
