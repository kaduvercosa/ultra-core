# Workflows coláveis

Arquivo nesta pasta é o modelo: ele, sozinho, não roda nem
aparece na aba Actions — quem roda é a cópia em
`.github/workflows/` (colada por Eduardo ou gravada pelo
conector de workflows `custom.github-workflows`, restrito aos
três repositórios ultra). Modelo e workflow ativo precisam
ficar idênticos; divergência entre os dois é defeito de
documentação. Desde 2026-12-24 **todos** os workflows ativos têm
modelo aqui, byte a byte idêntico ao ativo (paridade com
qobuz/tidal): `tests.yml`, `tests-crossplatform.yml`,
`python-futuro.yml`, `ruff.yml`, `qualidade.yml`, `pypi.yml`,
`changelog.yml`, `publicar-wiki.yml`, `auditoria-reutilizavel.yml`
e `auditoria-semanal.yml`. O teste de contrato
`test_todos_workflows_tem_modelo_colavel_identico` derruba a
suíte se um workflow novo nascer sem modelo ou se modelo e ativo
divergirem -- atualizar um workflow é atualizar os dois juntos.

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

## `tests.yml`

Matriz Linux Python 3.10–3.15 em push/PR na `master`, botão
manual e `workflow_call` (o `pypi.yml` chama este workflow antes
de publicar). Instalação só com o necessário para testar
(`pytest`/`pytest-cov`, sem ruff/mypy/vulture do extra `dev`),
cobertura sempre medida pelo `addopts` do `pyproject.toml`
(piso 74%), JUnit como artefato só na falha e Codecov
(resultados + cobertura) só na perna Ubuntu + Python 3.12.
Concurrency só cancela run substituído de PR; push na `master`,
manual e `workflow_call` nunca cancelam.

**Estado:** ativo (`.github/workflows/tests.yml`), idêntico a
este modelo desde 2026-12-24; o teste
`test_todos_workflows_tem_modelo_colavel_identico` exige modelo
e ativo byte a byte iguais. Para atualizar, cole o conteúdo
inteiro de `tests.yml` desta pasta sobre o ativo (ou grave pelo
conector de workflows).

## `qualidade.yml`

mypy + Vulture bloqueantes (sem `continue-on-error`) em
push/PR na `master`, semanal (segunda 09:00 UTC) e botão
manual, com cache pip e instalação só das ferramentas e dos
imports que o mypy resolve (`httpx`/`mutagen`/`tqdm`). O Ruff
saiu daqui em 2026-12-24 e mora só no `ruff.yml`.

**Estado:** ativo (`.github/workflows/qualidade.yml`), idêntico
a este modelo desde 2026-12-24; o teste
`test_todos_workflows_tem_modelo_colavel_identico` exige modelo
e ativo byte a byte iguais. Para atualizar, cole o conteúdo
inteiro de `qualidade.yml` desta pasta sobre o ativo (ou grave
pelo conector de workflows).

## `pypi.yml`

Publicação no PyPI ao sair uma release (trusted publishing,
environment `pypi`) e no botão manual a partir da tag: primeiro
roda a suíte inteira chamando o `tests.yml`, depois confere que
a tag é `v<__version__>` do código marcado -- tag divergente ou
disparo sem tag falha antes do build, nunca publica versão
diferente da anunciada. Build sem cache pip de propósito.

**Estado:** ativo (`.github/workflows/pypi.yml`), idêntico a
este modelo desde 2026-12-24; o teste
`test_todos_workflows_tem_modelo_colavel_identico` exige modelo
e ativo byte a byte iguais. Para atualizar, cole o conteúdo
inteiro de `pypi.yml` desta pasta sobre o ativo (ou grave pelo
conector de workflows). Não disparar para testar: a prova é a
próxima release que Eduardo liberar.

## `changelog.yml`

Changelog automático da release: em tag (e no botão manual com
a tag informada) chama o workflow reutilizável do
qobuz-dl-ultra **fixado por SHA** (`75e5979`, reutilizável 2.8.2
do qobuz, bump do Dependabot em 2026-12-28), nunca `@master` --
mudança lá só entra com bump deliberado do pin aqui, e modelo e
ativo sobem juntos no mesmo PR. O pin `e83b2578` corrigiu o
checkout do gerador para `job.workflow_sha` e pôs o provedor
muse primeiro: com o pin anterior (`12f0d995`) o workflow da tag
`v0.10.0` falhou no checkout, e o changelog dessa release é
regerado pelo botão manual com a tag informada. O resultado sai
como artifact `changelog-<tag>` com um único `changelog.md`
integral, para virar o corpo da release sem descrição manual.

**Estado:** ativo (`.github/workflows/changelog.yml`), idêntico
a este modelo desde 2026-12-24; o teste
`test_todos_workflows_tem_modelo_colavel_identico` exige modelo
e ativo byte a byte iguais. Para atualizar, cole o conteúdo
inteiro de `changelog.yml` desta pasta sobre o ativo (ou grave
pelo conector de workflows).

## `auditoria-reutilizavel.yml` + `auditoria-semanal.yml`

Auditoria semanal compartilhada dos repositórios ultra: o
reutilizável mora aqui no ultra-core e cada repositório tem só o
chamador `auditoria-semanal.yml` (segunda 09:00 America/Recife +
manual, fora de PR/push; no ultra-core a chamada é local, nos
programas o chamador fixa o reutilizável por SHA do ultra-core,
nunca branch móvel). O reutilizável baixa `tools/` no mesmo
commit referenciado (`job.workflow_sha`), roda a auditoria
determinística de `tools/auditoria_semanal.py` (foco principal
em assincronicidade: bloqueios no laço, pools/filas sem teto,
tasks e offload `to_thread`/`rodar`, com inventário async;
documentação x versão do código, marcadores pendentes, workflows sem
`permissions:`/action em branch móvel, pin do ultra-core sem
faixa -- cada achado com motivo, melhoria e evidência; e as
novidades externas deduplicadas (PyPI/OSV faixa x versão nova,
vulnerabilidade, requires-python e wheel pura p/ o a-Shell; Python
série nova/EOL e API depreciada; Actions major nova/branch
móvel/write-all/pin atrasado; a-Shell release/commit recente em
Python/subprocesso/Atalho/pip; streaming sem fonte oficial
automatizável vira limitação registrada) numa issue única por
programa, atualizada só quando o fingerprint muda, sem
auto-update e com mudança/impacto/risco/teste/recomendação por
item; manual com `somente-relatorio` é dry-run), aplica só
correções seguras do Ruff e, havendo diff, abre/atualiza um PR
`auditoria/semanal` com o relatório no corpo, redisparando a
validação na branch. Sem diff, nenhum PR; nunca merge automático.

**Estado:** ativos (`.github/workflows/auditoria-reutilizavel.yml`
e `.github/workflows/auditoria-semanal.yml`), idênticos a estes
modelos; o teste `test_todos_workflows_tem_modelo_colavel_identico`
exige modelo e ativo byte a byte iguais. Para atualizar, cole o
conteúdo inteiro dos dois modelos sobre os ativos (ou grave pelo
conector de workflows) e confira na aba **Actions** →
**Auditoria semanal** → **Run workflow**.
