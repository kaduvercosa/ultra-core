# Entrega, CI e release

Volte para a [skill compartilhada](../SKILL.md). Vale para os quatro
repositórios; o comando exato de cada suíte está na skill do programa.

## Validação local

- Só enviar ao GitHub depois de corrigir completamente: suíte completa,
  Ruff (check + format check), mypy e Vulture conforme o repositório, sem
  push parcial para descobrir erro no CI. Erro repetido se corrige em
  todos os afetados de uma vez, não um push por tentativa.
- Warning de teste é defeito para corrigir na causa (coroutine sem await,
  conexão sem fechar, deprecação), em todos os irmãos com o mesmo padrão;
  filtrar o warning não é correção e suíte verde com warnings não está
  limpa.
- Teste de contrato antes de mudar superfície externa (Atalho, fila, JSON
  de sessão, eventos/hooks); rede real nunca entra na suíte (fakes
  injetáveis), canário com conta real é do dono, no aparelho dele.
- Relatório com números reais: testes, cobertura, o que mudou e o que só
  o CI da plataforma ou o aparelho/conta real ainda precisam provar.

## CI leve e paridade de workflows

- Nenhum workflow baixando arquivo desnecessário: só o que o job usa,
  ferramenta pesada num job só (ffmpeg do qobuz só em 1 job Linux), áudio
  real só nos formatos que cada programa baixa.
- macOS só semanal/manual, fora de PR/push (ficava na fila e cancelava);
  canários de Python futuro, free-threaded, arm64 e instalação mínima
  também semanais/manuais, sem `continue-on-error` escondendo falha.
  Job na fila e cancelado não é job que rodou e falhou: distinga.
- Um arquivo de workflow por ferramenta de qualidade em cada irmão:
  `ruff.yml` único (PR/push só confere `ruff check .` + `ruff format
  --check .` e ordem de imports; correção só no disparo manual, que roda
  `ruff format .` e `ruff check --select I --fix`). Unificar nunca
  enfraquece o portão. Modelos coláveis em `docs/ci-colavel/` ficam byte
  a byte iguais a `.github/workflows/` onde o repositório tem esse teste.
- Auditoria semanal compartilhada: o reutilizável
  `auditoria-reutilizavel.yml` + `tools/auditoria_semanal.py` moram no
  ultra-core; cada repositório ultra tem só o chamador
  `auditoria-semanal.yml` (segunda 09:00 America/Recife + manual, fora
  de PR/push), fixando o reutilizável por SHA (no ultra-core, chamada
  local). Auditoria determinística com foco principal em assincronicidade
  (bloqueios no laço, pools/filas sem teto, tasks, offload
  `to_thread`/`rodar` + inventário async; docs x versão, marcadores,
  workflows sem `permissions:`/branch móvel, pin sem faixa) +
  novidades deduplicadas (PyPI/OSV faixa x nova/vulnerabilidade/
  requires-python/wheel pura a-Shell, Python série/EOL/API
  depreciada, Actions major/branch móvel/write-all/pin atrasado,
  a-Shell release/commit Python/subprocesso/Atalho/pip; streaming
  sem fonte oficial automatizável = limitação, sem endpoint
  inventado) em issue única por programa atualizada só com
  fingerprint novo, sem auto-update, item com
  mudança/impacto/risco/teste/recomendação + só correções
  seguras do Ruff; manual `somente-relatorio` é dry-run; havendo diff, um PR `auditoria/semanal`
  com motivo/melhoria/evidência e validação redisparada na branch;
  sem diff, nenhum PR; nunca merge automático. Bump do pin é
  deliberado, como o do changelog. Ocorrência async justificada
  se anota no código com
  `# async-audit: accept[<categoria>] — motivo` (categoria
  conhecida e motivo útil obrigatórios; anotação inválida não
  suprime nada e a exceção aceita aparece no inventário).
- Dependabot: minor/patch pode auto-mergear só após todos os checks
  verdes; major é manual, conferindo breaking changes, o mesmo pacote nos
  irmãos e todos os manifestos/templates (piso em `pyproject.toml`,
  `requirements*.txt` e constraints sincronizados).

## Codecov

- Upload só na perna Linux + Python 3.12, cobertura + JUnit, mesmo desenho
  nos irmãos (token, branch padrão e meta de cada um). Badge sozinho não
  sobe nada; confira se o projeto saiu de "unknown".
- Melhorar sempre com testes de verdade, sobretudo caminho de erro e de
  borda; nunca baixar meta/piso para fechar check. Ao reportar, dê a
  cobertura geral de cada projeto, a meta e o que os testes novos cobriram.

## devin-ai e review

- Apontamento do devin-ai é ajuda: conferir cada um no código e corrigir
  com regressão, ou provar que não é defeito. Não seguir cegamente nem
  ignorar em silêncio.
- Merge só com tudo correto, tudo mesmo: CI verde no head final,
  apontamentos resolvidos, conflitos resolvidos e revalidados, nada
  pendente conhecido. Dentro do escopo já aprovado pelo dono, seguir
  confirmando correções, PRs, CI, devin e limpeza de branches até verde,
  sem pedir confirmação repetida; cartão de aprovação do sistema continua
  sendo do dono tocar, e escopo novo, visual novo e lançamento seguem
  decisão explícita dele.
- Branch encerrada é verificada e apagada (código correto e já na padrão,
  sem commit único), deixando só a padrão; exceções enquanto necessárias:
  PR aberto e `wiki-publicacao-temp` até a wiki publicar.

## Release e changelog automático

- Publicação só quando o dono disser que pode lançar, com o número de
  versão dele. Versão nova só quando commit pós-tag muda o que quem
  instala precisa receber; docs/sincronização sozinhos não pedem versão.
  Correção mergeada sem lançamento não chega a quem instala do PyPI: ao
  reportar, diga isso e traga a decisão de lançar.
- Ordem: núcleo primeiro, confirmar no PyPI, depois os programas que o
  pinam (faixa estreita por minor enquanto o núcleo é 0.x). Se correção do
  núcleo entrar depois da tag dele enquanto os programas lançam, diga na
  hora que ficou para patch e traga os números.
- Antes de queimar a tag: versão sincronizada em todos os arquivos
  (código, CHANGELOG, SKILL.md da raiz, README, docs, fonte da wiki),
  pacote construído e instalado limpo como o workflow fará, dependência
  nova instalável no a-Shell, head/tag/release reconferidos ao vivo.
  Nunca criar tag para descobrir se publica.
- Notas de release são só as do changelog automático do GitHub, sem
  descrição manual: criar a release com o corpo totalmente vazio, esperar
  o workflow "Changelog automático" terminar após a tag e só então editar
  o corpo com o artifact único, integral, sem resumir nem remontar. Nunca
  preencher antes de o workflow acabar; se ele falhar ou truncar,
  conserte o workflow em vez de escrever nota à mão. Provedor do changelog
  sem a chave/secret do dono (ex.: `MODEL_API_KEY`) nasce inativo e se
  anuncia assim, com o que ele precisa criar.
- Depois de lançar, nenhuma parte fica desatualizada: README, docs, wiki,
  CHANGELOG, SKILL e modelos acompanham a versão atual, distinguindo
  versão publicada no PyPI de branch padrão ainda não lançada.

## Wiki

- Publicar/atualizar a wiki de cada programa só depois da versão lançada e
  confirmada no PyPI, para não anunciar como atual versão ainda não
  lançada. Fonte das páginas em `docs/wiki/` de cada repositório.
- Nome de página com pontuação/acentuação correta (ex.: `Configuração`,
  não `Configuracao`); duplicata/página antiga conferida para não faltar
  informação antes de apagar qualquer uma; workflow publicar-wiki apaga
  a branch `wiki-publicacao-temp` só depois de publicar com sucesso.
- Link de âncora na wiki do GitHub vai como rótulo com URL completa
  `/wiki/Página#âncora`, nunca `[[Página#âncora]]` (link vermelho quebrado).
  Confira páginas e links publicados ao vivo.
