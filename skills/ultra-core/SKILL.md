---
name: ultra-core
description: Guia de atualização do ultra-core, núcleo compartilhado Python puro dos programas ultra (letras, tags, biblioteca, UI/config, capa Apple, qualidade real, pool, fila única, Atalho e orquestrador udl/ultra-dl). Leia antes de alterar ultra_core/, o orquestrador, a fila, o contrato do Atalho ou qualquer API consumida por qobuz-dl-ultra, tidal-dl-ultra e deezer-dl-ultra, e ao preparar release do núcleo.
---

# ultra-core - guia de atualização

Camada curta; a memória longa é o [SKILL.md da raiz](../../SKILL.md) e as
regras comuns estão em [ultra-compartilhado](../ultra-compartilhado/SKILL.md).
Mapa de módulos e comandos em
[arquitetura e comandos](references/arquitetura-e-comandos.md).

## O que é

Pacote `ultra-core` (import `ultra_core`), Python puro 3.10-3.15, núcleo
compartilhado do
[qobuz-dl-ultra](https://github.com/kaduvercosa/qobuz-dl-ultra/blob/master/skills/qobuz-dl-ultra/SKILL.md),
do
[tidal-dl-ultra](https://github.com/kaduvercosa/tidal-dl-ultra/blob/master/skills/tidal-dl-ultra/SKILL.md)
e do
[deezer-dl-ultra](https://github.com/kaduvercosa/deezer-dl-ultra/blob/main/skills/deezer-dl-ultra/SKILL.md).
Traz letras, tags/COMMENT, biblioteca local, UI/config/apresentação, capa
Apple, qualidade real, pool com backpressure, aviso de demora, fila única,
contrato do Atalho e o orquestrador `udl`/`ultra-dl` (também
`python3 -m ultra_core`). Importar a biblioteca não carrega a CLI.

Estado a conferir sempre ao vivo antes de afirmar: versão do código
(`ultra_core/__init__.py`), versão no PyPI e o que a `master` tem além da
tag. Exemplo do cuidado: a 0.10.9 está preparada na `master`,
ainda sem tag/release, e o PyPI serve a 0.10.8 (2026-12-29);
quem instala do PyPI ainda não recebe a auditoria semanal
compartilhada nem as correções async da 0.10.9. Nunca anuncie
como lançado o que só está na `master`.

## Regras específicas do núcleo

- **Congelamento temporário registrado**: o dono testa o ultra-core em
  modo editável no a-Shell e determinou não implementar nada novo aqui por
  enquanto, salvo o necessário para os outros programas. Mudança nova no
  núcleo precisa nomear essa necessidade; confirme se o congelamento ainda
  vale antes de propor fatia só do núcleo.
- **API pública é contrato com três consumidores**: remover/renomear
  import, mudar assinatura ou semântica exige conferir os três programas
  (inclusive pontes/reservas locais por detecção de recurso, que degradam
  sem erro com núcleo anterior) e testar os dependentes contra a versão
  exata que vai sair, não a antiga do PyPI. Pin dos programas é faixa
  estreita por minor (`ultra-core>=0.10.6,<0.11` na época da 0.10.6).
- **Comportamento compartilhado nasce aqui**, com vocabulário parametrizado
  por programa; conhecimento específico de plataforma (ex.: letra só do
  Qobuz) não vaza para o núcleo sem desenho aprovado.
- **Pool** (`ultra_core/pool.py`): workers fixos + `asyncio.Queue` limitada
  com backpressure, ordem original e exceção por item preservadas,
  `asyncio.TaskGroup` no 3.11+ e caminho manual só como reserva no 3.10,
  contrato de erro fatal/cancelamento fechado (`is_fatal`). Não recriar
  tarefa/coroutine por faixa nos programas.
- **Pipeline** (`ultra_core/pipeline.py`, desde a 0.10.7 publicada): contrato
  único plano -> pré-busca capa+letra paralela ao áudio -> download ->
  entrega -> tags/COMMENT -> organizar -> resumo, ganchos da plataforma
  sobre o pool; completo pula, incompleto completa, `--force` rebaixa,
  pré-busca falha é aviso, download falha é isolada, pós falha é
  `parcial`/retry. Capa é uma busca por `ItemPlano.grupo_capa`
  (álbum reaproveita, playlist agrupa por álbum, avulsa própria,
  aviso único). Programa não recria pipeline local divergente.
- **Lixeira do iOS** (`ultra_core/lixeira.py`, desde a 0.10.7 publicada):
  limpeza automática segura de `~/Documents/.Trash` só no iOS/a-Shell,
  chaves comuns `trash_*`, throttle 24h por marcador compartilhado,
  symlink nunca seguido; `udl` varre antes de delegar e no doctor
  (`--fix`/`--dry-run`, objeto `trash` no JSON). Núcleo anterior
  à 0.10.7 não tem a API: irmão com ele usa fallback local
  idêntico. Regra
  completa em ultra-compartilhado (design e superfícies).
- **Fila e Atalho são contrato**: fila única entre portas, nome humano ao
  adicionar, progresso escalonado ordenado por item, anel cumulativo,
  resumo total em texto puro. Detalhe em
  [design e superfícies](../ultra-compartilhado/references/design-e-superficies.md#atalho-do-ios-superfície-de-primeira-classe).
  Mudança aqui se testa nos três programas e só fecha com validação no
  aparelho do dono.
- **Capa Apple 30 s + diário que aprende** (`pipeline.PRAZO_BUSCA_CAPA_APPLE_S`,
  `diario_erros.py`, desde a 0.10.7 publicada): teto
  único de busca de capa igual nos três (15 s era pouco), aplicado na
  busca com motivo nomeado; diário compartilhado aprende
  falha/demora (hash, motivo sanitizado sem segredo, backoff/validade,
  fallback vencedor), pula só repetida, sucesso limpa, ausência não
  penaliza -- integrado em letras e capa; irmão adota prazo local pela
  constante, mostra teto na linha viva/fallback avisado e usa
  `decisao`/`registrar_*` nos downloads, com pasta/env pelo vocabulário.
- **Descoberta de programa irmão** (`orquestrador/clone.py`): instalado,
  editável e clone irmão são reconhecidos igual para qobuz/tidal/deezer em
  fila, Atalho, nome, doctor, direto e retry; ausente avisa com instrução
  por dispositivo, quebrado avisa sem traceback, e um ausente não bloqueia
  o outro.
- **Auditoria semanal compartilhada** (0.10.9 preparada na
  `master`; PyPI 0.10.8 ainda sem ela): o reutilizável
  `auditoria-reutilizavel.yml` + `tools/auditoria_semanal.py`
  moram aqui e cada programa tem só o chamador fixado por SHA.
  Foco principal em assincronicidade + novidades deduplicadas
  (PyPI/OSV, Python/EOL, Actions, a-Shell; streaming sem fonte
  oficial automatizável = limitação registrada) em issue única
  por programa, só atualizada quando o fingerprint muda, sem
  auto-update; manual `somente-relatorio` é dry-run. Ocorrência
  justificada se
  anota com `# async-audit: accept[<categoria>] — motivo`
  (validado: categoria conhecida + motivo útil, exceção listada
  no inventário). Só Ruff seguro é automático; nunca merge
  automático. Detalhe em ultra-compartilhado (entrega e release).

- **Explícito 🅴 sempre no final** (`ultra_core/explicito.py`,
  master não lançado -- PyPI ainda sem ele, irmão usa detecção de
  recurso/reserva local): parsing robusto e dedup canônica são do
  núcleo; programa não recria `bool(texto)` nem concatena marcador
  à mão. O 🅴 é o último token do nome de arquivo (antes da
  extensão) e do `TITLE`/`TITLESORT`, independente do template
  (`{explicit}` no meio renderiza vazio) e dos sufixos ativados
  (versão/ISRC/qualidade/ano depois do título); marcador existente
  em qualquer posição move para o fim e faixa limpa não tem
  marcador em posição nenhuma. Advisory é o trio
  `EXPLICIT`/`ITUNESADVISORY`/`RATING` canônico nos três formatos
  e manda no `TITLE` na gravação (explícito põe no fim, limpo
  tira); `no_explicit_tag` remove só o trio, sem tirar o 🅴 do
  `TITLE`. Pasta de álbum/playlist idem (último componente),
  Tracklist nunca sai com `[E]` (conteúdo e nome do arquivo),
  `ALBUM`/`ALBUMSORT` movem o marcador do texto para o fim e
  marcador colado entre palavras não cola o título. Organize
  retroativo usa `nome_com_marcador_explicito` sobre o nome já
  montado; busca/terminal/inspect dos programas usam os helpers.
- **Hook de letras é contrato com clone antigo**: parâmetro novo em
  hook que irmão sobrescreve (`classe_atual` em
  `_provedor_pode_melhorar`/`_candidata_melhor`/
  `_candidata_final_melhor`, `lyrics_separate_translation`/`forcar`
  em `_deliver`) não pode derrubar clone editável antigo com
  TypeError. Override legado é adaptado na definição da subclasse
  (assinatura nova exposta, classe PT decidindo antes dele sem
  rebaixar nem ressuscitar plana, legado recebendo só o que
  declara); override novo que declara o parâmetro recebe e decide
  sozinho. Chamadas internas aos hooks vão por palavra-chave nos
  parâmetros novos. Painel/caixa e resumo do núcleo: exatamente um
  branco antes e um depois, capa após o painel sem agarrar na
  borda e sem branco duplicado do respiro seguinte. Retomada:
  pasta `[INCOMPLETE]` é o mesmo álbum incompleto (helpers em
  `biblioteca/nomes.py`, scan na mesma regra); existente incompleto
  completa letra/capa/tags sem rebaixar áudio, renomeia sem o
  marcador uma vez só sem mesclar destino com conteúdo, retry só
  falha/parcial e force sobrescreve no mesmo lugar sem duplicar.

## Validar uma mudança no núcleo

```sh
pip install -e ".[dev]"
pytest
ruff check .
ruff format --check .
mypy ultra_core
vulture ultra_core --min-confidence 80
```

Além disso: rode a suíte dos programas afetados contra este núcleo (não
contra o do PyPI) quando a API ou o comportamento compartilhado mudar, e
diga no PR o que só o CI (Windows/macOS/semanal) ou o a-Shell provam.
Cobertura com piso no `pyproject.toml` (`fail_under`) e meta no
`codecov.yml`: melhorar com teste de verdade, nunca baixar.

## Ao entregar

Atualize esta skill se arquitetura/comando/contrato mudar, o
[SKILL.md da raiz](../../SKILL.md) (registro de alterações), o
[README](../../README.md), o [CHANGELOG](../../CHANGELOG.md) na seção em
desenvolvimento e a fonte da wiki em `docs/wiki/` sem publicar wiki antes
do lançamento. Release do núcleo vai primeiro que a dos programas, com
corpo vazio e changelog automático integral, só com decisão do dono:
ver [entrega e release](../ultra-compartilhado/references/entrega-e-release.md#release-e-changelog-automático).
