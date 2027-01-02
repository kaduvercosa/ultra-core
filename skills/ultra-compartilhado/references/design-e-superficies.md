# Design e superfícies compartilhadas

Volte para a [skill compartilhada](../SKILL.md). Aqui fica o desenho que
vale igual nos quatro repositórios; o que a plataforma impõe de diferente
está na skill de cada programa.

## Terminal e design unificado

- Home/ajuda completa: logo em `accent_color`, versão em cinza logo
  abaixo do nome do programa; só comandos/flags e rótulos antes de `:`
  coloridos, explicações na cor padrão do terminal, nada cinza no
  conteúdo. Nenhum comando/subcomando/alias/flag escondido: cada item
  uma vez, descrição concisa, uso curto, exemplo só onde ajuda,
  separação entre itens e largura conferida no iPhone estreito;
  inventário parser x ajuda em teste prova a completude.
- Painel de conteúdo (faixa, álbum, playlist, artista) com informações do
  conteúdo antes de baixar, no mesmo desenho em todos; painel de 72
  colunas, resumo em `min(72, terminal - 1)`, bloco por item
  `[+]`/`[-]`/`[!]` com diff e resumo explicado.
- Link que quebra para a linha de baixo continua dentro do painel, borda
  intacta, e qualquer pedaço clicado abre o endereço inteiro como um link
  só (OSC 8 por segmento); sem cor/TTY, URL íntegra copiável. Confira na
  largura estreita do celular, não só no mock aprovado.
- Informação grande ou com muito texto fica concisa, incluindo mensagem
  de fallback: parede de texto num irmão lê como inacabado ao lado do
  outro.
- Assistente de configuração igual, em 6 etapas (cor de destaque primeiro,
  login embutido com opção de pular, pasta, qualidade, nomes e
  preferências, resumo e confirmação), retomável sem repetir cor/login.
- Numeração igual: `[01/03]` num disco, `[01.01]` em vários CDs, playlist
  `[01/20]`, faixa avulsa `[03/12]`; progresso, resumo, nome de arquivo e
  metadado concordam em número, total e preenchimento.
- Pasta só com o artista principal (tags e créditos completos), com
  formato+qualidade reais no padrão do qobuz (`[FLAC 24/48]` uniforme,
  misto `[FLAC 24/96 · 16/44.1]` sem prometer a maior/teto; playlist
  sem qualidade na pasta). Cálculo/nome centralizados no núcleo
  (`qualidade_de_registro`/`valores_template_*`/`nome_pasta_album` com
  `qualidades` reais vencendo tag velha; organize/retroativo sonda os
  arquivos via `nome_pasta_album_de_arquivos`, sem dividir o álbum);
  irmãos consomem, não recalculam. Resumo misto em árvore indentada
  por qualidade com contagem. Nome escolhido antes de saber o valor
  real é corrigido depois da sondagem, sem sobrescrever destino
  existente.

## Atalho do iOS (superfície de primeira classe)

- Resultado sempre em texto puro legível: sem JSON, ANSI, caixa, barra ou
  heartbeat; nome `Artista — Título` em vez de só ID, também ao adicionar
  (inclusive pela porta `python3 -m ultra_core adicionar "LINK"`) e no
  download direto; no fim, só o resumo total da fila, qualquer que seja o
  tipo (faixa, álbum, playlist, vídeo) e a rota (direto, fila, retry,
  delegado).
- Progresso escalonado por etapa igual ao terminal, em telas de até 32
  caracteres: `[01/10] Nome da música - Etapa` (Download, Capa, Letra,
  provedor real da letra com sincronia, ex. `LRCRED - sincronizada`,
  Letra sync, Tags, Pronta). Nome cortado com `…` mantendo a etapa
  inteira; provedor e sincronia reais substituem o rótulo genérico.
  Atual nunca maior que total: posição no álbum e posição/total do
  lote/fila são contagens separadas; par inconsistente (`08/01`) perde
  o total/prefixo e mostra `[08]`, sem clamp.
- Mesmo baixando em paralelo, mostrar em ordem o passo a passo de cada
  item: uma faixa/vídeo por vez, todas as etapas antes do próximo,
  faixas e vídeos na ordem correta do álbum com numeração geral (22
  faixas + 5 vídeos vão até 27), com espera curta por tela (1 s) para não
  parecer que pulou etapa, sem travar o download. Nenhuma etapa some por
  coalescência; Pronta/Falha/Já existia entram na ordem do item.
- O anel de progresso do a-Shell é cumulativo na rodada e nunca recua
  entre links; progresso é reportado em todas as fases (metadado, capa,
  letra, conversão, retry, espera de rede), não só enquanto bytes movem.
- Isolamento nos dois sentidos: progresso/heartbeat do Atalho nunca
  aparece no terminal, e a árvore rica do terminal nunca vaza para o
  texto do Atalho. Gate central desde a partida, inclusive no caminho
  sequencial de um item só.
- Correção de Atalho só fecha com validação no iPhone/a-Shell real;
  teste simulado prova a lógica, não o aparelho. Até lá, diga o que falta
  validar em vez de declarar fechado.
- Partida (`comando_baixa` leve, pré-argparse) reconhece o que o parser/
  roteador aceita: referência pelada (host sem esquema, app link,
  prefixo `programa:<id>`, `@fila`; ISRC/ID com `--em`/padrão do config
  no udl), opção válida da `fila` antes/depois da ação conforme o parser
  de cada programa e `-v`/`-vv`/`-vvv` combinados (com ação global, ex.
  `-vr`, nunca). Consulta, ajuda e simulação (`--simular`/`--dry-run`)
  não abrem banner. Fechamento do banner delegado: canal de progresso
  ou `ULTRA_DL_FILA_SEM_DONE=1` = pai fecha no fim; sem eles, dono decide
  por `ULTRA_DL_FILA_EXECUTADOS=i/N` (rodada executada, não a posição
  informativa -- `retry 1` com 2 falhas é executados `1/1`); sem sinal
  de consumidor antigo, dono fecha em vez de pendurar (multi-item antigo
  fecha entre itens e o próximo reabre; validar no aparelho).

## Fila única, portas e retry

- Uma fila só, mesma independente da porta: `udl`, `qobuz-dl`, `tidal-dl`
  e `dzdl` enxergam e consomem os mesmos itens; o `udl` delega cada URL
  ao programa dono, com o perfil gravado no item (perfil não cria fila
  separada). Link adicionado durante a rodada entra na mesma rodada.
- Paridade entre portas e rotas: direto, fila, retry e delegado mostram o
  mesmo nome, contam cada item uma vez, organizam igual (vídeo não fica
  solto) e respeitam perfil/proxy gravados. Programa irmão ausente vira
  aviso com instrução de instalação por dispositivo, sem bloquear o
  outro; instalado mas quebrado vira aviso claro, sem traceback.
- `retry` baixa de fato o que faltou ou deu erro, em todas as portas, só
  nos falhos, pulando prontas e sem loop infinito.
- Dry-run/simulação não grava nada: nem config, nem credencial, nem
  migração de fila antiga, nem arquivo.
- Toda forma de endereço que a plataforma compartilha é auditada (canônica,
  curta, `browse`, `mix`, esquema do app); forma não reconhecida falha com
  motivo claro sem quebrar fila/retry, e o caminho de erro também é seguro
  (handler de sinal restaurado como estava, limpeza não atropela a causa).

## Tags e COMMENT

- COMMENT com endereço fixo em 8 categorias (01 ORIGEM, 02 QUALIDADE,
  03 FAIXA, 04 LINKS DO SERVIÇO, 05 LINKS EXTERNOS, 06 CAPA, 07 LETRA,
  08 NOTAS do usuário/desconhecidas sempre no fim). Cabeçalho de categoria
  só no painel, nunca na tag; slot vazio colapsa sem placeholder; valor
  novo troca só o slot dele; sem valor novo, o antigo fica. No painel,
  cada parte na própria linha, sem aumentar o retângulo.
- `tags` retroativo agrupa por álbum, força a ordem canônica do COMMENT
  mesmo só reordenando (2ª execução sem mudança) e mostra diff só dos
  slots alterados. Nos outros caminhos, só reordenar não é diff.
- `multi_tags` completo: ativado, uma tag por valor; desativado, todos os
  valores separados por vírgula numa tag só, nunca só o artista principal.
  Gênero retroativo segue a mesma regra, unificando o álbum.
- Retroativos (`tags`, `lyrics`, `organize`, `inspect`) têm o mesmo desenho
  em todos: `organize` leva arquivos relacionados, pasta esvaziada pela
  execução some após revalidação, desconhecido/lixo de SO fica e avisa,
  com dry-run/journal/undo onde o programa já tem. `inspect` sem caminho
  abre o navegador prompt_toolkit igual ao qobuz.

## Lixeira do a-Shell/iOS

- Limpeza automática de `~/Documents/.Trash` (e `~/.Trash`) é
  contrato único dos quatro: só no iOS/a-Shell detectado (fora,
  no-op), `.Trash` symlink recusada, symlink interno apaga só o
  link, pasta nunca some, só primeiro nível como unidade.
  Chaves comuns `trash_auto_clean=true`,
  `trash_retention_days=7`, `trash_max_size_mb=1024` (0 = sem
  teto; completar só acrescenta faltante, nunca sobrescreve).
  Retenção apaga o vencido; teto apaga as mais antigas até
  caber, com graça de 1 hora. Throttle 1x/24h pelo marcador
  compartilhado `~/Documents/.ultra-dl/.trash-auto-clean`
  (espaço livre < 2 GiB ou `doctor --fix`/`cleanup` destravam);
  `ULTRA_TRASH_AUTO_CLEAN=0/1` sobrescreve o ligado. Varredura
  antes de delegar download/fila/retry e no doctor (item
  Lixeira, objeto `trash` no JSON); linha humana só quando
  libera e no terminal humano -- nunca Atalho/JSON/quiet,
  `--dry-run` nunca apaga, volume grande avisa antes. Programa
  com ultra-core do PyPI antigo (0.10.6, sem a API) usa fallback
  local idêntico até o núcleo novo ser lançado.

## Letras

- Cascata de provedores do núcleo (sincronizadas primeiro), com teto de
  tempo por fonte e total para a letra nunca travar o download; a etapa
  mostra o provedor real e a sincronia, e ausência de letra é dita, não
  silenciosa. Só sincronizada, em qualquer hipótese
  (qobuz/tidal/deezer/ultra-core): plana/TTML sem tempos/nativa sem
  sincronia/LRCLIB plain/Google sobre plana descartados sem apagar
  a existente; `only_synced_lyrics=false` antigo não reabre
  (normalizado p/ `true`), existente plana não completa e só sobe
  com sincronizada segura. Identidade forte LrcRed
  (título/artista/álbum/ISRC) vence duração divergente; sem ela,
  tolerância recusa homônimo.
  Idioma exibido/gravado é o da letra entregue (detecção confiante
  pelo texto vence rótulo errado do provedor; `unknown` sem evidência
  não vira chute EN). No `--force`, plana é sobrescrita por
  sincronizada válida; sem sincronizada que sirva, a existente fica
  e sincronizada boa nunca é rebaixada (regra do núcleo:
  `decidir_substituicao_letra`/`fetch_and_inject(forcar=True)`).
  Matriz `--force` igual em todos os modos: sobrescrever/completar
  pela configuração atual, sem apagar com vazio nem rebaixar sem
  substituto válido; destrutivo exige flag própria
  (`remover_chaves`, limpeza total, `doctor --fix`/`cleanup`);
  dry-run não grava, JSON/quiet/Atalho limpos, idempotente.
  Hierarquia do idioma alvo (padrão `pt-BR` ausente, explícito
  preservado): PT humana > PT automática opt-in > EN/outra humana >
  monolíngue, classe antes do rank na cascata/retroativo/`--force`;
  bilíngue fora do alvo é reserva sem encerrar (TTML EN rotulado PT
  idem; adaptadores TTML devolvem humana fora do alvo como reserva
  sem PT, exceto Qobuz/alvo vazio), Qobuz só alvo, existente es+en
  sobe p/ PT, PT gravada nunca rebaixa, sidecar PT humana local
  vence principal EN sem rede/`--force` nos destinos pedidos,
  `en+unknown` não comprovada não cai p/ automática opt-in/humana
  fora, automática TTML sem opt-in não promove sobre humana (a
  gravada fica protegida), LRCLIB sem tradução não é pulado
  (original PT vence reserva) e fora do alvo provado sinaliza
  pendência p/ `tags`
  (`translation_pending`/`pendencia_traducao_letra`). ISRC/UPC provam a gravação (divergente
  rejeita, certo aceita, sem inventar parâmetro que a API não tem).
- Tradução automática é opt-in via Google web (padrão desligado no
  núcleo, aviso de que linhas vão ao Google, original e tradução no
  mesmo timestamp, COMMENT marcando "tradução automática"); tradução
  humana NO ALVO vence; sem ela, a automática opt-in no alvo vence
  humana fora do alvo e monolíngue, traduzindo a candidata vencedora
  (inclusive o original de uma bilíngue fora do alvo). Teto total do Google de 15 s (ou
  `network_budget` menor) compartilhado entre semáforo e lotes, mesmo
  sem `total_budget`; com prazo total da cascata vale o menor restante,
  prazo vencido entrega a original sem tradução e a etapa anuncia
  "Google Tradutor" só na consulta real. Romanização embutida foi
  recusada pelo dono: não reintroduzir.
- Formato e local são escolhas independentes: `lyrics_format=lrc|ttml|ambos`
  x `lyrics_location=embutida|arquivo|ambos`, padrão `lrc` + `embutida`;
  `lyrics_word_sync=false` independente e desligado por padrão em
  todos (ausência, config exemplo/completar e docs; explícito
  `true` preservado). Original e
  tradução juntas intercalados no mesmo timestamp é o padrão que o
  player do dono (Neutron) mostra certo
  (`lyrics_separate_translation=false`, sem campo); separadas
  (`true`) grava original só em `LYRICS` e tradução só em
  `LYRICS-<LANG>`, sem duplicar, só com LRC embutida na matriz.
  Migração de representação existente é só com `--force` nos dois
  sentidos, preservando alternativa diferente. `save_lrc` é legado: fora do completar, valor lido derivado
  de `lyrics_location` (embutida = false, sem vazar arquivo); explícito
  antigo sem local migra o local. Monolíngue + tradução sincronizada sobe
  para intercalada de timestamps iguais sem rebaixar; no `--force`, TTML/
  campo/timestamps diferentes convertem localmente quando nenhuma
  candidata serve; sidecar `.lrc` é fonte e só é completado/subido
  conforme o destino. Neutron não mostra palavra/letra: word-sync da
  candidata/existente vira linha na entrega/conversão/`--force` no
  padrão `lyrics_word_sync=false`, preservando timestamp da linha
  e tradução no mesmo timestamp, e só fica com
  `lyrics_word_sync=true` explícito. Destino fora da matriz nunca apaga letra existente;
  valor inválido é erro claro nomeando a chave e os aceitos.

## Capa

- Prioridade padrão: capa Apple HQ primeiro, capa do serviço só como
  última opção (no Deezer isso é explícito; nos outros, a cadeia do
  programa manda e o painel mostra a fonte real). Fallback mostra o
  motivo da recusa da fonte preferida, de forma concisa.
- Reaproveitamento conforme o tipo: álbum busca a capa uma vez e reutiliza
  em todas as faixas, playlist agrupa por álbum, faixa avulsa busca só a
  dela, com aviso claro e único quando reutilizada, sem repetir a nota em
  cada faixa. Prova de identidade usa o total real do álbum, não o do
  grupo parcial. Capa personalizada nunca é sobrescrita; erro ao gravar
  capa vira aviso, não derruba o lote.
- Match da capa Apple (núcleo, `ultra_core.apple`): título canoniza o
  sufixo de edição ("(Deluxe Edition)"/"- Deluxe Edition"/"[Deluxe]" =
  "(Deluxe)"); total de faixas considera vídeos à parte
  (`album_video_count`, clipes fora da lista de áudio); divergência só
  de edição (Deluxe x padrão), tipo (single x álbum) ou contagem vira
  reserva e só entra no fim da busca com a imagem provada a mesma arte
  da referência -- sem prova recusa, homônimo de outro artista nunca
  entra pela reserva.

## Demora nunca muda

- Onde pode travar (rede, serviço externo, conversão, lote), avisar o
  motivo: linha viva aos 5 s, espera conhecida de 4 s ou mais avisa de
  imediato, linha permanente aos 30 s e depois no máximo uma por minuto,
  sem token nem URL com código. No terminal do deezer, só linha
  transitória.
- Linha de estado é curta sempre (`Capa: Apple · 5s`,
  `Aguardando: MusicBrainz · 17s`, `2 esperas: MusicBrainz · 17s`):
  nunca repetir título/item já visível na largada nem etapa/provedor/
  motivo redundante; motivo/tentativa só quando informam algo novo
  (`limite (429)`, `2/4`), espera conhecida só com a regressiva
  (`tenta em 20s`). Vale p/ viva, permanente, fechamento, resumo e
  postfix. Rótulo antes de `:` em `accent_color`, resto padrão.
- Linha temporária só em demora real, com flush imediato, e some
  depois: nunca vira linha permanente nem aparece quando não houve
  espera. Nunca ocupar a última coluna: truncamento por células
  contando o prefixo, derrubando motivo/tentativa primeiro e
  preservando etapa, provedor e tempo (conferir 79/60/48/40/37).
- Uma linha viva só na tela: etapa (`step_inline`) e demora dividem
  o mesmo slot físico do núcleo, quem escreve depois atualiza no
  mesmo lugar, exatamente um branco antes e a próxima permanente
  ocupando o lugar dela (limpar apaga sem avançar; separador/lead
  de caixa não duplicam o respiro). Dentro do bloco da faixa
  (`Baixando: nome` ... `Concluído: nome`) sem branco interno:
  viva colada, permanente (`Capa salva`) na mesma linha, respiro
  só entre blocos/painel. Painel/caixa e resumo emitidos pelo
  núcleo têm exatamente um branco antes e um depois: a informação
  da capa logo após o painel do álbum não sai agarrada na borda, e
  separator/blank/lead do bloco seguinte não soma o segundo branco
  (dentro do bloco da faixa, sem branco interno). A largura viva do TTY vence
  `COLUMNS`/largura do boot maiores que a janela atual (Split
  View/rotação no iPad): linha que quebra fisicamente duplica a
  cada redesenho no a-Shell.
- Download paralelo NÃO é ordenado nem segurado: `Baixando`/
  `Concluído` de cada faixa saem com flush à medida que acontecem,
  na ordem em que acontecerem entre faixas. Só a coerência da
  mesma faixa é garantida pelo núcleo (Baixando sempre antes do
  Concluído: fechamento antes da largada sintetiza o Baixando,
  Baixando tardio após o Concluído é suprimido). Ordenação por
  álbum/faixa é só do `tags` (`EmissorOrdenado`). Respiro: seção
  (ex.: conclusão do Digital Booklet) -> primeiro Baixando =
  exatamente um branco; entre blocos de faixa, nenhum; painel um
  antes/depois. Faixa aberta há 5 s sem permanente ganha linha
  viva única nomeando espera/motivo (`Aguardando: [01/15] Título ·
  sem atualização há 7s`), cedendo o slot à demora; timeout de
  vigia limpa a viva e religa, nunca congela o display.

## a-Shell e plataformas

- O dono testa no a-Shell (iPhone/iPad, Python 3.13): núcleo 100% Python
  puro, dependência que compila é extra opcional com degradação elegante
  e aviso claro, com marker `sys_platform != 'ios'` quando a roda nova só
  vem como fonte lá. Antes de subir piso/major de dependência, prove que
  ela instala no a-Shell, não só no desktop.
- No a-Shell não há git nem heredoc de shell: comando para o dono rodar lá
  vai em uma linha só (`python3 -c` quando for Python). Ele usa os
  programas em modo editável e roda `ruff format .` lá; "não lançou" não
  explica código velho sem conferir a pasta que o editável carrega.
- Caminhos: `~` no Python do a-Shell é a raiz do container, então caminho
  gravado de container antigo com sufixo `Documents/...` é remapeado uma
  vez para `~/Documents/...`; destino externo realmente indisponível é
  preservado e consulta/dry-run não grava.
- Também utilizável e testado em Windows, Mac, Linux e Termux (Android):
  codificação explícita em toda fronteira de processo/arquivo (nome com
  acento/emoji quebra primeiro), sem o CI mascarar isso forçando encoding.
- Python 3.10-3.15 numa release só, Python puro: recurso novo por detecção
  (`asyncio.TaskGroup` no 3.11+, caminho manual só como reserva no 3.10),
  sem sintaxe nova em arquivo que o 3.10 importa, sem correção separada
  por versão. Pool com fila limitada e backpressure no núcleo; coroutine
  só nasce quando um worker pega o item.
