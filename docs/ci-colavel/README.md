# Workflows coláveis

O app do GitHub usado pela Muse **não grava** em `.github/workflows/`.
Arquivo nesta pasta é o modelo pronto para colar: ele, sozinho, não
roda nem aparece na aba Actions — quem roda é a cópia colada em
`.github/workflows/`. Modelo e workflow ativo precisam ficar
idênticos; divergência entre os dois é defeito de documentação.

## `tests-crossplatform.yml`

Roda a suíte em Windows (`windows-latest`) em push/PR e macOS arm64
(`macos-latest`) só no semanal (segunda 07:00 UTC) e no botão manual
— decisão de 2026-12-22: os jobs macOS ficavam na fila do GitHub e
cancelavam sem rodar, travando merge; o botão manual
(`workflow_dispatch`) roda Windows e macOS. Python 3.10 e 3.13 — os
extremos que importam (piso suportado e o Python do a-Shell). O
`tests.yml` continua cobrindo 3.10–3.15 no Linux. O passo de testes
usa `-ra --tb=short` (nome e erro de cada falha no log) e o artefato
JUnit sobe com `always()`.

**Estado:** colado e ativo desde 2026-12-21
(`.github/workflows/tests-crossplatform.yml`, criado no commit
`644c9df`; conteúdo atual colado em `4477df5`), mas o ativo ainda é
a versão antiga, com macOS em PR/push. O modelo desta pasta já traz
o macOS só semanal/manual e falta colar o conteúdo inteiro dele no
workflow ativo — passo abaixo. Até colar, PR continua chamando os
jobs macOS antigos. O teste
`test_workflow_colavel_existe_e_nao_finge_ci` aceita só o arquivo
antigo conhecido (hash exato) ou o modelo idêntico; qualquer outra
divergência derruba o teste.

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
