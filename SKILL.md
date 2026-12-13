# SKILL.md — memória do projeto ultra-core

> Memória oficial do projeto (mesma convenção do qobuz-dl-ultra e do
> tidal-dl-ultra): ao alterar, atualize as seções afetadas e acrescente uma
> linha ao registro no fim. Não invente fatos.

## 1. O que é

Pacote `ultra-core` (versão `0.2.0` no código, ainda não publicada),
núcleo compartilhado do qobuz-dl-ultra e do tidal-dl-ultra. Nasceu na
Fase 1 do plano do núcleo compartilhado (2026-12-13), com a pilha de
letras extraída do qobuz-dl-ultra; a Fase 2a (2026-12-13) acrescentou o
subpacote `ultra_core.tags` (tags/metadados genéricos FLAC/MP3/M4A).
Publicação no PyPI e migração dos programas aguardam o Eduardo/fatias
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
- `ultra_core/tags/modelo.py`: `OpcoesTags`, `VocabularioServico`.
- `ultra_core/tags/escrita.py`: `gravar_tags`/`ler_tags`/`ler_capa`
  (FLAC/MP3/M4A, mapeamentos ID3/átomos, preservação, link tags).
- `ultra_core/tags/capa.py`: `image_mime`, dimensões do cabeçalho
  JPEG/PNG/GIF/WebP, `imagem_quadrada` (sem Pillow).
- `ultra_core/tags/valores.py`: quebra multivalorada protegida,
  número/total. `ultra_core/tags/links.py`: URLs do COMMENT por
  vocabulário.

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
