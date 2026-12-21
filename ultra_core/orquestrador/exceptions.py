"""Erros do orquestrador, sempre com mensagem em pt-BR e saída limpa."""

from __future__ import annotations


class ErroUltra(Exception):
    """Erro esperado: mensagem clara, sem traceback, código de saída."""

    codigo = 1


class ErroUso(ErroUltra):
    """Uso errado da linha de comando (saída 2, como os programas)."""

    codigo = 2


class ErroRoteamento(ErroUso):
    """Não deu para decidir o programa a partir da referência."""


class ProgramaAusente(ErroUltra):
    """Programa irmão não encontrado no PATH nem na configuração."""


class ProgramaQuebrado(ProgramaAusente):
    """Programa irmão instalado, mas falhando ao importar.

    Subclasse de ProgramaAusente para o lote misto tratar igual:
    o grupo quebrado falha com aviso claro e o outro baixa.
    """
