"""Emissor ordenado de blocos (``tags`` streaming e afins).

Desenho do Eduardo: o processamento é paralelo (``max_workers``) e
cada arquivo concluído sai em flush na hora -- mas na ordem certa,
agrupado por álbum: álbuns na ordem da varredura/organização e
faixas na ordem certa dentro do álbum. Quem conclui fora de ordem
fica bufferizado até o álbum/faixa anterior sair; o painel do álbum
sai uma vez, no início do grupo, junto da primeira faixa emitida.
Esta ordenação é SÓ do ``tags``: download paralelo não usa este
emissor -- Baixando/Concluído saem à medida que acontecem, sem
segurar nem ordenar entre faixas (renderer/terminal).

Linha viva só após 5 s sem nenhum bloco emitido, sem quebrar a
ordem (ela é apagada antes do próximo bloco). Ctrl+C/cancelamento
não deixa fantasma: o buffer não emitido é descartado e a linha
viva é limpa; o que já saiu, saiu. Timeout/exceção da vigia não
trava o display: ela sobrevive a erro de escrita, limpa a viva ao
ser cancelada e pode ser religada.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import Callable, Hashable, Sequence
from typing import Any

__all__ = ["EmissorOrdenado", "GrupoEmissao"]

# (grupo, painel do grupo ou None, itens na ordem certa)
GrupoEmissao = tuple[Hashable, Any, Sequence[Hashable]]


class EmissorOrdenado:
    """Bufferiza blocos concluídos e emite com flush na ordem certa.

    ``emitir(texto)`` escreve um bloco (o programa passa
    ``Apresentacao.emitir`` ou equivalente, que já faz flush);
    ``linha_viva(texto)``/``limpar_viva()`` são a linha temporária
    de espera. ``relogio`` é injetável para teste.
    """

    def __init__(
        self,
        grupos: Sequence[GrupoEmissao],
        *,
        emitir: Callable[[Any], None],
        linha_viva: Callable[[str], None] | None = None,
        limpar_viva: Callable[[], None] | None = None,
        texto_viva: Callable[[], str] | None = None,
        espera_viva_s: float = 5.0,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self._grupos = [(grupo, painel, list(itens)) for grupo, painel, itens in grupos]
        self._emitir = emitir
        self._linha_viva = linha_viva
        self._limpar_viva = limpar_viva
        self._texto_viva = texto_viva or (lambda: "processando…")
        self._espera_viva_s = espera_viva_s
        self._relogio = relogio
        # Fila por item: a mesma identidade pode repetir no plano
        # (mesma faixa em dois álbuns/playlist, item repetido no
        # grupo) e cada ocorrência conclui/emite uma vez, na ordem
        # de conclusão -- chave única sobrescrevia a 1ª ocorrência e
        # a 2ª nunca destravava (painel do grupo seguinte sumia).
        self._buffer: dict[Hashable, deque[Any]] = {}
        self._grupo_atual = 0
        self._item_atual = 0
        self._painel_emitido = False
        self._ultimo_bloco = relogio()
        self._viva_ativa = False
        self._cancelado = False
        self._vigia: asyncio.Task[None] | None = None

    @property
    def concluido(self) -> bool:
        return self._grupo_atual >= len(self._grupos)

    def concluir(self, item: Hashable, bloco: Any) -> None:
        """Registra o bloco do item concluído e emite o que destravou."""
        if self._cancelado:
            return
        self._buffer.setdefault(item, deque()).append(bloco)
        self._destravar()

    def _destravar(self) -> None:
        while not self.concluido:
            _grupo, painel, itens = self._grupos[self._grupo_atual]
            if self._item_atual >= len(itens):
                self._grupo_atual += 1
                self._item_atual = 0
                self._painel_emitido = False
                continue
            item = itens[self._item_atual]
            fila_item = self._buffer.get(item)
            if not fila_item:
                return
            bloco = fila_item.popleft()
            if not fila_item:
                del self._buffer[item]
            self._apagar_viva()
            if painel is not None and not self._painel_emitido:
                self._emitir(painel)
                self._painel_emitido = True
            if bloco is not None and str(bloco).strip():
                self._emitir(bloco)
            self._ultimo_bloco = self._relogio()
            self._item_atual += 1

    def _apagar_viva(self) -> None:
        if self._viva_ativa and self._limpar_viva is not None:
            # Limpar nunca segura o bloco/flush seguinte.
            with contextlib.suppress(Exception):
                self._limpar_viva()
        self._viva_ativa = False

    def verificar_linha_viva(self) -> bool:
        """Mostra a linha viva se passaram 5 s sem bloco emitido."""
        if (
            self._cancelado
            or self.concluido
            or self._linha_viva is None
            or self._viva_ativa
            or self._relogio() - self._ultimo_bloco < self._espera_viva_s
        ):
            return False
        try:
            self._linha_viva(self._texto_viva())
        except Exception:
            return False  # escrita falhou: não marca, tenta de novo
        self._viva_ativa = True
        return True

    async def _vigiar(self) -> None:
        try:
            while not self.concluido and not self._cancelado:
                await asyncio.sleep(0.25)
                # A vigia sobrevive; display não congela.
                with contextlib.suppress(Exception):
                    self.verificar_linha_viva()
        except asyncio.CancelledError:
            self._apagar_viva()
            raise
        finally:
            if self._vigia is asyncio.current_task():
                self._vigia = None

    def iniciar_vigia(self) -> None:
        """Liga a vigia assíncrona da linha viva (5 s sem bloco).

        Vigia encerrada por timeout/cancelamento é religável: a
        referência morta não bloqueia a próxima.
        """
        if self._linha_viva is None:
            return
        if self._vigia is None or self._vigia.done():
            tarefa = asyncio.get_running_loop().create_task(self._vigiar())
            self._vigia = tarefa

            def _ao_encerrar(encerrada: asyncio.Task[None]) -> None:
                # Cancelada antes do primeiro passo, o corpo nem
                # roda: sem isto a viva ficava marcada p/ sempre.
                if self._vigia is encerrada:
                    self._vigia = None
                if encerrada.cancelled():
                    self._apagar_viva()

            tarefa.add_done_callback(_ao_encerrar)

    def cancelar(self) -> None:
        """Ctrl+C: descarta o buffer, limpa a viva, nada de fantasma."""
        self._cancelado = True
        self._buffer.clear()
        self._apagar_viva()
        if self._vigia is not None:
            self._vigia.cancel()
            self._vigia = None

    def finalizar(self) -> None:
        """Encerra: para a vigia e limpa a linha viva."""
        self._apagar_viva()
        if self._vigia is not None:
            self._vigia.cancel()
            self._vigia = None
