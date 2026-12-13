# SKILL.md — memória do projeto ultra-core

> Memória oficial do projeto (mesma convenção do qobuz-dl-ultra e do
> tidal-dl-ultra): ao alterar, atualize as seções afetadas e acrescente uma
> linha ao registro no fim. Não invente fatos.

## 1. O que é

Pacote `ultra-core` (versão `0.1.1`), núcleo compartilhado do
qobuz-dl-ultra e do tidal-dl-ultra. Nasceu na Fase 1 do plano do núcleo
compartilhado (2026-12-13), com a pilha de letras extraída do
qobuz-dl-ultra. Os programas ainda **não** dependem dele: isso é o passo
seguinte (publicar 0.1.1 no PyPI (a 0.1.0 não chegou ao PyPI), qobuz depender com shims, tidal trocar o
`lyrics.py` próprio pela cascata).

## 2. Regras que não se quebram

- Só dependências Python puras que os dois programas já usam: `httpx`,
  `mutagen`, `tqdm`. Nada que quebre o a-Shell.
- O núcleo não conhece Qobuz nem Tidal, não lê `config.ini` nem
  credenciais. Opções entram como `OpcoesLetra` (duck-typed); user-agent,
  terminal e sessão HTTP são injetáveis, com padrões neutros.
- Só letra sincronizada é gravada; letra plana é sempre descartada.
- Código, comentários, mensagens, testes e commits em pt-BR.
- Testes nunca tocam a rede real.
- Variáveis de ambiente: `ULTRA_CORE_MXM_TRADUCAO`/`ULTRA_CORE_MXM_ISRC`,
  com os nomes antigos `QOBUZ_DL_MXM_*` aceitos por compatibilidade.

## 3. Estrutura

- `ultra_core/letras/engine.py`: `LyricsEngine` (cascata, tradução,
  gravação), `LyricsQuery`, `LyricsCandidate`.
- `ultra_core/letras/provedores_extra.py`: LrcRed, BetterLyrics, Unison,
  LyricsPlus, SimpMusic, KuGou, Megalobiz.
- `ultra_core/letras/binilyrics.py`: parser TTML com traduções por linha.
- `ultra_core/letras/mxm_traducao.py`: checagens da tradução do Musixmatch.
- `ultra_core/letras/provedores.py`: nomes/rótulos das fontes e
  `OpcoesLetra`.
- `ultra_core/letras/comentario.py`, `idiomas.py`, `terminal.py`
  (terminal neutro padrão).
- `ultra_core/http_resiliente.py`: retries/cooldown/orçamento.
- `ultra_core/http_cliente.py`: fábrica mínima de cliente síncrono.

## 4. Qualidade

pytest, Ruff `E9,F`, mypy com baseline (`engine`, `provedores_extra`,
`http_resiliente` fora até serem tipados) e Vulture `--min-confidence 80`,
configurados no `pyproject.toml`. Workflows criados manualmente pelo
Eduardo em 2026-12-13: `.github/workflows/tests.yml`, `qualidade.yml` e
`pypi.yml` (publica no PyPI ao sair uma release, via trusted publishing,
environment `pypi`).

## 5. Registro de alterações

| Data | Alteração | Arquivos principais |
| :--- |:--- |:--- |
| 2026-12-13 | **Criação do pacote 0.1.0 (Fase 1):** pilha de letras extraída do qobuz-dl-ultra após o desacoplamento (user-agent/terminal/opções injetáveis), imports adaptados para `ultra_core`, terminal neutro e cliente HTTP mínimo próprios, variáveis de ambiente renomeadas com compatibilidade, testes de letras copiados e adaptados | `ultra_core/`, `tests/`, `pyproject.toml`, `README.md`, `CHANGELOG.md` |
| 2026-12-13 | **Correção de empacotamento:** removido classifier de licença incompatível com a expressão PEP 639, que fazia o setuptools recusar a instalação e derrubou o CI/publicação da 0.1.0; workflows de CI registrados | `pyproject.toml`, `CHANGELOG.md`, `SKILL.md` |
