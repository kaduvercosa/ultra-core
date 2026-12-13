# Changelog

## Não lançado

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
