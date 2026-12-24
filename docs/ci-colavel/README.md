# Workflows coláveis

Arquivo nesta pasta é o modelo: ele, sozinho, não roda nem
aparece na aba Actions — quem roda é a cópia em
`.github/workflows/` (colada por Eduardo ou gravada pelo
conector de workflows `custom.github-workflows`, restrito aos
três repositórios ultra). Modelo e workflow ativo precisam
ficar idênticos; divergência entre os dois é defeito de
documentação. Os demais workflows ativos sem modelo aqui:
`tests.yml`, `qualidade.yml`, `pypi.yml` e `changelog.yml` (este fixando o reutilizável do qobuz-dl-ultra
por SHA, com artifact `changelog-<tag>`/`changelog.md`).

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
`ruff.yml`/`qualidade.yml` e não rodam aqui).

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
3. **Commit changes** direto na `master` (ou numa branch + PR).
4. Aba **Actions** → **Tests cross-platform** → **Run workflow**
   deve rodar com 4 jobs (windows/macos × 3.10/3.13); em PR/push
   rodam só os 2 de Windows. Verde só vale depois disso.

Se um job falhar, o relatório JUnit de cada job fica como artefato da
execução (`junit-<os>-py<versão>`).

## `python-futuro.yml`

Semanal (terça 06:00 UTC) e botão manual, **nunca** em PR/push:
Python 3.15t free-threaded (sem GIL, conferido no job) com
instalação mínima `--only-binary=:all:` sem extras pesados
(`covers`/`speed`/`all` fora; dependência sem wheel para o 3.15t
falha na instalação, alto e cedo) e Python 3.16-dev
allow-failure (`continue-on-error`), os dois com
`filterwarnings=error::DeprecationWarning:^ultra_core(\.|$)` (warning do próprio
pacote vira erro; de dependência, não). Nenhum workflow daqui --
nem este, nem o `tests-crossplatform.yml` -- força
`PYTHONUTF8`/`PYTHONIOENCODING`: isso mascararia o cp1252 real do
Windows que a regressão de encoding simula no teste
(`tests/test_encoding_e_apis.py`).

**Estado:** colado e **ativo desde 2026-12-24**
(`.github/workflows/python-futuro.yml`), idêntico a este modelo;
o teste `test_workflow_python_futuro_colavel_sem_mascara` exige
modelo e ativo idênticos. Para atualizar, cole o conteúdo
inteiro de `python-futuro.yml` desta pasta sobre o ativo (ou
grave pelo conector de workflows) e confira na aba **Actions**
→ **Python futuro (semanal/manual)** → **Run workflow**: os
2 jobs (3.15t e 3.16-dev) devem aparecer.

## `ruff.yml`

Lint e formatação com Ruff num arquivo só (unificação de
2026-12-24; antes o Ruff morava no `qualidade.yml`, sem conferir
formatação, e o `qualidade.yml` ficou só com mypy + Vulture).
Job `conferir` (nome do check `Ruff lint + format`, só leitura) em
push/PR na `master`, semanal (segunda 09:00 UTC) e no disparo
manual sem `corrigir`: `ruff check .` + `ruff format --check .` no
repositório inteiro. Job `corrigir` só no disparo manual com
`corrigir: true`: `ruff check --select I --fix --exit-zero`
(ordena imports), `ruff check . --fix --exit-zero` (autofix geral;
`--exit-zero` para infração sem autofix não impedir o resto),
`ruff format .` e commit automático
`style: correções automáticas do Ruff` na branch de onde foi
disparado, redisparando `ruff.yml`/`tests.yml`/`qualidade.yml`/
`tests-crossplatform.yml` na
branch para validar o commit (commit com o token padrão não
dispara workflow de push). Cache pip, concurrency de PR, timeout 15,
checkout do `conferir` sem credencial persistida.

Local, o `.pre-commit-config.yaml` da raiz (rev `v0.17.8`, mesmo
piso `ruff>=0.17.8` do extra `dev` no `pyproject.toml`) roda os
hooks `ruff-check --fix` + `ruff-format` a cada commit; o CI segue
com o Ruff mais novo sem pin, e o teste de contrato cobra rev e
piso em sincronia.

**Estado:** ativo desde 2026-12-24
(`.github/workflows/ruff.yml`), idêntico a este modelo; o teste
`test_workflow_ruff_unificado_modelo_e_ativo` exige modelo e ativo
idênticos, triggers só na `master` e `qualidade.yml` sem Ruff.
Para atualizar, cole o conteúdo inteiro de `ruff.yml` desta pasta
sobre o ativo (ou grave pelo conector de workflows) e confira na
aba **Actions** → **Ruff** → **Run workflow** sem `corrigir`: o job
`conferir` deve ficar verde e o `corrigir` pulado.

## `publicar-wiki.yml`

Só botão manual (`workflow_dispatch`), nunca em push/PR: sparse
checkout só de `wiki-temp/` da branch `wiki-publicacao-temp`
(com `actions/checkout@v7`, paridade com os demais workflows e
com qobuz/tidal desde 2026-12-24), guardas de `Home.md` e pelo
menos 5 páginas antes do `rsync --delete`, clone `--depth 1` da
wiki, publicação e apagamento da branch temporária só após o
sucesso (se falhar, a branch fica para corrigir e tentar de
novo). Não disparar para testar sem staging completo: a prova é
a próxima publicação de wiki que Eduardo decidir.

**Estado:** ativo (`.github/workflows/publicar-wiki.yml`),
idêntico a este modelo; o teste
`test_workflow_publicar_wiki_checkout_v7_modelo_e_ativo` exige
modelo e ativo idênticos e nenhum `actions/checkout@v4` nos
workflows/modelos. Para atualizar, cole o conteúdo inteiro de
`publicar-wiki.yml` desta pasta sobre o ativo (ou grave pelo
conector de workflows).
