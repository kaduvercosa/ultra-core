# Changelog

## Não lançado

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
