# Changelog

## Em desenvolvimento

- **Renomeio seguro de pasta centralizado (sem publicar):**
  `renomear_pasta_seguro(origem, destino, raiz=, avisar=)` em
  `biblioteca/nomes.py`, contrato único da classe do qobuz #176 --
  destino ancestral/descendente troca via temporária irmã curta só
  com a cadeia limpa (conteúdo alheio recusa sem tocar), raiz da
  biblioteca nunca renomeia, destino ocupado não mescla/apaga,
  falha no meio restaura a origem ou devolve a temporária nomeada.
  Tidal recusava aninhado (pasta ficava provisória com aviso falso
  de destino existente) e renomeava a raiz inteira; deezer varria
  conteúdo alheio p/ dentro do destino aninhado. Irmãos consomem
  via `getattr` (núcleo antigo mantém o comportamento anterior até
  o pin subir). Revisão do espelho no qobuz (Devin #178) apertou:
  subpasta de disco no renomeio é rótulo estrito (`DVD 1 - Ao vivo`
  é coleção independente, não disco) e troca aninhada com symlink
  no último componente recusa sem quebrar o link. Sem
  tag/release/PyPI/wiki.
- **Pasta padrão formato+qualidade centralizada (sem publicar):**
  pastas igual ao qobuz (`[FLAC 24/48]`) nos três, cálculo só no
  núcleo -- `qualidade_de_registro`/`taxa_para_hz` (taxa kHz ou Hz,
  perda sem bits, `UNKNOWN` sem inventar, EAC3 sem deduzir Atmos),
  `valores_template_faixa`/`valores_template_agregado` (misto sem
  prometer teto: tag lista distintas/`FLAC misto`, números
  uniformes vazios, formato comum), `AgregadoQualidade.formato_comum`
  e `linhas_arvore()` (resumo misto indentado com contagem).
  `nome_pasta_album` deriva `[FLAC 24/48]`/`[AAC 320]` do registro
  (antes saía `[FLAC 24]`/`[AAC]`) e, com `qualidades`/
  `agregado_qualidade` reais por faixa, o agregado vence
  `quality_tag` velho/teto configurado. Organize/retroativo:
  `agregar_qualidades_de_arquivos`/`nome_pasta_album_de_arquivos`
  sondam os arquivos da pasta e nomeiam pelo disco, sem dividir o
  álbum misto. Irmãos consomem o contrato; clone antigo sem as
  chaves novas continua igual. Sem tag/release/PyPI/wiki.
- **Cobertura: instrumento fixo ctrace + piso explícito (sem
  publicar):** `core = "ctrace"` em `[tool.coverage.run]` -- mesmo
  instrumento em toda perna/local que o da perna Linux 3.12 que
  sobe pro Codecov e calibrou o piso; sem isto o Python 3.14+
  media com sysmon (padrão novo), que diverge do ctrace (linha
  após `async for` que levanta conta como executada, coveragepy
  #2303; com branch, parcial falso na saída por raise). Piso de
  versão explícito do coverage no extra `dev`
  (`coverage>=7.18.1` no Python 3.11+; no 3.10
  `coverage>=7.16.2,<7.17`, última linha que ainda o suporta;
  fora do iOS p/ não forçar wheel compilada no a-Shell, onde sem
  extensão C cai p/ pytrace com aviso), p/ um release do coverage
  não mudar o número sem mudança de código. Meta intacta
  (74% project / 60% patch, `fail_under` igual): subir com
  testes reais, nunca baixar p/ fechar check. Contrato em
  `tests/test_cobertura_ctrace.py`. Sem tag/release/PyPI/wiki.
- **Renderer: respiro do Booklet, coerência da faixa e viva de
  espera (sem publicar):** fotos do qobuz -- faltava branco entre
  `Concluído: Digital Booklet` e o primeiro `Baixando`, o paralelo
  saía com `Baixando` depois do `Concluído` da mesma faixa e, se
  travasse, o terminal parecia travado. Regra do Eduardo: download
  paralelo aparece à medida que acontece, nada segurando/ordenando
  entre faixas (nenhum gate de ordenação de download no núcleo; o
  `EmissorOrdenado` continua só do `tags`, ordem por álbum). O
  núcleo agora garante: seção -> primeiro `Baixando` exatamente um
  branco (entre blocos de faixa nenhum, painel um antes/depois, em
  chamadas separadas e nas portas antigas), coerência da mesma
  faixa (fechamento antes da largada sintetiza o `Baixando`,
  `Baixando`/ramo tardio após o `Concluído` suprimido, segundo
  fechamento não sai), flush imediato da saída padrão e linha viva
  única após 5 s sem permanente com faixa aberta nomeando
  espera/motivo (`Aguardando: [01/15] Título · sem atualização há
  7s`, paralelo agregado, cedendo o slot à demora via novo
  `demora.dono_linha_viva()`; `bloco_faixa(titulo=)`/
  `begin_track_view(titulo=)` opcionais nomeiam antes da largada,
  clone desencontrado compatível). Vigias (faixa, emissor do
  `tags`, demora) sobrevivem a exceção e timeout/cancelamento
  limpa a viva e religa, sem congelar o display; sem thread nova
  (tarefa no laço principal, a-Shell), quiet/Atalho/sem TTY sem
  transitória. Sem tag/release/PyPI/wiki; validação no aparelho
  pendente.

- **Renderer único no núcleo (sem publicar):** espaçamentos
  iguais/corretos direto no ultra-core, p/ qobuz/tidal/deezer
  consumirem a mesma API -- `ultra_core.ui.Renderer` (+ `Bloco`/
  `TipoBloco`/`juntar_blocos`/`respiro_entre` em
  `ultra_core/ui/renderer.py`): painel um branco antes/depois,
  bloco de faixa sem branco interno/entre blocos (sequencial e
  paralelo), seção um respiro mesmo em chamadas separadas, linha
  comum colada, linha viva num slot só que vira permanente no
  mesmo lugar. Duplicações divergentes do núcleo removidas:
  `juntar_blocos` saiu da Apresentação p/ o renderer (re-exportado),
  `emit_box`/`summary` dividem `TerminalUI.emitir_painel`,
  `separator`/`blank` são o mesmo respiro, painéis home/doctor
  juntam pelo renderer, estado vestigial de separação de bloco
  apagado e `Apresentacao.emitir`/`EmissorOrdenado` (via
  `Renderer.emissor_ordenado`) passam pelo mesmo caminho.
  Gate do Atalho comum centralizado no núcleo
  (`TerminalUI.definir_atalho/emitir_resultado_atalho/
  encerrar_saida_atalho/garantir_logging_atalho`, `configure
  (espelho=, atalho=)`, `Renderer.definir_atalho/resultado_atalho/
  encerrar_atalho`): intermediário espelha e bufferiza, resumo é
  o resultado, sem resumo o buffer sai inteiro -- antes duplicado
  em qobuz (`EstadoUI`/`_definir_atalho`) e tidal
  (`_suprimir_atalho`). Compatibilidade total das portas antigas
  (`TerminalUI`/`Apresentacao`/`Painel`/fachada) p/ clone
  desencontrado; migração dos programas é trocar desenho/respiro
  próprio pelo Renderer. Testes de contrato snapshot
  estreito/largo/paralelo em `tests/test_ui_renderer.py`. Sem
  tag/release/PyPI/wiki; validação no aparelho pendente.

- **Terminal sem branco interno/entre blocos (sem publicar):**
  foto do deezer com branco entre `Baixando`/`Concluído` -- no
  paralelo, outra faixa concluindo no meio fazia o branco de
  separação cair dentro do bloco da primeira; sequencial também
  separava blocos de faixa com branco. Regra única dos três:
  respiro só o do painel (exatamente um antes/um depois);
  `separator`/`blank`/`emit("")` com vista de faixa aberta não
  entram, branco interno de texto multilinha colapsa na vista e
  bloco de faixa nasce colado no anterior, na ordem. Resumo do
  Atalho agrega motivo repetido (mesma causa em várias faixas sai
  uma vez, nomes na ordem). Sem tag/release/PyPI/wiki; validação
  no aparelho pendente.
- **`_deliver` legado do tidal + erro de letras incompleto (sem
  publicar):** foto do Eduardo -- `_EngineTidal._deliver` com
  `unexpected keyword argument lyrics_separate_translation`, erro
  de letras na tela mas álbum "Concluído" e tradução EN em vez de
  PT (Revelación). Causa no contrato do núcleo: a adaptação de
  hook legado só olhava o `__dict__` da classe final (override via
  mixin/intermediária ou embrulhado escapava) e o mapeamento
  posicional deslocava `forcar` quando o legado não tinha
  `lyrics_separate_translation`. Agora a adaptação procura no MRO
  até o núcleo, desembrulha static/classmethod e mapeia por nome
  do contrato (renomeado pelo lugar); a chamada de entrega filtra
  kwarg que a assinatura do clone não aceita (inclusive `_deliver`
  trocado dinamicamente) sem derrubar, e layout separadas/`--force`
  pedidos que não couberam viram `layout_pendente` +
  `incompleto`/`parcial` no resultado -- layout não some em
  silêncio nem fecha como concluído. Erro de entrega/busca/prazo
  de letras marca `success=False` + `incompleto`/`parcial`; gancho
  do pipeline que devolve erro/incompleto sem levantar marca o
  item `parcial` (resumo por completar, retry refaz, marcador
  fica pela auditoria de completude). Hierarquia PT conferida sem
  mudança: PT humana > PT automática opt-in > EN/outra humana,
  alvo ausente pt-BR, existente es+en sobe p/ PT -- com o
  `_deliver` legado entregando a PT em vez de cair e deixar a EN.
  Sem tag/release/PyPI/wiki; validação no aparelho pendente.
- **mypy completo, sem baseline e sem `type: ignore` (sem
  publicar):** `letras.engine`, `letras.provedores_extra` e
  `http_resiliente` saíram do `ignore_errors` que os mantinha fora
  desde 2026-12-13 e o mypy passou a conferir também corpo de
  função sem anotação (`check_untyped_defs`). Os 27 `type: ignore`
  de `ultra_core/` foram corrigidos na causa -- assinatura explícita
  (`tela_etapa`, `duracao`, comentário dos links), estreitamento por
  plataforma/versão (Windows, `Task.cancelling` 3.11+), gancho
  legado com nome por variante, tempos/offset estreitados, tags do
  mutagen ligadas como dinâmicas relidas a cada uso e stubs do tqdm
  (`types-tqdm` no extra `dev` e no `qualidade.yml`) -- sem ignore
  novo, sem baseline e sem enfraquecer a configuração; teste-guarda
  cobra o contrato. Sem mudança de comportamento, sem
  tag/release/PyPI/wiki.
- **Retomada incompleta: contratos compartilhados (sem publicar):**
  auditoria pelo caso do qobuz (baixar de novo pulando existente
  incompleto) achou furos só de contrato do núcleo, sem mexer no
  congelamento além do necessário aos irmãos:
  `pasta_existente_estado` reconhece variante caixa/espaço do
  marcador em disco e prefere a pasta incompleta/em curso à limpa
  quando as duas existem (áudio entregue não fica órfão);
  normalização da fila/Atalho/retry preserva `incompleto`/`parcial`
  explícito do dono mesmo com prontas == total e entende os estados
  do pipeline por faixa (`pronta`/`ja_existia`/`parcial`/`falha`,
  `estado` ou `status`) -- parcial é lista própria `parciais`
  (presente por completar, sem inflar total nem virar falha),
  resumo do Atalho/retry mostra `incompleta:` e `eh_parcial` vale
  com todas presentes; resumo de download reconhece os mesmos
  status e parcial nunca some no "… e mais N" como ok;
  `EmissorOrdenado` aceita identidade repetida entre grupos/no
  grupo sem travar a ordem nem perder o painel seguinte; novo
  `capa_candidata_substitui` (regra do qobuz) p/ completar/
  retroativo nunca rebaixar a capa embutida entregue;
  `CompletudeAlbum`/`finalizar_pasta_album`/`marcar_pasta_incompleta`:
  o marcador só sai após auditoria completa provada de
  letras/tags/capa/booklet -- qualquer parte faltando ou não
  conferida mantém/restaura o `[INCOMPLETE]` (pasta limpa e
  `[IN PROGRESS]` inclusos) e o desfecho é parcial honesto p/
  resumo/retry, nunca sucesso limpo; colisão com destino com
  conteúdo idem, sem mesclar/apagar. Sem
  tag/release/PyPI/wiki; validação no aparelho pendente.

- **Contrato de letras com clone antigo + respiro do painel (sem
  publicar):** erro real do Eduardo no qobuz -- o núcleo chamava
  `_provedor_pode_melhorar(provider, teto, tipo, forcar, classe)`
  (6 argumentos com o `self`) e o override do clone editável antigo
  (4-5) derrubava a busca com TypeError; o mesmo furo valia para
  `_candidata_melhor`/`_candidata_final_melhor` e para o `_deliver`
  do tidal (sem `lyrics_separate_translation`/`forcar`). Override
  legado de irmão é adaptado pelo núcleo na definição da subclasse:
  ganha a assinatura nova, a classe PT decide antes dele (fonte vale
  p/ subir p/ o alvo, PT humana sobre es+en sobe, es+en nunca rebaixa
  PT gravada, plana nunca vence pela classe) e ele só recebe os
  argumentos que declara (pelo lugar no contrato, nome renomeado
  incluso); override novo que já declara `classe_atual` recebe a
  classe e decide sozinho, e as chamadas internas vão por
  palavra-chave p/ override só-palavra-chave. Painel/caixa e resumo
  com respiro exato: exatamente uma linha em branco antes e uma
  depois -- a informação da capa logo após o painel do álbum não sai
  agarrada na borda, e separator/blank/lead seguinte não soma o
  segundo branco; dentro do bloco da faixa segue sem branco interno.
  Retomada do mesmo álbum: contrato do núcleo reconhece a pasta
  `[INCOMPLETE]`/`[IN PROGRESS]` como o mesmo álbum
  (`estado_marcador_pasta`/`pasta_existente_estado`/
  `renomear_pasta_sem_marcador`, scan usando a mesma regra) e o
  pipeline completa o existente incompleto sem rebaixar o áudio
  (capa uma busca do álbum, letra/tags/organizar), renomeando sem o
  marcador uma vez só e sem mesclar/apagar destino com conteúdo;
  retry só falha/parcial e force sobrescreve no mesmo lugar, sem
  duplicar pasta/faixa. Sem tag/release/PyPI/wiki; validação no
  aparelho pendente.

- **🅴 sempre no final (sem publicar):** o símbolo explícito é o
  último token do nome de arquivo (antes da extensão) e do
  `TITLE`/`TITLESORT`, independente do que estiver ativado:
  `{explicit}` no meio do template customizado, sufixo de
  versão/ISRC/qualidade/ano depois do título e marcador existente
  em qualquer posição (`"X 🅴 (Remix)"`) movem para o fim, uma vez
  só; faixa limpa não tem marcador em posição nenhuma. Advisory
  entregue manda no título na gravação (explícito põe o 🅴 no fim
  mesmo se o título veio sem, limpo/nenhum tira; remover o
  advisory continua apagando só ele) e o Tracklist mostra `🅴`
  no fim com a mesma regra -- a saída é sempre o símbolo, nunca
  `[E]`, que só entra como marcador legado para dedup/mover/
  remover. Pasta de álbum/playlist idem (🅴 no fim do último
  componente, depois de ano/qualidade; template sem `{explicit}`
  e sem marcador de entrada não ganha 🅴 inventado), nome do
  arquivo do Tracklist nunca sai com `[E]`, `ALBUM`/`ALBUMSORT`
  movem o marcador que já veio no texto para o fim sem o advisory
  da faixa inventar marcador no álbum, e marcador colado entre
  palavras não cola o título ao sair. Sem tag/release/PyPI/wiki;
  validação
  no aparelho pendente.

- **Tradução juntas ou separadas, sem duplicar (sem publicar):**
  `lyrics_separate_translation=false` (padrão, juntas) grava
  original+tradução intercalados em `LYRICS` com timestamps iguais
  (formato que Neutron/Poweramp/OpenLyrics leem), sem campo;
  `true` (separadas, opt-in de arquivo; nenhum player comum lê
  `LYRICS-<LANG>`, aviso na config) grava original só em
  `LYRICS` e tradução só em `LYRICS-<LANG>`, sem duplicar, só com
  LRC embutida na matriz `lyrics_format` x `lyrics_location`
  (FLAC Vorbis, MP3 TXXX/USLT preservado, M4A freeform); sidecar
  `.lrc` segue juntas e TTML segue estruturado. Migração de
  representação existente é só com `--force`/`forcar` nos dois
  sentidos, preservando alternativa diferente, multivalor e outro
  idioma; sem force, juntas fica juntas e separadas fica separada.
  Sem tag/release/PyPI/wiki; validação no aparelho pendente.

- **Letras somente sincronizadas, sem exceção (sem publicar):**
  plana nunca é aceita em download/fila/retry/Atalho/delegado via
  núcleo, `lyrics`/`tags`/`--force`/existente/sidecar/
  `UNSYNCEDLYRICS` (LRCLIB `plainLyrics`, TTML sem tempos, nativa
  sem sincronia e Google sobre plana recusados);
  `only_synced_lyrics=false` antigo é normalizado para `true` na
  leitura/`completar`/`definir`/`OpcoesLetra`, sem sincronizada
  nada novo grava, existente plana não completa e só sobe com
  sincronizada segura (principal sincronizada aposenta o
  `UNSYNCEDLYRICS`). Matching LrcRed: identidade forte
  (título/artista/álbum ou ISRC) vence duração divergente
  (arquivo 2:12 x LrcRed 2:28); sem ela, tolerância recusa
  homônimo. Word-by-word desativado por padrão em todos:
  `lyrics_word_sync=false` na ausência, config exemplo/completar
  e docs, explícito `true` preservado; desligado converte LRC
  estendido/TTML por palavra para linha preservando timestamp da
  linha e tradução no mesmo timestamp. Sem tag/release/PyPI/wiki.

- **Marcador de explícito único 🅴 (sem publicar):** novo
  `ultra_core.explicito` com parsing robusto (`true/1/yes/sim/on`
  explícito; `false/0/no/não/off/vazio/None` limpo; iTunes `1`
  explícito, `2` clean) e dedup canônica do título (marcadores
  finais `🅴`/`[E]` repetidos colapsam; exatamente um 🅴 se
  explícito, nenhum se limpo). O template de faixa nunca duplica
  (`01. X 🅴 🅴` vira `01. X 🅴`, inclusive título já marcado sem
  `explicit` entregue e template sem placeholder), `explicit` em
  texto `"false"`/`"0"` não marca mais o arquivo e o Tracklist
  mostra `[E]` único com o mesmo parsing. Advisory canônico igual
  em FLAC/MP3/M4A nas três chaves (`EXPLICIT` `1/0`,
  `ITUNESADVISORY` `1/2/0` -- `rtng` do M4A sem transformar limpo/0
  em 1 --, `RATING` `Explicit/Clean/Not Explicit`; valor fora do
  vocabulário conhecido fica como entregue) e `TITLE`/`TITLESORT`
  com dedup do marcador, sem o núcleo inventar/tirar marcador a
  partir do advisory: remover o advisory (`no_explicit_tag` dos
  programas) apaga só as chaves de advisory. Só arquivo/TITLE/
  advisory/dedup -- terminal, COMMENT, pasta e Atalho fora. Master
  não lançado: sem bump/tag/release/PyPI/wiki, validação no
  aparelho pendente.

- **Linha viva única etapa × demora (sem publicar):** a etapa
  (`step_inline`) e o aviso de demora dividiam a tela sem se
  conhecer — a demora terminava a linha da etapa e abria outra
  abaixo, a etapa apagava avançando linha e repetia, e cada
  alternância deixava branco a mais e fazia a tela saltar (deezer
  no a-Shell/iPad: `Aguardando: MusicBrainz · 5s`, salto, etapa
  repetida, `· 7s`). Agora as duas ocupam o mesmo slot físico do
  núcleo (`assumir_linha_viva`/`limpar_slot_vivo`/
  `registrar_saida_permanente` em `ultra_core.demora`): quem
  escreve depois atualiza no mesmo lugar, exatamente um branco
  antes do slot, limpar apaga sem avançar e a próxima saída
  permanente (inclusive separador e lead de caixa, sem duplicar o
  respiro) ocupa o lugar dela; fim da espera não apaga etapa que
  assumiu o slot. A largura viva do TTY vence `COLUMNS`/teto do
  boot maiores que a janela atual (Split View/rotação), na demora
  e na etapa, p/ a linha nunca quebrar fisicamente e duplicar a
  cada redesenho. Dentro do bloco da faixa
  (`Baixando: nome` ... `Concluído: nome`, caso qobuz) sem branco
  interno: viva colada no bloco, transição viva→permanente
  (`Capa salva`) na mesma linha sem `\n` extra, separador/branco
  suprimidos dentro do bloco e respiro só entre blocos/painel.
  Tela simulada nos testes (MusicBrainz 5 s/7 s, bloco da faixa,
  separador, caixa, permanente/redesenho, largura viva).
  Sem tag/release/PyPI/wiki; validação no aparelho pendente.

- **Tags compartilhado: ajuda, perfil e Atalho (sem publicar):**
  `udl tags --help` sem destino abre a home em vez de erro 2 (com
  destino, a ajuda do dono vai fiel); o `--perfil` global
  (`--perfil NOME` ou `--perfil=NOME`) passa a ir ao programa dono
  em todo modo compartilhado, não só no `login`, p/ a sessão/config
  ser a do perfil (explícito vence sem duplicar; no Deezer antes do
  modo, nos outros antes do `--`); modo que não baixa (`tags` e
  irmãos) com `--atalho`/`--atalho-json` é recusa limpa pedindo o
  terminal — sem pergunta pendurada no Long Command, sem canal de
  progresso aberto sem banner da partida e sem progress falso — e
  no repasse direto (`udl tidal tags pasta --atalho`) o canal do
  pai só abre em subcomando que baixa, com o mesmo critério da
  partida; `--em` sem valor/vazio/inválido, `programa_padrao`
  inválido gravado à mão e link no lugar da pasta do `tags` são
  erro nomeado sem delegar. Sem tag/release/PyPI/wiki.
- **Prioridade PT da tradução de letras (sem publicar):** alvo padrão
  `pt-BR` quando `lyrics_translation_lang` está ausente (explícito,
  inclusive vazio/outro idioma, preservado) e hierarquia por classe de
  idioma antes do rank da fonte -- PT humana > PT automática opt-in >
  EN/outra humana > monolíngue -- na cascata, no retroativo e no
  `--force`. Bilíngue fora do alvo vira reserva e não encerra a busca
  (TTML EN rotulado PT idem, reconciliado pelo texto), o provedor
  Qobuz só entrega tradução no alvo, existente es+en sobe p/ PT
  humana/automática em qualquer rank e PT gravada nunca é rebaixada.
  Resultado ganha `translation_pending`/`translation_pending_reason` e
  `pendencia_traducao_letra()` p/ o modo `tags` sinalizar sem rede;
  `fetch_and_inject(current_language=...)` e `classe_traducao()`
  exportados. Correções do review: sidecar/TTML/campo PT humana local
  vence principal EN sem rede/`--force` nos destinos pedidos
  (`aplicar_derivados_letra(idioma_alvo=, traducao_automatica=)`);
  bilíngue `en+unknown` tem classe não comprovada e não é apagada por
  automática opt-in nem humana fora do alvo (`decidir_substituicao_letra`
  conservadora por intervalo); automática PT de TTML sem opt-in não
  promove sobre humana fora do alvo (avaliada pelo original, último
  recurso) e a já gravada fica protegida; cascata não pula
  LRCLIB/fontes sem tradução (original PT classe 0 vence a reserva);
  adaptadores TTML devolvem humana fora do alvo como reserva quando
  não há PT, exceto Qobuz e alvo vazio. Correções do review seguinte:
  bilíngue fora do alvo empatada com a existente e elegível p/
  automática opt-in não é descartada antes de traduzir (seleção presume
  classe/tipo/rank da entrega; falha do Google não piora a gravada nem
  a reserva); automática sobre TTML bilíngue preserva
  palavras/fins/agentes/seções com `lyrics_word_sync=true` e o LRC sai
  no nível da configuração; `pendencia_traducao_letra()` lê e compara
  os quatro destinos (campo alternativo inclusive, `destinos=` p/ o
  destino pedido do `fetch`/`kept_existing`); `.lrc` criado de TTML
  mono PT sai com cabeçalho/idioma/fonte/corpo do TTML, sem herdar da
  principal preservada; campo separado alternativo (`LYRICS-PT` sobre
  principal es+en) é candidata independente com pareamento inequívoco
  de timestamps, a classe decide a principal e o campo é preservado;
  promovê-lo com `lyrics_word_sync=true` intercala sobre os originais
  pareados (tradução antiga sai, PT entra) sem perder os tempos por
  palavra, e o fallback renderiza as palavras da candidata. Review
  seguinte: reparo bilíngue com `lyrics_word_sync=true` não reutiliza
  o LRC antigo além da duração (`principal_cabe` falso renderiza a
  candidata válida nos tempos próprios); span TTML parcial preserva
  o texto fora dos spans na posição original (fragmento sem tempo) e,
  sem reconstruir o verso inteiro, o LRC exportado sai com o verso
  inteiro no tempo da linha, sem omitir trecho; espaço dentro da
  borda do span (`Hello ` ou ` world`) separa os fragmentos igual
  ao espaço fora dele, sem derrubar a sincronia por palavra. Review
  do PR seguinte: `.lrc` bilíngue sem `[la:]` é bilíngue de classe
  incerta protegida (pares sincronizados), nunca monolíngue
  sobrescrevível; idioma só no COMMENT (sem `LYRICS_LANG`) vale no
  retroativo p/ seleção e proteção; upgrade PT nas separadas sem
  `--force` preserva juntas trocando a tradução vencedora e com
  `--force` separa gravando a vencedora nos tempos do original final
  (antiga só se for a vencedora/parcial do mesmo campo); TTML local
  com `xml:lang` divergente dos versos é reconciliado pelo texto
  (mesma reconciliação do motor) antes da escolha e da classe.

- **Respiro entre blocos de faixa:** a saída sequencial/paralela insere
  uma única linha em branco entre grupos concluídos sem criar uma linha
  vazia antes da primeira faixa nem quebrar a escrita atômica dos workers.
  Linhas vivas começam separadas, atualizam no mesmo lugar e deixam
  espaço antes da próxima saída permanente.

- **Rank de letras nativas:** `Tidal` e `Deezer` agora usam o mesmo nível
  nativo que `Qobuz`; origem desconhecida continua protegida pelo contrato
  de `--force`, em vez de ser presumida inferior.

- **Dependências seguras da auditoria #117 (sem publicar):** `httpx>=0.29,<1`, `pytest>=9,<10`, `setuptools>=77,<85`, `vulture<3`, tetos sem piso compilado (`cryptography<52`, `Pillow<14`), compilados fora do iOS e action de publicação fixada por SHA; sem afetar o a-Shell.

- **Auditoria semanal: novidades deduplicadas (sem publicar):** o
  reutilizável ganha relatório de novidades em issue única por
  programa (PyPI/OSV, Python/EOL, Actions, a-Shell; streaming sem
  fonte oficial automatizável registrado como limitação), atualizado
  só quando o fingerprint muda, sem auto-update; disparo manual com
  `somente-relatorio` é dry-run. Correções seguras do Ruff e PR
  `auditoria/semanal` preservados, nunca merge automático.
- **Atalho: ajuda/versão global no repasse sem banner (sem
  publicar):** `udl deezer --help dl --atalho LINK` (idem
  `--version` e abreviações `--he`/`--vers` do qobuz/tidal) é
  pedido terminal do dono e não abre mais o banner da partida;
  `--help` depois do `dl` segue vetado, termo depois do `--`
  continua dado e valor com `=` (`--ui=--help`) não é ajuda.
  Irmãos auditados: qobuz/tidal/deezer já vetavam ajuda/versão
  global antes do comando (regressão travada nos três).

- **Atalho: banner aberto sempre fecha, exatamente uma vez (sem
  publicar):** posse do banner sobrevive à transferência p/ o
  emissor (`parar()` não apaga o aberto); qualquer saída -- erro
  de sintaxe/validação, dry-run/simulação tardia, exceção, ajuda
  tardia, `SystemExit` -- fecha com `progress --done` uma vez
  (`finally` do `main` + `atexit`), sem fechar o banner do pai
  delegado/canal/`SEM_DONE`. `fila baixar --tentativas +2/-2` e
  `--espera +.5/-1` valem igual à CLI (`int()`/`float()`);
  repasse reconhece abreviação longa única dos donos com
  `allow_abbrev` (qobuz/tidal) e as opções válidas da `fila` de
  cada dono antes da ação. Dry-run detectável antes não abre;
  detectado tarde, fecha sem telas de download, resumo mantido.

- **Atalho: forma sem `dl`, fila e `--done` do retry único (sem
  publicar):** a partida reconhece toda referência válida do
  roteador na forma sem `dl` (`tidal.com/browse/track/9`,
  `deezer:3135556`, host sem esquema www/open/play, app link,
  prefixo `programa:<id>`, `@fila`/`@lista` e ISRC/ID com `--em`
  ou `isrc_padrao`/`id_padrao` do config, leitura leve sem importar
  a CLI); consulta, ajuda e simulação (`--simular`/`--dry-run`)
  não ligam. `fila` só baixa com as opções da ação (opção antes da
  ação é erro de uso do parser manual). Consumidor passa
  `ULTRA_DL_FILA_EXECUTADOS=i/N` (rodada executada; `retry 1` com
  2 falhas é `1/1`, a posição `1/2` fica só p/ o título): dono
  novo sem canal/SEM_DONE decide o `--done` por esse sinal e, sem
  sinal (consumidor antigo), fecha em vez de pendurar o banner --
  no multi-item antigo fecha entre itens e o próximo reabre com
  as telas dele (reabertura só o aparelho prova). `--` conforme
  o parser manual: `--atalho -- LINK` e `fila retry -- 1
  --atalho` ligam a partida; dry-run/ajuda depois do `--` no
  `dl`/`fila` vetam (voltam a ser flag), no repasse são termo do
  dono; repasse com referência pelada ou `--` antes do
  subcomando é erro do dono e não abre banner, `fila baixar` do
  dono abre. Erro inicial fecha o banner (`fechar()` no fim do
  `main`, respeitando o dono); dry-run delegado sem andamento
  nem canal de telas, resumo preservado.

- **Atalho: coordenação do `--done` e simulação sem banner:** o
  pai passa `ULTRA_DL_FILA_SEM_DONE=1` junto do canal de progresso
  (fecha só no fim da rodada; consumidores irmãos sem canal usam o
  mesmo sinal) e a partida do udl/`-m` só liga em comando que
  baixa -- consulta, ajuda e `--simular` com ambiente herdado não
  emitem banner enganoso. Motor de letras: `_inject_metadata` sem
  instância completa (`self=None`/`__new__` sem `settings`) usa o
  padrão linha por linha em vez de `AttributeError`.

- **Atalho delegado sem timeout em 0%:** `python3 -m ultra_core dl
  --atalho LINK` (deezer/qobuz/tidal) ganha a partida dos irmãos no
  pai -- primeiro `progress` já na importação pela porta do udl,
  fases carregando/configuração/preparando/delegando, heartbeat de
  2 s e `--done` só no fim da rodada. O dono delegado escreve as
  telas escalonadas no arquivo `ULTRA_DL_FILA_PROGRESSO` (com
  `<PROGRAMA>_DL_ATALHO=1` no ambiente) e o pai reemite na thread
  principal enquanto captura a saída, sem engolir nem atrasar: da
  thread do filho o `progress` nativo não chegava ao banner
  (ios_system só registra a primeira thread) e a sonda `--version`
  importava o dono em silêncio antes disso. Sonda sem herdar o
  ambiente do banner; dono antigo degrada p/ o heartbeat do pai.
  Revisão (devin): em `-m` quem liga é o `__main__` antes da CLI
  (na importação do pacote o `argv[0]` ainda é `-m`; biblioteca de
  irmão segue sem banner), a partida aceita o a-Shell `darwin` com
  HOME no container (mesmo critério leve do detector de
  dispositivo; macOS comum não liga) e, entre links, a fase
  `delegando` preserva a fração cumulativa do dono em vez de
  reaplicar a da partida sobre o piso (anel saltava p/ 901/902 e o
  heartbeat avançava). Protocolo coordenado com os PRs dos donos
  (qobuz/tidal/deezer): esta é a ponta consumidora; sem publicar.

- **Clone irmão igual para qobuz/tidal/deezer:** a descoberta validada
  de clone editável irmão do ultra-core ou em `~/<programa>-dl-ultra`,
  que só existia para o deezer, agora vale também para qobuz e tidal.
  No a-Shell, com os clones lado a lado e sem PATH/módulo registrado,
  a fila compartilhada enxerga e chama o programa dono em
  direto/fila/retry/Atalho/nome/doctor/home/rotear, com `PYTHONPATH`
  clone+ultra e origem `clone` no doctor. Explícito/PATH/módulo
  instalado continuam vencendo; explícito quebrado não cai para o
  clone e clone no cwd nunca vale.

## 0.10.9 - 2026-12-30

Preparada na `master`, ainda sem tag/release; o PyPI serve a
0.10.8 (2026-12-29, release `v0.10.8`) até o lançamento.

- **Letras LRC/Neutron no núcleo:** padrão `lyrics_format=lrc`,
  `lyrics_location=embutida`, `lyrics_word_sync=false` fechado na
  configuração: `save_lrc` legado sai do `config completar` (completar
  com `save_lrc=true` fazia tidal/deezer gravarem `.lrc` arquivo mesmo
  com local embutida) e o valor lido deriva de `lyrics_location`
  (embutida = `false`, arquivo/ambos = `true`); explícito antigo sem
  local continua migrando o local e escolha explícita ttml/ambos é
  preservada. Existente monolíngue + campo de tradução sincronizado
  sobe para a LRC bilíngue intercalada original/tradução com
  timestamps iguais (Neutron), sem rebaixar e sem apagar o campo;
  candidata monolíngue não rebaixa principal+campo. Quando nenhuma
  candidata nova serve, o motor converte/completa localmente a partir
  de TTML embutido/arquivo, campo separado e sidecar `.lrc` existente
  (fonte sempre; completado/subido só conforme o destino, intacto
  fora dele); com `--force`, campo/intercalada com timestamps
  diferentes também convertem pareando pela ordem. Neutron é linha
  por linha: sincronização por palavra/letra da candidata/existente
  é removida na entrega/conversão/`--force` no padrão
  (`lyrics_word_sync=false`) e só fica com escolha explícita. Só
  sincronizada por padrão e valor vazio nunca apaga existente.

- **Matriz `--force` auditada:** nas rotas compartilhadas, `--force`
  sobrescreve/completa pela configuração atual sem apagar com vazio
  nem rebaixar sem substituto válido. Divergência corrigida:
  `gravar_tags`/sessão apagavam tag com valor vazio (`""`/`[]`) --
  agora vazio nunca apaga e remover é só `remover_chaves` (limpeza
  total segue `preservar_desconhecidas=False`, ambas explícitas).
  Download completo pula/incompleto completa/force rebaixa, retry só
  falha/parcial, letra plana vira sincronizada válida sem rebaixar
  boa/humana, conversão local respeita formato/local, config
  completar não sobrescreve, lixeira só em `doctor --fix`/`cleanup`
  e `udl` delega a flag fiel ao dono; dry-run não grava e repetir é
  idempotente (`tests/test_force_matriz.py`).

- **Explicação de cada opção do `config.ini`:** auditoria do
  inventário achou 17 chaves comuns sem `descricao`
  (`interactive_sort_date`, `default_limit`, `max_workers`,
  `retries`, `requests_per_minute`, modelos de nome
  `folder/track/multiple_disc_track_format`/`playlist_folder`,
  `embedded/saved_art_size`, `lyrics_providers`,
  `lyrics_word_sync`, `lyrics_translation_lang`, `no_database`,
  `write_sentinel`, `disable_keyring`) e descrições que não chegavam
  ao usuário. Agora toda chave comum tem descrição (teste de
  inventário) e o `config completar` grava cada chave acrescentada
  com `# chave: descrição` no próprio `config.ini`.

- **Ajuda `-h`/`--help` reauditada:** inventário parser x home
  (comandos, modos, subcomandos, aliases e flags, cada um uma vez
  com descrição concisa) já estava completo; a divergência era
  `udl dl --help` sem link cair em erro de uso -- agora abre a home,
  como os demais comandos próprios. Com link, `--help` continua
  repassado fiel ao programa dono.

- **Emissor ordenado p/ `tags` streaming:** novo
  `ultra_core.ui.EmissorOrdenado` -- processamento paralelo, bloco
  de cada arquivo em flush na ordem certa, agrupado por álbum
  (álbuns na ordem da varredura, faixas na ordem dentro do álbum,
  painel do álbum uma vez no início do grupo); quem conclui fora de
  ordem bufferiza até o anterior sair, linha viva só após 5 s sem
  bloco e Ctrl+C descarta o buffer sem fantasma.

- **Correções de assincronicidade (#107):** a leitura e a gravação
  do cache persistente do MusicBrainz e a checagem `Path.is_dir`
  da raiz do scan da biblioteca saem do laço de eventos para o
  pool de disco (`rodar("disco", ...)`), sem bloquear as demais
  tarefas durante o I/O.
- **Prazo da busca de nome da fila (#109):** o tempo restante
  repassado ao programa dono nunca passa do orçamento concedido;
  o arredondamento de ponto flutuante podia somar alguns ULPs ao
  prazo (visto no Windows).
- **Exceções async documentadas na auditoria (#108):** ocorrência
  async justificada pode ser anotada no código com
  `# async-audit: accept[<categoria>] — motivo`; categoria
  desconhecida ou motivo curto não suprime nada, e a exceção
  aceita entra no inventário do relatório em vez de sumir.
- **Auditoria semanal mais robusta:** o reutilizável reutiliza PR de auditoria aberto em branch datada (sem duplicar), trata emenda do commit do bot como commit humano (autor e committer), aplica o diff do Ruff arquivo a arquivo pulando parte já presente sem bloquear a nova e redispara também `build.yml`/`docker.yml` quando existem e só reutiliza PR criado pela própria automação neste repositório (nome fixo/datado), nunca PR manual com prefixo parecido.

- **Auditoria semanal compartilhada:** novo workflow reutilizável
  `auditoria-reutilizavel.yml` + `tools/auditoria_semanal.py` (só
  biblioteca padrão): cada repositório ultra ganha só o chamador
  `auditoria-semanal.yml` (segunda 09:00 America/Recife + manual,
  fora de PR/push; programas fixam o reutilizável por SHA e as
  ferramentas baixam no mesmo commit, `job.workflow_sha`). A
  auditoria determinística tem foco principal em
  assincronicidade (análise AST de bloqueios diretos/indiretos no
  laço de eventos, I/O síncrono em função async, pools/filas sem
  teto, `run_in_executor(None)`, task sem referência, offload
  errado de função async e `gather` sem teto, com inventário de
  funções async/offloads/semáforos no relatório) e verifica
  também documentação x versão do código, marcadores pendentes
  com arquivo:linha, workflows sem
  `permissions:`/action em branch móvel e pin do ultra-core sem
  faixa `>=,<`; a única alteração automática é correção segura do
  Ruff e, havendo diff, abre/atualiza um PR `auditoria/semanal`
  com motivo, melhoria e evidência de cada achado, redisparando a
  validação na branch -- nunca merge automático, sem diff nenhum
  PR.

## 0.10.8 - 2026-12-29

- **Tags embutidas com áudio ainda inexistente:** o motor de letras
  não abre FLAC/MP3/M4A antes de o arquivo existir, evitando erro
  durante a busca antecipada de letras. Sidecars `.lrc` e `.ttml`
  continuam sendo lidos; teste de regressão cobre áudio FLAC ausente
  e preservação da letra `.lrc` existente.

## 0.10.7 - 2026-12-29

- **Capa Apple com prazo de 30 s + diário de erros que aprende:**
  a busca de capa Apple ganha teto único
  `PRAZO_BUSCA_CAPA_APPLE_S=30` (em `ultra_core.pipeline` e
  reexportado em `ultra_core.apple`), igual para os três
  programas -- 15 s cortava busca lenta que entregaria; vencido,
  cai com motivo nomeado sem travar. O enriquecimento opcional dos links Apple tem prazo
  próprio: timeout ou falha não descartam a capa validada; resultados incompletos
  não viram cache positivo. Quem chama mostra o teto
  na linha viva e avisa o fallback. Novo
  `ultra_core.diario_erros`: aprende fonte que falhou/demorou
  (operação/fonte/chave em hash, motivo sanitizado sem
  URL/token/cookie/segredo, prazo, duração, fallback que
  funcionou, backoff com teto e validade de 7 dias), pula só
  falha temporária repetida dentro do backoff, reduz prazo na
  primeira, sucesso limpa, ausência legítima não penaliza;
  persistência atômica limitada em `diario_erros.json` ao lado do
  `apple_cover_erros.json` (intacto), corrompido separado sem
  derrubar, `ULTRA_DIARIO_ERROS=off`/caminho trocam o local.
  Integrado onde o núcleo é dono: motor de letras (provedor com
  timeout/limite repetido é pulado/rebaixado, fallback vencedor
  registrado, `--force`/`--provedor` explícito não são pulados)
  e busca de capa Apple (timeout/sem resposta registrados, mesmo
  pedido/fonte não repete consulta inútil). Downloads dos irmãos
  adotam pela mesma API (`decisao`/`registrar_falha`/
  `registrar_sucesso`/`registrar_fallback`/`ordenar_fontes`).
  Validação no aparelho pendente.
- **Painel com um espaço antes e um depois:**
  `emit_box` não põe mais linha em branco extra no
  fim da caixa -- sai um `\n` antes (`lead`) e um só depois, e o
  respiro do bloco seguinte soma exatamente uma linha em branco
  entre o retângulo e o próximo bloco (antes somava duas).
  Snapshot do cabeçalho `ÁLBUM` atualizado e regressão nova
  provando um espaço de cada lado, com e sem `lead`.
- **Pin do changelog automático atualizado:**
  o PR #97 do Dependabot subiu o workflow
  reutilizável do qobuz de 2.8.0 para 2.8.2
  (`e83b2578` -> `75e5979`) só no ativo, e o teste de modelo
  colável derrubou Tests/cross-platform; modelo
  `docs/ci-colavel/changelog.yml` sincronizado byte a byte com o
  ativo e estado atual de README, SKILL e
  `docs/ci-colavel/README.md` acompanhando o pin novo (menções
  históricas ao pin antigo ficam). Sem mudança de código nem de
  pisos pip.
- **Capa Apple com vídeos e Deluxe divergente:**
  título do álbum canoniza a edição ("(Deluxe
  Edition)", "- Deluxe Edition", "[Deluxe]" = "(Deluxe)"); total de
  faixas considera vídeos (`album_video_count`: Apple contando ou
  não os clipes no `trackCount` confere, e o lookup ignora
  `music-video` na lista de áudio); candidato que só diverge em
  edição (Deluxe x padrão), tipo (single x álbum) ou contagem vira
  reserva e só entra no fim da busca com a imagem provada a mesma
  arte da capa de referência -- sem prova, continua recusado, e
  homônimo de outro artista nunca entra pela reserva. Diário de
  erros sobe para a regra 2.
  Validação no aparelho pendente.
- **Pisos de dependência de volta ao mínimo:**
  o PR #95 do Dependabot subiu os 10 pisos do
  `pyproject.toml` para a versão mais nova (setuptools, httpx,
  aiolimiter, filelock, wcwidth, mutagen, tqdm, cryptography,
  pytest e vulture) e o pós-merge quebrou no teste de contrato.
  Auditoria piso a piso: nenhum ganho de API (o código só usa a
  API antiga de cada pacote), httpx/tqdm acima do observado no
  a-Shell forçando upgrade no aparelho e wcwidth/cryptography
  compilados sem necessidade -- pisos revertidos ao mínimo
  documentado (httpx corrigido para >=0.26, o mínimo real do
  `proxy=` das fábricas -- 0.24/0.25 quebravam na criação),
  teste de contrato ampliado para os 10 pisos e
  Dependabot em `increase-if-necessary` para não repetir; o CI,
  sem lockfile, segue provando a versão mais nova.
- **Capa uma vez por grupo e `--force` por destino:**
  `ItemPlano.grupo_capa` (aditivo) agrupa a pré-busca
  de capa do pipeline -- álbum busca uma vez e reaproveita em todas
  as faixas, playlist agrupa pelo álbum de cada faixa (mesmo
  intercalada/parcial), avulsa busca só a dela, pulado não dispara
  e aviso de falha é único. Na letra, o teto do `--force` é por
  destino gravado: destino vazio é preenchido sem ganhar teto da
  letra boa de outro destino, e a candidata grava só onde não
  rebaixa a existente (ambos preserva a melhor de cada destino);
  a fonte do TTML (arquivo e embutido) vai gravada no próprio XML
  (`ultra-core:fonte=`), então `.ttml` externo monolíngue renova
  no force sem herdar a origem da embutida -- sem marca, origem
  desconhecida segue conservadora.
  Validação no aparelho pendente.
- **Capa primeiro no pipeline:**
  a pré-busca
  da capa resolve antes da largada do áudio (informação da capa
  primeiro), com prazo nomeado `prazo_capa_s` (padrão 30 s) --
  vencido, aviso único e o áudio começa sem esperar, com a busca
  seguindo em paralelo e a entrega no pós; letra continua paralela
  sem serializar, existente completo não busca capa nem baixa.
  Validação no aparelho pendente.

- **Letra certa, humana primeiro:**
  tradução
  humana/de provedor vence sem chamar o Google; Google Tradutor só
  último recurso, após a cascata sincronizada humana completa
  (teto total de 15 s e anúncio só na consulta real, como já era).
  ISRC da faixa e UPC do álbum provam a gravação: divergente
  conhecido rejeita (seleção BiniLyrics/LrcRed e barreira local da
  cascata com título/versão, artista, álbum e duração ±4 s), certo
  aceita, ISRC exato vale mesmo em outra edição; parâmetro só onde
  a API aceita (Musixmatch `track_isrc`, LrcRed por ISRC,
  LyricsPlus `isrc`, BiniLyrics na seleção), nos demais validação
  local da identidade declarada, sem inventar campo.
  Validação no aparelho pendente.
- **Letra no `--force` sem rebaixar:**
  regra
  compartilhada `decidir_substituicao_letra` +
  `fetch_and_inject(forcar=True)` -- existente sem sincronia é
  sobrescrita por sincronizada válida (verso + duração cabível);
  sem sincronizada que sirva, a existente fica
  (`kept_existing=True`, sem erro); vazia/plana nunca apaga nem
  rebaixa sincronizada boa (rank/tipo piores fora, humana não vira
  automática, empate renova só no force, rank desconhecido conta
  como boa). Sem `better_than`, o teto é derivado da letra já
  gravada (embutida/sidecar); destino só TTML completa o formato
  sem teto.
  Validação no aparelho pendente.
- **Ajuda completa do udl:**
  a home/`--help`
  mostra tudo, sem esconder nada -- comandos, todos os modos
  compartilhados (não só tags/lyrics/library), subcomandos de
  fila/config/completion/hooks com aliases e todas as flags por
  contexto (download/fila `@fila`/`--atalho`/`--tentativas`, busca
  `-t/-l/--filter-label/-sd/-sq`, doctor
  `--completo/--json/--fix/--dry-run/--quiet`, config/update e
  portas leves), cada item uma vez com descrição concisa (<= 44
  células), uso curto e exemplo só onde ajuda; comando/flag em
  `accent_color`, explicação na cor padrão, separação entre itens e
  largura conferida em 110/80/48/40/37. `render_home` ganhou
  painéis extras opcionais (irmãos intactos); completion lista
  aliases e flags do orquestrador; portas leves
  (`python3 -m ultra_core.fila` com alias `rodar`, `report_viewer`)
  com `--help` em pt-BR (`uso:`, toda flag/posicional descrito).
  Teste de inventário parser x ajuda prova a completude. A versão 0.10.6 publicada ainda trazia a home anterior.
  Validação no aparelho pendente.
- **Linhas de demora concisas:**
  a linha
  viva/permanente do aviso de demora encurtou para
  `Rótulo: provedor · tempo` (`Capa: Apple · 5s`,
  `Aguardando: MusicBrainz · 17s`, `2 esperas: MusicBrainz · 17s`
  no paralelo), sem repetir título/item já visível na largada nem
  etapa/provedor/motivo redundante (`consultando MusicBrainz ·
  MusicBrainz · .. · aguardando vaga · há 17s` da foto no
  a-Shell/iPad vira a linha acima); espera conhecida mostra só a
  regressiva (`tenta em 20s`), motivo/tentativa só quando informam
  (`limite (429) · 2/4`), fechamento `Encerrada..`, resumo e
  postfix (`sem dados · Xs`) no mesmo tamanho. Truncamento por
  células contando o prefixo, sem última coluna em 79/60/48/40/37,
  derrubando motivo/tentativa antes de etapa/provedor/tempo;
  rótulo antes de `:` em `accent_color` também na permanente.
  Evento JSON segue completo (item/motivo) e o Atalho não muda.
  A versão 0.10.6 publicada ainda trazia o formato anterior.
  Validação no aparelho pendente.

- **Limpeza automática da lixeira do a-Shell/iOS:**
  novo `ultra_core.lixeira`
  (`limpar_lixeira_automatica`/`inspecionar_lixeira`/
  `ResultadoLimpezaLixeira`) varre `~/Documents/.Trash` (e
  `~/.Trash`) só no iOS/a-Shell detectado -- fora disso, no-op com
  motivo. Pasta `.Trash` symlink é recusada, symlink interno apaga
  só o link, a pasta em si nunca some e só conteúdos de primeiro
  nível saem como unidade. Regra pelas chaves comuns novas
  `trash_auto_clean=true`, `trash_retention_days=7` e
  `trash_max_size_mb=1024` (0 = sem teto; completar só acrescenta
  faltante): retenção apaga o vencido e o teto apaga as mais
  antigas até caber, com graça de 1 hora (vale também para a
  retenção via `ctime`: arquivo antigo recém-movido para a
  lixeira não some na hora). Throttle por marcador
  compartilhado `~/Documents/.ultra-dl/.trash-auto-clean`
  (1x/24h; espaço livre < 2 GiB ou força destravam) e
  `ULTRA_TRASH_AUTO_CLEAN=0/1` sobrescreve o ligado. O `udl` varre
  antes de delegar download/fila/retry (silencioso no Atalho/JSON/
  quiet, linha só quando libera no terminal humano) e no
  `doctor` (item Lixeira no painel, objeto `trash` no `--json`,
  `--fix` força, `--dry-run` só simula). A versão 0.10.6 publicada ainda não tinha esta API.
  Validação no aparelho pendente.
- **Pipeline de download compartilhado:**
  
  novo `ultra_core.pipeline` com o contrato único dos três
  programas -- plano/índice, pré-busca de capa+letra em paralelo
  com o áudio, download, entrega capa/letra, tags/COMMENT,
  organizar e resumo/Atalho -- via ganchos da plataforma
  (`GanchosPipeline`/`executar_pipeline` sobre o pool com
  backpressure). Existente completo pula sem pré-busca, incompleto
  só completa, `--force` rebaixa; falha de pré-busca é aviso,
  falha de download é isolada por item, falha no pós é `parcial`
  (entra no retry, áudio não some); `workers=1` é sequencial e
  `workers>1` libera a vaga de download ao entrar no pós
  (`vagas_pos`). Ordem de provedores de letra ganha forma genérica
  (`ORDEM_PROVEDORES_LETRA`/`ordem_provedores_de_letra(nativa)`:
  nativa, LrcRed, BetterLyrics, BiniLyrics, Musixmatch, Unison,
  LyricsPlus, SimpMusic, LRCLIB, KuGou, Megalobiz), sem mudar
  `PROVEDORES_DE_LETRA` nem a cascata. Aditivo e retrocompatível:
  Programas com núcleo antigo continuam compatíveis.
- **Teto total da tradução automática do Google:**
  o orçamento de 15 s do Google agora limita o timeout de
  verdade (`limitar_timeout=True`), não só esperas/cooldown: a fila do
  semáforo (2 traduções simultâneas) e todos os lotes sequenciais
  compartilham o mesmo prazo, o lote seguinte só recebe o timeout que
  restou e resposta depois do prazo é descartada, entregando a letra
  original sem tradução. Sem `total_budget`, o teto é 15 s (ou
  `network_budget`, se menor); com `total_budget=45`, vale o menor
  entre os 15 s e o restante da cascata. `on_provider` também anuncia
  `"Google Tradutor"` quando a consulta realmente vai acontecer (sem
  cache, com linhas enviáveis e prazo vivo), sem quebrar a API.
- **Prazo total opcional da cascata de letras:**
  
  `fetch_and_inject(total_budget=segundos)` compartilha um teto só
  entre todos os provedores e a tradução automática (Google) da
  entrega: o timeout de cada requisição é limitado ao tempo restante
  (`http_budget(.., limitar_timeout=True)`), fonte nova não é
  consultada com o prazo vencido, a espera do dedup entre threads
  também cabe no prazo e, vencido o prazo, a letra sincronizada de
  reserva já achada é entregue como está em vez de se perder; sem
  reserva, o resultado marca `deadline_exceeded=True` com erro de
  tempo esgotado. `on_provider` opcional avisa o rótulo da fonte
  antes de cada consulta. Sem `total_budget`, os provedores seguem
  sem teto total e com o timeout da requisição intocado; só o Google
  mantém o teto próprio de 15 s do item acima.
- **Linha viva única, sem "Aguardando" repetido:**
  a linha transitória de demora nunca ocupa a última
  coluna (prefixo `[*] ` conta na largura; truncamento pelo meio
  preserva contagem/motivo no fim) -- no a-Shell ela quebrava e
  cada redesenho virava linha permanente nova. Bytes fluindo não
  é demora: espera com byte novo há menos de 5 s não ganha
  "Aguardando" nem permanente; stall/retry real continua avisando
  e a linha some quando o fluxo volta. `limpar_linha_viva()` novo
  e o terminal compartilhado limpa a transitória antes de qualquer
  linha permanente (nada cola no fim dela); ela redesenha abaixo,
  uma linha só.

- **Idioma da letra é o do texto entregue:**
  
  detecção confiante pelo texto (palavras comuns, evidência mínima)
  vence o metadado do provedor -- letra em português rotulada EN
  vira PT no `language`, na estruturada (campo `LYRICS-<LANG>`/
  TTML), no COMMENT slot 07 e no `LYRICS_LANG`; bilíngue detecta
  original e tradução separados (EN+PT continua EN+PT, rótulo
  trocado corrige o campo); Qobuz sem `lang` não chuta mais `en`
  (fica `unknown` até a detecção decidir); sem evidência,
  `unknown` continua `unknown` e parte desconhecida não vira
  rótulo no COMMENT. Tradução automática não traduz PT rotulada
  EN (reconcilia antes de decidir). No TTML, `xml:lang` da raiz e
  da tradução também é reconciliado com o texto (PT sai `pt-BR`,
  inclusive campo `LYRICS_TTML`/sidecar/retroativo; `pt-PT`
  explícito fica). Candidata com duração incompatível (último
  verso/fim do TTML além da faixa + folga provada de 5 s; duração
  reportada pelo provedor segue com tolerância de 4 s na seleção)
  é rejeitada na barreira da cascata, de qualquer fonte, sem
  descartar sincronizada boa por fade/intro dentro da folga nem
  por ser mais curta que a faixa (outro longo).
- **Atalho: atual nunca maior que total:**
  
  as primitivas de `ultra_core/atalho.py` não renderizam mais par
  inconsistente tipo `08/01` (faixa 8 do álbum contra total 1 da
  fila/link único): cabeçalho escalonado, faixa atual, progresso,
  vários álbuns, etapa, espera e prefixos `Fila`/`Download`/`Retry`
  perdem o total/prefixo inconsistente e mostram só o atual
  (`[08]`, `08 · nome`, `Buscando letra · faixa 08`), sem clampar
  o atual para o total; título de andamento já gravado com
  `08/01` normaliza igual. Posição no álbum e posição/total do
  lote/fila seguem contagens separadas de quem emite.
- **Letras só sincronizadas como padrão:**
  
  `only_synced_lyrics=true` vira a chave comum da tabela de
  configuração e o campo `OpcoesLetra.only_synced_lyrics=True`
  (motor lê `getattr(settings, "only_synced_lyrics", True)`, objeto
  antigo sem o atributo cai no padrão). A cascata do núcleo já
  descartava plana/TTML sem tempos e continua descartando mesmo
  com `false` explícito -- o `false` fica preservado no config
  (`completar` só acrescenta a chave faltante com `true`, nunca
  sobrescreve) e libera a letra plana nativa do programa que a
  tem. Fechados os caminhos que gravavam TTML sem tempos sob o
  padrão: estruturada plana não alimenta campo/TTML da entrega,
  `_inject_metadata` recusa `LYRICS_TTML` sem tempos sem tocar no
  existente, e `gravar_sidecar_ttml`/`aplicar_derivados_letra`
  ganham `only_synced_lyrics=True` (padrão) sem gerar derivado de
  plana já gravada. Não achar sincronizada nunca apaga letra
  existente. Sem mudança nos padrões de tradução
  automática/formato/local/word-sync.

- **Pasta `skills/` do projeto (sem mudança de comportamento nem de versão):**
  skill curta do ultra-core e skill compartilhada dos programas ultra
  (paridade, design, Atalho, fila, tags/COMMENT, letras, capa Apple,
  qualidade real, a-Shell, CI/Ruff/Codecov/devin, gates, release com
  changelog automático integral, wiki pós-lançamento e segredos) como
  fonte única que qobuz, tidal e deezer apontam em vez de copiar.
  README e SKILL apontam para ela; nada lançado nesta fatia.
- **Deezer editável/clone reconhecido em toda porta:**
  sem PyPI, PATH nem módulo instalado, o `udl` agora
  descobre o clone validado do deezer-dl-ultra irmão do clone do
  ultra-core ou em `~/deezer-dl-ultra` (marcadores + nome no
  `pyproject.toml`, nunca a pasta atual; explícito/PATH/módulo
  instalado vencem) e o chama com `PYTHONPATH` clone+ultra na
  sonda e no filho -- direto, Atalho, fila (adicionar/nome/
  listar/baixar delegado), retry, busca, comando compartilhado e
  doctor iguais ao instalado. Doctor/home/rotear mostram a origem
  (`clone em ~/deezer-dl-ultra`; JSON com `origem`/`clone`), os
  avisos de ausência/quebrado e o `.falhou` do Deezer não mandam
  mais `pip install` impossível, e `udl update --check` não
  consulta o PyPI por ele.
- **Deezer no orquestrador e na fila única:**
  
  depois da 0.10.6 publicada no PyPI (que ainda não conhece o
  Deezer), o `udl` reconhece e roteia o deezer-dl-ultra direto
  (host `deezer.com`, link curto `link.deezer.com`/
  `deezer.page.link`/`dzr.page.link`, `deezer://track/<id>` do
  app normalizado, `deezer:<id>`, `--em deezer`, aliases
  `deezer`/`dzdl`, config `executavel_deezer`/`flags_deezer`,
  ambiente `ULTRA_DL_DEEZER_CMD`, home/doctor/busca com
  `--type`->`--tipo` e `-l`->`--limit`) e o Deezer entra na
  fila única compartilhada no mesmo contrato dos irmãos:
  adicionar/listar/nome com `Artista — Título` pelo módulo leve
  `deezer_dl.fila.buscar_nome` (reserva `dzdl fila nome`),
  etiqueta `[ DEEZER · TIPO ]` (link curto como `[ DEEZER ·
  LINK ]`), dedup pelas grafias do link, consumo `@fila`/direto
  do Atalho/retry delegando ao dono em sessão externa
  (`--atalho-json` por faixa: `baixadas`/`existentes`/`falhas`/
  `itens` com `estado`/`anel`), resumo total único em texto
  puro, parcial com a faixa que faltou em `.falhou` p/ `udl
  retry`, migração do `fila.json` antigo do Deezer (perfis,
  falho preservado, baixado não volta) e
  `DEEZER_DL_FILA_DIR`/`DEEZER_DL_FILA_REDE` em paridade.
  A versão 0.10.6 publicada ainda não incluía Deezer; a 0.10.7 preparada traz a integração compartilhada.

## 0.10.6 - 2026-12-25

- **TTML opcional das letras + campo só da tradução (núcleo):**
  desenho aprovado por Eduardo -- a principal continua duplicada
  como sempre (LRC intercalado, original e tradução no mesmo
  timestamp, Neutron intocável) e o modelo estruturado novo
  (`ultra_core.letras.ttml`: linhas original/tradução/tempos,
  palavras da fonte) alimenta dois acréscimos. O campo
  `LYRICS-<LANG>` só da tradução (ex.: `LYRICS-PT`) acompanha o
  embed por padrão quando a tradução é estruturada inequívoca:
  FLAC campo Vorbis, MP3 TXXX com a principal como único USLT
  (sem segundo USLT para player nenhum trocar pela principal),
  M4A freeform; leitura de MP3 com vários USLT não colapsa
  (principal pela descrição/idioma, tradução volta como
  `LYRICS-<LANG>`), remoção do campo não toca a principal e
  vazio nunca apaga. Formato e local são independentes
  (`lyrics_format=lrc|ttml|ambos`,
  `lyrics_location=embutida|arquivo|ambos`, padrão
  `lrc`+`embutida`; `lyrics_word_sync` independente;
  `lyrics_ttml=true` legado migra para ambos/ambos, superset
  sem apagar): TTML embutido no campo `LYRICS_TTML`, arquivo
  é sidecar `.lrc`/`.ttml`, destino fora da matriz nunca apaga
  o existente. TTML com `xml:lang` original
  na raiz, tradução no `<head>` como `ttm:translation
  type="subtitle"` com `automaticallyCreated` só na automática
  (humana vence), `xml:id`/`for`, `end` só conhecido ou da
  próxima linha/palavra, spans de palavra da fonte mesmo com o
  LRC só por linha. COMMENT slot 07 ganha o sufixo do que foi
  gravado de fato (`campo LYRICS-PT, TTML embutido, TTML arquivo`). Retroativo sem
  rede/Google (`aplicar_derivados_letra`) só acrescenta o
  derivável inequívoco da principal/campo já gravados, sem
  apagar nem substituir existente e idempotente; `.ttml` entra
  nos relacionados da faixa (`relacionados_letra`/
  `destino_relacionado`) para o `organize` dos programas.
  Publicada núcleo primeiro (depois qobuz 2.8.3 e tidal
  0.6.1 com TTML antes da tag); PyPI serve a 0.10.6.

## 0.10.5 - 2026-12-25

- **Buffer ordenado do Atalho no papel do núcleo:** desenho de
  Eduardo (2026-12-25, substitui intercalar/coalescer da
  0.10.4) -- no paralelo, as etapas completas de uma faixa/
  vídeo antes das do próximo, na ordem total do álbum/
  playlist/fila (numeração geral no misto: faixa 22 e vídeo
  26 de 27), 1 s por tela, sem intercalar e sem descartar/
  coalescer etapa nenhuma; `Pronta ✓`/`Falha` na ordem do
  item, letra como provedor + sincronia numa tela só, nome +
  etapa inteira em até 32 caracteres. `FilaTelasEtapa` ganha
  ordem total por item (lançamento, posição geral/disco.faixa,
  aparição; `ordem` explícita desempata), `registrar_item(s)`
  antes do pool (item anterior preparando já segura o banner),
  barreira do item incompleto (posterior espera no buffer, o
  download não espera o banner) e `limpar_link`/
  `liberar_itens` soltando a barreira sem descartar tela na
  troca de link/lançamento concluído. Repetição consecutiva da
  mesma etapa enriquece a tela enfileirada; etapa repetida
  depois de outra volta a aparecer. Quem emite o banner segue
  sendo o programa dono (qobuz/tidal, inclusive delegado): o
  núcleo não emite por cima, não sobrescreve o andamento
  durante a delegação, heartbeat/"processando a fila" continua
  só no Atalho (nunca no terminal) e o anel cumulativo não
  zera entre links. Auditoria de warnings da suíte: o único
  `ResourceWarning` (pipe do subprocesso da trava não fechado
  no teste) corrigido na causa, sem filtro. Preparada na
  no PyPI em 2026-12-25 (release `v0.10.5`, núcleo
  primeiro, depois qobuz 2.8.2 e tidal 0.6.1).

## 0.10.4 - 2026-12-25

- **Progresso escalonado do Atalho no papel do núcleo:** desenho
  aprovado por Eduardo em 2026-12-25 -- no Atalho, progresso
  escalonado igual ao terminal (`[01/10] Blue Moon - Download/
  Capa/Letra/LRCRED - sincronizada/Tags/Pronta ✓` (provedor +
  sincronia numa tela só, nunca fonte e sync separados), nome da música
  no lugar de `Faixa 01`, nome longo cortado com `…`, etapa sempre
  inteira, tudo em até 32 caracteres; paralelo um evento real por
  vez na ordem em que acontece, intercalando faixas, sem rotação
  por relógio nem agregado confuso, coalescendo só a transição
  intermediária velha e nunca descartando Pronta/Falha; `%` só no
  anel). Quem emite o banner é o programa dono (qobuz/tidal),
  inclusive delegado em sessão externa; o núcleo ganha as
  primitivas compartilhadas do formato em `ultra_core.atalho`
  (`tela_etapa_escalonada`/`FilaTelasEtapa`/`titulo_andamento`/
  `etapa_letra`) e,
  como orquestrador, não emite banner por cima, não sobrescreve o
  andamento durante a delegação (batimento só renova a marca
  `ativo`), não coalesce nem reordena telas e não zera o anel
  cumulativo da 0.10.3 -- passa sessão/posição/modo/base ao dono e
  agrega só o resumo final único em texto puro (`Artista —
  Título`, contagem uma vez só) na fila, no direto misto
  Qobuz+Tidal e no retry. O andamento compartilhado preserva a
  tela escalonada sem mutilar a etapa ao caber em 32 (antes o
  corte no meio genérico comia o fim da etapa). Heartbeat/
  "processando a fila" continua só no Atalho, nunca no terminal
  (sem `--atalho` o delegado nem recebe a flag). Publicada no
  PyPI em 2026-12-25 (release `v0.10.4`, núcleo primeiro).

## 0.10.3 - 2026-12-25

- **Anel do Atalho cumulativo na rodada (timeout do álbum pelo
  Atalho):** o
  anel não zera mais entre links da fila/direto/retry -- o a-Shell
  guarda o maior `done` enviado ao `progress` e rejeitava o menor
  do álbum seguinte (20000/20000 e depois 17000 nunca andava, o
  iOS dava timeout). Quem consome mantém a base cumulativa com
  reserva de denominador por link não descoberto (20 faixas/link;
  denominador estável, fração sem recuar sem consumir a reserva
  dos pendentes -- numerador e denominador calculados juntos,
  álbum maior reescala e o anel não fecha 100% com link por
  baixar; já anunciado 100% com pendente, vencem o `done`
  monotônico e a reserva), passa ao delegado em
  `ULTRA_DL_FILA_ANEL=feito/total` e adota o
  total final do anel dele (JSON interno `anel.feito/total`) como
  piso do próximo, com defesa de piso/fração do já enviado;
  delegado antigo sem o campo avança pelo total de faixas ou pela
  reserva. Heartbeat/"processando a fila" continua só no Atalho
  (banner), nunca no terminal. Testes com guard simulando o
  a-Shell (20→17 faixas, 25+17 e 55+17+17 sem fechar 100% com
  pendente, nova tentativa com o piso da anterior, retry
  múltiplo e delegado, zero rejeições). A marca `ativo` com token dono e o dedup do
  `registrar_falho` por identidade já eram do núcleo e seguem.

## 0.10.2 - 2026-12-24

- **Mix do Tidal com paridade de playlist:** URL `tidal.com/mix/<id>` e
  `tidal.com/browse/mix/<id>` (também `listen.tidal.com/mix/<id>/u`,
  `tidal://mix/<id>` do app normalizado p/ HTTPS ao delegar e as
  formas sem esquema) vira tipo próprio `mix` na fila única:
  roteamento delegando ao tidal-dl-ultra no terminal, no direto e
  no consumo da fila, nome perguntado ao módulo leve do dono e
  gravado em `nomes.json` como `tidal:mix:<id>` (identidade/cache
  próprios, sem mesclar com playlist de mesmo id; grafias `/mix/` e
  `/browse/mix/` deduplicam como o mesmo pedido), etiqueta
  `[ TIDAL · MIX ]` em adicionar/listar/nome e nos resumos do
  Atalho e do retry, e comportamento de coleção igual ao da
  playlist (todos os nomes no resumo; sem nome na raiz, o álbum de
  dentro -- mesmo único -- não vira o nome do mix nem sobrescreve o
  nome conhecido). Quem baixa continua sendo o tidal-dl-ultra; o
  núcleo só roteia, nomeia e agrega.
- **Restauração de handler de sinal sem atropelar troca:** `sinais_encerramento` restaura o handler
  anterior de cada sinal -- callable, `SIG_DFL` ou `SIG_IGN`, como
  estava -- só se o handler instalado ainda for o do bloco; troca
  feita dentro do bloco (para callable, `SIG_DFL` ou `SIG_IGN`) é
  respeitada. Sinal repetido na lista não vaza o handler do bloco
  como "anterior", bloco aninhado restaura em cascata e anterior
  `None` (handler posto fora do Python) cai para `SIG_DFL` em vez
  de deixar o handler do bloco engolindo o sinal depois.

## 0.10.1 - 2026-12-24

- **Pós-release 0.10.0: repin do changelog automático:** a
  **0.10.0 está publicada no PyPI** (2026-12-24; release `v0.10.0`
  criada com o corpo vazio, como manda a regra), mas o workflow
  Changelog automático da tag falhou no checkout do gerador com o
  pin anterior (`12f0d995`). O reutilizável do qobuz-dl-ultra sobe
  para o commit `e83b2578` (master do qobuz em 2026-12-24), que
  corrigiu o checkout para `job.workflow_sha` e pôs o provedor
  muse primeiro -- workflow ativo e modelo em `docs/ci-colavel/`
  idênticos, como sempre. Com o repin na `master`, o changelog da
  `v0.10.0` é regerado pelo botão manual (tag informada) e o
  `changelog.md` do artifact vira o corpo da release, integral e
  sem descrição manual. O repin entra nesta 0.10.1, junto com a
  API compartilhada de FFmpeg abaixo; README, SKILL, `docs/` e
  fontes `docs/wiki/` conferidos no estado desta versão --
  0.10.1 preparada na `master`, PyPI ainda servindo a 0.10.0
  até a tag/release publicar.

- **API compartilhada de FFmpeg (`ultra_core.ffmpeg`) + ReplayGain
  com orçamento total:**
  descoberta única para os três programas -- `ffmpeg_location`
  explícito estilo yt-dlp (pasta ou arquivo, `~`/`$VAR`/`%VAR%`
  expandidos; nova chave comum `ffmpeg_location` do `config.ini`,
  vazia por padrão) > `ULTRA_CORE_FFMPEG_LOCATION` > `$APPDIR/bin`
  > PATH seguro (busca manual sem cwd implícito do Windows, sem
  entradas vazias/`.` do PATH; `PATHEXT` seguro
  `.exe`/`.bat`/`.cmd`/`.com`, batch via `cmd /d /s /c`, argv em
  lista sem shell), explícito inválido com motivo claro sem cair
  para o PATH, ffprobe ao lado/`$APPDIR/bin`/PATH (ausente é
  aviso), aviso do `~/Documents/bin/ffmpeg.wasm` do a-Shell
  (prioridade no shell, invisível para o Python: com nativo nomeia
  os dois caminhos, só wasm explica a invisibilidade) e sonda
  `-version`/`-encoders`/`-filters` com cache por
  caminho+mtime+tamanho (versão/recursos parseados, falha vira
  motivo/aviso). `resolver_executavel` com PATH vazio no ambiente
  dado não vaza mais para o PATH real do processo. ReplayGain usa
  a API (`ffmpeg_location=`, `on_aviso=`): `timeout` vira orçamento
  total das tentativas (antes a tolerante dobrava para ~600 s),
  backoff curto antes da tolerante, erro determinístico
  (filtro/encoder/opção ausente, silêncio) não repete, log por
  frame abaixo do nível padrão (`framelog=verbose` com fallback para
  build antiga) e log retido com teto de linhas/caracteres
  (`resumir_log_ffmpeg`).

## 0.10.0 - 2026-12-24

- **Modelos coláveis de todos os workflows:** `docs/ci-colavel/`
  ganha os modelos que faltavam
  -- `tests.yml`, `qualidade.yml`, `pypi.yml` e `changelog.yml`
  -- byte a byte idênticos aos ativos em `.github/workflows/`
  (paridade com qobuz/tidal, que já tinham todos). Agora os 8
  workflows ativos têm modelo, e o teste de contrato
  `test_todos_workflows_tem_modelo_colavel_identico` derruba a
  suíte se um workflow nascer sem modelo ou se modelo e ativo
  divergirem. Nenhum workflow ativo mudou: nenhum portão
  enfraquecido. README de `docs/ci-colavel/` e SKILL
  atualizados.

- **pre-commit do Ruff + piso sincronizado:** novo
  `.pre-commit-config.yaml` na raiz (paridade
  com os programas ultra; faltava neste repositório) com os hooks
  `ruff-check --fix` + `ruff-format` na rev `v0.17.8`, e o piso
  do extra `dev` sobe de `ruff>=0.6` para `ruff>=0.17.8` -- a
  mesma versão, para hook local e `ruff` do ambiente não
  divergirem; `pre-commit` entra no extra `dev` para o hook
  funcionar com o mesmo `pip install -e ".[dev]"`. Teste de
  contrato leve cobra rev, hooks e piso em sincronia. O CI segue
  instalando o Ruff mais novo sem pin (o hook antecipa o portão,
  não o substitui). README, `docs/ci-colavel/`, wiki-fonte e
  SKILL atualizados.

- **Download direto do Atalho com resumo total único:**
  `udl dl --atalho LINK` (sem `@fila`; `--atalho`
  antes/entre/depois dos links, misto Qobuz+Tidal inclusive, também
  na porta solta `udl --atalho LINK`) deixa de repassar um resumo
  por programa e devolve **um resumo total único** em texto puro com
  `Artista — Título` em sucesso, parcial, falha e já existia
  (prontas/total, novas, já estavam, falhas, duração e todos os
  nomes de playlist/artista), qualquer tipo de conteúdo. O direto
  não consome pendentes da fila (`somente_iniciais` sync/async em
  `ultra_core.fila`): sucesso não enfileira, falha/parcial registra
  `.falhou` sem duplicar o mesmo pedido (identidade efetiva
  catálogo+referência, perfil e flags; mesmo link com outro
  perfil/flags é pedido distinto, sem mesclar nem associar a
  pendente incompatível) para `udl retry` baixar só
  o que faltou (perfil/flags do pedido preservados; retry sem
  `--perfil` delega/valida/diagnostica/simula pela config do
  perfil gravado no item), simulação não
  baixa nem consome e programa ausente/quebrado vira bloco de falha
  com a instrução dentro do resumo, nunca stderr solto no Atalho.
  Banner `Download i/N ·` só com mais de 1 link
  (`ULTRA_DL_FILA_MODO=direto`); código 0 com JSON dizendo que
  faltou (inclusive só contagens conhecidas `prontas < total`)
  conta como parcial/falha registrável (regra única
  `detalhe_incompleto` no baixar, direto e retry); contagem
  completa de prontas (raiz ou todos os itens informando) prova
  falta, e falta comprovada dentro de um álbum da playlist
  também, mesmo com outro item sem contagem -- soma parcial de
  playlist concluída não vira falha, e prontas sem contagem
  completa são limite inferior ("pelo menos X prontas", nunca
  fração falsa nem falha total ao lado das novas). Erro gravado
  separa diagnóstico curto (sem comando embutido) da instrução
  acionável em linha própria com as aspas do perfil/caminho com
  espaços, sem duplicar comando inválido sem aspas no retry.
  Item sem perfil numa rodada `--perfil <nome>` delega com o
  perfil da rodada (dedup pelo destino efetivo, nenhum pedido
  some sem executar no perfil dele).
  Playlist/artista sem nome próprio preserva o nome conhecido (item
  único de dentro não vira `nome_link`) e login expirado mostra
  `udl login --em <programa>` antes do retry, extraído do motivo do
  dono e do erro gravado sem duplicar; com perfil efetivo,
  `udl --perfil <nome> login --em <programa>` (executável e sessão
  do perfil) no resumo e no `.falhou`. Terminal sem `--atalho` mantém
  o repasse rico agrupado por programa.

- **Isolamento do vigia de demora nos testes:** novo
  `tests/conftest.py` com fixture autouse que
  reinicia o vigia global de `ultra_core.demora` antes e depois de
  cada teste e tira `ULTRA_CORE_DEMORA` do ambiente durante o teste
  (restaurando no fim). Sem isso, um teste que configurava
  Atalho/quiet/JSON, desligava o vigia (inclusive via `main()` do
  orquestrador) ou vazava limiar/escrita fazia a linha de espera e o
  postfix `sem dados há Xs` da espera do vigia padrão sumirem no
  teste seguinte que pressupõe o padrão -- falha intermitente sob
  `pytest-randomly`, mesma classe provada no tidal. O
  `postfix_sem_dados` puro nunca dependeu do global; teste novo
  determinístico exercita o isolamento sem depender da ordem.
  Produção intacta.

- **Checkout v7 também no Publicar wiki + labels do
  Dependabot:** o
  `publicar-wiki.yml` era o último workflow em
  `actions/checkout@v4`; subiu para `@v7` (paridade com os
  demais workflows e com qobuz/tidal, major revisado sem
  quebra aplicável: sem `pull_request_target`/`workflow_run`,
  token explícito), ganhou modelo idêntico em
  `docs/ci-colavel/publicar-wiki.yml` e teste de contrato
  modelo×ativo sem `@v4` residual. Labels
  `dependencies`/`github-actions`/`python` do Dependabot
  criadas nos três repositórios com cores/descrições
  consistentes.

- **Ruff unificado num workflow só:**
  novo `.github/workflows/ruff.yml` (modelo idêntico em
  `docs/ci-colavel/ruff.yml`) -- job `conferir` em push/PR na
  `master`, semanal e manual sem `corrigir`, com `ruff check .` +
  `ruff format --check .` no repositório inteiro (o gate de
  formatação é novo; baseline já estava formatado); job `corrigir`
  só manual com `corrigir: true`, rodando
  `ruff check --select I --fix`, `ruff check . --fix` e
  `ruff format .` com commit automático. O Ruff saiu do
  `qualidade.yml`, que ficou só com mypy + Vulture bloqueantes.

- **Branch padrão `master`:** a branch
  padrão foi renomeada de `main` para `master` (badge do Codecov já
  apontava para `master`); referências atuais de README, SKILL,
  `codecov.yml`, modelos de CI e fontes da wiki atualizadas,
  triggers dos workflows só em `master` e a `main` antiga apagada
  após conferir que não tinha nenhum commit único. Registros
  históricos de quando a padrão era `main` ficam como estavam.

- **Atalho: resultado é só o resumo total da fila:** no
  consumidor `udl`/porta leve e no retry, barra de
  progresso, aviso, erro e log intermediários do programa dono não
  são mais repassados ao stdout/stderr finais do Atalho, qualquer
  que seja o tipo de conteúdo (faixa, álbum, playlist ou vídeo);
  o progresso ao vivo continua no banner e o terminal normal mantém
  os avisos. Barra tqdm nunca vira motivo, motivo gravado/exibido
  sai sem ANSI/traceback/URL com query/token, dedup e simulação no
  Atalho não imprimem link cru/comando, instrução de instalação
  entra inteira no resumo e erro fatal antes do resumo vira texto
  final legível, nunca vazio. Os 2 xfail restantes do contrato
  viraram regressão.

- **Aviso de demora no núcleo:** novo
  `ultra_core.demora` -- nenhuma espera possível fica muda.
  Linha viva TTY aos 5 s (operação/serviço/item/decorrido/
  tentativa/motivo/próxima tentativa, rótulo em `accent_color`),
  espera conhecida >= 4 s (Retry-After/cooldown/pausa) imediata
  com regressiva, permanente `[!]` aos 30 s e depois no máximo
  1/min, fechamento e resumo das esperas >= 30 s, aviso
  agregado no paralelo, `sem dados há Xs` na barra sem bytes,
  linha abreviada em tela estreita (< 60 colunas), não-TTY só
  permanentes sem ANSI, JSON só evento no canal de eventos
  (stdout intocado), quiet nada até 60 s, `NO_COLOR`/ASCII,
  login/QR sem permanente mas com contagem de validade e
  heartbeat do Atalho em texto puro <= 32 caracteres. Motivo em
  vocabulário fechado pt-BR; nunca token/URL com código/query.
  Sem thread nova (tarefa no laço principal, fatias de sono no
  síncrono, executor existente). Instrumentado no núcleo: HTTP
  resiliente (retry/429/503/cooldown, inclusive letras), capa
  Apple, MusicBrainz (semáforo/limitador), trava de arquivo,
  lock do relatório, SQLite da biblioteca, sonda `--version` e
  update do `udl`, backoff e batimento da fila. API para os
  programas: `configurar_demora(...)`, `vigiar(...)`,
  `vigiar_async(...)`, `postfix_sem_dados(...)`,
  `tela_espera_atalho(...)`, `resumo_esperas()`. Sem configurar,
  escreve em stderr respeitando `NO_COLOR` e
  `ULTRA_CORE_DEMORA=off|quiet|json`. Docs sempre atualizadas:
  README inteiro auditado distinguindo a versão publicada no
  PyPI da `master` (nesta versão, a 0.10.0 publicada), `docs/ci-colavel`
  sincronizado com os workflows ativos (python-futuro ativo
  desde 2026-12-24, changelog com artifact) e fontes
  `docs/wiki` corrigidas.

- **Artifact do changelog automático:** o
  `changelog.yml` fixou o reutilizável do qobuz-dl-ultra no commit
  `12f0d995` (pin SHA, nunca `@master`), que publica o resultado como
  artifact `changelog-<tag>` com um único arquivo `changelog.md`
  integral na execução daqui, antes do passo da release; na próxima
  versão, release com corpo vazio, esperar o workflow terminar e
  colar o `changelog.md` do artifact inteiro, sem descrição manual.
  A prova real do artifact era a tag desta versão: o checkout do
  gerador falhou com esse pin, e o repin que corrige está no
  seção 0.10.1 acima.

- **Thread nova sem herdar contexto no free-threaded:** achado
  do canário Python -- no build 3.15t a thread
  nova herda uma cópia do `contextvars` de quem a criou
  (`thread_inherit_context` ligado por padrão); no build com GIL
  nasce vazia. Orçamento HTTP (`http_budget`), captura da capa Apple
  e índice/vista da faixa vazariam para thread de fundo só num dos
  builds. `executores.isolada`/`thread_isolada` rodam com contexto
  vazio explícito (compatível 3.10+), o `submit` direto nos
  executores dedicados também isola (nem herança do criador do pool,
  nem `set` sem reset vazando entre tarefas da mesma thread) e a
  consulta de nome da fila usa thread isolada, inclusive no caminho
  sem thread. Quem precisa do contexto continua propagando de
  propósito (`rodar`/`asyncio.to_thread`/task). Teste-guarda de APIs
  removidas/deprecadas ganha `get_event_loop_policy` e
  `os.path.commonprefix` e passa a olhar a AST (citar em
  comentário/string não reprova); `threading.local` do Musixmatch
  ganha teste de isolamento entre threads (não vaza, nem com a
  herança simulada). Sem mudança de uso/config.

- **Porta solta `adicionar` no orquestrador:** uso real do
  Eduardo -- `python3 -m ultra_core
  adicionar "LINK"` caía em comando desconhecido. Agora
  `adicionar`/`add` soltos são alias exato de `fila adicionar` em
  todas as portas do orquestrador (`udl`, `ultra-dl`,
  `python3 -m ultra_core`, e `queue` continua alias de `fila`):
  mesma fila única, mesma confirmação em texto puro pt-BR com
  `Artista — Título` (sem cache/slug pergunta ao dono, prazo curto
  já existente, degrada com `Sem o nome: <motivo>`, sem
  JSON/ANSI/query/token), `--perfil` global, `--em` e flags
  guardadas no item preservados; `--help` antes do link abre a
  home e depois do link é flag guardada, como em `fila adicionar`.
  A porta leve ganha o mesmo apelido (`python3 -m ultra_core.fila
  add`). Home/completion anunciam `adicionar`. Consulta de nome
  desligada (`ULTRA_DL_FILA_REDE=0`) agora degrada com motivo
  explícito em vez de silêncio; erro de roteamento de link
  inválido não devolve mais a URL crua com query/token (2 xfail
  de vazamento viraram teste passando).

- **Auditoria Python fatias 1–3:** encoding
  explícito em toda a delegação -- sonda de importação, `versao`,
  `executar` (herdando terminal) e `executar_capturado` pedem
  `PYTHONIOENCODING=utf-8` ao programa dono e decodificam UTF-8 com
  `errors="replace"` (a fila já fazia); `icacls`/notificação
  (`plataforma`) e log do FFmpeg (`replaygain`) idem, sem depender do
  locale cp1252 do Windows. Ruff ganha `PLW1514`
  (`open`/`read_text`/`write_text` sem encoding) com baseline zerado
  -- regra ainda preview, ligada só no lint com as demais regras
  preview ignoradas de propósito (ver `pyproject.toml`). Regressão
  com filho UTF-8 (acento/emoji/`—`) sob pai `PYTHONIOENCODING=cp1252`
  simulado; CI não força `PYTHONUTF8`/`PYTHONIOENCODING`, para não
  mascarar o cp1252 real. Novo modelo colável
  `docs/ci-colavel/python-futuro.yml` (destino
  `.github/workflows/python-futuro.yml`, colado e **ativo desde
  2026-12-24**): só semanal/manual, 3.15t free-threaded com instalação
  mínima `--only-binary=:all:` sem extras pesados, 3.16-dev
  allow-failure e `filterwarnings=error::DeprecationWarning:^ultra_core(\.|$)`. Busca
  de APIs removidas/deprecadas (`set_event_loop_policy`,
  `Windows*EventLoopPolicy`, `iscoroutinefunction`, `is_reserved`,
  `__loader__`, `utcnow`, `get_event_loop()`) sem achado no pacote,
  com teste-guarda.

- **Nome na fila por qualquer porta:**
  adicionar/listar/nome/remover por `python3 -m ultra_core.fila` e
  `udl fila` não mostram mais só o ID quando o cache está vazio e o
  link não tem trecho legível (`play.qobuz.com/album/<id>`, Tidal sem
  slug): o núcleo pergunta o nome ao módulo leve do programa dono
  (`buscar_nome` do qobuz/tidal, o contrato da porta
  `python3 -m qobuz_dl.fila nome LINK`; módulo fora do interpretador
  -- pipx em ambiente separado -- cai na reserva `<dono> fila nome`
  capturada, sem delegação em círculo), com prazo curto de ponta a
  ponta (4 s por consulta, orçamento de 8 s por comando, link
  repetido consulta uma vez) e grava o nome real `Artista — Título`
  no `nomes.json` compartilhado (slug é só exibição, nunca vai ao
  cache nem bloqueia o nome real; nome aprendido no item alimenta o
  cache; cache legado sem programa só vale p/ Qobuz). Dono ausente/
  quebrado, rede/API/timeout degradam em texto puro pt-BR
  (`[ QOBUZ · ÁLBUM ] <id>` + `Sem o nome: <motivo curto>`), sem
  travar a fila, inventar nome ou vazar query/token/JSON/ANSI --
  `link_curto` também corta query/fragmento (3 xfail de vazamento
  viraram teste passando). `ULTRA_DL_FILA_REDE=0` (ou a variável
  antiga de um irmão) desliga a consulta.

- **Atalho em 32 caracteres (desenho aprovado):** resultado do
  Atalho continua só texto puro; o banner
  iOS ganha telas de no máximo 32 caracteres em novo módulo puro
  `ultra_core/atalho.py` (`TITULO_MAX=32`, rotação de 2,5 s com o
  progresso como tela-casa -- metade do tempo --, falha/espera/
  travamento preemptando): `Fila 1/1 ·` e `Álbum 1/1` saem (prefixo
  só quando há mais de 1 link), nome artista--título com orçamento
  dividido e corte no meio (`Tyler, The C… — Chromakopia`), etapa
  de mapa curto conhecido (nunca linha crua do terminal), sequencial
  com faixa atual + `%` dela, paralelo com agregado, contagem em
  voo por fase, última pronta rotulada e falhas na tela de
  progresso (1 em voo = sequencial). Consumidor da fila lê o JSON
  do programa dono mesmo com código de saída 1 (no Atalho o JSON é
  canal interno capturado sempre; o resultado é texto): parcial é
  estado próprio (`⚠ Parcial · 12/13 faixas`, faixa que faltou e
  motivo curto em pt-BR, nunca `saiu com código 1`), item parcial
  vai para `.falhou` e `udl retry` baixa só o que faltou. Nome nunca
  só ID: JSON do dono > `nomes.json` > nome aprendido gravado no
  item (ao marcar `.falhou`/parcial, e no cache compartilhado) >
  ID com tipo/programa e motivo; `listar`/`remover` usam o mesmo
  nome resolvido, sem link cru. Andamento do banner gravado sempre
  ≤ 32 e sem prefixo que não informa. Testes novos de propriedade
  (toda tela ≤ 32 com nomes longos/Unicode), sequencial x paralelo,
  parcial, ordem do nome e texto puro; 2 xfail de vazamento do
  `listar`/`remover` viraram teste passando. Qobuz/tidal adotam
  as telas nas fatias deles.

- **Modo retry da fila:** desenho aprovado
  por Eduardo -- `udl retry` (terminal), `udl retry --atalho` (Long
  Command, texto puro), `udl retry 2` (só o 2º falho) e `udl retry
  --simular` (lista sem baixar), também `udl fila retry` e
  `python3 -m ultra_core.fila retry`. Só itens `.falhou` (parcial e
  falha total) na ordem original, um por vez, delegando ao programa
  dono com o perfil do item (`ULTRA_DL_FILA_MODO=retry` + posição
  entre os falhos no banner, telas ≤ 32: `Retry 1/3 · nome`,
  `Retry · falta 1 faixa`); pendentes intocados e prontas puladas
  pela verificação já-existe do dono. Completou sai da fila; faltou
  de novo continua falho atualizado com falta/motivo real em pt-BR
  e tentativas incrementadas -- o JSON parcial do dono é lido mesmo
  com código 1 (nome aprendido e parcial gravados no item, vazio
  nunca apaga), nunca só ID nem "saiu com código 1". Uma passada
  por comando, sem loop; sem falha, `Nenhuma falha para repetir.`
  (código 0); login expirado/programa ausente fica falho com
  instrução e os outros seguem; outro consumidor ativo avisa e sai
  sem mexer; Ctrl+C devolve o atual a falho. Resumo texto puro
  (`✓ Retry · 13/13 faixas`, bloco por item com novas/já estavam;
  parcial indica rodar `udl retry` de novo depois) e o resumo de
  parcial/falha do baixar passa a indicar o retry, não o repetir
  (que continua existindo). Home ganha `retry: baixa de novo só o
  que faltou/falhou na fila`. Consumidor de falhos sync/async e
  títulos/detalhe em `ultra_core.fila` para os irmãos adotarem nas
  portas deles (`qobuz-dl retry`/`tidal-dl retry`). 40 testes novos.

- **Testes do Atalho em texto puro (sem mudar produção):**
  pedido do Eduardo -- tudo que volta como
  resultado para o Atalho iOS tem que vir em texto, e testar antes
  de mudar. Novo `tests/test_atalho_texto.py` (44 testes, 35
  passando + 9 `xfail(strict=True)` de vazamento conhecido)
  caracterizando o contrato em todas as superfícies: porta leve
  `python3 -m ultra_core.fila
  adicionar|listar|nome|repetir|limpar|baixar|remover`, `udl fila
  ...`, `udl dl --atalho @fila`, `udl dl LINK @fila`, sessão externa
  (`ULTRA_DL_FILA_SESSAO`/`POSICAO`), `--atalho-json` interno entre
  programas (só o pai captura; `--atalho` sozinho nem pede JSON ao
  dono e o resumo final é texto), banner/andamento, erros (link
  inválido, programa ausente, fila vazia/ocupada, falhou), stdout x
  stderr e códigos de saída -- sem JSON cru, ANSI/cor, traceback ou
  token/query no resultado. Os 9 xfail nomeiam onde a query/link cru
  ou o stderr do dono ainda vazam, como evidência para a correção
  que o Eduardo decidir depois; nenhum código de produção mudou.

- **Fila única compartilhada udl/Qobuz/Tidal:** desenho
  aprovado por Eduardo -- uma fila só para os
  três programas, consumidor esvazia tudo delegando o link do outro
  programa ao dono, perfil gravado no item (fila única para todos os
  perfis) e anel por link com `Fila i/N`. Novo módulo leve
  `ultra_core.fila` (stdlib + plataforma + roteamento, sem
  login/rede): `python3 -m ultra_core.fila
  adicionar|listar|nome|repetir|limpar|baixar|remover` aceita link
  Qobuz ou Tidal roteando pelo host; armazenamento em
  `<config ultra-dl>/fila` (`ULTRA_DL_FILA_DIR` muda para os três,
  variáveis antigas apontam para o mesmo lugar), 1 arquivo por item
  `.link`/`.andamento`/`.falhou` com JSON (link, programa, perfil,
  flags, tentativas, erro, criado_em), marca `ativo` compartilhada
  (30 s, um consumidor só) e `nomes.json` compartilhado. Consumidor
  na ordem global, link adicionado durante a rodada entra na mesma
  rodada, falho com motivo + `repetir`, Ctrl+C devolve o atual,
  dono ausente vira `.falhou` com instrução de instalação e a rodada
  segue. Delegação em sessão externa do Atalho com contrato
  documentado (`ULTRA_DL_FILA_SESSAO=1`,
  `ULTRA_DL_FILA_POSICAO=i/N`, `--atalho-json`): banner com prefixo
  `Fila i/N ·`, resumo do link suprimido, JSON agregado no resumo
  final único. No udl: `fila
  adicionar|listar|nome|repetir|limpar|baixar|remover` (`rodar` =
  apelido de `baixar`), `dl --atalho @fila` e `dl LINK @fila`.
  Migração automática (só sem consumidor ativo, idempotente, com
  importação posterior) funde `fila.json` do udl e as pastas `fila/`
  dos irmãos (perfis inclusive) na ordem de chegada, dedup na
  posição/estado mais antigos, `.andamento` órfão volta pendente,
  falhos/flags/tentativas/perfis preservados e fontes como backup
  marcado. API antiga `orquestrador.fila` preservada sobre a
  compartilhada. 44 testes novos.

- **Cobertura de testes (Codecov, sem baixar meta):**
  48 testes novos nos módulos puros que a suíte só exercitava de
  passagem -- seletor interativo (layouts de tabela por categoria,
  linha compacta apertada, painel de detalhes, histórico de busca),
  quebra/medição de texto por células (prefixo, ANSI, recuo de
  marcador), provedores de letra (apelidos/ordem da cascata), capa
  (MIME e dimensões JPEG/PNG/GIF/WebP de cabeçalho truncado/corrompido),
  tracklist + anexo de letras, escrita atômica, links/diário Apple e
  retry HTTP (429/cooldown/orçamento). Cobertura local medida:
  81,02% -> 83,52% (meta project 74% e piso `fail_under` intactos).
  De quebra, três testes do orquestrador que dependiam de a suíte não
  rodar num venv agora fixam `em_venv=False`/`_em_venv`, então a suíte
  passa também dentro de ambiente virtual.

- **Desempenho dos outros modos, fatia 2 -- um parse, inventário
  único, lotes e dedup de rede:** nova
  `SessaoArquivo`/`ler_arquivo`/`gravar_tags_e_letra` em
  `ultra_core.tags` (API aditiva): abre FLAC/MP3/M4A uma vez,
  devolve tags + qualidade real (`qualidade_de_objeto`) + duração +
  capa do mesmo objeto e grava tags + letra (contrato do motor,
  linha `Letra:` no slot 07.1) + capa num save só; letra vazia
  nunca apaga a existente e `gravar_tags`/`ler_tags`/`ler_capa`/
  `sondar_qualidade` seguem intactos para quem usa o núcleo
  publicado. Scan com inventário único
  (`inventario_album_folders`: descoberta já traz áudios e
  sentinela, metadados não re-escaneiam a pasta, `_read_tags` num
  parse só) e janela de 4 leituras no executor de disco com
  aplicação na ordem de sempre; sentinela colhe a contagem de
  áudios na descoberta e `validate_folder(audios=...)` não
  re-varre. SQLite em lote: `mark_downloaded_lote`/
  `get_records_lote`/`is_downloaded_lote` (+ wrappers `a_*`) e
  `LibraryDB.get_albums_by_source_ids`, uma conexão/transação por
  lote, mesma semântica (vazio nunca apaga, obsoleto descartado);
  cache compartilhado sem fsync (regenerável) com
  `obter_lote`/`gravar_lote`. Dedup de rede: motor de letras
  divide consulta em voo e cacheia candidata positiva por
  `track_id`/ISRC (negativa/erro tenta de novo; provedores e
  prioridade intactos, tradução automática opt-in continua
  desligada e humana vence) e MusicBrainz ganha cache persistente
  opt-in (`cache=CacheCompartilhado(...)`: positivo 30 dias,
  negativo de resposta válida 7 dias, erro nunca) com caches de
  sessão limitados. Só Python puro, 3.10--3.15, a-Shell ok.

- **Desempenho dos outros modos, fatia 1 -- vitórias rápidas:**
  `limpar_nome`/`titulo_sem_versao` e as
  normalizações puras da capa Apple (essência, título completo/
  comparável, edição, marcadores, números, resíduo, artistas,
  score) com `lru_cache` limitado; novo `IndiceColisao` reutilizável
  em `ultra_core.plataforma` (lê a pasta uma vez, resolve o lote em
  O(1) amortizado e registra cada destino; `resolver_colisao`
  delega e aceita gerador de existentes sem consumi-lo duas vezes);
  `anexar_letras` confere `.lrc`/`.txt` no índice do próprio walk,
  sem `exists` por faixa; comparação de tracklists Apple normaliza
  cada título uma vez (antes O(N*M) renormalizações) com teto
  `quick_ratio` antes do ratio cheio, mesmo veredito e mesma ordem
  gulosa; diário de erros da capa Apple com cache parseado validado
  por assinatura do arquivo (edição externa relê; anotar grava e já
  atualiza o cache); descoberta/contagem de sentinelas via
  `scandir` com profundidade rastreada, sem `resolve()` por pasta,
  mantendo as recusas de symlink (fora da raiz, sentinela symlink)
  e os contadores. Testes de complexidade por contagem de
  operações em `tests/test_perf_outros_modos.py`. Só stdlib,
  Python 3.10--3.15, a-Shell ok.

- **COMMENT com categorias e endereço fixo:**
  novo registro único em `ultra_core/comentario.py` (reexportado em
  `ultra_core.tags`): categorias 01 ORIGEM, 02 QUALIDADE, 03 FAIXA,
  04 LINKS DO SERVIÇO, 05 LINKS EXTERNOS, 06 CAPA, 07 LETRA e
  08 NOTAS, cada slot com endereço fixo (`fonte`, `qualidade`,
  `maximo_servico`, `hi_res`, `duracao`, `tipo`, `lancamento`,
  `trk_id`, `faixa_servico`, `album_servico`, `artista_servico`,
  `faixa_apple`, `album_apple`, `capa_embutida`, `capa`, `letra`,
  `notas`). `montar_comentario`/`mesclar_comentario`/
  `atualizar_comentario` são o caminho de todos os modos: valor novo
  troca o slot no lugar, sem valor novo mantém o antigo (vazio nunca
  apaga, inclusive capa/letra/Apple no re-download), duplicata do
  mesmo serviço sem novo fica com a primeira ocorrência e excedente
  de outro serviço no mesmo slot (biblioteca mista qobuz+tidal:
  `Faixa Tidal:` ao lado de `Faixa Qobuz:`) é preservado com o texto
  exato na categoria 08 -- inclusive o ocupante antigo deslocado por
  valor novo de outro serviço --, continuando a alimentar a tag de
  link derivada do serviço dele em `gravar_tags`/`urls_do_comentario`
  (teste exato da biblioteca mista; link de rótulo pelado `Faixa:` é
  do serviço do host da URL, na ordenação do legado e na derivação da
  tag), fragmento preenche depois no
  lugar certo e nota do usuário fecha na categoria 08 na ordem
  relativa dela. Cabeçalho de categoria só no painel (na tag, as
  linhas de sempre na ordem canônica); slot vazio colapsa, sem
  placeholder. Legado reconhecido pelo slot preservando o texto até a
  parte ser reescrita (`Cover:` 06.1, `Álbum na Apple Music:` 05.2,
  EN `Track/Album/Artist` 04, MP3 antigo `" | "`, fonte sem rótulo);
  `comparar_comentarios`/`comentarios_equivalentes` comparam por slot
  (só reordenar não é diff nos outros caminhos; no `tags` retroativo,
  decisão de Eduardo, reordenação pura conta como alteração e regrava
  -- suporte em `precisa_reordenar_comentario`/
  `precisa_canonicalizar_comentario`/
  `forcar_ordem_canonica_comentario`/`mesmo_conteudo_fora_de_ordem`,
  com teste exato de primeira regrava/segunda sem mudança). Painel/inspect/diff agrupados por
  categoria com coluna de valores fixa no maior rótulo canônico e link
  segmentado dentro do retângulo. Merge de letra (FLAC/MP3) e de links
  Apple trocam no slot; tags de link derivam do COMMENT final por slot
  (legado inclusive); `gravar_tags` ordena o COMMENT entregue; motor
  de letras passa a gravar M4A (`©lyr` + `©cmt` no mesmo contrato).
  Só stdlib, Python 3.10--3.15, sem dependência nova (a-Shell ok).
  Qobuz/tidal consomem o registro nas fatias deles.

## 0.9.4 - 2026-12-22

- **Raiz dos contornos dos irmãos corrigida:** `ajustar_caminho_total` não entra mais em laço
  infinito com componente multibyte com ponto (ex.:
  `夜に駆ける.完全生産限定盤` em base longa): cada passo do corte
  encolhe o componente em caracteres, extensão curta de verdade
  (`.flac`) continua preservada, sufixo longo depois do ponto é
  tratado como nome, e componente curto ainda pode ceder antes do
  erro claro. `backup_sem_segredos` adota o contrato dos programas:
  `config.ini.backup.ini` ao lado do config, sufixo ` (2)` sem
  sobrescrever (criação exclusiva), `proxy`/`webhook_url`/`ntfy`
  redigidos, separador `:` do INI, continuação multilinha com recuo
  maior que o da chave virando `<redacted>` legível e branco/
  comentário no meio sem encerrar a continuação. Mesma classe:
  `definir_no_texto` não apaga mais a opção recuada seguinte nem
  deixa continuação órfã após branco/comentário;
  `resolver_colisao` respeita os 255 bytes com o sufixo ` (2)`;
  `truncar_meio`/`truncar_nome_faixa` respeitam o limite pedido e
  `truncar_componente_bytes` com limite zero devolve vazio. É a
  correção que permite aos irmãos aposentar as reservas locais.

## 0.9.3 - 2026-12-22

- **Tradução automática opt-in das letras (desligada por padrão):** nova
  chave comum `lyrics_auto_translation = false` e
  `OpcoesLetra.lyrics_auto_translation=False`. Ligada pelo usuário (o
  assistente dos programas pergunta antes, com aviso explícito), quando
  nenhuma fonte traz tradução humana a melhor letra sincronizada --
  inclusive LrcRed -- ganha tradução do Google Tradutor web **não
  oficial** (`translate.googleapis.com/translate_a/single`,
  `client=dict-chrome-ex`, `sl=auto`), com as linhas da letra enviadas ao
  Google; original e tradução intercaladas no mesmo timestamp, sem trocar
  letra nem tempos. Novo `ultra_core/letras/traducao_automatica.py`
  (reimplementação limpa, sem dependência nova): lotes de ~3000 caracteres
  com sentinelas próprias e validação dura (contagem/ordem, branco e
  vazamento de marcador descartam tudo), linhas repetidas deduplicadas,
  vazias/pausa `♪ ♪ ♪`/vocalizações fora do envio, cabeçalho de seção sem
  colchetes e reembrulhado, tags word-sync fora do texto enviado, idioma
  detectado igual ao destino não traduz (música já em português não
  duplica), proporção alta de linhas inalteradas descarta, semáforo global
  de 2 e cache em memória limitado por hash da letra + idioma. Fail-open
  total: erro/429/timeout mantém só a original e nunca trava o download
  (tentativa única via `request_sync(max_attempts=1)`, respeitando
  cooldown/orçamento de rede). A automática só entra no ponto de entrega,
  depois da cascata humana (reserva continua buscando humana; humana
  sempre vence e o Google nem é chamado). `LyricsCandidate`/`LyricsResult`
  ganham `translation_kind` (`""`/`"humana"`/`"automatica"`; TTML marcado
  como automático também é nomeado assim), o COMMENT grava
  `Letra: LrcRed (sincronizada, bilíngue EN+PT, tradução automática)` no
  FLAC e no MP3, e `lyrics_source_rank` não dá à automática o impulso da
  humana (Musixmatch automática continua 4, Unison 5, Qobuz 2). O
  retroativo (`better_than` + novo `current_translation_kind`, lido do
  COMMENT pelos programas) compara rank e tipo: humana gravada nunca é
  substituída por automática nem por letra sem tradução, e
  automática/sem tradução pode virar humana mesmo no empate de rank da
  mesma fonte (LrcRed automática -> LrcRed humana); o desempate é
  conferido de novo na entrega com o tipo real (automática assumida que
  não entrou não sobrescreve) e, se a reserva for rejeitada, a cascata
  retoma candidatas descartadas e fontes puladas sem repetir consultas.
  Intercalar preserva
  `[offset:]` e pausa vazia da original, e tradução igual a verso
  original de outro horário não some.
- **Workflows mínimos e modelo `docs/ci-colavel/` sincronizado:** os
  workflows ativos colados na `main` em 2026-12-22 (só baixar o
  necessário, sem enfraquecer portão; macOS só semanal/manual) e o
  modelo em `docs/ci-colavel/` idêntico ao ativo, conferido por teste.
- **Pacotes PyPI prioridade 1+2 no núcleo:** `httpx[http2,socks]`
  declarado (HTTP/2 e proxy `socks5://` sem instalar nada a mais) e
  novo `ultra_core.utilidades` com `aiolimiter` (limitador do
  MusicBrainz, 1 req/s, no lugar do `sleep(1.0)`; os programas usam
  o mesmo nas APIs deles), `filelock` (trava entre processos do
  `.report.json`, com timeout virando `TimeoutError`, lock órfão sem
  bloquear e degradação com aviso) e `wcwidth` (largura em células
  de painéis/árvore/resumo, sem mudar o desenho aprovado) — todos
  Python puro, com reserva só-stdlib quando o pacote falta. É a
  fatia que a ponte `auxiliares/utilidades.py` do qobuz esperava.
  macOS fora do CI de PR/push (fila cancelava sem rodar): modelo em
  `docs/ci-colavel/` com macOS só semanal/manual e Windows em
  push/PR, colado no workflow ativo em 2026-12-22.
- **Docs vencidos corrigidos:** `SKILL.md` §1 com a 0.9.2 publicada
  no PyPI, cross-platform da `main` e registro do PR #36; README com
  a ressalva `main` × 0.9.2 do PyPI; `docs/CROSS-PLATFORM.md` e
  `docs/ORQUESTRADOR.md` com os quatro achados do PR #36;
  `docs/ci-colavel/` com o estado ativo desde 2026-12-21 e o
  cabeçalho do modelo corrigido (divergência só de comentário até
  colar no workflow ativo, com o teste exigindo o conteúdo que roda
  idêntico); `docs/wiki/Cross-platform.md` conferida contra a
  branch `wiki-publicacao-temp` e acrescida do parágrafo do PR #36
  (a branch temporária ainda não o tem; publicar a wiki segue
  manual).
- **Caça a bugs do orquestrador/plataforma:** dica de reparo editável
  com o interpretador do dispositivo (`py`/`python3`/venv; `pip`
  pelado só no a-Shell/Termux) quando o Python do irmão é
  desconhecido; no Windows, arquivo sem extensão não sombreia mais
  o `.exe` do `PATHEXT`; `find_spec` com guarda (`__spec__` None vira
  "não instalado"/HTTP/2 desligado, sem traceback); filho morto por
  sinal entrega `128 + sinal`, nunca código de saída negativo.
- **Cross-platform do núcleo (Windows/macOS/Linux/iOS/Termux):**
  novo `ultra_core.plataforma` -- comando em texto na regra do
  Windows (executável/flags sem perder `C:\\...`, `PATHEXT`
  `.exe`/`.bat`/`.cmd`, `.bat` via `cmd /c`), orçamento de caminho
  total de 260 no Windows e componente em 255 bytes, colisão
  case-insensitive/NFC-NFD com sufixo, pastas nativas de
  config/cache/dados por sistema com migração do legado sem perda
  (origem fica), Termux detectado com destino `~/storage/shared/
  Download`, UTF-8 + VT no console do Windows, permissão privada
  0600/ACL quando viável, notificação opt-in, SIGTERM/SIGINT
  repassados ao programa irmão (143/130, sem órfão) e exemplos de
  hooks por shell. `atomic_writer` (com `privada=`) em todos os
  escritores do núcleo (relatório/HTML, Tracklist, sentinela, backup
  do dedup, `.lrc`, diário de capas, configs, fila) + `atomic_copy`/
  `anexar_texto` para diário. OSC 8 completo: só esquema seguro
  (http/https/file/mailto), `link_arquivo`, terminador BEL opcional,
  `extrair_links`/`remover_osc8`. `udl`: config na pasta nativa
  (`%APPDATA%`, Application Support, XDG, Termux, Documents no iOS),
  `doctor --json` expandido (sistema/pastas/terminal/fila/programas;
  `--completo` capturado), `completion powershell`, `hooks exemplos`,
  `config backup` sem segredos, `fila rodar --tentativas N --espera S`
  com backoff e tentativas registradas, notificação de fim de fila
  opt-in (`config set notificar true`). Cache compartilhado com TTL
  em `ultra_core.cache` (chave de credencial recusada). CI
  Windows/macOS arm64 Python 3.10+3.13 colado em
  `.github/workflows/tests-crossplatform.yml` em 2026-12-21 (modelo
  em `docs/ci-colavel/`); verde só pelo resultado dos jobs. Primeira
  execução Windows (2026-12-21) revelou: sonda/`versao` do `udl` sem
  `cmd /c` para `.bat`/`.cmd` e sem UTF-8, URI SQLite readonly sem
  escape de caminho Windows, e testes com script falso shebang/
  `os.kill(SIGTERM)` (no Windows mata o próprio pytest) -- corrigidos,
  com workflow detalhado (`-ra --tb=short`, JUnit `always()`) para
  colar de novo. Rodada seguinte: `reason` de destino com caminho
  puro (sem escape de barra), separador do sistema nos nomes de
  pasta/playlist, lançador `.bat` relativo absolutizado para o
  `cmd.exe` (que rejeita `./`) e teste aceitando o `COMSPEC`
  absoluto. Docs em
  `docs/CROSS-PLATFORM.md` e página de wiki preparada em
  `docs/wiki/Cross-platform.md` (publicação manual, sem tocar na
  branch da wiki).

## 0.9.2 - 2026-12-21

- **Busca do `udl` pergunta a plataforma e repassa certo:** `udl search
  the weeknd` sem `--em` abre painel **Buscar onde?** (1 Qobuz, 2 Tidal,
  3 Ambos); `--em` continua direto e `comparar` segue nos dois. O termo
  vai posicional ao tidal; ao qobuz não vai (o `search` dele é
  interativo e rejeitava com "Argumentos não reconhecidos") -- só as
  flags que ele aceita. Reparo de programa quebrado mira o Python do
  venv do irmão (não o do shell) e a sonda `--version` não barra mais
  lançador relativo dependente da pasta atual, com cache por
  caminho/mtime/ambiente sem mascarar dessincronia.
- **Relatório com cache/coalescência, SQLite/scan/texto rápidos:**
  `update_track_status` concorrente na mesma pasta coalesce num lote
  só (cada chamada retorna após gravação com fsync; sequencial grava
  na hora), cache validado por assinatura do arquivo e serialização
  incremental byte-idêntica -- 500 faixas: 7,28 s para 1,44 s
  sequencial e 6,27 s para 44 ms concorrente. Catálogo ganha
  `upsert_albums` em lote, dedup não reinicializa o banco por faixa,
  scan sem stat por filho nem abertura dupla de FLAC, e medição/
  quebra de texto linear com saída visual idêntica.

- **Executores dedicados e reuso da capa Apple:** o trabalho síncrono
  do núcleo saiu do executor padrão do asyncio (o mesmo que os
  programas usam para baixar/gravar) para três executores limitados e
  nomeados -- `disco` (4 threads: relatório, pastas do scan, diário
  da capa), `sqlite` (2: dedup e catálogo) e `cpu` (2: assinatura
  Pillow) -- criados preguiçosamente e preservando o contexto de
  quem chama. Na capa Apple, pedidos idênticos em voo dividem uma
  busca só e o resultado fica em cache limitado por sessão/fábrica
  (positivo 6h, negativo definitivo 15min, erro de rede nunca
  cacheado; `trace` não reusa; links entregues na captura de cada
  chamador; `limpar_cache_capa()` para testes/troca de sessão). JSON
  e HEAD da arte ganharam cache/dedup limitados por sessão (negativo
  HTTP por 60s) e todas as consultas -- busca principal e lookup
  exato incluídos -- passam pelo mesmo caminho. JSON (teto de
  16 MiB) e imagem da prova de identidade (4 MiB) são lidos em
  streaming e abortados ao passar do teto, sem baixar o corpo
  inteiro; cliente injetado só com `get`/`head` segue pela interface
  histórica. A assinatura de imagem ganhou dedup em voo, cache
  positivo/negativo LRU limitado (negativo por 5min) e as imagens de
  referência/Apple são comparadas em paralelo. Medição offline no
  benchmark: 12 pedidos idênticos em paralelo caem de 12 GET+12 HEAD
  para 1+1.

- **Home inicial do `udl` com logo, no desenho dos programas:** sem
  argumentos ou com `--help`/`-h` (`udl`, `ultra-dl` e
  `python3 -m ultra_core`), o orquestrador deixa os painéis de grupos
  e abre a mesma tela inicial dos irmãos, desenhada pela primitiva
  compartilhada `render_home`: logo em bloco `ULTRA`/`CORE` em
  `accent_color` (mesmo traço 5x5 dos logos do qobuz/tidal), versão
  `ultra-core vX.Y.Z` em cinza logo abaixo, `Uso: udl [FLAGS] COMANDO
  [ARGUMENTOS]...`, **Início rápido** (`dl <url>` reconhecendo
  Qobuz/Tidal pela URL, `doctor`, `rotear`, `search`), **Comandos**,
  **Flags globais** e **Dicas** com o estado dos dois programas, o
  perfil ativo e o caminho `python3 -m ultra_core`. Só comandos e
  rótulos antes de `:` em accent; explicações, bordas e títulos na
  cor padrão. `NO_COLOR`/sem TTY sem ANSI nenhum e legível; terminal
  de 40/72/80 colunas dentro da largura (abaixo do bloco, o logo
  degrada para o texto `ULTRA-CORE`; sem Unicode, `#` no lugar de
  `█`). Na primitiva, a versão da home passa a sair em cinza e
  `render_home` aceita `texto_versao` (linha pronta) para logo com
  outro nome que o do uso, e `descricao_ajuda` para não anunciar
  ajuda por comando onde ela não existe. Nos comandos próprios do
  orquestrador, `-h`/`--help` abre a home em vez de executar a ação
  (pedir ajuda nunca apaga a fila: `udl fila limpar --help` mostra a
  home; argumento inesperado em `fila listar|rodar|limpar` é erro de
  uso, sem gravar nada); no repasse, a flag continua do programa
  irmão. Roteamento e demais flags/códigos intactos.

- **Painel LINKS clicável no a-Shell e COMMENT destrinchado:** a foto
  do inspect no iPad mostrou o clique abrindo link cortado -- a URL
  segmentada da ponte local dependia de cada trecho ser resolvido
  pelo destino completo, e a primitiva do núcleo transbordava o
  retângulo numa linha lógica só (borda deslocada no soft wrap).
  Agora `Apresentacao.painel_links` mantém a largura única do painel
  (não alarga), a borda fecha em toda linha e, com clique (cor/TTY,
  fora do espelho do Atalho), cada segmento visual da URL fecha/
  reabre o OSC 8 com terminador ST, a URI INTEIRA e o mesmo
  `id` derivado da URL (um link só, bordas intactas, sem vazar do
  retângulo):
  tocar qualquer trecho, inclusive a continuação no iPhone estreito,
  abre o endereço completo, e concatenar os trechos devolve a URL
  exata. Sem clique (`NO_COLOR`/sem TTY/`--no-color`/espelho) não há
  retângulo nem ANSI nenhum e a URL vai pura e íntegra numa linha só,
  fora da caixa, copiável; esquema não-web nunca vira clique. E o
  COMMENT técnico não sai mais agarrado numa massa em OUTRAS TAGS:
  novo parser
  `partes_comentario` (linhas `Rótulo: valor`, lista multi-valor,
  massa juntada com ` / ` e separador legado ` | ` do MP3 antigo, sem
  partir o ` / `/` | ` de dentro de um valor)
  + `Apresentacao.linhas_comentario` mostram cada parte
  (`Fonte:`/`Qualidade:`/`Máx. no Tidal:`/`Trk ID:`/links/`Letra:`)
  na própria linha, rótulo em `accent_color` e valor na cor padrão,
  no painel de pares, no `Painel.kv` do inspect e no diff de tags;
  link do COMMENT segue a mesma regra de segmentos. Matriz de
  testes em terminal de 40/72/80 colunas;
  confirmação do clique no aparelho fica para o uso real.

- **Desempenho assíncrono medido, sem mudar comportamento:** o pool
  troca a `asyncio.Queue` genérica por uma fila limitada interna
  (deque + futures de espera, mesmos pontos de suspensão e o mesmo
  contrato de erro fatal/cancelamento da 0.9.1 nos caminhos
  TaskGroup 3.11+ e manual 3.10); lote de tamanho conhecido
  (`list`/`tuple`/`range`) vazio volta sem criar task e consumidores
  além do número de itens não são criados. Medido com
  `benchmarks/bench_assincrono.py` (Python 3.12, medianas): 10 mil
  itens triviais com 8 workers de 38,8 ms para 22,0 ms, álbum de 12
  itens x200 chamadas de 27,4 ms para 20,9 ms, faixa única x200 de
  19,7 ms para 8,7 ms; com I/O simulado (sleep de 1 ms) o tempo é o
  do I/O e não muda. O `.report.json` oculto passa a ser gravado
  compacto (mesmos dados; com `indent` o `json` caía no encoder
  Python puro a cada faixa) e `update_track_status` roda
  leitura/mutação/gravação inteiros numa thread sob o lock da pasta
  (um hop em vez de dois, mutação fora do event loop; cancelamento
  durante o trabalho aguarda o fim e propaga, sem liberar o lock com
  gravação em andamento): registrar 500 faixas caiu de 8,75 s para
  4,46 s e o arquivo de 320 KiB para 197 KiB; relatório antigo
  indentado continua sendo lido, e o `report.html` não muda. O scan
  da biblioteca lê sentinela e metadados num hop de thread só e a
  resolução dos opcionais rapidfuzz/Pillow é cacheada (sem o extra,
  o import falho a cada chamada era o custo dominante do fuzzy).
  Classifiers de Python 3.14/3.15 declarados e matriz de testes do
  CI ampliada para 3.10--3.15.

- **Painel LINKS e OPÇÃO ALTERADA na apresentação unificada:**
  `Apresentacao.painel_links` (com `LinkPainel`/`hiperlink`) desenha
  o painel `LINKS` dos programas: rótulo legível em `accent_color`
  e, abaixo dele, cada URL como uma linha lógica única clicável via
  OSC 8, sem quebra nem espaço inserido na URL -- quem quebra é o
  terminal, só visualmente, conforme a largura (nova `LinhaLogica`:
  a caixa nunca parte essa linha). Com `NO_COLOR`/sem TTY/
  `--no-color` não sai ANSI nenhum e a URL vai pura e íntegra na
  mesma linha lógica; escape/controle vindo da plataforma é
  removido da URL e espaço cru vira `%20`, para o link não injetar
  ANSI nem quebrar ao copiar. `Apresentacao.painel_opcao_alterada`
  é o recibo do `config set` no mesmo desenho: pares
  `Opção`/`Antes`/`Agora` com rótulo em accent e valor vazio como
  `(vazio)` e valor exato (espaços internos preservados, para
  `Antes`/`Agora` com caminhos diferentes não parecerem iguais).

- **Compatibilidade dos shims e orquestrador sem traceback cru:**
  `Optional` volta a ser reexportado de `ultra_core.apple.capa`,
  `ultra_core.apple.links` e `ultra_core.auxiliares.report_viewer`
  (os shims do qobuz/tidal importam esse nome; a limpeza de imports
  o tinha removido e os dois programas quebravam ao importar, em
  modo editável ou não). Auditoria de todos os imports
  `ultra_core.*` dos dois programas contra o núcleo: era o único
  nome ausente. O orquestrador pré-verifica a importação do
  programa chamado e, em falha, avisa claro nomeando o erro e como
  atualizar os dois juntos, sem despejar traceback e sem bloquear
  o outro programa no lote misto; o doctor mostra o estado
  quebrado.

- **`python3 -m ultra_core` igual ao `udl`:** novo
  `ultra_core/__main__.py` delegando ao orquestrador, para o comando
  único funcionar mesmo sem o entry point no PATH (no a-Shell, antes
  de reinstalar o pacote editável, `udl` ainda não existe e
  `python3 -m ultra_core` falhava por falta de `__main__`). Mesmos
  comandos, flags e códigos de saída.

- **Orquestrador `udl`/`ultra-dl` (comando único, entry point
  opcional):** novo subpacote `ultra_core.orquestrador` que reconhece
  pela URL (hosts Qobuz/Tidal e subdomínios, sufixo `/u`), por prefixo
  `qobuz:<id>`/`tidal:<id>` e por ISRC/ID pelado só com escolha
  explícita (`--em`/`isrc_padrao`/`id_padrao`, nunca chute) qual
  programa irmão usar, chamando o qobuz-dl-ultra/tidal-dl-ultra
  instalado como subprocesso com repasse fiel de comandos e flags
  (lote misto agrupado, `@lista.txt`, `--simular`). Busca/comparação
  nos dois, modos compartilhados com `--em`/URL/`programa_padrao`,
  fila unificada em JSON, doctor dos dois, config/perfis próprios
  (`Documents/.ultra-dl` no a-Shell), completion e `update --check`.
  Exceção estreita à regra "núcleo não conhece Qobuz/Tidal": só este
  subpacote conhece hosts/nomes de comando, só para rotear; sem API,
  sem credencial, sem lógica de download, sem dependência nova e sem
  carregar no `import ultra_core`. Programa irmão ausente avisa
  nomeando o dispositivo detectado (iOS/a-Shell, Android/Termux,
  Windows, macOS ou Linux) com o comando literal de instalação por
  pip daquele aparelho, no download, na busca, no roteamento, no
  doctor, na home e na fila, sem bloquear o outro programa.

- **`accent_color` nomeado e inválido sem bloquear:** nome básico de cor
  em inglês ou pt-BR (`red`/`vermelho`, `blue`/`azul`, `azul-marinho`,
  `salmão`...; tabela única `ultra_core.ui.cor.CORES_NOMEADAS`, sem
  distinção de caixa/acento/hífen) é aceito em todo lugar onde o
  `R;G;B` era -- leitura/validação da configuração (normaliza para o
  `R;G;B` canônico; `R;G;B` bem formado volta idêntico), `Accent`,
  preview e a cor personalizada do seletor do assistente. Valor
  inválido de `accent_color` não levanta mais `ErroConfig` (um
  `accent_color = red` barrou o login de um programa): cor é cosmética,
  então degrada para o padrão `95;168;211` com aviso no log. As demais
  chaves seguem com erro claro em valor inválido (compatível com a
  faixa `>=0.9.1,<0.10` dos programas).

- **Portões de qualidade bloqueantes:** mypy e Vulture deixam de ser
  `continue-on-error` no `qualidade.yml` (a baseline do mypy --
  `engine`/`provedores_extra`/`http_resiliente` sem tipagem estrita --
  continua declarada no `pyproject.toml`; erro novo derruba o job; o
  `import-not-found` do Pillow opcional, que o não-bloqueio escondia,
  foi resolvido com `ignore_missing_imports` para os extras
  `covers`/`speed`). Cobertura medida em toda a suíte
  (`pytest-cov` no extra `dev`, `--cov` no `addopts`) com piso de 74%
  logo abaixo dos 75,63% medidos em 2026-12-20. Ruff sobe de `E9,F`
  para `E,W,F,I,B,SIM,C4,RET,PIE,RUF,UP` com o baseline corrigido
  (só ficam fora RUF001-003, unicode pt-BR intencional, SIM905 das
  stopwords e E501 das strings-conteúdo HTML/TTML). Novo teste de
  sincronia de versão (`__version__` x README x CHANGELOG x
  `SKILL.md`). Release: o `pypi.yml` falha antes do build se a tag
  não for `v<__version__>`; o `changelog.yml` fixa o workflow
  reutilizável do qobuz-dl-ultra por SHA em vez de `@master`. Sem
  auto-merge do Dependabot neste repo (não há
  `dependabot-auto-merge.yml`): PR de dependência segue os mesmos
  portões e merge manual. Sem mudança de comportamento do núcleo
  (só modernização de anotações e simplificações equivalentes).
- **Documentação alinhada ao estado real:** removido do README o badge
  do Codecov -- nenhum workflow gera ou envia cobertura (sem
  `pytest-cov`/Codecov no `pyproject.toml` nem em
  `.github/workflows/`), então o badge não tinha cobertura real para
  mostrar. `SKILL.md` passa a registrar a 0.9.1 como mergeada (PR #20)
  e publicada no PyPI em 2026-12-20, lista o `changelog.yml` e o
  relatório JUnit XML do `tests.yml`, e a seção 0.8.1 abaixo foi
  acrescentada retroativamente (a versão saiu sem seção no CHANGELOG).
  Sem mudança de código nem de comportamento.

## 0.9.1 - 2026-12-20

- **Pool: contrato de erro fatal/cancelamento (`ultra_core.pool`,
  0.9.1):** corrige os defeitos do pool da 0.9.0 reproduzidos nos dois
  caminhos de orquestração (`asyncio.TaskGroup` no Python 3.11+,
  a-Shell inclusive, e manual no 3.10): lote travado após cancelamento
  interno com a fila cheia, item novo puxado/começado após fatal ou
  cancelamento (inclusive travando na sentinela), limpeza assíncrona
  interrompida por segundo cancelamento, cancelamento externo perdido
  na limpeza, autocancelamento do worker virando `KeyError`,
  autocancelamento no fim da fila (worker que retorna e pega a
  sentinela sem suspender, ou iterador que se autocancela ao se
  esgotar com as sentinelas cabendo na fila) deixando o lote rodando
  até os outros workers terminarem sozinhos, e
  Ctrl+C/`KeyboardInterrupt` chegando como `CancelledError` genérico,
  derrubando a task principal ou deixando gravação continuar.
  Assinatura nova, compatível:
  `run_pool(items, worker, *, workers=8, queue_size=None, is_fatal=None)`.
  `Exception` comum de item continua voltando na posição dele, na
  ordem original, sem cancelar o lote; `is_fatal(excecao)` opcional
  marca quais `Exception` de item são fatais para o lote (se o
  predicado levantar, a exceção dele é a fatal).
  `KeyboardInterrupt`/`SystemExit`/outro `BaseException`, erro do
  iterável e `CancelledError` espontâneo/autocancelamento são sempre
  fatais. O primeiro erro fatal manda: para de puxar do iterável, item
  na fila não começa, produtor/consumidores em voo são cancelados uma
  única vez, a limpeza assíncrona completa e o erro propaga como ele
  mesmo (sem `ExceptionGroup`, sem `KeyError`, sem resultado parcial,
  sem task órfã). Cancelamento externo propaga como `CancelledError`
  após a limpeza, mesmo chegando durante a limpeza de um erro fatal;
  cancelamentos repetidos não são repassados aos workers. Ao encerrar
  antes do fim, o iterador é fechado uma vez sem puxar item novo.
  Backpressure, ordem e limite de concorrência inalterados. Os
  programas consumidores podem remover as proteções locais de
  fail-fast/supervisão e passar o predicado de fatalidade deles em
  `is_fatal`.

## 0.9.0 - 2026-12-20

- **Pool com backpressure (`ultra_core.pool`, 0.9.0):**
  `run_pool(items, worker, *, workers=8, queue_size=None)` com
  consumidores fixos sobre `asyncio.Queue(maxsize=...)`
  (`queue_size=None` -> `workers * 2`): o produtor bloqueia com a fila
  cheia, sem criar task/coroutine por item (entram itens + função
  `worker(indice, item)`). Resultado na ordem original; exceção de item
  volta na posição dele sem cancelar o lote (`CancelledError` nunca
  vira resultado); cancelamento externo e erro do iterável propagam
  cancelando e aguardando produtor/consumidores, sem task órfã.
  `workers`/`queue_size` inválidos levantam `ValueError`. Só biblioteca
  padrão: Python 3.11+ (a-Shell, 3.13, inclusive) orquestra com
  `asyncio.TaskGroup` e o Python 3.10 usa o caminho manual equivalente,
  com o mesmo contrato (erro do iterável desembrulhado do
  `ExceptionGroup`, `CancelledError` espontâneo propagando). Auditoria do
  núcleo: nenhum `gather`/tarefa-por-item sobre faixas existia para
  trocar (capa Apple é cascata com saída antecipada, scan escreve no
  banco em ordem, MusicBrainz é 1 req/s por desenho) -- adoção é nos
  programas consumidores.

## 0.8.4 - 2026-12-19

- **Destinos de download (`ultra_core.auxiliares.destinos`):**
  `ensure_writable_directory` cria e testa gravação/remover no destino;
  `prepare_download_directory` tenta o caminho preferido e, se falhar, o
  fallback resolvido pelo consumidor. O core retorna o caminho efetivo,
  a causa e o indicador de fallback, sem decidir defaults, plataforma ou iCloud.

## 0.8.3 - 2026-12-19

- **Letras bilíngues:** omite a linha traduzida quando o texto completo já
  aparece na letra original, mesmo com pequena diferença no timestamp. Linhas
  apenas parcialmente iguais continuam visíveis.
- **ReplayGain no a-Shell:** captura stdout e stderr do FFmpeg, pois algumas
  builds escrevem o resumo `ebur128` em stdout; antes, a análise descartava
  essa saída e retornava `None` mesmo quando havia medidas válidas.
- **Diagnóstico ReplayGain:** expõe o motivo da falha por callback opcional
  (timeout, código de saída ou medidas ausentes), mantendo o retorno `None`
  para consumidores que não pedem detalhes.
- **Recuperação ReplayGain opt-in:** permite uma segunda tentativa após erro
  de decodificação com `discardcorrupt`/`ignore_err`; resultados recuperados
  são marcados como tolerantes e podem ser aproximados. Timeout não é repetido.

## 0.8.2 - 2026-12-17

- **Análise local de ReplayGain (`ultra_core.replaygain`).** A API
  `analisar_replaygain(caminho, *, ffmpeg=None, timeout=300,
  referencia_lufs=-18.0)` mede loudness EBU R128 sem alterar o arquivo e
  retorna ganho de faixa relativo a -18 LUFS e pico em escala linear para
  `REPLAYGAIN_TRACK_GAIN`/`REPLAYGAIN_TRACK_PEAK`. FFmpeg é opcional,
  injetável e não vira dependência Python; arquivo ausente, silêncio,
  timeout, falha de decodificação ou medidas inválidas retornam `None`.
  `calcular_replaygain(loudness_lufs, pico_dbfs, *,
  referencia_lufs=-18.0)` expõe o cálculo puro para outros analisadores.
  Inclui testes offline; a integração em cada downloader permanece no
  programa consumidor.

## 0.8.1 - 2026-12-16

- **Changelog automático da release:** novo
  `.github/workflows/changelog.yml`, que em tag chama o workflow
  reutilizável do qobuz-dl-ultra para gerar as notas da release.
  Anotações de tipo nas tuplas de provedores do engine de letras
  (`PROVIDERS`/`TRANSLATING_PROVIDERS`/`TRANSLATION_SEEKERS`). Sem
  mudança de comportamento. (Seção acrescentada retroativamente: a
  0.8.1 foi publicada sem seção neste CHANGELOG.)

## 0.8.0 - 2026-12-15

- **Qualidade real do conteúdo (`ultra_core.qualidade`).** Base única
  para os dois programas pararem de mostrar o teto do nível
  configurado (o "192 kHz" fixo do tier) como se fosse do conteúdo:
  bits/taxa/bitrate só aparecem quando reais e conhecidos; sem fonte
  confiável, `qualidade desconhecida` e a pasta não ganha qualidade
  falsa. API nova:
  - `QualidadeReal(formato=None, bits=None, taxa_hz=None,
    bitrate_kbps=None, atmos=False)` (dataclass congelada, forma
    canônica: Atmos apaga o contêiner, formato com perda apaga
    bits/taxa, bits/taxa apagam o bitrate redundante, número inválido
    vira `None`), com `conhecida`, `rotulo_curto`
    (`24bit/96kHz`, `16bit/44,1kHz`, `AAC 320 kbps`, `Dolby Atmos`;
    parcial não inventa o outro lado: `24bit`, `96kHz`),
    `rotulo_longo` p/ tags/COMMENT (`FLAC 24-bit / 96 kHz`) e
    `rotulo_pasta` sem colchetes e com ponto decimal (`FLAC 24/96`,
    `FLAC 16/44.1`, `AAC 320`, `ATMOS`; desconhecida `""`).
    Ordenação maior->menor definida: sem perda por bits depois taxa
    (`24/44,1` antes de `16/192`), depois Atmos, depois com perda
    por bitrate, desconhecida por último.
  - `agregar_qualidades(qualidades)` -> `AgregadoQualidade` p/
    álbum/playlist misto: `distintas` ordenadas (desconhecidas fora),
    `grupos` `(QualidadeReal, contagem)` com o grupo desconhecido por
    último, `uniforme` só com uma distinta conhecida e nenhuma
    desconhecida (`tem_desconhecida`/`desconhecidas` expõem o resto),
    `tag_pasta` com colchetes (`[FLAC 24/96]` uniforme,
    `[FLAC 24/96 · 16/44.1]`/`[FLAC 24/96 · AAC 320]`/
    `[FLAC 24/96 · ATMOS]` misto até 3 distintas omitindo o formato
    repetido, `[FLAC misto]` acima de 3 do mesmo formato e `[misto]`
    de formatos mistos) e `quality_tag` sem colchetes p/ o
    placeholder do template de pasta, `linhas_resumo()`/
    `texto_resumo()` agrupados com codec e plural
    (`FLAC 24bit/96kHz · 10 faixas`), e `formato`/`bits`
    (`bit_depth`)/`taxa_hz` (`sampling_rate_khz`)/`bitrate_kbps`/
    `atmos` uniformes só quando uniforme -- misto devolve `None` em
    vez de prometer a qualidade de uma faixa pelas outras.
  - `sondar_qualidade(caminho)` -> `QualidadeReal | None`: probe do
    arquivo real com mutagen (sem ffprobe, funciona no a-Shell).
    FLAC devolve bits/taxa do STREAMINFO, MP3 o bitrate, MP4/M4A o
    codec real da trilha (`mp4a` -> AAC com bitrate, sem transformar
    `sample_size`/`sample_rate` do contêiner em bits/taxa; `alac` ->
    ALAC com bits/taxa; `ec-3` -> `EAC3`). Limitação documentada: o
    mutagen não expõe sinal confiável de Atmos (`ec-3` pode ser
    Dolby Digital Plus comum ou Atmos/JOC), então o probe nunca
    afirma Atmos nem inventa AAC pela extensão -- quem sabe pela API
    constrói `QualidadeReal(atmos=True)`. Arquivo ausente/ilegível/
    sem trilha conhecida devolve `None`, sem exceção vazando.
  `sufixo_qualidade` de `ultra_core.biblioteca.nomes` passa a delegar
  para `QualidadeReal.rotulo_pasta` (comportamento histórico intacto,
  inclusive `ec-3` -> `ATMOS` nessa função) e ganha os parâmetros
  opcionais `taxa_hz=`/`bitrate_kbps=` (`FLAC 24/96`, `AAC 320`).
  Nenhuma dependência nova; adoção pelos programas é a fatia seguinte
  de cada um.

## 0.7.0 - 2026-12-15

- **Resumo de download estruturado no desenho único.** O resumo final
  (`RESUMO DO ÁLBUM` etc.) sai da caixa antiga de 48 colunas com
  `notes` em texto livre pintado inteiro de cinza e entra no desenho
  da `Apresentacao`: largura `min(72, terminal - 1)`, pares
  `rótulo: valor` alinhados com o rótulo em `accent_color` e o valor
  na cor padrão (só status semântico colore o valor: `Baixadas`
  verde, puladas amarelo, falhas vermelho), respiro entre seções,
  itens resumidos (primeiros 5 + `• … e mais N faixas`; falhas e
  puladas sempre todas, com marcador de atenção/erro e motivo),
  prefixo curto `[01/15]` com a continuação alinhada sob o título,
  qualidade e diagnóstico em frase única com o rótulo em accent
  (empilhados no estreito, na mesma linha no largo) e decimais com
  vírgula (`9,8 MB/s`, `42,0 s` -- vale também para
  `stats_text`/`format_bytes`/`format_elapsed`/`format_speed`).
  API nova: `Apresentacao.resumo_download(titulo, *, subtitulo,
  pares, itens, rotulo_itens, unidade_itens, max_itens, qualidade,
  rotulo_qualidade, diagnostico, rotulo_diagnostico, notas)` com
  `ItemResumo(titulo, status, indice, detalhe)` (exportado em
  `ultra_core.ui`; tupla/dict/texto também servem como item), e
  `TerminalUI.summary_downloads`/`summary` ganham as mesmas seções
  por palavra-chave (`itens=`, `qualidade=`, `diagnostico=`,
  `pares=` extras) mantendo a assinatura posicional histórica.
  `notes` em texto livre continua aceito por compatibilidade, agora
  na cor padrão com rótulo curto em accent -- prefira as seções
  estruturadas. Mudança visual: quem chamava `summary`/`summary_
  downloads` sem `cols` passa da caixa de 48 para o painel de até 72;
  `cols` continua encolhendo o teto.
- **Letra sincronizada preserva o `UNSYNCEDLYRICS` no MP3.** Gravar a
  letra apaga só os frames USLT que são o alvo (a letra antiga de
  outra fonte); o frame de descrição `UNSYNCEDLYRICS` (letra plana de
  outro programa) é preservado, mesma semântica que
  `ultra_core.tags` já tinha.
- **Bônus de apresentação.** `Painel.detail` não sai mais cinza
  inteiro: rótulo curto antes de `:` em accent, resto na cor padrão,
  e em `Comando: ...` o comando também leva accent. Os painéis de
  home/ajuda/doctor usam `terminal - 1` (a caixa não encosta mais na
  última coluna). O resumo explicado empilha o par em tela estreita
  quando a coluna do valor espremeria a explicação numa tirinha
  (rótulo na linha, valor/explicação recuados abaixo); rótulo longo
  com valor curto sai numa linha só, sem empurrar o grupo.

## 0.6.0 - 2026-12-14

- **Apresentação unificada de todos os modos (`ultra_core.ui.apresentacao`).**
  Novo desenho único para os dois programas usarem em todos os modos
  (retroativos, manutenção, sync, config), no lugar dos dois desenhos
  que conviviam (caixa-título vazia de 48 colunas + pares soltos num
  programa, painéis de 72 no outro): teto único de 72 colunas
  (`LARGURA_APRESENTACAO`; em terminal estreito, largura - 1), painel
  com título na borda e corpo dentro da caixa (sem corpo, sem caixa),
  pares `rótulo: valor` alinhados com o rótulo em `accent_color` e
  valor/explicação na cor padrão, legenda de cores (verde/amarelo/
  cinza/vermelho, palavra colorida e explicação na cor padrão), bloco
  por item com status (`[+]` verde alterado, `[-]` cinza inalterado,
  `[!]` amarelo/vermelho), detalhes com rótulo em accent e diff por
  campo (`~ CAMPO:` / `- velho` amarelo / `+ novo` verde), resumo
  explicado com conclusão `[+]` e comando sugerido em accent, e
  respiros padronizados (nenhum bloco nasce com linha em branco;
  `juntar_blocos` põe exatamente uma entre blocos). API:
  `Apresentacao` (ou `ui.apresentacao()`), `Par`/`LinhaResumo`,
  `BlocoItem`, `DiffCampo`, `juntar_blocos`, `colorir_rotulo`/
  `parece_rotulo` -- exportados em `ultra_core.ui`, só stdlib, sem
  ANSI com cor desligada (`NO_COLOR`/sem TTY). A heurística do `:`
  vira única do núcleo e não colore mais fragmento de explicação
  (`a 4; padrão:`, `socks5 exige:`): home/ajuda/doctor passam a usá-la.
  Os programas adotam trocando os desenhos próprios por estas
  primitivas; download (árvore/caixas do álbum) e home/ajuda/doctor
  não mudam de desenho nesta fatia.

- **Pisos de dependência, extras declarados e Dependabot.** Pisos
  conservadores para as dependências do núcleo (`httpx>=0.24`,
  `mutagen>=1.45`, `tqdm>=4.62`), todos abaixo das versões observadas
  no a-Shell/iPad, para não forçar upgrade no aparelho. Os opcionais
  compilados que o código já usa com degradação elegante ganham extras
  declarados, nos mesmos nomes dos programas: `covers` (Pillow, prova
  de identidade da capa Apple; sem ele a imagem fica "não verificada")
  e `speed` (rapidfuzz, fuzzy do scan; sem ele cai para `difflib`),
  mais o `all` juntando os dois -- sem piso de versão de propósito,
  para usar o que o a-Shell já tiver instalado. Novo
  `.github/dependabot.yml` (pip + github-actions, semanal, agrupado),
  espelhando o dos programas.

## 0.5.0 - 2026-12-13

- **Capa Apple HQ + links, arquivos auxiliares e MusicBrainz (0.5.0).**
  Novos subpacotes extraídos do qobuz-dl-ultra, com o específico de cada
  serviço parametrizado (vocabulário), para os dois programas gerarem o
  mesmo: `ultra_core.apple` (busca da capa em alta resolução na
  Apple/iTunes com prova de identidade por UPC/ISRC -- título/versão,
  artistas, duração, posição, nº de faixas e a própria imagem quando há
  Pillow; diário de erros `apple_cover_erros.json`; links Apple Music
  p/ o COMMENT e as tags `APPLE_MUSIC_*_URL`/`COVER_SOURCE`),
  `ultra_core.auxiliares` (`<Álbum> - Tracklist.txt`, `.report.json` +
  `report.html`, `collection_index.jsonl`, escrita atômica; eventos
  injetáveis p/ não duplicar os de quem já emite do downloader) e
  `ultra_core.musicbrainz` (IDs opt-in com correspondência estrita,
  1 req/s; User-Agent/fábrica HTTP de quem chama). Chaves comuns novas
  na tabela: `og_cover=true` (capa Apple), `no_credits=false`
  (Tracklist.txt) e `musicbrainz=false` -- mesmos nomes/defaults
  históricos do qobuz. Pillow continua opcional (sem ele a imagem fica
  "não verificada"); nenhuma dependência nova.

## 0.4.1 - 2026-12-13

- **Home/ajuda: só os comandos e os rótulos coloridos (0.4.1).** Nos
  painéis da tela inicial e da ajuda de comando, bordas, títulos e
  explicações ficam na cor padrão do terminal; o `accent_color` fica só
  nos comandos (nome/aliases, linhas de uso/exemplo, flags, início
  rápido, dicas), no logo (a marca) e em todo rótulo curto antes de
  `:` (com os dois-pontos: `Uso:`, `Escolha:`...), com o texto depois
  na cor padrão -- frase longa antes do `:` é explicação, não rótulo.
  `TerminalUI.caixa(..., neutro=True)` é o mecanismo. No doctor, os
  rótulos com `:` (`Opcional:`, `rode:`) também levam accent, sem mudar
  o resto; a UI de download (árvore/caixas do álbum/resumo) não muda.

## 0.4.0 - 2026-12-13

- Novo subpacote `ultra_core.ui` (Fase 4 do plano do núcleo: o terminal
  dos dois programas vira um desenho só, extraído do qobuz-dl-ultra).
  Quem chama injeta o específico do serviço (nome do programa, comandos,
  qualidade, métricas, estilo/teto de caixa vindos da própria env); o
  núcleo não conhece Qobuz nem Tidal e não lê env de programa nenhum.
- `cor`: `accent_color` no formato `R;G;B`, os 8 presets do assistente +
  RGB personalizado, derivados (escuro ×0,55, tons p/ tipos/qualidade),
  preview em fundo escuro/claro e seletor reutilizável com
  entrada/saída injetáveis (`escolher_accent`) -- o tidal ganha o seletor
  que só o qobuz tinha. Sem colorama: ANSI escrito à mão.
- `terminal`: `TerminalUI` com mensagens `[+]/[!]/[*]/[-]` (aviso/erro
  ignoram `--quiet`), o desenhista único de caixas/painéis
  (`box`/`emit_box`/`header`/`Painel`/`summary`/`summary_downloads`,
  título na borda, bordas no accent, estilos
  round/square/double/heavy/ascii por parâmetro, fallback ASCII,
  medição por células Unicode ANSI-aware) e a árvore de downloads:
  sequencial com ramos `├─` ao vivo e um único `└─`, paralelo com bloco
  atômico (Arquivo/Origem/Letras + ramos anotáveis) numa escrita só,
  estado por tarefa via `contextvars`, índice `01/15`/`02.05`/`05`,
  já-existe sem fechar árvore, erro de letra visível no `--quiet`,
  tela estreita sem rótulos. A fachada de módulo
  (`from ultra_core.ui import terminal as ui` + `ui.configure(...)`)
  mantém as chamadas históricas do `ui.py` do qobuz.
- `paineis`: renderizadores puros de tela inicial/ajuda/doctor
  (`render_home`/`render_ajuda_comando`/`render_doctor`, painéis até 110
  colunas, tabela ou cartões conforme a largura, `ok`/`aviso`/`FALHA` +
  próximos passos) com logo/versão/comandos/flags/dicas parametrizados.
- `seletor`: base testável do seletor interativo e do prompt de busca
  (ordenação, layout tabela/cartão/compacto, linha compacta de 1 linha,
  painel de detalhes, degrau/tons de qualidade, tema como dict p/
  prompt_toolkit, histórico ↑↓, caixa de busca como texto). A tela em si
  (key bindings/navegação com prompt_toolkit) continua nos programas
  nesta fatia: o núcleo não ganha a dependência.
- Novo módulo `ultra_core.configuracao`: base unificada de `config.ini`
  -- tabela única das chaves comuns (nome, polaridade positiva e default
  um só), leitura tipada com migração das chaves antigas dos dois
  programas (`default_quality`→`quality`, `no_fallback`→
  `allow_quality_fallback` invertendo, `fetch_lyrics`+`embed_lyrics`→
  `lyrics`, `no_lrc_files`→`save_lrc`, `cover_size`→
  `embedded_art_size`/`saved_art_size`, `default_folder`→`directory`),
  `obter`/`definir`/`completar` genéricos com seção parametrizada,
  edição preservando comentários, gravação atômica 0600, credenciais
  fora do `set` e valor inválido como erro claro (não fallback
  silencioso). Formato atual intacto: nenhum `config.ini` precisa mudar.
- Nenhuma dependência nova (só stdlib + o `tqdm` já usado, com fallback
  para `print`): instala no a-Shell sem compilar nada.
- Ainda não publicado no PyPI e ainda sem consumidores na UI/config: a
  adoção pelos programas é a fatia seguinte do plano.

## 0.3.0 - 2026-12-13

- Novo subpacote `ultra_core.biblioteca` (Fase 3 do plano do núcleo: a
  organização em disco e os arquivos de estado dos dois programas viram
  um desenho só). Quem chama descreve o próprio vocabulário
  (`VocabularioBiblioteca`: `source`, chaves de ID de tag, nome do
  arquivo de dedup); os nomes históricos que os programas já usam
  (`LibraryDB`, `build_payload`, `run_scan`, `is_downloaded`...) foram
  mantidos para a adoção ser trocar o import.
- `catalogo`: `library.db` com schema único v6 -- base no schema v5 do
  qobuz (`albums` com 21 colunas, `sync_runs`, `followed_artists`/
  `artist_releases`, WAL e índices). Banco tidal v1 e qobuz v5 abrem e
  migram de forma aditiva, sem perda, e o programa antigo continua
  abrindo o banco migrado (ida e volta testada). O tidal ganha a API de
  artistas seguidos/revisão que só o qobuz tinha.
- `dedup`: banco de dedup com schema único (união dos dois esquemas, PK
  `(id, media_type, quality)`), migração sem perda dos bancos
  `qobuz_dl.db`/`tidal_dl.db` atuais (com backup `.bak`), nome do
  arquivo parametrizável por programa, só `sqlite3` da biblioteca
  padrão (sem aiosqlite) e `get_stats` com a união das chaves dos dois
  comandos `stats`.
- `sentinela`: `.streamrip.json` com payload único -- `tracks[]` com
  `success` real e `path`, `quality` com os campos unificados e
  opcionais `format`/`bit_depth`/`sampling_rate`/`tier`. A leitura
  continua aceitando os payloads antigos dos dois programas (e os sem
  `source`, do libsync), normalizando sem perder chaves desconhecidas.
- `nomes`: templates padrão únicos (pasta/faixa/playlist do qobuz),
  placeholders ricos validados, sanitização fullwidth do qobuz +
  reservados do Windows e caracteres de controle do tidal, truncamento
  no meio do qobuz (pasta 120, faixa 180), marcador de explícito único,
  faixa pelo título base (sem versão), playlist singular `Playlist/`
  sem índice, classificação de release type única (heurística do qobuz
  parametrizada com o `type` da API) e sufixo de qualidade único (sem
  `[ATMOS ]` com espaço).
- `scan`: varredura completa que casa pastas do disco com o catálogo
  (match por ID de tag, UPC, nome exato e fuzzy só para revisão;
  multi-disco como um álbum; adoção de desconhecidos; reconciliação de
  sentinelas), parametrizada pelo vocabulário -- a mesma árvore produz
  o mesmo catálogo nos dois programas. Inclui a leitura de ID em M4A
  que só o tidal tinha.
- Ainda não publicado no PyPI e ainda sem consumidores na biblioteca: a
  adoção pelos programas é a fatia seguinte do plano.

## 0.2.0 - 2026-12-13

- Novo subpacote `ultra_core.tags`: gravação e leitura genéricas de
  tags/metadados em FLAC, MP3 e M4A a partir de um dicionário estilo
  Vorbis (`gravar_tags`/`ler_tags`/`ler_capa`), com capa embutida nos três
  formatos, USLT com idioma, campos multivalorados com quebra protegida
  de nomes com vírgula, tags de link derivadas do COMMENT e dimensões de
  imagem lidas do cabeçalho (JPEG/PNG/GIF/WebP, sem Pillow). O desenho é
  neutro: opções entram como `OpcoesTags` e o que é específico de cada
  serviço (nome da fonte, chaves de ID, links) como `VocabularioServico`;
  o núcleo continua sem conhecer Qobuz nem Tidal.
- Preservação por padrão: `gravar_tags` não apaga tags existentes que não
  estejam no dicionário de entrada -- inclusive chaves desconhecidas e de
  outro vocabulário (ex.: ID/link de outro serviço) -- nem a capa
  existente. A limpeza total antiga só acontece com
  `OpcoesTags(preservar_desconhecidas=False)`; remoções pontuais vão em
  `remover_chaves` ou com valor vazio no dicionário.
- `py.typed` incluído no pacote.
- Ainda não publicado no PyPI e ainda sem consumidores nas tags: a
  migração dos programas (montagem dos dicionários a partir das APIs) é a
  fatia seguinte do plano do núcleo compartilhado.

## 0.1.1 - 2026-12-13

- Correção de empacotamento: removido o classifier de licença antigo,
  incompatível com a expressão `license = "GPL-3.0-or-later"` (PEP 639);
  o setuptools atual recusava instalar o pacote, o que derrubou o CI e a
  primeira tentativa de publicar a 0.1.0 no PyPI.

## 0.1.0 - 2026-12-13

- Primeira versão: pilha de letras sincronizadas extraída do
  qobuz-dl-ultra (cascata de 11 fontes, traduções TTML e do Musixmatch,
  gravação em tags e `.lrc`, HTTP resiliente), com user-agent, terminal,
  sessão HTTP e opções (`OpcoesLetra`) injetáveis.
- Ainda não publicado no PyPI e ainda sem consumidores: qobuz-dl-ultra e
  tidal-dl-ultra passam a depender dele nos passos seguintes do plano do
  núcleo compartilhado.
