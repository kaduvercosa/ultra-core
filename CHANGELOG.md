# Changelog

## Não lançado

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
