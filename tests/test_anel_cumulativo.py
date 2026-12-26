"""Anel cumulativo do Atalho: nunca zera entre links (timeout).

Causa provada (Eduardo, 2026-12-24): álbum pelo Atalho estourava
timeout porque o anel zerava a cada link e o a-Shell guarda o
maior ``done`` enviado ao ``progress``, rejeitando o menor do
álbum seguinte (20000/20000 e depois 17000 nunca andava). Quem
consome (fila/direto/retry) mantém a base cumulativa, passa ao
delegado em ``ULTRA_DL_FILA_ANEL=feito/total`` com reserva de
denominador por link não descoberto (denominador estável, fração
sem recuar) e adota o total final do anel do delegado (JSON
interno ``anel.feito/total``) como piso do próximo. Heartbeat/
"processando a fila" é só do Atalho (banner), nunca do terminal.
"""

from __future__ import annotations

import json

from ultra_core.fila import ENV_ANEL, FilaCompartilhada
from ultra_core.orquestrador import consumo, retry
from ultra_core.orquestrador.config import ler_config
from ultra_core.orquestrador.consumo import AnelCumulativo, baixar_fila


class _GuardAShell:
    """Simula o guard do a-Shell: ``done`` menor que o maior é rejeitado."""

    def __init__(self) -> None:
        self.maior = 0
        self.rejeicoes = 0
        self.enviados: list[tuple[int, int]] = []

    def enviar(self, feito: int, total: int) -> None:
        if feito < self.maior:
            self.rejeicoes += 1
            return
        self.maior = feito
        self.enviados.append((feito, total))


def _delegado_simulado(guard: _GuardAShell, base: tuple[int, int], faixas: int) -> dict:
    """Dono que continua o anel da base e fecha o álbum dele."""
    feito, total = base
    total = max(total, feito + faixas * 1000)
    for passo in range(1, faixas + 1):
        guard.enviar(feito + passo * 1000, total)
    return {"ok": True, "anel": {"feito": feito + faixas * 1000, "total": total}}


def test_guard_20_para_17_sem_rejeicao():
    # O caso do timeout: 20 faixas e depois 17, na mesma rodada.
    anel = AnelCumulativo()
    guard = _GuardAShell()
    for indice, faixas in ((1, 20), (2, 17)):
        ambiente = anel.ambiente(indice, 2)
        base = tuple(int(parte) for parte in ambiente[ENV_ANEL].split("/"))
        dados = _delegado_simulado(guard, base, faixas)  # type: ignore[arg-type]
        anel.registrar(dados, {"total": faixas})
    assert guard.rejeicoes == 0
    assert guard.enviados[-1] == (37000, 40000)  # denominador estável
    assert anel.base == (37000, 40000)


def test_reserva_denominador_estavel_e_fracao_sem_recuar():
    anel = AnelCumulativo()
    # 3 links: denominador nasce com a reserva dos 3 (3*20*1000).
    assert anel.ambiente(1, 3) == {ENV_ANEL: "0/60000"}
    anel.registrar({"anel": {"feito": 20000, "total": 60000}}, {"total": 20})
    # Próximo link: mesmo denominador, feito continua de 20000.
    assert anel.ambiente(2, 3) == {ENV_ANEL: "20000/60000"}
    # Delegado devolve fração menor (denominador inflado): o piso
    # do já enviado defende a fração, sem recuar.
    anel.registrar({"anel": {"feito": 21000, "total": 90000}}, {"total": 17})
    feito, total = anel.base
    assert total == 90000
    assert feito / total >= 20000 / 60000
    assert feito >= 30000


def test_delegado_antigo_sem_anel_avanca_pelo_total_ou_reserva():
    anel = AnelCumulativo()
    assert anel.ambiente(1, 2) == {ENV_ANEL: "0/40000"}
    anel.registrar({"ok": True}, {"total": 20})  # JSON sem anel
    assert anel.ambiente(2, 2) == {ENV_ANEL: "20000/40000"}
    anel.registrar(None, None)  # sem JSON nem total: consome a reserva
    assert anel.base == (40000, 40000)


def test_link_unico_sem_base_e_album_maior_que_reserva_reescala():
    anel = AnelCumulativo()
    assert anel.ambiente(1, 1) == {}  # anel só do link, fecha no real
    anel.registrar({"anel": {"feito": 45000, "total": 45000}}, {"total": 45})
    # Rodada que cresce (link novo durante a rodada) depois de já
    # anunciado 100%: manter a fração e deixar espaço é
    # impossível -- vencem o feito monotônico e a reserva do
    # link novo, e a fração recua só neste caso.
    assert anel.ambiente(2, 2) == {ENV_ANEL: "45000/65000"}


def _config(tmp_path, monkeypatch):
    monkeypatch.setenv("ULTRA_DL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("ULTRA_DL_FILA_DIR", raising=False)
    return ler_config()


def test_fila_delega_base_cumulativa_e_adota_anel_do_dono(tmp_path, monkeypatch, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar("https://tidal.com/album/111")
    fila.adicionar("https://tidal.com/album/222")
    ambientes: list[dict] = []
    guard = _GuardAShell()
    faixas_por_link = {"111": 20, "222": 17}

    def executar_capturado(comando, **kwargs):
        ambientes.append(dict(kwargs["ambiente"]))
        link = comando[2]
        faixas = faixas_por_link[link.rsplit("/", 1)[-1]]
        base = tuple(int(p) for p in kwargs["ambiente"][ENV_ANEL].split("/"))
        dados = _delegado_simulado(guard, base, faixas)  # type: ignore[arg-type]
        dados.update({"nome": f"Álbum {faixas}", "total": faixas, "prontas": faixas})
        return 0, json.dumps(dados), ""

    monkeypatch.setattr(consumo.programas, "executar_capturado", executar_capturado)
    monkeypatch.setattr(
        consumo,
        "comando_do_item",
        lambda config, item, **kw: (["tdl", "dl", item.link], ["tdl"], {}),
    )
    codigo = baixar_fila(_config(tmp_path, monkeypatch), fila=fila, atalho=True)
    assert codigo == 0
    assert [a[ENV_ANEL] for a in ambientes] == ["0/40000", "20000/40000"]
    assert guard.rejeicoes == 0
    saida = capsys.readouterr().out
    assert "processando" not in saida.lower()


def test_retry_multiplo_base_cumulativa(tmp_path, monkeypatch, capsys):
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.registrar_falho("https://tidal.com/album/111", "faltou", programa="tidal")
    fila.registrar_falho("https://tidal.com/album/222", "faltou", programa="tidal")
    ambientes: list[dict] = []

    def executar_capturado(comando, **kwargs):
        ambientes.append(dict(kwargs["ambiente"]))
        base = tuple(int(p) for p in kwargs["ambiente"][ENV_ANEL].split("/"))
        dados = {
            "ok": True,
            "nome": "Álbum",
            "total": 17,
            "prontas": 17,
            "anel": {"feito": base[0] + 17000, "total": base[1]},
        }
        return 0, json.dumps(dados), ""

    monkeypatch.setattr(retry.programas, "executar_capturado", executar_capturado)
    monkeypatch.setattr(
        retry,
        "comando_do_item",
        lambda config, item, **kw: (["tdl", "dl", item.link], ["tdl"], {}),
    )
    codigo = retry.retry_fila(_config(tmp_path, monkeypatch), fila=fila, atalho=True)
    assert codigo == 0
    assert [a[ENV_ANEL] for a in ambientes] == ["0/40000", "17000/40000"]
    assert "processando" not in capsys.readouterr().out.lower()


def test_terminal_sem_heartbeat_processando(tmp_path, monkeypatch, capsys):
    # Terminal (sem --atalho): nenhum heartbeat/"processando a
    # fila" intercalado; a base do anel continua indo ao delegado
    # (o banner dele é quem mostra vida no Atalho).
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar("https://tidal.com/album/111")
    fila.adicionar("https://tidal.com/album/222")
    ambientes: list[dict] = []

    def executar(comando, dono, **kwargs):
        ambientes.append(dict(kwargs["ambiente"]))
        return 0

    monkeypatch.setattr(consumo.programas, "executar", executar)
    monkeypatch.setattr(
        consumo,
        "comando_do_item",
        lambda config, item, **kw: (["tdl", "dl", item.link], ["tdl"], {}),
    )
    codigo = baixar_fila(_config(tmp_path, monkeypatch), fila=fila)
    assert codigo == 0
    assert [a[ENV_ANEL] for a in ambientes] == ["0/40000", "20000/40000"]
    saida = capsys.readouterr()
    assert "processando" not in (saida.out + saida.err).lower()
    assert "heartbeat" not in (saida.out + saida.err).lower()


def test_album_maior_que_reserva_fracao_nao_recua_no_proximo():
    # 25 + 17 faixas: o primeiro fecha 25000/40000 (62,5%); a base
    # do segundo não pode entregar fração menor.
    anel = AnelCumulativo()
    guard = _GuardAShell()
    fracoes = []
    for indice, faixas in ((1, 25), (2, 17)):
        ambiente = anel.ambiente(indice, 2)
        base = tuple(int(parte) for parte in ambiente[ENV_ANEL].split("/"))
        fracoes.append(base[0] / base[1])
        dados = _delegado_simulado(guard, base, faixas)  # type: ignore[arg-type]
        anel.registrar(dados, {"total": faixas})
        fracoes.append(anel.base[0] / anel.base[1])
    assert guard.rejeicoes == 0
    assert fracoes == sorted(fracoes)


def test_nova_tentativa_recebe_piso_da_anterior(tmp_path, monkeypatch, capsys):
    # --tentativas: a 1ª falha após progresso; a 2ª recebe a base
    # atualizada (piso), não a antiga que o a-Shell rejeitaria.
    fila = FilaCompartilhada(str(tmp_path / "fila"))
    fila.adicionar("https://tidal.com/album/111")
    fila.adicionar("https://tidal.com/album/222")
    ambientes: list[dict] = []
    chamadas = {"n": 0}

    def executar_capturado(comando, **kwargs):
        ambientes.append(dict(kwargs["ambiente"]))
        chamadas["n"] += 1
        if chamadas["n"] == 1:
            dados = {
                "ok": False,
                "nome": "Álbum",
                "total": 20,
                "prontas": 12,
                "anel": {"feito": 12000, "total": 40000},
            }
            return 1, json.dumps(dados), ""
        dados = {
            "ok": True,
            "nome": "Álbum",
            "total": 20,
            "prontas": 20,
            "anel": {"feito": 32000, "total": 40000},
        }
        return 0, json.dumps(dados), ""

    monkeypatch.setattr(consumo.programas, "executar_capturado", executar_capturado)
    monkeypatch.setattr(
        consumo,
        "comando_do_item",
        lambda config, item, **kw: (["tdl", "dl", item.link], ["tdl"], {}),
    )
    codigo = baixar_fila(
        _config(tmp_path, monkeypatch),
        fila=fila,
        atalho=True,
        tentativas_max=2,
        espera=0,
        dormir=lambda _s: None,
    )
    assert codigo == 0
    # 2º link: numerador/denominador juntos -- fração defendida
    # (32000/40000 = 80%) sem consumir a reserva do link (sobram
    # 20000 de espaço: 100000 - 80000).
    assert [a[ENV_ANEL] for a in ambientes] == ["0/40000", "12000/40000", "80000/100000"]


def test_album_grande_nao_fecha_anel_com_pendentes():
    # 55 + 17 + 17 faixas: defender a fração do primeiro álbum
    # não pode consumir a reserva dos pendentes nem fechar 100%
    # no segundo, com o terceiro ainda por baixar.
    anel = AnelCumulativo()
    guard = _GuardAShell()
    ambientes = []
    fracoes = []
    for indice, faixas in ((1, 55), (2, 17), (3, 17)):
        ambiente = anel.ambiente(indice, 3)
        ambientes.append(ambiente[ENV_ANEL])
        base = tuple(int(parte) for parte in ambiente[ENV_ANEL].split("/"))
        # Espaço livre cobre a reserva de todos os restantes.
        assert base[1] - base[0] >= (3 - indice + 1) * 20000
        fracoes.append(base[0] / base[1])
        dados = _delegado_simulado(guard, base, faixas)  # type: ignore[arg-type]
        anel.registrar(dados, {"total": faixas})
        fracoes.append(anel.base[0] / anel.base[1])
        if indice < 3:
            assert anel.base[0] < anel.base[1]  # nunca 100% com pendente
    assert ambientes == ["0/60000", "440000/480000", "457000/480000"]
    assert guard.rejeicoes == 0
    assert fracoes == sorted(fracoes)
    assert all(feito < total for feito, total in guard.enviados)
