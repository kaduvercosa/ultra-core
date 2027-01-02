"""Pipeline de download compartilhado dos programas ultra.

Um único contrato de estágios para qobuz-dl-ultra, tidal-dl-ultra e
deezer-dl-ultra; cada programa injeta só o que é da plataforma (API,
login, formato entregue) como ganchos assíncronos:

    plano/índice -> capa (antes do áudio) + letra (paralela)
    -> download -> entrega capa/letra -> tags/COMMENT -> organizar
    -> resumo/Atalho (``resumir_pipeline``/eventos por etapa)

Regras que valem igual nos três, independente da porta (direto, fila,
retry, Atalho) e do modo (barra sequencial ``workers=1`` ou árvore
paralela ``workers>1`` -- a superfície é de quem chama, via
``ao_evento``; a semântica não muda):

- item já existente e completo é pulado sem pré-busca nem download
  (``ja_existia``); existente incompleto só completa o que falta
  (sem rebaixar o áudio); ``forcar=True`` (``--force``) rebaixa;
- capa primeiro: a pré-busca da capa resolve (e a informação dela
  sai) antes da largada do áudio, com prazo nomeado
  (``prazo_capa_s``) -- vencido, o áudio começa sem esperar e a
  busca segue em paralelo; a letra pré-busca em paralelo com capa
  e áudio, sem serializar. Entrega de capa/letra só depois do
  download; falha de pré-busca vira aviso do item, nunca derruba
  o item nem o lote (letra/capa ausente é desfecho normal);
- capa é uma busca por grupo: itens com o mesmo ``grupo_capa``
  (álbum; playlist agrupa pelo álbum de cada faixa, mesmo
  intercalada ou parcial) reaproveitam a pré-busca do primeiro
  item do grupo que precisa dela -- material e aviso únicos, sem
  repetir busca nem nota por faixa; ``grupo_capa=None`` (faixa
  avulsa) busca só a dela. Item pulado não dispara a busca do
  grupo nem conta para ela; falha/cancelamento de um item não
  cancela a busca que os demais do grupo ainda vão usar;
- falha do download marca o item ``falha``, cancela as pré-buscas
  dele e não impede os demais itens (erro isolado por item, ordem
  do plano preservada no resultado);
- falha depois do download (entrega/tags/organizar) marca
  ``parcial``: o áudio entregue não é apagado nem reportado como
  falha total, e o item entra no retry;
- com ``workers>1`` a vaga de download é liberada ao entrar no
  pós (entrega/tags/organizar tem vagas próprias, ``vagas_pos``),
  então a rede não fica ociosa esperando tags/letra; com
  ``workers=1`` é estritamente sequencial, item a item;
- cancelamento externo cancela pré-buscas em voo e propaga como
  ``CancelledError``, sem task órfã e sem resultado parcial
  disfarçado de lote inteiro (contrato do ``ultra_core.pool``).

A ordem/prioridade dos provedores de letra, ``only_synced`` e
tradução humana > automática no mesmo timestamp moram na cascata
(``ultra_core.letras``); aqui só entra o gancho ``pre_letra`` já
resolvido por ela, com provedor/sincronia reportados no evento e
no resultado para terminal/Atalho mostrarem a verdade entregue.

Só biblioteca padrão; importável no Python 3.10--3.15 e no a-Shell.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Hashable, Sequence
from dataclasses import dataclass, field
from typing import Any

from ultra_core.pool import run_pool

__all__ = [
    "ETAPAS_PIPELINE",
    "ETAPA_ATALHO",
    "PRAZO_BUSCA_CAPA_APPLE_S",
    "PRAZO_CAPA_ANTES_AUDIO_S",
    "GanchosPipeline",
    "ItemPlano",
    "ResultadoPipeline",
    "decisao_existente",
    "executar_pipeline",
    "resumir_pipeline",
    "selecionar_retry",
    "texto_resumo_pipeline",
]

# Estágios na ordem canônica. Pré-buscas rodam em paralelo com o
# download; a ordem da lista é a ordem de entrega/relato.
ETAPAS_PIPELINE: tuple[str, ...] = (
    "plano",
    "pre_capa",
    "pre_letra",
    "download",
    "entrega_capa",
    "entrega_letra",
    "tags",
    "organizar",
    "resumo",
)

# Etapa do pipeline -> chave de etapa do Atalho/terminal
# (``ultra_core.atalho.ETAPAS_ESCALONADAS``); quem emite não inventa
# nome novo por programa.
ETAPA_ATALHO: dict[str, str] = {
    "plano": "consultando",
    "pre_capa": "capa",
    "pre_letra": "letra",
    "download": "baixando",
    "entrega_capa": "capa",
    "entrega_letra": "letra",
    "tags": "tags",
    "organizar": "pos",
    "resumo": "pronta",
}

# Prazo da capa antes do áudio: capa demorada não trava o lote.
PRAZO_CAPA_ANTES_AUDIO_S = 30.0

# Prazo da BUSCA de capa Apple, igual nos três programas: 15 s era
# pouco (decisão do dono) e cortava busca lenta que entregaria.
# Quem chama mostra o teto na linha viva e avisa o fallback; vencido
# o prazo, a busca cai com motivo nomeado, sem espera muda. A busca
# em si (``ultra_core.apple.capa.get_apple_hq_cover``) já aplica
# este teto; os programas adotam a constante nos prazos locais
# deles (antes 15 s no tidal/deezer) em vez de número próprio.
PRAZO_BUSCA_CAPA_APPLE_S = 30.0

ESTADOS = ("pronta", "ja_existia", "parcial", "falha")
EXISTENTES = ("ausente", "completo", "incompleto")


@dataclass
class ItemPlano:
    """Um item do plano (faixa/vídeo), já com índice e nome de exibição.

    ``grupo_capa`` identifica a capa compartilhada (ex.: id do
    álbum): itens do mesmo grupo reaproveitam uma única pré-busca
    de capa; ``None`` é faixa avulsa, com busca própria. Playlist
    usa o grupo do álbum de cada faixa, então faixas do mesmo
    álbum agrupam mesmo intercaladas com outros álbuns ou numa
    playlist parcial (só parte da tracklist no plano).
    """

    indice: int
    nome: str = ""
    existente: str = "ausente"  # ausente | completo | incompleto
    forcar: bool = False
    dados: Any = None  # payload da plataforma, opaco para o núcleo
    grupo_capa: Hashable | None = None

    def __post_init__(self) -> None:
        if self.existente not in EXISTENTES:
            raise ValueError(f"existente deve ser um de {EXISTENTES}, recebido: {self.existente!r}")
        if self.grupo_capa is not None:
            try:
                hash(self.grupo_capa)
            except TypeError as erro:
                raise ValueError(
                    f"grupo_capa deve ser hashável ou None, recebido: {self.grupo_capa!r}"
                ) from erro


def decisao_existente(item: ItemPlano) -> str:
    """``pular`` | ``completar`` | ``baixar`` para o item do plano.

    Completo sem ``--force`` pula; incompleto sem ``--force``
    completa só o que falta; o resto baixa (inclusive completo com
    ``--force``).
    """
    if item.forcar:
        return "baixar"
    if item.existente == "completo":
        return "pular"
    if item.existente == "incompleto":
        return "completar"
    return "baixar"


@dataclass
class ResultadoPipeline:
    """Desfecho de um item; ``estado`` é a verdade entregue."""

    indice: int
    nome: str = ""
    estado: str = "falha"  # pronta | ja_existia | parcial | falha
    erro: str | None = None
    avisos: list[str] = field(default_factory=list)
    etapas: list[str] = field(default_factory=list)
    capa: Any = None
    letra: Any = None
    provedor_letra: str = ""
    sincronizada: bool | None = None

    @property
    def tentavel_retry(self) -> bool:
        """Retry só refaz falha/parcial; pronta e já-existia ficam."""
        return self.estado in ("falha", "parcial")


@dataclass
class GanchosPipeline:
    """Ganchos da plataforma; todos opcionais, todos assíncronos.

    ``pre_capa``/``pre_letra`` devolvem o material pré-buscado (ou
    ``None``); ``baixar`` baixa o áudio; ``entregar_capa``/
    ``entregar_letra`` recebem ``(item, material)``; ``tags`` grava
    tags/COMMENT; ``organizar`` move para a pasta final. Gancho
    ausente = estágio sem trabalho (não é erro). ``ao_evento``
    recebe ``(indice, etapa, detalhe)`` de forma síncrona para
    terminal/Atalho/demora; exceção dele nunca derruba o item.
    """

    pre_capa: Callable[[ItemPlano], Awaitable[Any]] | None = None
    pre_letra: Callable[[ItemPlano], Awaitable[Any]] | None = None
    baixar: Callable[[ItemPlano], Awaitable[Any]] | None = None
    entregar_capa: Callable[[ItemPlano, Any], Awaitable[Any]] | None = None
    entregar_letra: Callable[[ItemPlano, Any], Awaitable[Any]] | None = None
    tags: Callable[[ItemPlano], Awaitable[Any]] | None = None
    organizar: Callable[[ItemPlano], Awaitable[Any]] | None = None
    ao_evento: Callable[[int, str, str], None] | None = None


class _ErroFatalPipeline(Exception):
    """Marca interna: erro que o chamador classificou como fatal.

    O pool recebe só esta marca como ``is_fatal``; assim erro fatal
    do download e do pós encerram o lote igual, e exceção levantada
    pelo próprio classificador também é fatal (contrato do pool),
    sem o pool reclassificar o erro original uma segunda vez.
    """

    def __init__(self, original: BaseException) -> None:
        super().__init__(str(original))
        self.original = original


def _texto_erro(erro: BaseException) -> str:
    texto = str(erro).strip()
    return texto or type(erro).__name__


async def executar_pipeline(
    itens: Sequence[ItemPlano],
    ganchos: GanchosPipeline,
    *,
    workers: int = 1,
    vagas_pos: int | None = None,
    prazo_capa_s: float = PRAZO_CAPA_ANTES_AUDIO_S,
    is_fatal: Callable[[BaseException], bool] | None = None,
) -> list[ResultadoPipeline]:
    """Executa o plano inteiro e devolve um resultado por item, na ordem.

    ``workers`` é o teto de downloads simultâneos; ``vagas_pos``
    (padrão: ``min(workers, 4)``) é o teto do pós simultâneo.
    ``is_fatal`` segue o contrato do pool (ex.: disco cheio,
    autenticação expirada encerram o lote e propagam).
    """
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ValueError(f"workers deve ser um inteiro >= 1, recebido: {workers!r}")
    pos = min(workers, 4) if vagas_pos is None else vagas_pos
    if isinstance(pos, bool) or not isinstance(pos, int) or pos < 1:
        raise ValueError(f"vagas_pos deve ser um inteiro >= 1, recebido: {pos!r}")
    plano = list(itens)
    if not plano:
        return []

    # Porta do lote: fatal/interrupção fecha sincronamente, antes de
    # qualquer limpeza assíncrona, para nenhum worker começar
    # download novo enquanto o pool ainda não foi avisado.
    encerrando = False

    def classificar_fatal(erro: BaseException) -> None:
        """Levanta ``_ErroFatalPipeline`` se ``erro`` for fatal."""
        nonlocal encerrando
        if is_fatal is None:
            return
        try:
            fatal = is_fatal(erro)
        except BaseException as erro_classificador:
            encerrando = True
            raise _ErroFatalPipeline(erro_classificador) from erro_classificador
        if fatal:
            encerrando = True
            raise _ErroFatalPipeline(erro)

    vaga_download = asyncio.Semaphore(workers)
    vaga_pos = asyncio.Semaphore(pos)

    def evento(item: ItemPlano, etapa: str, detalhe: str = "") -> None:
        if ganchos.ao_evento is None:
            return
        with contextlib.suppress(Exception):
            ganchos.ao_evento(item.indice, etapa, detalhe)

    async def pre_buscar(
        item: ItemPlano,
        resultado: ResultadoPipeline,
        etapa: str,
        gancho: Callable[[ItemPlano], Awaitable[Any]] | None,
    ) -> Any:
        if gancho is None:
            return None
        evento(item, etapa)
        try:
            return await gancho(item)
        except asyncio.CancelledError:
            raise
        except Exception as erro:  # pré-busca falhar não derruba o item
            resultado.avisos.append(f"{etapa}: {_texto_erro(erro)}")
            return None

    # Agrupador de capa: uma pré-busca por ``grupo_capa``. ``restantes``
    # conta os itens do grupo que ainda vão usar o material (pulado não
    # conta); a busca compartilhada só é cancelada quando o último uso
    # termina ou no encerramento do lote -- falha de um item não a
    # cancela se outro item do grupo ainda vem aí (sequencial ou não).
    grupos_capa: dict[Hashable, dict[str, Any]] = {}
    if ganchos.pre_capa is not None:
        for item_plano in plano:
            if item_plano.grupo_capa is None or decisao_existente(item_plano) == "pular":
                continue
            entrada = grupos_capa.setdefault(item_plano.grupo_capa, {"tarefa": None, "restantes": 0})
            entrada["restantes"] += 1

    async def _aguardar_tarefa(tarefa: asyncio.Task[Any]) -> Any:
        # Shield: cancelar a espera deste item não cancela a busca
        # compartilhada que os demais itens do grupo ainda usam.
        return await asyncio.shield(tarefa)

    def adquirir_capa(item: ItemPlano, resultado: ResultadoPipeline) -> asyncio.Task[Any]:
        if item.grupo_capa is None or ganchos.pre_capa is None:
            return asyncio.ensure_future(pre_buscar(item, resultado, "pre_capa", ganchos.pre_capa))
        entrada = grupos_capa[item.grupo_capa]
        if entrada["tarefa"] is None:
            # Primeiro item do grupo que precisa da capa dispara a
            # busca (e fica com o aviso único, se ela falhar).
            entrada["tarefa"] = asyncio.ensure_future(
                pre_buscar(item, resultado, "pre_capa", ganchos.pre_capa)
            )
        else:
            evento(item, "pre_capa")
        return asyncio.ensure_future(_aguardar_tarefa(entrada["tarefa"]))

    async def _aguardar_encerramento(tarefa: asyncio.Task[Any]) -> bool:
        """Aguarda a busca compartilhada terminar, mesmo sob cancelamento.

        Devolve se houve cancelamento externo durante a espera: quem
        chama só propaga depois de aguardar todas as buscas, para
        nenhuma ficar órfã quando há vários grupos limpando.
        """
        cancelamento_externo = False
        while not tarefa.done():
            try:
                await asyncio.shield(tarefa)
            except asyncio.CancelledError:
                if tarefa.done():
                    break
                cancelamento_externo = True
            except BaseException:
                break
        return cancelamento_externo

    async def liberar_capa(item: ItemPlano) -> None:
        if item.grupo_capa is None or ganchos.pre_capa is None:
            return
        entrada = grupos_capa[item.grupo_capa]
        entrada["restantes"] -= 1
        tarefa = entrada["tarefa"]
        if entrada["restantes"] <= 0 and tarefa is not None and not tarefa.done():
            tarefa.cancel()
            if await _aguardar_encerramento(tarefa):
                raise asyncio.CancelledError

    async def encerrar_grupos_capa() -> None:
        # Itens que nunca começaram (fatal/cancelamento) não liberam:
        # nenhuma busca compartilhada fica órfã ao sair do lote.
        pendentes = [
            entrada["tarefa"]
            for entrada in grupos_capa.values()
            if entrada["tarefa"] is not None and not entrada["tarefa"].done()
        ]
        for tarefa in pendentes:
            tarefa.cancel()
        # Aguarda TODAS antes de propagar cancelamento externo que
        # chegue durante a limpeza: propagar na primeira deixaria as
        # demais buscas rodando depois que o pipeline retorna.
        cancelamento_externo = False
        for tarefa in pendentes:
            if await _aguardar_encerramento(tarefa):
                cancelamento_externo = True
        if cancelamento_externo:
            raise asyncio.CancelledError

    async def pos_processar(item: ItemPlano, resultado: ResultadoPipeline, capa: Any, letra: Any) -> None:
        # Ligar em locais: o lambda captura o gancho já estreitado
        # (atributo opcional relido dentro do lambda não estreita).
        entregar_capa = ganchos.entregar_capa
        entregar_letra = ganchos.entregar_letra
        gravar_tags = ganchos.tags
        organizar = ganchos.organizar
        passos: list[tuple[str, Callable[[], Awaitable[Any]] | None]] = [
            (
                "entrega_capa",
                None if entregar_capa is None or capa is None else lambda: entregar_capa(item, capa),
            ),
            (
                "entrega_letra",
                None if entregar_letra is None or letra is None else lambda: entregar_letra(item, letra),
            ),
            ("tags", None if gravar_tags is None else lambda: gravar_tags(item)),
            ("organizar", None if organizar is None else lambda: organizar(item)),
        ]
        for etapa, passo in passos:
            if passo is None:
                continue
            evento(item, etapa)
            resultado.etapas.append(etapa)
            try:
                retorno = await passo()
                # Gancho que devolve erro/incompleto sem levantar
                # (ex.: resultado de letras com error/layout
                # pendente) é parcial, nunca pronta/concluída: o
                # resumo mostra por completar e o retry refaz.
                if isinstance(retorno, dict) and (
                    retorno.get("incompleto")
                    or retorno.get("parcial")
                    or retorno.get("layout_pendente")
                    or retorno.get("error")
                ):
                    resultado.estado = "parcial"
                    motivo = str(
                        retorno.get("error") or retorno.get("layout_pendente_reason") or "incompleto"
                    )
                    if resultado.erro is None:
                        resultado.erro = f"{etapa}: {motivo}"
                    resultado.avisos.append(f"{etapa}: {motivo}")
            except asyncio.CancelledError:
                raise
            except Exception as erro:
                classificar_fatal(erro)  # disco cheio etc. encerra o lote
                # Áudio já entregue: parcial, segue para os próximos
                # estágios (organizar não fica refém de tags) e o
                # retry refaz o que faltou.
                resultado.estado = "parcial"
                if resultado.erro is None:
                    resultado.erro = f"{etapa}: {_texto_erro(erro)}"
                resultado.avisos.append(f"{etapa}: {_texto_erro(erro)}")

    async def executar_item(_posicao: int, item: ItemPlano) -> ResultadoPipeline:
        nonlocal encerrando
        resultado = ResultadoPipeline(indice=item.indice, nome=item.nome)
        decisao = decisao_existente(item)
        if decisao == "pular":
            resultado.estado = "ja_existia"
            resultado.etapas.append("resumo")
            evento(item, "resumo", "ja_existia")
            return resultado

        tarefa_capa: asyncio.Task[Any] | None = None
        tarefa_letra: asyncio.Task[Any] | None = None
        capa_liberada = False

        async def liberar_capa_item() -> None:
            nonlocal capa_liberada
            if tarefa_capa is not None and not capa_liberada:
                capa_liberada = True
                await liberar_capa(item)

        async def limpar_pre_buscas() -> None:
            for tarefa in (tarefa_capa, tarefa_letra):
                if tarefa is not None and not tarefa.done():
                    tarefa.cancel()
            cancelamento_externo = False
            for tarefa in (tarefa_capa, tarefa_letra):
                if tarefa is None:
                    continue
                # Shield: cancelamento do worker pelo pool durante a
                # limpeza não interrompe a limpeza da pré-busca; ela
                # completa uma vez e só então o cancelamento propaga.
                while not tarefa.done():
                    try:
                        await asyncio.shield(tarefa)
                    except asyncio.CancelledError:
                        if tarefa.done():
                            break
                        cancelamento_externo = True
                    except BaseException:
                        break
            # Só depois da espera deste item: se era o último uso do
            # grupo, a busca compartilhada é cancelada e aguardada;
            # com uso futuro restante, ela segue para o próximo item.
            await liberar_capa_item()
            if cancelamento_externo:
                raise asyncio.CancelledError

        try:
            # Pré-busca começa já, em paralelo com a espera da vaga
            # e com o download; entrega só depois do áudio.
            tarefa_capa = adquirir_capa(item, resultado)
            tarefa_letra = asyncio.ensure_future(pre_buscar(item, resultado, "pre_letra", ganchos.pre_letra))
            if ganchos.pre_capa is not None or ganchos.pre_letra is not None:
                # Deixa as pré-buscas partirem antes do download:
                # sem este respiro, download síncrono no início
                # passaria na frente do primeiro passo delas.
                await asyncio.sleep(0)
            if decisao == "baixar" and ganchos.pre_capa is not None:
                # Capa primeiro, informação primeiro: o áudio só
                # larga depois de a capa resolver, até o prazo
                # nomeado; vencido, avisa uma vez e o áudio começa
                # sem esperar (busca segue, entrega no pós). Letra
                # continua em paralelo, sem serializar.
                # asyncio.wait (não wait_for+shield): no Python 3.10
                # a capa concluir durante o cancelamento do worker
                # fazia o wait_for descartar o cancelamento e o
                # download começava mesmo assim (devin PR #93).
                concluidas, _pendentes = await asyncio.wait(
                    (tarefa_capa,), timeout=max(0.0, float(prazo_capa_s))
                )
                if concluidas:
                    # Cancelamento da busca propaga antes do áudio
                    # (erro comum já virou aviso em pre_buscar).
                    tarefa_capa.result()
                elif item.grupo_capa is None or not grupos_capa[item.grupo_capa].get("avisou_prazo"):
                    # Aviso de prazo único por grupo: as demais
                    # faixas reaproveitam a mesma busca demorada.
                    if item.grupo_capa is not None:
                        grupos_capa[item.grupo_capa]["avisou_prazo"] = True
                    resultado.avisos.append(
                        f"pre_capa: demorou mais de {float(prazo_capa_s):g}s; áudio começou sem esperar"
                    )
            if decisao == "baixar" and ganchos.baixar is not None:
                if encerrando:
                    # Lote abortando: não começa download novo; o
                    # erro fatal original é quem propaga pelo pool.
                    # Pré-busca já iniciada é cancelada e aguardada.
                    await limpar_pre_buscas()
                    resultado.estado = "falha"
                    resultado.erro = "lote interrompido"
                    return resultado
                async with vaga_download:
                    if encerrando:
                        await limpar_pre_buscas()
                        resultado.estado = "falha"
                        resultado.erro = "lote interrompido"
                        return resultado
                    evento(item, "download")
                    resultado.etapas.append("download")
                    await ganchos.baixar(item)
            capa, letra = await asyncio.gather(tarefa_capa, tarefa_letra)
            await liberar_capa_item()
            resultado.capa = capa
            resultado.letra = letra
            if isinstance(letra, dict):
                resultado.provedor_letra = str(letra.get("provedor") or "")
                sync = letra.get("sincronizada")
                resultado.sincronizada = sync if isinstance(sync, bool) else None
            resultado.etapas.extend(
                etapa
                for etapa, material in (("pre_capa", capa), ("pre_letra", letra))
                if material is not None
            )
            resultado.estado = "pronta"
            async with vaga_pos:
                await pos_processar(item, resultado, capa, letra)
            resultado.etapas.append("resumo")
            evento(item, "resumo", resultado.estado)
            return resultado
        except BaseException as erro:
            if not isinstance(erro, Exception) or isinstance(erro, _ErroFatalPipeline):
                encerrando = True
            # Qualquer saída anormal cancela e aguarda as pré-buscas
            # do item: nada fica órfão após falha, fatal, Ctrl+C ou
            # cancelamento externo.
            await limpar_pre_buscas()
            if not isinstance(erro, Exception) or isinstance(erro, _ErroFatalPipeline):
                raise
            classificar_fatal(erro)
            resultado.estado = "falha"
            resultado.erro = _texto_erro(erro)
            resultado.etapas.append("resumo")
            evento(item, "resumo", "falha")
            return resultado

    # Consumidores = downloads + pós: item no pós não segura a vaga
    # de rede do próximo. Sequencial (workers=1) é um só, sem
    # sobreposição, igual à barra sequencial.
    consumidores = 1 if workers == 1 else workers + pos
    erro_fatal: BaseException | None = None
    try:
        resultados = await run_pool(
            plano,
            executar_item,
            workers=consumidores,
            is_fatal=lambda erro: isinstance(erro, _ErroFatalPipeline),
        )
    except _ErroFatalPipeline as fatal:
        erro_fatal = fatal.original
    finally:
        await encerrar_grupos_capa()
    if erro_fatal is not None:
        # Fora do ``except`` do marcador: relançar aqui preserva
        # ``__context__``/``__cause__`` originais do erro fatal.
        raise erro_fatal
    finais: list[ResultadoPipeline] = []
    for item, resultado in zip(plano, resultados, strict=True):
        if isinstance(resultado, ResultadoPipeline):
            finais.append(resultado)
        else:  # exceção que escapou do item vira falha dele, nunca some
            finais.append(
                ResultadoPipeline(
                    indice=item.indice,
                    nome=item.nome,
                    estado="falha",
                    erro=_texto_erro(resultado),
                    etapas=["resumo"],
                )
            )
    return finais


def resumir_pipeline(resultados: Sequence[ResultadoPipeline]) -> dict[str, int]:
    """Contagens do lote por estado, sempre com todas as chaves."""
    resumo = {"total": len(resultados), **dict.fromkeys(ESTADOS, 0)}
    for resultado in resultados:
        if resultado.estado in resumo:
            resumo[resultado.estado] += 1
    return resumo


def texto_resumo_pipeline(resultados: Sequence[ResultadoPipeline]) -> str:
    """Resumo total em texto puro (Atalho): uma linha, sem caixa/ANSI."""
    resumo = resumir_pipeline(resultados)
    partes = [f"{resumo['pronta']} pronta(s)"]
    if resumo["ja_existia"]:
        partes.append(f"{resumo['ja_existia']} já existia(m)")
    if resumo["parcial"]:
        partes.append(f"{resumo['parcial']} parcial(is)")
    if resumo["falha"]:
        partes.append(f"{resumo['falha']} falha(s)")
    return f"{resumo['total']} item(ns): " + ", ".join(partes)


def selecionar_retry(resultados: Sequence[ResultadoPipeline]) -> list[int]:
    """Índices que o retry refaz: só falha/parcial, na ordem do plano."""
    return [r.indice for r in resultados if r.tentavel_retry]
