"""Aviso de demora: relógio falso, matriz larga/estreita/paralelo/JSON/quiet/Atalho."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from ultra_core.demora import (
    ConfigDemora,
    VigiaDemora,
    configurar_demora,
    formatar_espera,
    motivo_de_status,
    postfix_sem_dados,
    reiniciar_demora_para_testes,
    tela_espera_atalho,
    vigia_padrao,
)


class Relogio:
    def __init__(self) -> None:
        self.agora = 1000.0

    def __call__(self) -> float:
        return self.agora

    def avancar(self, segundos: float) -> None:
        self.agora += segundos


def _vigia(relogio: Relogio, saida: list[str], **kwargs) -> VigiaDemora:
    config = ConfigDemora(
        largura=kwargs.pop("largura", 100),
        tty=kwargs.pop("tty", True),
        cor=kwargs.pop("cor", False),
        unicode=kwargs.pop("unicode", True),
        escrever=saida.append,
        relogio=relogio,
        **kwargs,
    )
    return VigiaDemora(config)


def test_nada_ate_4s_linha_viva_aos_5s():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida)
    espera = vigia.iniciar("buscando capa", servico="Apple", item="Álbum X")
    relogio.avancar(4)
    vigia.tick()
    assert saida == []
    relogio.avancar(1)
    vigia.tick()
    assert len(saida) == 1
    assert saida[0].startswith("\r\033[K[*] Aguardando: buscando capa · Apple · Álbum X")
    assert "há 5s" in saida[0]
    espera.concluir()
    assert saida[-1] == "\r\033[K"  # limpa a viva, sem permanente


def test_espera_conhecida_avisa_de_imediato_com_regressiva():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida)
    espera = vigia.iniciar(
        "consultando serviço",
        servico="api.exemplo",
        motivo="limite",
        tentativa=2,
        total_tentativas=4,
        espera_conhecida=30,
    )
    assert saida and "limite de requisições (429)" in saida[0]
    assert "próxima tentativa em 30s" in saida[0]
    relogio.avancar(10)
    vigia.tick()
    assert "próxima tentativa em 20s" in saida[-1]
    espera.concluir()


def test_permanente_aos_30_depois_1_por_minuto_e_fechamento_resumo():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, tty=False)
    espera = vigia.iniciar("buscando capa", servico="Apple", motivo="sem_resposta")
    relogio.avancar(29)
    vigia.tick()
    assert saida == []  # não-TTY: sem transitória
    relogio.avancar(1)
    vigia.tick()
    assert len(saida) == 1 and saida[0].startswith("[!] ")
    assert "\033" not in saida[0]
    relogio.avancar(30)
    vigia.tick()
    assert len(saida) == 1  # no máximo 1/min
    relogio.avancar(31)
    vigia.tick()
    assert len(saida) == 2
    espera.concluir()
    assert "Demora encerrada" in saida[-1]
    resumo = vigia.resumo()
    assert resumo and "Apple" in resumo[0] and "sem resposta" in resumo[0]


def test_paralelo_agregado_uma_linha():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida)
    esperas = [vigia.iniciar("buscando capa", servico="Apple", item=f"Álbum {i}") for i in range(3)]
    relogio.avancar(42)
    vigia.tick()
    vivas = [linha for linha in saida if linha.startswith("\r")]
    assert vivas and "3 esperas" in vivas[-1] and "mais antiga" in vivas[-1]
    for espera in esperas:
        espera.concluir()


def test_estreita_iphone_uma_linha_abreviada():
    texto = formatar_espera("buscando capa", servico="Apple", decorrido=12, proxima_em=6, largura=48)
    assert texto == "[*] Apple: aguardando · 12s · tenta em 6s"
    assert "\n" not in texto


def test_json_sem_texto_so_evento():
    relogio, saida, eventos = Relogio(), [], []
    vigia = _vigia(relogio, saida, json_modo=True, eventos=eventos.append)
    espera = vigia.iniciar("buscando capa", servico="Apple", motivo="limite")
    relogio.avancar(35)
    vigia.tick()
    assert saida == []
    assert eventos and eventos[0]["evento"] == "demora"
    assert eventos[0]["motivo"] == "limite de requisições (429)"
    espera.concluir()
    assert saida == []


def test_quiet_nada_ate_60s():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, quiet=True, tty=False)
    espera = vigia.iniciar("buscando capa", servico="Apple", espera_conhecida=90)
    relogio.avancar(59)
    vigia.tick()
    assert saida == []
    relogio.avancar(1)
    vigia.tick()
    assert saida and saida[0].startswith("[!] ")
    espera.concluir()


def test_no_color_e_ascii():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, cor=False, unicode=False, tty=False)
    espera = vigia.iniciar("buscando capa", servico="Apple", motivo="limite")
    relogio.avancar(31)
    vigia.tick()
    assert saida and "\033" not in saida[0]
    assert saida[0].isascii()
    espera.concluir()


def test_accent_so_no_rotulo():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, cor=True, accent="255;0;0")
    espera = vigia.iniciar("buscando capa", servico="Apple")
    relogio.avancar(6)
    vigia.tick()
    linha = saida[-1]
    assert "\033[38;2;255;0;0m[*] Aguardando: \033[0mbuscando capa" in linha
    espera.concluir()


def test_login_usuario_nao_e_demora_incomum_mas_conta_validade():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida)
    espera = vigia.iniciar(
        "aguardando login",
        servico="Tidal",
        motivo="usuario",
        aguardando_usuario=True,
        validade=300,
    )
    relogio.avancar(120)
    vigia.tick()
    assert not any(linha.startswith("[!]") for linha in saida)
    assert "válido por mais 3min" in saida[-1]
    espera.concluir()
    assert vigia.resumo() == []


def test_nunca_token_url_query():
    texto = formatar_espera(
        "consultando https://api.exemplo/x?token=segredo123",
        servico="api.exemplo",
        item="code=abc123 Álbum",
        motivo="motivo inventado com token=segredo123",
        decorrido=40,
        largura=120,
    )
    assert "segredo123" not in texto and "abc123" not in texto
    assert "https://" not in texto and "?" not in texto
    assert "aguardando" in texto  # motivo fora do vocabulário fechado degrada


def test_postfix_sem_dados_e_bytes_fluindo():
    assert postfix_sem_dados(100.0, agora=104.0) == ""
    assert postfix_sem_dados(100.0, agora=112.0) == "sem dados há 12s"
    assert postfix_sem_dados(None, agora=112.0) == ""


def test_isolamento_demora_entre_testes_e_postfix_do_padrao(monkeypatch):
    """Poluição quiet/Atalho/inativo/limiar/env não alcança o próximo teste.

    Determinístico sem depender da ordem (pytest-randomly): exercita o
    mesmo ``demora_isolada()`` da fixture autouse do ``tests/conftest.py``
    (carregado pelo caminho, pois ``tests`` não é pacote). Antes da
    fixture, a configuração herdada fazia a linha da espera conhecida
    e o postfix da espera do vigia padrão sumirem; o
    ``postfix_sem_dados`` puro nunca dependeu do global e segue igual.
    """
    import importlib.util

    caminho = Path(__file__).with_name("conftest.py")
    spec = importlib.util.spec_from_file_location("conftest_demora", caminho)
    assert spec is not None and spec.loader is not None
    conftest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conftest)

    # O "teste anterior": superfície do Atalho/quiet, vigia desligado,
    # limiar vazado, escrita presa numa lista velha e env desligando.
    saida_velha: list[str] = []
    monkeypatch.setenv("ULTRA_CORE_DEMORA", "off")
    configurar_demora(
        quiet=True,
        atalho=True,
        json_modo=True,
        ativo=False,
        escrever=saida_velha.append,
        tty=True,
        cor=False,
        largura=100,
        limiar_viva=999.0,
        unicode=False,
    )

    with conftest.demora_isolada():
        assert "ULTRA_CORE_DEMORA" not in os.environ
        vigia = vigia_padrao()
        assert vigia.config.quiet is False
        assert vigia.config.atalho is False
        assert vigia.config.json_modo is False
        assert vigia.config.ativo is True
        assert vigia.config.escrever is None
        assert vigia.config.limiar_viva == 5.0

        # No padrão, a espera conhecida avisa de imediato e o postfix
        # da espera do vigia padrão aparece aos 12 s sem bytes.
        relogio, saida = Relogio(), []
        configurar_demora(escrever=saida.append, tty=True, cor=False, largura=100, relogio=relogio)
        espera = vigia.iniciar("buscando capa", servico="Apple", espera_conhecida=60)
        assert saida and "Apple" in saida[0]
        espera.registrar_bytes()
        relogio.avancar(12)
        assert espera.postfix() == "sem dados há 12s"
        espera.concluir()
        assert saida_velha == []

        # Poluir de novo dentro do isolamento não vaza para fora dele.
        configurar_demora(quiet=True, atalho=True, ativo=False, limiar_viva=999.0)

    # Ambiente original restaurado e vigia resetado ao sair: sem
    # reiniciar na mão, o próximo acesso já nasce no padrão.
    assert os.environ["ULTRA_CORE_DEMORA"] == "off"
    monkeypatch.delenv("ULTRA_CORE_DEMORA")
    vigia = vigia_padrao()
    assert vigia.config.quiet is False
    assert vigia.config.atalho is False
    assert vigia.config.ativo is True
    assert vigia.config.limiar_viva == 5.0


def test_atalho_texto_puro_32():
    for texto in (
        tela_espera_atalho("Tidal", tentativa=2, total_tentativas=5),
        tela_espera_atalho("Qobuz", proxima_em=30),
        tela_espera_atalho(""),
    ):
        assert len(texto) <= 32
        assert "\033" not in texto and "{" not in texto


def test_motivo_de_status_fechado():
    assert motivo_de_status(429) == "limite"
    assert motivo_de_status(503) == "servidor_instavel"
    assert motivo_de_status(500) == "servidor_erro"
    assert motivo_de_status(408) == "sem_resposta"


def test_dormir_sync_em_fatias_tickando(monkeypatch):
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida)
    dormidas = []
    monkeypatch.setattr(
        "ultra_core.demora.time.sleep",
        lambda s: (dormidas.append(s), relogio.avancar(s)),
    )
    espera = vigia.iniciar("consultando serviço", servico="api", motivo="cooldown")
    vigia.dormir_sync(6, espera)
    assert dormidas == [1.0] * 6
    assert saida  # espera conhecida >= 4 avisou
    espera.concluir()


def test_vigiar_async_sem_thread_nova():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida)

    async def cenario():
        async with vigia.vigiar_async("buscando capa", servico="Apple"):
            relogio.avancar(7)
            vigia.tick()
            await asyncio.sleep(0)

    asyncio.run(cenario())
    assert any("Apple" in linha for linha in saida)


def test_configurar_padrao_e_atalho_silencia():
    reiniciar_demora_para_testes()
    try:
        saida: list[str] = []
        vigia = configurar_demora(atalho=True, escrever=saida.append, tty=True)
        assert vigia is vigia_padrao()
        espera = vigia.iniciar("buscando capa", servico="Apple", espera_conhecida=60)
        vigia.tick()
        assert saida == []  # Atalho: heartbeat é o banner, não esta linha
        espera.concluir()
        with pytest.raises(TypeError):
            configurar_demora(inexistente=True)
    finally:
        reiniciar_demora_para_testes()


def test_http_retry_avisa_motivo_e_tentativa(monkeypatch):
    """Integração: 429 do HTTP resiliente alimenta o vigia padrão."""
    from ultra_core import http_resiliente
    from ultra_core.demora import reiniciar_demora_para_testes as reiniciar

    reiniciar()
    saida: list[str] = []
    configurar_demora(escrever=saida.append, tty=True, cor=False, largura=120)
    monkeypatch.setattr(http_resiliente.time, "sleep", lambda _s: None)
    http_resiliente._reset_state_for_tests()

    class Resposta:
        status_code = 429

        def __init__(self):
            self.headers = {"Retry-After": "30"}

        def close(self):
            pass

    class Cliente:
        def __init__(self):
            self.chamadas = 0

        def get(self, url, **kwargs):
            self.chamadas += 1
            if self.chamadas == 1:
                return Resposta()
            resposta = Resposta()
            resposta.status_code = 200
            return resposta

    try:
        resposta = http_resiliente.request_sync(Cliente(), "GET", "https://api.exemplo/x?token=s")
        assert resposta.status_code == 200
        junto = "".join(saida)
        assert "limite de requisições (429)" in junto
        assert "token=s" not in junto and "?" not in junto
    finally:
        http_resiliente._reset_state_for_tests()
        reiniciar()


def test_paralelo_permanente_agregado_um_so():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, tty=False)
    esperas = [vigia.iniciar("buscando capa", servico="Apple") for _ in range(3)]
    relogio.avancar(35)
    vigia.tick()
    permanentes = [linha for linha in saida if linha.startswith("[!]")]
    assert len(permanentes) == 1 and "3 esperas longas" in permanentes[0]
    for espera in esperas:
        espera.concluir()
    fechamentos = [linha for linha in saida if "Demora encerrada" in linha]
    assert len(fechamentos) == 1


def test_quiet_fechamento_antes_de_60_silencioso():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, quiet=True, tty=False)
    espera = vigia.iniciar("buscando capa", servico="Apple")
    relogio.avancar(40)
    vigia.tick()
    espera.concluir()
    assert saida == []
    assert vigia.resumo()  # contabiliza >= 30 s mesmo sem anunciar


def test_json_aviso_com_proxima_tentativa():
    relogio, saida, eventos = Relogio(), [], []
    vigia = _vigia(relogio, saida, json_modo=True, eventos=eventos.append)
    espera = vigia.iniciar("consultando serviço", servico="api", motivo="limite", espera_conhecida=30)
    relogio.avancar(10)
    vigia.tick()
    avisos = [e for e in eventos if e["tipo"] == "aviso"]
    assert avisos and avisos[-1]["proxima_em_s"] == 20.0
    espera.concluir()


def test_executor_arma_vigia_do_laco_principal():
    """Operação bloqueante no executor avisa sem outro vigia ativo."""
    import time as _time

    from ultra_core.demora import configurar_demora as configurar
    from ultra_core.demora import reiniciar_demora_para_testes as reiniciar
    from ultra_core.demora import vigiar as vigiar_padrao_ctx
    from ultra_core.executores import rodar

    reiniciar()
    saida: list[str] = []
    configurar(escrever=saida.append, tty=True, cor=False, largura=100, limiar_viva=0.1)

    def bloqueante():
        with vigiar_padrao_ctx("acessando biblioteca", motivo="banco"):
            _time.sleep(1.2)
        return 42

    try:
        assert asyncio.run(rodar("disco", bloqueante)) == 42
        assert any("acessando biblioteca" in linha for linha in saida), saida
    finally:
        reiniciar()


def test_pausas_sequenciais_cada_uma_avisa():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, tty=False)
    for _ in range(2):
        espera = vigia.iniciar("aguardando nova tentativa", motivo="pausa")
        relogio.avancar(35)
        vigia.tick()
        espera.concluir()
        relogio.avancar(5)
    permanentes = [linha for linha in saida if linha.startswith("[!]")]
    assert len(permanentes) == 4  # aviso + fechamento, nas duas pausas


def test_linha_viva_nunca_ocupa_ultima_coluna_nem_repete():
    # Foto 2026-12-26 (deezer, álbum paralelo): a linha viva estourava
    # a largura pelo prefixo "[*] ", quebrava no a-Shell e cada
    # redesenho virava um "Aguardando" permanente novo.
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=80)
    esperas = [
        vigia.iniciar(
            "baixando faixa",
            servico="Deezer",
            item=f"Doja Cat — slide · {i},6 MiB/17,6 MiB · 15% · 646 KiB/s · restam ~23s",
            motivo="rede",
            tentativa=1,
            total_tentativas=4,
        )
        for i in range(4)
    ]
    relogio.avancar(6)
    for _ in range(5):
        relogio.avancar(1)
        vigia.tick()
    vivas = [linha for linha in saida if linha.startswith("\r")]
    assert vivas
    for linha in vivas:
        visivel = linha.removeprefix("\r\033[K")
        assert "\n" not in visivel
        assert len(visivel) <= 79  # largura - 1, prefixo incluído
    for espera in esperas:
        espera.concluir()


def test_bytes_fluindo_nao_e_aguardando_so_stall():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=100)
    espera = vigia.iniciar("baixando faixa", servico="Deezer", item="slide", motivo="rede")
    for _ in range(10):
        relogio.avancar(2)
        espera.registrar_bytes()
        vigia.tick()
    assert saida == []  # 20 s baixando de verdade: sem "Aguardando"
    relogio.avancar(6)  # stall: sem byte novo há >= 5 s
    vigia.tick()
    assert saida and "Aguardando" in saida[-1]
    espera.registrar_bytes()  # voltou a fluir: linha some
    vigia.tick()
    assert saida[-1] == "\r\033[K"
    espera.concluir()


def test_limpar_linha_viva_antes_de_permanente_redesenha():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=100)
    espera = vigia.iniciar("buscando letra", servico="LrcRed", item="slide")
    relogio.avancar(6)
    vigia.tick()
    assert "Aguardando" in saida[-1]
    vigia.limpar_linha_viva()  # print permanente entra aqui
    assert saida[-1] == "\r\033[K"
    vigia.tick()  # redesenha já, abaixo da permanente
    assert "Aguardando" in saida[-1]
    espera.concluir()


def test_estreita_32_rotulo_longo_nao_estoura_nem_perde_contagem():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=32)
    espera = vigia.iniciar("aguardando nova tentativa", espera_conhecida=10)
    assert saida
    visivel = saida[-1].removeprefix("\r\033[K")
    assert len(visivel) <= 31
    assert "10s" in visivel
    espera.concluir()


def test_download_longo_fluindo_sem_fechamento_nem_resumo():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=100)
    espera = vigia.iniciar("baixando faixa", servico="Deezer", item="slide", motivo="rede")
    for _ in range(40):
        relogio.avancar(1)
        espera.registrar_bytes()
        vigia.tick()
    espera.concluir()
    assert saida == []
    assert vigia.resumo() == []


def test_stall_observado_continua_no_fechamento_mesmo_apos_retomar():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=100)
    espera = vigia.iniciar("baixando faixa", servico="Deezer", item="slide", motivo="rede")
    espera.registrar_bytes()
    relogio.avancar(35)  # stall longo: permanente sai
    vigia.tick()
    assert any(linha.startswith("[!]") for linha in saida)
    espera.registrar_bytes()  # retomou
    relogio.avancar(2)
    espera.concluir()
    assert "Demora encerrada" in saida[-1]
    assert vigia.resumo()


def test_ascii_32_preserva_contagem_e_47_nao_ocupa_ultima_coluna():
    from ultra_core.demora import _truncar_celulas

    ascii_cortado = _truncar_celulas("aguardando | 0s | tenta em 5s", 14, unicode=False)
    assert "tenta em 5s" in ascii_cortado and len(ascii_cortado) <= 14
    estreita = _truncar_celulas(
        "aguardando nova tentativa: aguardando · 0s · tenta em 5s",
        46,
    )
    assert len(estreita) <= 46 and "tenta em 5s" in estreita
