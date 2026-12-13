# SKILL.md — memória do projeto ultra-core

> Memória oficial do projeto (mesma convenção do qobuz-dl-ultra e do
> tidal-dl-ultra): ao alterar, atualize as seções afetadas e acrescente uma
> linha ao registro no fim. Não invente fatos.

## 1. O que é

Pacote `ultra-core` (versão `0.3.0` no código, ainda não publicada),
núcleo compartilhado do qobuz-dl-ultra e do tidal-dl-ultra. Nasceu na
Fase 1 do plano do núcleo compartilhado (2026-12-13), com a pilha de
letras extraída do qobuz-dl-ultra; a Fase 2a (2026-12-13) acrescentou o
subpacote `ultra_core.tags` (tags/metadados genéricos FLAC/MP3/M4A) e a
Fase 3 (2026-12-13) o subpacote `ultra_core.biblioteca` (catálogo
`library.db`, banco de dedup, sentinela, nomes e scan únicos).
Publicação no PyPI e adoção pelos programas aguardam o Eduardo/fatias
seguintes.

## 2. Regras que não se quebram

- Só dependências Python puras que os dois programas já usam: `httpx`,
  `mutagen`, `tqdm`. Nada que quebre o a-Shell.
- O núcleo não conhece Qobuz nem Tidal, não lê `config.ini` nem
  credenciais. Opções entram como `OpcoesLetra` (duck-typed); user-agent,
  terminal e sessão HTTP são injetáveis, com padrões neutros. Nas tags,
  opções entram como `OpcoesTags` e o específico de cada serviço (nome da
  fonte, chaves de ID, links do COMMENT) como `VocabularioServico`.
- `gravar_tags` preserva por padrão tags existentes fora do dicionário de
  entrada (desconhecidas e de outro vocabulário) e a capa existente;
  limpeza total só com `preservar_desconhecidas=False`. Não regredir
  isso: é o critério da Fase 2.
- Só letra sincronizada é gravada; letra plana é sempre descartada.
- Biblioteca (Fase 3): schema único do `library.db` é a v6 (base: v5 do
  qobuz); banco tidal v1 e qobuz v5 migram de forma aditiva sem perda e
  o programa antigo continua abrindo o banco migrado -- não regredir a
  ida e volta. O banco de dedup único (PK `(id, media_type, quality)`)
  migra os dois formatos sem perda, mas o `db.py` antigo do qobuz não
  deve voltar a escrever nele (adoção troca o módulo junto). Sentinela:
  escrita no payload único (`success` real + `path`, `quality`
  unificada), leitura aceitando os payloads antigos dos dois. Nomes:
  templates/sanitização/truncamento/release-type do qobuz + reservados
  do Windows do tidal; sufixo de qualidade sem `[ATMOS ]`. O específico
  de cada serviço entra como `VocabularioBiblioteca` (`source`, chaves
  de ID de tag, nome do arquivo de dedup); os nomes históricos da API
  (`LibraryDB`, `build_payload`, `run_scan`, `is_downloaded`...) foram
  mantidos para a adoção ser trocar o import. Só `sqlite3` da stdlib
  (sem aiosqlite) e rapidfuzz opcional no scan (fallback difflib).
- Código, comentários, mensagens, testes e commits em pt-BR.
- Testes nunca tocam a rede real.
- Variáveis de ambiente: `ULTRA_CORE_MXM_TRADUCAO`/`ULTRA_CORE_MXM_ISRC`,
  com os nomes antigos `QOBUZ_DL_MXM_*` aceitos por compatibilidade;
  `ULTRA_CORE_SQLITE_WAL=0` desliga o WAL dos bancos da biblioteca
  (nome antigo `QOBUZ_DL_SQLITE_WAL` aceito).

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
- `ultra_core/tags/modelo.py`: `OpcoesTags`, `VocabularioServico`.
- `ultra_core/tags/escrita.py`: `gravar_tags`/`ler_tags`/`ler_capa`
  (FLAC/MP3/M4A, mapeamentos ID3/átomos, preservação, link tags).
- `ultra_core/tags/capa.py`: `image_mime`, dimensões do cabeçalho
  JPEG/PNG/GIF/WebP, `imagem_quadrada` (sem Pillow).
- `ultra_core/tags/valores.py`: quebra multivalorada protegida,
  número/total. `ultra_core/tags/links.py`: URLs do COMMENT por
  vocabulário.

- `ultra_core/biblioteca/modelo.py`: `VocabularioBiblioteca`.
- `ultra_core/biblioteca/catalogo.py`: `LibraryDB` (schema único v6,
  migração aditiva v1/v5, WAL parametrizável, artistas seguidos).
- `ultra_core/biblioteca/dedup.py`: `init_db`/`create_db`,
  `is_downloaded`/`mark_downloaded`/`get_record`/`remove_record`/
  `purge`/`get_stats`/`handle_download_id` (+ wrappers `a_*`),
  `caminho_dedup`.
- `ultra_core/biblioteca/sentinela.py`: `build_payload`/
  `write_sentinel`/`read_sentinel`/`discover_sentinels`/
  `validate_folder`/`sentinel_identity`, `normalizar_payload`,
  `montar_qualidade`/`extrair_qualidade`.
- `ultra_core/biblioteca/nomes.py`: templates/placeholders,
  `nome_pasta_album`/`nome_faixa`/`caminho_playlist`/
  `nome_faixa_playlist`/`pasta_disco`, `sanitizar_componente`/
  `limpar_nome`, truncamentos, `classificar_release_type`/
  `rotulo_release_type`, `sufixo_qualidade`, `validar_template`
  (+ aliases históricos dos dois programas).
- `ultra_core/biblioteca/scan.py`: `run_scan`/`classify`/
  `build_library_index`/`find_album_folders`/`read_folder_metadata`/
  `mark_album_downloaded`/`unmark_album_downloaded`/
  `apply_review_choice`/`reconcile_sentinels` (completo, não mínimo).

Ficou de fora da Fase 2a (fatia seguinte, de propósito): a montagem dos
dicionários a partir das APIs (`_get_tags_to_add`/`retro_tags` do qobuz,
`build_tags` do tidal -- acoplados a API/settings de cada programa), o
COMMENT técnico (qualidade/duração/links montados), tradução de gêneros,
busca de capa Apple e encolhimento de capa com ffmpeg/Pillow. O núcleo
recebe o dicionário e os bytes da capa prontos.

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
| 2026-12-13 | **Subpacote de tags 0.2.0 (Fase 2a):** `ultra_core.tags` genérico (modelo/opções/vocabulário, escrita/leitura FLAC/MP3/M4A com preservação de desconhecidas e de vocabulário alheio, capa embutida, USLT com idioma, link tags do COMMENT, multi-value protegido, dimensões de imagem), `py.typed`, testes novos com arquivos reais mínimos; sem publicar e sem consumidores ainda | `ultra_core/tags/`, `ultra_core/py.typed`, `tests/test_tags_*.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-13 | **Subpacote de biblioteca 0.3.0 (Fase 3):** `ultra_core.biblioteca` com catálogo `library.db` de schema único v6 (base v5 do qobuz; migração aditiva sem perda do tidal v1 e do qobuz v5, ida e volta com os programas antigos), banco de dedup único PK `(id, media_type, quality)` com migração sem perda dos dois formatos e nome de arquivo por programa, sentinela `.streamrip.json` com payload único (`success` real + `path`, `quality` unificada) e leitura dos payloads antigos, nomes únicos (templates do qobuz, fullwidth + reservados Windows, truncamento no meio, explícito, título base, `Playlist/` singular sem índice, release type único, sufixo sem `[ATMOS ]`) e scan completo parametrizado por `VocabularioBiblioteca` (incl. leitura de ID em M4A); 32 testes novos; sem publicar e sem consumidores ainda | `ultra_core/biblioteca/`, `tests/test_biblioteca_*.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
