"""Emissor ordenado: flush por álbum/faixa, viva aos 5 s, sem fantasma."""

from __future__ import annotations

from ultra_core.ui.emissor import EmissorOrdenado


def _emissor(saida, **kwargs):
    return EmissorOrdenado(
        [
            ("album-a", "PAINEL A", ["a1", "a2", "a3"]),
            ("album-b", "PAINEL B", ["b1", "b2"]),
        ],
        emitir=saida.append,
        **kwargs,
    )


def test_albuns_intercalados_saem_na_ordem_com_painel_uma_vez():
    saida: list[str] = []
    emissor = _emissor(saida)
    # Paralelo conclui intercalado: B inteiro e A fora de ordem.
    emissor.concluir("b2", "b2")
    emissor.concluir("b1", "b1")
    emissor.concluir("a3", "a3")
    emissor.concluir("a2", "a2")
    assert saida == []  # bufferizado: a1 ainda não saiu
    emissor.concluir("a1", "a1")
    assert saida == ["PAINEL A", "a1", "a2", "a3", "PAINEL B", "b1", "b2"]
    assert emissor.concluido


def test_flush_imediato_quando_ordem_permite():
    saida: list[str] = []
    emissor = _emissor(saida)
    emissor.concluir("a1", "a1")
    assert saida == ["PAINEL A", "a1"]  # não espera o álbum fechar


def test_linha_viva_so_apos_5s_sem_bloco_e_apaga_antes_do_bloco():
    saida: list[str] = []
    vivas: list[str] = []
    limpezas: list[bool] = []
    agora = [100.0]
    emissor = _emissor(
        saida,
        linha_viva=vivas.append,
        limpar_viva=lambda: limpezas.append(True),
        texto_viva=lambda: "aguardando faixa…",
        relogio=lambda: agora[0],
    )
    agora[0] += 4.9
    assert emissor.verificar_linha_viva() is False
    agora[0] += 0.2
    assert emissor.verificar_linha_viva() is True
    assert vivas == ["aguardando faixa…"]
    emissor.concluir("a1", "a1")
    assert limpezas == [True]
    assert saida == ["PAINEL A", "a1"]


def test_cancelar_sem_fantasma():
    saida: list[str] = []
    limpezas: list[bool] = []
    agora = [0.0]
    emissor = _emissor(
        saida,
        linha_viva=lambda texto: None,
        limpar_viva=lambda: limpezas.append(True),
        relogio=lambda: agora[0],
    )
    emissor.concluir("b1", "b1")  # bufferizado
    agora[0] += 6
    assert emissor.verificar_linha_viva() is True
    emissor.cancelar()
    emissor.concluir("a1", "a1")  # depois do Ctrl+C nada sai
    assert saida == []
    assert limpezas == [True]


def test_item_repetido_entre_grupos_e_no_grupo_nao_trava_ordem():
    # Mesma identidade em dois álbuns (playlist) e repetida no
    # grupo: cada ocorrência conclui/emite uma vez, painel do grupo
    # seguinte não some atrás da ocorrência já emitida.
    saida: list[str] = []
    emissor = EmissorOrdenado(
        [("a", "PAINEL A", [1, 2]), ("b", "PAINEL B", [1, 3])],
        emitir=saida.append,
    )
    emissor.concluir(2, "a2")
    emissor.concluir(1, "a1")
    emissor.concluir(3, "b3")
    assert saida == ["PAINEL A", "a1", "a2"]
    emissor.concluir(1, "b1")
    assert saida == ["PAINEL A", "a1", "a2", "PAINEL B", "b1", "b3"]
    assert emissor.concluido

    saida = []
    emissor = EmissorOrdenado([("a", None, [1, 1, 2])], emitir=saida.append)
    emissor.concluir(1, "um")
    emissor.concluir(2, "dois")
    assert saida == ["um"]
    emissor.concluir(1, "um-bis")
    assert saida == ["um", "um-bis", "dois"]
    assert emissor.concluido
