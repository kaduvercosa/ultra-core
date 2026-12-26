---
name: ultra-compartilhado
description: Regras compartilhadas dos programas ultra (qobuz-dl-ultra, tidal-dl-ultra, deezer-dl-ultra e ultra-core). Leia antes de qualquer atualização em qualquer um deles, sobretudo paridade entre irmãos, design do terminal, Atalho do iOS, fila única, tags e COMMENT, letras, capa Apple, qualidade real, aviso de demora, a-Shell, CI, Ruff, Codecov, apontamentos do devin-ai, merge, release, changelog automático, wiki e segredos.
---

# Programas ultra - regras compartilhadas

Fonte única do que é comum aos quatro repositórios. O específico de cada
programa mora na skill dele; o histórico datado mora no SKILL.md da raiz
de cada repositório (neste: [../../SKILL.md](../../SKILL.md)). Não copie
estas regras para os programas: aponte para cá.

Referências:

- [Design e superfícies](references/design-e-superficies.md) - terminal,
  Atalho, fila, tags/COMMENT, letras, capa, qualidade, demora, a-Shell.
- [Entrega e release](references/entrega-e-release.md) - validação, CI,
  Ruff, Codecov, devin-ai, gates, changelog automático, wiki, segredos.

## Princípios que não se quebram

- **Paridade**: mesma organização e complexidade nos arquivos gravados e
  no terminal (árvore de downloads paralelos, caixas/painéis coloridos com
  `accent_color`); só diverge o que a plataforma impõe. Onde o qobuz já
  está correto, ele é a referência e os outros são trazidos até ele.
  Paridade se prova função a função (comandos, flags, chaves de config nos
  dois estados, retroativos, tela estreita), nunca por lista de funções
  ou contagem de testes.
- **Comportamento compartilhado mora no ultra-core**; o programa guarda só
  o que é da plataforma (API, login, formato entregue). Correção num irmão
  obriga auditar a mesma classe nos outros e no núcleo.
- **Qualidade real, nunca promessa**: terminal, rótulos, resumo, tags e
  nome da pasta mostram a qualidade do conteúdo entregue (sondada do
  arquivo), diferenciando faixa, álbum e playlist com qualidades mistas.
  Teto configurado ou máximo do catálogo nunca aparece como se fosse do
  conteúdo; desconhecida sai como desconhecida.
- **Nunca apagar valor existente com vazio**: só valor novo substitui.
  Vale para tags, COMMENT, capa, letra, config e metadado vindo de fora.
  Segunda execução sobre o mesmo dado não pode gerar diff fantasma.
- **Falso erro é bug** tão sério quanto falha real: trabalho que concluiu
  não pode sair como erro em nenhuma superfície (terminal, Atalho, fila,
  retry, delegado).
- **pt-BR em tudo**: código, comentários, mensagens, testes, commits e
  textos de PR seguem o idioma e as convenções de cada repositório.
- **Não inventar fato de plataforma**: campo de API, limite, teto de
  qualidade ou viabilidade de login/DRM só com verificação na fonte ou no
  código atual. Entitlement ausente/nulo é "não confirmado", nunca falso.
  Sem verificar, diga e deixe de fora.
- **Segredo nunca passa pelo chat**: login e coleta desenhados para o
  dono não colar token, senha, ARL ou código em conversa, log ou
  argumento. Se um segredo chegar mesmo assim, pare, não use nem repita,
  e mande invalidar a sessão. Saída de máquina (JSON, doctor, config)
  redige segredo.
- **DRM é limite, não tarefa**: detectar conteúdo protegido e parar com
  motivo claro é o comportamento; não contornar proteção. No Deezer,
  faixa com DRM para sem fallback silencioso; no amazon-music-ultra
  (fora do foco), o Ultra HD segue travado pela credencial Widevine
  `.wvd` que o dono não tem, e login sozinho não destrava isso. Um limite
  desses nunca desliga o restante legítimo do programa nem dos irmãos.

## Antes de mudar qualquer coisa

1. Leia a skill do repositório, esta skill e as seções afetadas do
   SKILL.md da raiz dele; confira head da branch padrão, PRs abertos e
   versão publicada (PyPI) contra a do código, distinguindo publicado de
   branch padrão ainda não lançada.
2. Mudança visual ou de fluxo: mostre o desenho atual x proposto de forma
   visual, na matriz completa (faixa, álbum uniforme e misto, playlist,
   um e vários CDs, vídeo quando houver, tela estreita e larga) e só
   implemente após aprovação do dono. Aprovação num programa não vale
   para o outro; rejeição é final até o dono reabrir.
3. Antes de mexer em comportamento usado no a-Shell, verifique a
   documentação do a-Shell (holzschu/a-shell): terminal, filesystem,
   comandos e limites dele mandam no desenho.
4. Registre a linha de base (testes, Ruff, mypy, Vulture) antes de editar,
   para o relatório mostrar só o que a fatia mudou.

## Checklist de entrega (resumo)

- Validado localmente por completo antes de enviar ao GitHub, sem push
  parcial para descobrir erro no CI; diga o que só o CI da plataforma ou
  o aparelho real provam. Detalhe em
  [Entrega e release](references/entrega-e-release.md#validação-local).
- Skill afetada, SKILL.md da raiz (registro), README/docs visíveis e
  CHANGELOG (seção não lançada) atualizados na mesma fatia; nada
  anunciado como lançado antes de sair.
- Merge só com tudo correto: CI verde no head final, apontamentos de
  review (incluindo devin-ai) resolvidos ou provados sem defeito,
  conflitos resolvidos e revalidados, nada pendente conhecido.
- Publicação (tag, release, PyPI, wiki) só com decisão explícita do dono
  para aquela ação e aquele número de versão. Merge, aprovação de desenho
  ou escolha de versão não são ordem de lançamento.
