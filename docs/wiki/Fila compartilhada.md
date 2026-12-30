# Fila única compartilhada (udl, Qobuz, Tidal e Deezer)

> Página preparada para a wiki do ultra-core (fonte em
> `docs/wiki/Fila compartilhada.md` na `master`; na wiki a
> página usa hífen, `Fila-compartilhada`). Publicação é manual:
> rodar o workflow **Publicar wiki** a partir da branch de
> staging completa (republicação na 0.10.4 em 2026-12-25).
> Estado: implementada no núcleo em 2026-12-23, incluída na
> **0.10.0 publicada no PyPI** (2026-12-24) e presente na
> **0.10.1 publicada** e **0.10.2 publicada** (2026-12-24),
> com o mix do Tidal abaixo, **0.10.3 publicada**
> (2026-12-25, anel do Atalho cumulativo na rodada: nunca zera
> entre links da fila/direto/retry, base ao delegado em
> `ULTRA_DL_FILA_ANEL=feito/total` com reserva de denominador
> estável -- era o timeout do álbum pelo Atalho) e **0.10.4
> publicada** (2026-12-25, release `v0.10.4`) trazendo o
> progresso
> escalonado do Atalho no papel do núcleo (`[01/10] Nome -
> Etapa`, letra como provedor + sincronia numa tela só
> (`LRCRED - sincronizada`), etapa inteira, ≤ 32, Pronta/Falha
> sem descarte; quem
> emite é o dono delegado e o núcleo não sobrescreve o
> andamento nem zera o anel) e **0.10.5 publicada**
> (2026-12-25, release `v0.10.5`) e **0.10.6 publicada**
> (2026-12-25, release `v0.10.6`, formato/local das letras):
> buffer
> ordenado do Atalho -- etapas completas de um item antes
> das do próximo, na ordem total (numeração geral no
> misto), 1 s por tela, sem intercalar e sem descartar/
> coalescer etapa, Pronta/Falha na ordem do item. Os programas
> irmãos adotam a mesma fila
> nas fatias deles. A **0.10.7 publicada** (2026-12-29, release
> `v0.10.7`) trouxe a integração Deezer na mesma fila/Atalho/
> nome/retry, no contrato de sessão JSON dos irmãos, com links
> curtos (`link.deezer.com`/`deezer.page.link`/`dzr.page.link`)
> e migração do `fila.json` antigo. A **0.10.8 publicada**
> (2026-12-29, release `v0.10.8`) traz o fix #102 para não ler
> tags embutidas antes de o áudio existir. A **0.10.9 está
> preparada** na `master`, sem tag/release: o prazo da busca de
> nome ao adicionar nunca passa do orçamento concedido (#109) e
> as letras LRC/Neutron do núcleo entram no acumulado.

Uma fila só para os quatro programas. Não existe fila "do Qobuz",
"do Tidal" nem "do Deezer": existe a fila, e cada item sabe qual
programa é dono do link e com qual perfil foi adicionado.

## Comandos — qualquer porta, mesma fila

```bash
# Adicionar (Atalho rápido ou terminal) — qualquer porta aceita os três links
python3 -m ultra_core.fila adicionar "LINK"
python3 -m qobuz_dl.fila  adicionar "LINK"   # link do Tidal/Deezer entra igual
python3 -m tidal_dl.fila  adicionar "LINK"   # link do Qobuz/Deezer entra igual
python3 -m deezer_dl.fila adicionar "LINK"   # link do Qobuz/Tidal entra igual
udl fila adicionar "LINK"                    # idem qobuz-dl / tidal-dl / deezer-dl fila
udl adicionar "LINK"                         # atalho solto (add/queue idem)
python3 -m ultra_core adicionar "LINK"       # mesma porta, sem entry point

# Listar / nome / repetir / limpar / remover — mesmo resultado em qualquer porta
udl fila listar
udl fila nome "LINK"
udl fila repetir       # devolve os que falharam (não baixa)
udl fila limpar [tudo|pendentes|falhos]
udl fila remover 2

# Nome: sem cache/slug, pergunta ao dono (4 s/consulta, 8 s/comando),
# grava Artista — Título em nomes.json; sem dono/rede, tipo+id +
# "Sem o nome: <motivo curto>" em texto puro (ULTRA_DL_FILA_REDE=0 desliga)

# Retry — baixa de novo só o que faltou/falhou (parcial inclusive)
udl retry              # terminal
udl retry --atalho     # Long Command do Atalho (texto puro no resultado)
udl retry 2            # só o 2º falho da lista
udl retry --simular    # lista o que tentaria, sem baixar

# Baixar (Long Command ou terminal) — qualquer consumidor esvazia tudo
udl dl --atalho @fila
qobuz-dl dl --atalho @fila   # baixa os Qobuz e delega os Tidal/Deezer
tidal-dl dl --atalho @fila   # baixa os Tidal e delega os Qobuz/Deezer
deezer-dl dl --atalho @fila  # baixa os Deezer e delega os Qobuz/Tidal
udl fila baixar              # = qobuz-dl fila baixar = tidal-dl fila baixar = deezer-dl fila baixar
udl dl "LINK" @fila          # link direto primeiro, depois a fila
udl dl --atalho "LINK"       # direto: resumo total único, fila intocada
```

## Como o consumidor trata link dos outros programas

- A rodada segue a **ordem global** de chegada, Qobuz, Tidal e Deezer
  intercalados, um link por vez, com anel cumulativo na rodada
  (nunca zera entre links) e `Fila i/N` no
  título do banner só quando a rodada tem mais de 1 link
  (`Fila 1/1 ·` não informa e sai -- desenho de 32 caracteres).
- Link do próprio programa: baixa nativamente. Link do outro: o
  consumidor chama o programa dono em sessão externa do Atalho
  (banner com prefixo `Fila i/N ·` quando há mais de 1 link,
  resumo do link suprimido, JSON devolvido para agregar no resumo
  final único, com o programa em cada item).
- O resultado devolvido ao Atalho é **só o resumo total da
  fila, em texto puro**: barra de progresso, aviso, erro e log
  intermediários do programa dono não são repassados ao
  stdout/stderr finais, qualquer que seja o tipo de conteúdo
  (faixa, álbum, playlist ou vídeo); o progresso ao vivo
  continua no banner e o terminal normal mantém os avisos.
  Barra tqdm nunca vira motivo; motivo gravado/exibido sai sem
  ANSI/traceback/URL com query/token; dedup e simulação no
  Atalho não imprimem link cru/comando; instrução de instalação
  entra inteira no resumo e erro fatal antes do resumo vira
  texto final legível, nunca vazio. O JSON do
  programa dono é canal interno capturado e é lido mesmo com
  código de saída 1. Álbum parcial (ex.: 12/13 faixas prontas)
  aparece como parcial, com nome, faixa que faltou e motivo curto
  -- nunca só o ID nem `saiu com código 1`. O item parcial fica
  como falho: `udl retry` baixa só o que faltou.
- O banner do iOS mostra telas de até 32 caracteres, girando a
  cada 2,5 s com o progresso como tela principal: nome
  artista--título com corte no meio, etapa curta conhecida,
  faixa atual com % no download sequencial e, no paralelo,
  total pronto, quantas estão em cada fase e a última pronta.
- Um consumidor só por vez (marca `ativo` compartilhada, válida por
  30 s): se outro já está rodando, o comando avisa e sai. Link
  adicionado durante a rodada, por qualquer porta, entra na mesma
  rodada.
- Programa dono não instalado: o item vai para `.falhou` com a
  instrução de instalação, os demais seguem; `udl retry` depois de
  instalar resolve. Ctrl+C devolve o link atual à fila.

## Retry: baixar o que faltou/deu erro

Item parcial (ex.: 12/13 faixas prontas) ou falho fica em `.falhou`.
`udl retry` baixa de novo **só o que faltou/falhou**, num passo só:
só os falhos, na ordem original, um por vez, delegando ao programa
dono com o perfil gravado no item; pendentes não são tocados e as
faixas prontas são puladas sem rebaixar (arquivo apagado depois
volta a baixar). Completou, o item sai da fila; faltou de novo,
continua falho atualizado com o que falta e o motivo real, e o
resumo diz para rodar `udl retry` de novo depois. Sem falha
nenhuma, o resultado é `Nenhuma falha para repetir.`. O banner usa
telas de no máximo 32 caracteres (`Retry 1/3 · nome`,
`Retry · falta 1 faixa`) e o resumo final é só texto, com nome e
motivo -- nunca só o ID. `repetir` continua existindo para só
devolver os falhos para pendentes (inspecionar/editar antes), mas
não baixa nada.
- Perfil não cria fila separada: quem adiciona com `--perfil NOME`
  grava o perfil no item, e a delegação usa esse perfil no programa
  dono. Sem perfil, vale o padrão de cada programa.

## Armazenamento e migração

A fila mora em `<config ultra-dl>/fila`, um arquivo por item
(`.link`/`.andamento`/`.falhou`, JSON com link, programa, perfil,
flags, tentativas, erro, criado_em e nome aprendido), com a marca
`ativo` e o cache
`nomes.json` compartilhados. `ULTRA_DL_FILA_DIR` muda o lugar para
os três de uma vez; as variáveis antigas `QOBUZ_DL_FILA_DIR`/
`TIDAL_DL_FILA_DIR` apontam para o mesmo lugar.

Na primeira execução da versão nova, as três filas existentes
(`fila.json` do udl e as pastas `fila/` do Qobuz e do Tidal, perfis
inclusive) são fundidas na fila única, na ordem original de
chegada, preservando pendentes, falhos, flags, tentativas e
perfis. Link repetido entra uma vez só, na posição mais antiga;
`.andamento` órfão volta a pendente; as pastas antigas ficam como
backup com marca de migradas. A migração só roda sem consumidor
ativo, é idempotente e importa itens novos gravados na fila velha
por uma versão antiga.

## Mix do Tidal (desde a 0.10.2)

Desde a 0.10.2 publicada no PyPI, URL
de mix do Tidal -- `tidal.com/mix/<id>`,
`tidal.com/browse/mix/<id>`, `listen.tidal.com/mix/<id>/u`,
`tidal://mix/<id>` do app (normalizado p/ HTTPS ao delegar) e as
formas sem esquema -- entra na fila como tipo próprio `mix`, com
paridade de playlist: delega ao tidal-dl-ultra (terminal, direto,
fila e retry), nome perguntado ao dono e gravado como
`tidal:mix:<id>` sem mesclar com playlist de mesmo id, etiqueta
`[ TIDAL · MIX ]` em adicionar/listar/nome e nos resumos do
Atalho/retry, todos os nomes no resumo e álbum de dentro sem
virar o nome do mix quando falta nome na raiz.

## Download direto no Atalho (sem `@fila`)

`udl dl --atalho LINK` (desde a 0.10.0 publicada no PyPI): sem `@fila`, o `--atalho` pode vir
antes, entre ou depois dos links, misto Qobuz+Tidal inclusive, e o
resultado é **um resumo total único** em texto puro com
`Artista — Título` em sucesso, parcial, falha e já existia
(ex.: `✓ [ TIDAL · ÁLBUM ] Artista — Disco · 13/13 prontas · 13
novas`), com prontas/total, novas, já estavam, falhas, duração e
todos os nomes de playlist/mix/artista -- nunca um resumo por programa.
O direto **não consome pendentes** da fila: sucesso não enfileira,
falha/parcial registra `.falhou` (sem duplicar o mesmo pedido:
link+perfil+flags; mesmo link com outro perfil/flags é pedido
distinto e ganha item próprio) para
`udl retry` baixar só o que faltou, com perfil/flags do pedido
preservados; `--simular` lista sem baixar nem consumir; programa
ausente/quebrado vira bloco de falha com a instrução de
instalação/reparo dentro do resumo (nunca stderr solto no Atalho) e
os demais links seguem. O `udl retry` sem `--perfil` usa a config do perfil gravado no
item (executável e flags extras dele) p/ delegar, validar,
diagnosticar e simular. Playlist/mix/artista sem nome próprio no
JSON preserva o nome conhecido (o álbum de dentro, mesmo único,
não vira nome da coleção no cache/resumo) e login expirado traz
`udl login --em <programa>` antes da recomendação de retry, sem
duplicar instrução entre motivo do dono e erro gravado; com perfil
efetivo o comando é `udl --perfil <nome> login --em <programa>`
(executável e sessão do perfil, igual ao retry que volta a ele). Banner `Download i/N ·` só com mais de 1
link (`ULTRA_DL_FILA_MODO=direto` p/ o dono); código 0 com JSON
dizendo que faltou -- inclusive só contagens conhecidas de
prontas abaixo do total (contagem completa, ou falta comprovada
dentro de um álbum da playlist mesmo com outro item sem
contagem), sem `ok: false`/`falhas`/`faltaram` -- conta como
parcial/falha registrável p/ retry, não sucesso; soma parcial
(item de playlist sem contagem) não marca concluída como falha,
e prontas sem contagem completa são limite inferior ("pelo
menos X prontas", nunca fração falsa nem falha total). Item sem perfil
baixado numa rodada `--perfil <nome>` delega com esse perfil
(mesmo destino efetivo do pedido com o perfil gravado: executa
uma vez no perfil, nenhum pedido some sem executar). No
terminal, sem `--atalho`, nada muda: repasse rico agrupado por
programa. Com `@fila`, links diretos primeiro e depois a fila
inteira, resumo único da fila.

Um Atalho único serve aos três serviços por qualquer porta: o
rápido adiciona com `python3 -m ultra_core adicionar "LINK"`
(ou `python3 -m ultra_core.fila adicionar "LINK"`) e
o Long Command baixa com `udl dl --atalho @fila` (ou o `dl --atalho
@fila` de qualquer um dos programas) e devolve só o resumo total
da fila em texto puro, sem barra/aviso/log intermediário em
stdout/stderr, qualquer que seja o tipo de conteúdo.
