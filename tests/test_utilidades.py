"""Utilidades do núcleo: limitador, trava de arquivo e largura.

Offline e sem rede: aiolimiter/filelock/wcwidth declarados, com a
reserva só-stdlib exercitada desligando a sondagem do pacote.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time

import pytest

from ultra_core import utilidades
from ultra_core.ui.texto import largura_celulas as largura_ui


def _sem_pacote(monkeypatch, nome):
    monkeypatch.setitem(utilidades._sondado, nome, False)


# --- limitador -------------------------------------------------------------


def test_limitador_declarado_ou_reserva():
    assert utilidades.origem_limitador() in ("aiolimiter", "local")
    limitador = utilidades.criar_limitador(2, 0.2)

    async def usar():
        async with limitador:
            pass
        await limitador.acquire()

    asyncio.run(usar())


def test_limitador_reserva_espera_a_ficha(monkeypatch):
    _sem_pacote(monkeypatch, "aiolimiter")
    assert utilidades.origem_limitador() == "local"
    limitador = utilidades.criar_limitador(1, 0.2)
    assert isinstance(limitador, utilidades.LimitadorAssincrono)

    async def usar():
        inicio = time.monotonic()
        async with limitador:
            pass
        async with limitador:
            pass
        return time.monotonic() - inicio

    # Rajada inicial de 1 ficha; a segunda espera ~o período.
    assert asyncio.run(usar()) >= 0.15


def test_limitador_nomes_da_ponte():
    # A ponte do qobuz procura estes nomes em ultra_core.utilidades.
    for nome in ("AsyncLimiter", "FileLock", "largura_celulas"):
        assert getattr(utilidades, nome) is not None


# --- trava de arquivo ------------------------------------------------------


def test_trava_timeout_vira_timeouterror(tmp_path):
    alvo = tmp_path / "dados.json"
    alvo.write_text("{}", encoding="utf-8")
    with utilidades.trava_de_arquivo(str(alvo)):
        # A trava mora ao lado, nunca no arquivo de dados.
        assert (tmp_path / "dados.json.lock").exists()
        assert alvo.read_text(encoding="utf-8") == "{}"
        with pytest.raises(TimeoutError), utilidades.trava_de_arquivo(str(alvo), timeout=0.1):
            pass
    with utilidades.trava_de_arquivo(str(alvo), timeout=0.1):
        pass


def test_trava_reserva_sem_filelock(monkeypatch, tmp_path):
    _sem_pacote(monkeypatch, "filelock")
    assert utilidades.origem_trava() == "local"
    alvo = str(tmp_path / "fila.json")
    with (
        utilidades.trava_de_arquivo(alvo),
        pytest.raises(TimeoutError),
        utilidades.trava_de_arquivo(alvo, timeout=0),
    ):
        pass
    with utilidades.trava_de_arquivo(alvo, timeout=0):
        pass


def test_trava_orfa_nao_bloqueia(tmp_path):
    # .lock velho de processo morto (conteúdo qualquer, sem dono):
    # a trava do SO morreu com o processo, o arquivo sozinho não trava.
    orfao = tmp_path / "dados.json.lock"
    orfao.write_text("pid 999999 de um processo que já morreu", encoding="utf-8")
    inicio = time.monotonic()
    with utilidades.trava_de_arquivo(str(tmp_path / "dados.json"), timeout=2):
        pass
    assert time.monotonic() - inicio < 2
    # E liberar não apaga o arquivo (apagar criaria corrida de órfão).
    assert orfao.exists()


def test_trava_de_processo_morto_libera(tmp_path):
    alvo = tmp_path / "dados.json"
    codigo = (
        "import time\n"
        "from ultra_core.utilidades import trava_de_arquivo\n"
        f"trava = trava_de_arquivo({str(alvo)!r})\n"
        "trava.__enter__()\n"
        "print('travado', flush=True)\n"
        "time.sleep(60)\n"
    )
    filho = subprocess.Popen(
        [sys.executable, "-c", codigo],
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        assert filho.stdout is not None
        assert filho.stdout.readline().strip() == "travado"
        with pytest.raises(TimeoutError), utilidades.trava_de_arquivo(str(alvo), timeout=0.2):
            pass
    finally:
        filho.kill()
        filho.wait(timeout=10)
        if filho.stdout is not None:
            filho.stdout.close()  # pipe aberto vazava ResourceWarning
    # Processo morto: a trava do SO cai junto, sem limpar arquivo.
    with utilidades.trava_de_arquivo(str(alvo), timeout=5):
        pass


def test_trava_degrada_sem_pasta_gravavel(monkeypatch, tmp_path):
    # Pasta do .lock é um arquivo: makedirs falha e a trava degrada
    # para exclusão de thread, com aviso, em vez de derrubar quem grava.
    bloqueio = tmp_path / "bloqueio"
    bloqueio.write_text("x", encoding="utf-8")
    alvo = str(bloqueio / "dados.json")
    with (
        utilidades.trava_de_arquivo(alvo, timeout=1),
        pytest.raises(TimeoutError),
        utilidades.trava_de_arquivo(alvo, timeout=0.1),
    ):
        pass


def test_trava_caminho_literal_e_is_locked(tmp_path):
    caminho = tmp_path / "manual.lock"
    trava = utilidades.FileLock(str(caminho), timeout=1)
    assert not trava.is_locked
    with trava:
        assert trava.is_locked
        assert caminho.exists()
        assert not (tmp_path / "manual.lock.lock").exists()
    assert not trava.is_locked
    trava.release()  # liberar de novo é sem efeito


# --- largura ---------------------------------------------------------------


def test_largura_casos_e_desenho_aprovado():
    assert utilidades.origem_largura() in ("wcwidth", "local")
    assert utilidades.largura_celulas("") == 0
    assert utilidades.largura_celulas("abc") == 3
    assert utilidades.largura_celulas("ção") == 3
    assert utilidades.largura_celulas("á") == 1  # combinante não soma
    assert utilidades.largura_celulas("中文") == 4
    assert utilidades.largura_celulas("\x1b[31mabc\x1b[0m") == 3
    # Símbolos do desenho aprovado valem 2 mesmo onde o wcwidth conta 1:
    # painéis/árvore/resumo não mudam de largura ao trocar a fonte.
    for simbolo in "✔✖♪🎵⭐":
        assert utilidades.largura_celulas(simbolo) == 2
        assert largura_ui(simbolo) == 2
    assert utilidades.largura_texto("中文a") == 5
    assert utilidades.wcswidth("中文a") == 5


def test_largura_reserva_sem_wcwidth(monkeypatch):
    _sem_pacote(monkeypatch, "wcwidth")
    utilidades.largura_caractere.cache_clear()
    try:
        assert utilidades.origem_largura() == "local"
        assert utilidades.largura_celulas("中文a") == 5
        assert utilidades.largura_celulas("✔") == 2
    finally:
        utilidades.largura_caractere.cache_clear()


# --- httpx[http2,socks] ----------------------------------------------------


def test_httpx_http2_e_socks_declarados():
    import importlib.util

    from ultra_core.http_cliente import make_async_client

    # Os extras declarados instalam h2 + socksio (Python puro).
    assert importlib.util.find_spec("h2") is not None
    assert importlib.util.find_spec("socksio") is not None

    async def montar():
        cliente = make_async_client(proxy="socks5://127.0.0.1:1080")
        await cliente.aclose()

    asyncio.run(montar())


def test_dependencias_declaradas_no_pyproject():
    # Contrato dos pisos: cada piso é o mínimo que o código usa
    # (conservador, abaixo do observado no a-Shell, sem forçar
    # upgrade no aparelho), não a versão mais nova. Subir um piso é
    # decisão revisada -- API nova de verdade ou segurança -- e
    # exige atualizar este mapa junto, com a justificativa; bump
    # automático para a última versão (Dependabot, PR #95) não
    # passa. Quem prova compatibilidade com a versão mais nova é o
    # CI, que instala sem lockfile. Espaços são normalizados para o
    # contrato não quebrar com reformatação inocente.
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "pyproject.toml"), encoding="utf-8") as arquivo:
        texto = "".join(arquivo.read().split())
    for trecho in (
        '"setuptools>=77,<85"',
        '"httpx[http2,socks]>=0.29,<1"',
        '"aiolimiter>=1.1"',
        "\"filelock>=3.13,<4;python_version<'3.11'\"",
        "\"filelock>=4.7,<5;python_version>='3.11'\"",
        '"wcwidth>=0.2.5,<0.9"',
        '"mutagen>=1.45"',
        '"tqdm>=4.62"',
        '"cryptography>=3.4.8,<52"',
        '"pytest>=9,<10"',
        '"vulture>=2.11,<3"',
    ):
        assert trecho in texto, trecho
    # Sem a estratégia, o Dependabot volta a subir os pisos para a
    # última versão a cada semana e este contrato quebra de novo.
    caminho = os.path.join(raiz, ".github", "dependabot.yml")
    with open(caminho, encoding="utf-8") as arquivo:
        dependabot = arquivo.read()
    assert 'versioning-strategy: "increase-if-necessary"' in dependabot


def test_trava_contencao_permissionerror_vira_timeout(monkeypatch, tmp_path):
    # No Windows, contenção pode vir como PermissionError do filelock
    # em vez da exceção Timeout dele: não pode degradar (quebraria a
    # exclusão), tem de esperar até o timeout e levantar TimeoutError.
    import errno as errno_mod
    import types

    class FileLockFalso:
        def __init__(self, caminho, timeout=-1, **opcoes):
            self.is_locked = False

        def acquire(self, timeout=None):
            raise PermissionError(errno_mod.EACCES, "ocupada")

        def release(self):
            pass

    falso = types.SimpleNamespace(FileLock=FileLockFalso)
    monkeypatch.setitem(utilidades._sondado, "filelock", falso)
    inicio = time.monotonic()
    with pytest.raises(TimeoutError):
        utilidades.TravaArquivo(str(tmp_path / "x.lock"), timeout=0.2).acquire()
    assert time.monotonic() - inicio >= 0.2
