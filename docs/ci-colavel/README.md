# Workflows coláveis

O app do GitHub usado pela Muse **não grava** em `.github/workflows/`.
Arquivo nesta pasta é o modelo pronto para colar: ele, sozinho, não
roda nem aparece na aba Actions — quem roda é a cópia colada em
`.github/workflows/`. Modelo e workflow ativo precisam ficar
idênticos; divergência entre os dois é defeito de documentação.

## `tests-crossplatform.yml`

Roda a suíte em Windows (`windows-latest`) em push/PR e macOS arm64
(`macos-15` no 3.10, `macos-latest` no 3.13) só no semanal (segunda 06:00 UTC) e no botão manual
— decisão de 2026-12-22: os jobs macOS ficavam na fila do GitHub e
cancelavam sem rodar, travando merge; o botão manual
(`workflow_dispatch`) roda Windows e macOS. Python 3.10 e 3.13 — os
extremos que importam (piso suportado e o Python do a-Shell). O
`tests.yml` continua cobrindo 3.10–3.15 no Linux. O passo de testes
usa `-ra --tb=short` (nome e erro de cada falha no log) e o artefato
JUnit sobe só na falha (`failure()`; run verde não sobe artefato). A
instalação baixa só o necessário para testar (`pytest`/`pytest-cov`,
sem ruff/mypy/vulture do extra `dev`, que são o portão do
`qualidade.yml` e não rodam aqui).

**Estado:** colado e ativo desde 2026-12-21
(`.github/workflows/tests-crossplatform.yml`, criado no commit
`644c9df`); a versão com macOS só semanal/manual foi colada na
`main` em 2026-12-22 (`8b2f1a4`) e a versão mínima (só baixar o
necessário: instalação só com dependências de teste e JUnit só na
falha, nos 3 jobs) foi colada na `main` em 2026-12-22 (`9f7f72a`),
junto com os mínimos de `tests.yml`, `qualidade.yml`, `pypi.yml` e
`publicar-wiki.yml` colados no mesmo dia. O modelo desta pasta é
idêntico ao ativo; o teste
`test_workflow_colavel_existe_e_nao_finge_ci` exige isso (aceitando
só o arquivo antigo conhecido por hash em branch anterior à
colagem).

Para atualizar, Eduardo:

1. No GitHub, abra o repositório `ultra-core` →
   `.github/workflows/tests-crossplatform.yml` → **Edit** (ou
   **Add file** → **Create new file** com esse nome exato, se um dia
   ele deixar de existir).
2. Cole o conteúdo inteiro de `tests-crossplatform.yml` desta pasta.
3. **Commit changes** direto na `main` (ou numa branch + PR).
4. Aba **Actions** → **Tests cross-platform** → **Run workflow**
   deve rodar com 4 jobs (windows/macos × 3.10/3.13); em PR/push
   rodam só os 2 de Windows. Verde só vale depois disso.

Se um job falhar, o relatório JUnit de cada job fica como artefato da
execução (`junit-<os>-py<versão>`).
