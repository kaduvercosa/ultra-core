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
    # Curta e sem repetir: etapa+provedor uma vez, título da largada fora.
    assert saida[0] == "\n\r\033[K[*] Capa: Apple · 5s"
    assert "Álbum X" not in saida[0] and "buscando" not in saida[0]
    espera.concluir()
    assert saida[-1] == "\r\033[K"  # limpa no lugar, sem avançar/saltar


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
    assert saida and saida[0] == "\n\r\033[K[*] Aguardando: api.exemplo · limite (429) · 2/4 · tenta em 30s"
    relogio.avancar(10)
    vigia.tick()
    assert saida[-1].endswith("tenta em 20s") and "próxima tentativa" not in saida[-1]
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
    assert saida[-1] == "[!] Encerrada: Capa Apple · 1min31s\n"
    resumo = vigia.resumo()
    assert resumo and "Apple" in resumo[0] and "sem resposta" in resumo[0]


def test_paralelo_agregado_uma_linha():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida)
    esperas = [vigia.iniciar("buscando capa", servico="Apple", item=f"Álbum {i}") for i in range(3)]
    relogio.avancar(42)
    vigia.tick()
    vivas = [linha for linha in saida if linha.startswith(("\r", "\n\r"))]
    assert vivas and vivas[-1] == "\n\r\033[K[*] 3 esperas: Capa Apple · 42s"
    assert "Álbum" not in vivas[-1] and "mais antiga" not in vivas[-1]
    for espera in esperas:
        espera.concluir()


def test_estreita_iphone_uma_linha_abreviada():
    texto = formatar_espera("buscando capa", servico="Apple", decorrido=12, proxima_em=6, largura=48)
    assert texto == "[*] Capa: Apple · tenta em 6s"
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
    assert linha == "\n\r\033[K\033[38;2;255;0;0m[*] Capa: \033[0mApple · 6s"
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
    assert saida[-1] == "\n\r\033[K[*] Login: Tidal · válido 3min"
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
    assert texto == "[*] Aguardando: api.exemplo · 40s"  # motivo inventado degrada, item fora


def test_postfix_sem_dados_e_bytes_fluindo():
    assert postfix_sem_dados(100.0, agora=104.0) == ""
    assert postfix_sem_dados(100.0, agora=112.0) == "sem dados · 12s"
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
        assert espera.postfix() == "sem dados · 12s"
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
        assert "limite (429)" in junto and "tenta em" in junto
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
    assert permanentes == ["[!] 3 esperas: Capa Apple · 35s\n"]
    for espera in esperas:
        espera.concluir()
    fechamentos = [linha for linha in saida if "Encerrada:" in linha]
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
        assert any("Biblioteca: aguardando" in linha for linha in saida), saida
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
    vivas = [linha for linha in saida if linha.startswith(("\r", "\n\r"))]
    assert vivas
    for linha in vivas:
        visivel = linha.removeprefix("\n").removeprefix("\r\033[K")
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
    assert saida and saida[-1] == "\n\r\033[K[*] Download: Deezer · 26s"
    espera.registrar_bytes()  # voltou a fluir: linha some
    vigia.tick()
    assert saida[-1] == "\r\033[K"  # apaga no lugar, sem avançar
    espera.concluir()


def test_limpar_linha_viva_antes_de_permanente_redesenha():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=100)
    espera = vigia.iniciar("buscando letra", servico="LrcRed", item="slide")
    relogio.avancar(6)
    vigia.tick()
    assert saida[-1] == "\n\r\033[K[*] Letra: LrcRed · 6s"
    vigia.limpar_linha_viva()  # print permanente ocupa o slot aqui
    assert saida[-1] == "\r\033[K"  # apaga no lugar, sem avançar
    vigia.registrar_saida_permanente(ultima_vazia=False)
    vigia.tick()  # redesenha já, um branco abaixo da permanente
    assert saida[-1] == "\n\r\033[K[*] Letra: LrcRed · 6s"
    espera.concluir()


def test_estreita_32_rotulo_longo_nao_estoura_nem_perde_contagem():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=32)
    espera = vigia.iniciar("aguardando nova tentativa", espera_conhecida=10)
    assert saida
    visivel = saida[-1].removeprefix("\n").removeprefix("\r\033[K")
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
    assert saida[-1] == "[!] Encerrada: Download Deezer · 37s\n"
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


def _celulas(texto: str) -> int:
    import unicodedata

    return sum(
        0 if unicodedata.combining(c) else (2 if unicodedata.east_asian_width(c) in {"W", "F"} else 1)
        for c in texto
    )


def test_foto_20261227_agregado_curto_sem_repetir_titulo_etapa_provedor():
    # Foto no a-Shell/iPad (deezer): "[*] Aguardando: 2 esperas · mais
    # antiga: consultando MusicBrainz · MusicBrainz · hate that i made
    # you love me · aguardando vaga · há 17s" -- título já estava na
    # largada e etapa/provedor repetiam. Agora cabe até no iPhone.
    for largura in (80, 60, 48, 40, 37):
        relogio, saida = Relogio(), []
        vigia = _vigia(relogio, saida, largura=largura)
        esperas = [
            vigia.iniciar(
                "consultando MusicBrainz",
                servico="MusicBrainz",
                item="hate that i made you love me",
                motivo="aguardando_vaga",
            )
            for _ in range(2)
        ]
        relogio.avancar(17)
        vigia.tick()
        assert saida[-1] == "\n\r\033[K[*] 2 esperas: MusicBrainz · 17s", largura
        assert "hate" not in saida[-1] and "consultando" not in saida[-1]
        assert saida[-1].count("MusicBrainz") == 1
        for espera in esperas:
            espera.concluir()
        assert saida[-1] == "\r\033[K"  # viva some no lugar, sem permanente/salto


def test_larguras_preservam_etapa_provedor_tempo_sem_ultima_coluna():
    casos = [
        # (operação, kwargs, trechos que sobrevivem em toda largura)
        ("buscando capa", {"servico": "Apple", "item": "Álbum X"}, ("Capa:", "Apple", "16s")),
        ("buscando letra", {"servico": "Musixmatch"}, ("Letra:", "Musixmatch", "6s")),
        (
            "consultando MusicBrainz",
            {"servico": "MusicBrainz", "motivo": "aguardando_vaga"},
            ("Aguardando:", "MusicBrainz", "17s"),
        ),
        ("baixando faixa", {"servico": "Deezer", "motivo": "rede"}, ("Download:", "Deezer", "12s")),
    ]
    for largura in (79, 60, 48, 40, 37):
        for operacao, kwargs, trechos in casos:
            decorrido = int(trechos[-1].removesuffix("s"))
            texto = formatar_espera(operacao, decorrido=decorrido, largura=largura, **kwargs)
            assert _celulas(texto) <= largura - 1, (largura, texto)
            assert "\n" not in texto
            for trecho in trechos:
                assert trecho in texto, (largura, texto)
            assert "Álbum X" not in texto
    # Espera conhecida estreita: motivo/tentativa caem, provedor e
    # contagem ficam; host longo encurta com reticências, tempo inteiro.
    texto = formatar_espera(
        "consultando serviço",
        servico="api.exemplo",
        motivo="limite",
        tentativa=2,
        total_tentativas=4,
        decorrido=10,
        proxima_em=20,
        largura=37,
    )
    assert _celulas(texto) <= 36 and texto.endswith("tenta em 20s") and "…" in texto
    # Provedor CJK conta 2 células por caractere, sem estourar.
    texto = formatar_espera("buscando letra", servico="音楽音楽音楽音楽音楽", decorrido=6, largura=37)
    assert _celulas(texto) <= 36 and texto.endswith("· 6s")


def test_permanente_fechamento_resumo_curtos_e_accent_no_rotulo():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=37, cor=True, accent="255;0;0")
    esperas = [
        vigia.iniciar("consultando MusicBrainz", servico="MusicBrainz", item="stay", motivo="aguardando_vaga")
        for _ in range(2)
    ]
    relogio.avancar(37)
    vigia.tick()
    permanentes = [linha for linha in saida if "[!]" in linha]
    assert permanentes == ["\033[38;2;255;0;0m[!] 2 esperas: \033[0mMusicBrainz · 37s\n"]
    for espera in esperas:
        espera.concluir()
    assert saida[-1] == "\033[38;2;255;0;0m[!] Encerrada: \033[0mMusicBrainz · 37s\n"
    # Resumo curto mesmo em 37: provedor e total sobrevivem.
    assert vigia.resumo() == ["Espera: MusicBrainz · 1min14s"]
    vigia.emitir_resumo()
    assert saida[-1].endswith("MusicBrainz · 1min14s\n")
    assert _celulas(saida[-1].replace("\033[38;2;255;0;0m", "").replace("\033[0m", "").strip()) <= 36


def test_linha_viva_flush_imediato_e_some_sem_residuo():
    # O escrever do vigia é chamado no tick (flush no stderr real em
    # _escrever); concluir limpa a viva e nada permanente sobra.
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=48)
    espera = vigia.iniciar("buscando capa", servico="Apple", item="stay")
    relogio.avancar(16)
    vigia.tick()
    assert saida == ["\n\r\033[K[*] Capa: Apple · 16s"]
    espera.concluir()
    assert saida[-1] == "\r\033[K"  # apaga no lugar, sem avançar
    assert not any(linha.startswith("[!]") for linha in saida)


class _Tela:
    """Terminal mínimo (a-Shell): \\r, \\n e apagar linha, sem cor."""

    encoding = "utf-8"

    def __init__(self) -> None:
        self.linhas = [""]
        self.linha = 0
        self.coluna = 0

    def isatty(self) -> bool:
        return True

    def flush(self) -> None:
        pass

    def write(self, texto: str) -> int:
        import re

        texto = re.sub(r"\x1b\[[0-9;]*m", "", texto)
        indice = 0
        while indice < len(texto):
            caractere = texto[indice]
            if caractere == "\r":
                self.coluna = 0
            elif caractere == "\n":
                self.linha += 1
                self.coluna = 0
            elif caractere == "\x1b":
                casamento = re.match(r"\x1b\[(\d*)K", texto[indice:])
                assert casamento is not None, repr(texto[indice:])
                atual = self.linhas[self.linha]
                self.linhas[self.linha] = "" if casamento.group(1) == "2" else atual[: self.coluna]
                indice += len(casamento.group(0))
                continue
            else:
                atual = self.linhas[self.linha]
                if self.coluna >= len(atual):
                    atual = atual + " " * (self.coluna - len(atual)) + caractere
                else:
                    atual = atual[: self.coluna] + caractere + atual[self.coluna + 1 :]
                self.linhas[self.linha] = atual
                self.coluna += 1
            indice += 1
            while self.linha >= len(self.linhas):
                self.linhas.append("")
        return len(texto)

    def visivel(self) -> list[str]:
        linhas = [linha.rstrip() for linha in self.linhas]
        while linhas and linhas[-1] == "":
            linhas.pop()
        return linhas


def test_etapa_e_demora_dividem_slot_unico_musicbrainz_5_e_7s(monkeypatch):
    # Foto/vídeo do deezer no a-Shell/iPad: etapa e demora se
    # terminavam mutuamente -- "Aguardando: MusicBrainz · 5s", salto,
    # etapa repetida, "· 7s" abaixo. Agora uma linha só atualiza no
    # lugar, com um branco antes e a permanente ocupando o slot.
    from ultra_core.ui import TerminalUI
    from ultra_core.ui import terminal as terminal_mod

    tela = _Tela()
    monkeypatch.setattr(terminal_mod.sys, "stdout", tela)
    relogio = Relogio()
    configurar_demora(escrever=tela.write, tty=True, cor=False, unicode=True, largura=48, relogio=relogio)
    ui = TerminalUI(cor=False, unicode=True, largura=48)
    ui.emit("[02/12] Baixando: slide")
    ui.step_inline("Etapa: consultando")
    assert tela.visivel() == ["[02/12] Baixando: slide", "", "[*] Etapa: consultando"]

    espera = vigia_padrao().iniciar(
        "consultando MusicBrainz", servico="MusicBrainz", motivo="aguardando_vaga"
    )
    relogio.avancar(5)
    vigia_padrao().tick()
    assert tela.visivel() == [
        "[02/12] Baixando: slide",
        "",
        "[*] Aguardando: MusicBrainz · 5s",
    ]

    ui.step_inline("Etapa: ainda consultando")
    assert tela.visivel() == [
        "[02/12] Baixando: slide",
        "",
        "[*] Etapa: ainda consultando",
    ]

    relogio.avancar(2)
    vigia_padrao().tick()
    assert tela.visivel() == [
        "[02/12] Baixando: slide",
        "",
        "[*] Aguardando: MusicBrainz · 7s",
    ]

    espera.concluir()
    ui.emit("[+] Concluído: slide")
    assert tela.visivel() == ["[02/12] Baixando: slide", "", "[+] Concluído: slide"]


def test_respiro_exato_separador_e_caixa_apos_linha_viva(monkeypatch):
    from ultra_core.ui import TerminalUI
    from ultra_core.ui import terminal as terminal_mod

    tela = _Tela()
    monkeypatch.setattr(terminal_mod.sys, "stdout", tela)
    ui = TerminalUI(cor=False, unicode=True, largura=48)
    ui.emit("antes")
    ui.step_inline("aguardando")
    ui.separator()
    ui.emit("resultado")
    assert tela.visivel() == ["antes", "", "resultado"]

    ui.step_inline("aguardando de novo")
    ui.header("ÁLBUM", [("Título", "X")])
    visivel = tela.visivel()
    assert visivel[:3] == ["antes", "", "resultado"]
    assert visivel[3] == ""  # um branco antes da caixa, sem duplicar o lead
    assert visivel[4].startswith("╭")
    assert visivel.count("") == 2


def test_permanente_da_demora_ocupa_slot_e_redesenha_com_um_branco():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=48)
    vigia.registrar_saida_permanente(ultima_vazia=False)
    espera = vigia.iniciar("consultando MusicBrainz", servico="MusicBrainz")
    relogio.avancar(5)
    vigia.tick()
    relogio.avancar(25)
    vigia.tick()
    espera.concluir()
    assert saida == [
        "\n\r\033[K[*] Aguardando: MusicBrainz · 5s",
        "\r\033[K",
        "[!] Aguardando: MusicBrainz · 30s\n",
        "\n\r\033[K[*] Aguardando: MusicBrainz · 30s",
        "\r\033[K",
        "[!] Encerrada: MusicBrainz · 30s\n",
    ]


def test_branco_ja_impresso_nao_duplica_antes_da_viva():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=48)
    vigia.registrar_saida_permanente(ultima_vazia=True)
    espera = vigia.iniciar("buscando capa", servico="Apple")
    relogio.avancar(5)
    vigia.tick()
    assert saida == ["\r\033[K[*] Capa: Apple · 5s"]
    espera.concluir()


def test_fim_da_espera_nao_apaga_etapa_que_assumiu_o_slot():
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=48)
    espera = vigia.iniciar("consultando MusicBrainz", servico="MusicBrainz")
    relogio.avancar(5)
    vigia.tick()
    assert vigia.assumir_linha_viva("etapa") == "\r\033[K"
    saida.clear()
    espera.concluir()
    assert saida == []  # a linha na tela é da etapa, fica
    assert vigia.estado_linha_viva() == "viva"


def test_largura_viva_do_tty_vence_columns_e_teto_configurado(monkeypatch):
    # COLUMNS velho (120) e teto do boot (100) maiores que a janela
    # atual do iPad (37): a linha tem de caber em 36, senão quebra
    # fisicamente e cada redesenho duplica no a-Shell.
    from ultra_core import demora as demora_mod

    class TTY:
        encoding = "utf-8"

        def isatty(self):
            return True

        def fileno(self):
            return 2

    monkeypatch.setenv("COLUMNS", "120")
    monkeypatch.setattr(demora_mod.sys, "stderr", TTY())
    monkeypatch.setattr(demora_mod.os, "get_terminal_size", lambda _fd: os.terminal_size((37, 24)))
    relogio, saida = Relogio(), []
    vigia = _vigia(relogio, saida, largura=100)
    espera = vigia.iniciar("consultando MusicBrainz", servico="MusicBrainz")
    relogio.avancar(5)
    vigia.tick()
    visivel = saida[-1].removeprefix("\n").removeprefix("\r\033[K")
    assert len(visivel) <= 36
    assert "MusicBrainz" in visivel and visivel.endswith("5s")
    espera.concluir()


def test_bloco_da_faixa_sem_branco_interno_capa_salva_na_mesma_linha(monkeypatch):
    # Caso qobuz: a viva deveria virar "Capa salva" na mesma linha,
    # sem pular linha, e sem branco indevido entre "Baixando: nome"
    # e "Concluído" -- respiro só entre blocos/painel.
    from ultra_core.ui import TerminalUI
    from ultra_core.ui import terminal as terminal_mod

    tela = _Tela()
    monkeypatch.setattr(terminal_mod.sys, "stdout", tela)
    relogio = Relogio()
    configurar_demora(escrever=tela.write, tty=True, cor=False, unicode=True, largura=60, relogio=relogio)
    ui = TerminalUI(cor=False, unicode=True, largura=60)
    ui.emit("Painel do álbum")
    ui.separator()

    token = ui.begin_track_view()
    indice = ui.set_track_index("01/02")
    ui.progress("Baixando: Nome")
    ui.step_inline("Capa: buscando")
    assert tela.visivel() == [
        "Painel do álbum",
        "",
        "[01/02] Baixando: Nome",
        "[01/02] Capa: buscando",
    ]

    espera = vigia_padrao().iniciar("buscando capa", servico="Apple")
    relogio.avancar(5)
    vigia_padrao().tick()
    assert tela.visivel()[-1] == "[*] Capa: Apple · 5s"
    assert tela.visivel().count("") == 1  # nenhum branco interno novo

    espera.concluir()
    ui.ok("Capa salva")
    ui.separator()  # dentro do bloco: não entra
    ui.finish_track_view("Nome", True)
    ui.reset_track_index(indice)
    ui.end_track_view(token)
    assert tela.visivel() == [
        "Painel do álbum",
        "",
        "[01/02] Baixando: Nome",
        "[01/02] Capa salva",
        "[01/02] └─ Concluído: Nome",
    ]

    # Próximo bloco: sem branco entre blocos (regra do Eduardo,
    # foto deezer); respiro só o do painel.
    token = ui.begin_track_view()
    indice = ui.set_track_index("02/02")
    ui.progress("Baixando: Outro")
    ui.finish_track_view("Outro", True)
    ui.reset_track_index(indice)
    ui.end_track_view(token)
    assert tela.visivel()[-3:] == [
        "[01/02] └─ Concluído: Nome",
        "[02/02] Baixando: Outro",
        "[02/02] └─ Concluído: Outro",
    ]
    assert tela.visivel().count("") == 1  # só o respiro do painel


def test_stdout_redirecionado_sem_ansi_e_aviso_some_do_terminal(monkeypatch):
    # Devin #120: stdout em arquivo e demora viva no terminal
    # (stderr) -- a permanente não manda ANSI p/ o arquivo nem
    # libera o slot sem apagar o aviso da tela.
    import io

    from ultra_core.ui import TerminalUI
    from ultra_core.ui import terminal as terminal_mod

    tela = _Tela()
    arquivo = io.StringIO()
    monkeypatch.setattr(terminal_mod.sys, "stdout", arquivo)
    relogio = Relogio()
    configurar_demora(escrever=tela.write, tty=True, cor=False, unicode=True, largura=60, relogio=relogio)
    ui = TerminalUI(cor=False, unicode=True, largura=60)
    espera = vigia_padrao().iniciar("buscando capa", servico="Apple")
    relogio.avancar(5)
    vigia_padrao().tick()
    assert tela.visivel() == ["", "[*] Capa: Apple · 5s"]

    ui.ok("Capa salva")
    assert arquivo.getvalue() == "[+] Capa salva\n"  # sem \r/ANSI no arquivo
    assert tela.visivel() == []  # aviso apagado na superfície dele

    relogio.avancar(1)
    vigia_padrao().tick()  # espera segue: redesenha no mesmo slot
    assert tela.visivel() == ["", "[*] Capa: Apple · 6s"]
    espera.concluir()
    assert tela.visivel() == []
