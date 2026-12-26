# Skills do ultra-core e dos programas ultra

Camada curta e acionável para acelerar atualizações sem reler a memória
inteira do projeto a cada fatia. Não substitui o [SKILL.md da raiz](../SKILL.md)
(memória longa: histórico, decisões datadas e registro de alterações),
o [README](../README.md) nem o [CHANGELOG](../CHANGELOG.md): quando algo
aqui divergir do código, o código vence e esta pasta deve ser corrigida
na mesma fatia.

## Skills desta pasta

- [ultra-compartilhado](ultra-compartilhado/SKILL.md) - regras comuns a
  qobuz-dl-ultra, tidal-dl-ultra, deezer-dl-ultra e ultra-core: paridade,
  design unificado, Atalho, fila única, tags/COMMENT, letras, capa Apple,
  qualidade real, demora, a-Shell, CI/Ruff/Codecov/devin, gates de merge
  e publicação, release, wiki e segredos. É a fonte única do que é comum;
  os programas apontam para cá em vez de copiar.
- [ultra-core](ultra-core/SKILL.md) - o núcleo em si: arquitetura de
  `ultra_core/`, orquestrador `udl`/`ultra-dl`, fila, pool, letras, tags,
  biblioteca, UI e como validar uma mudança no núcleo sem quebrar os
  programas que o consomem.

## Skills dos programas irmãos

- [qobuz-dl-ultra](https://github.com/kaduvercosa/qobuz-dl-ultra/blob/master/skills/qobuz-dl-ultra/SKILL.md)
- [tidal-dl-ultra](https://github.com/kaduvercosa/tidal-dl-ultra/blob/master/skills/tidal-dl-ultra/SKILL.md)
- [deezer-dl-ultra](https://github.com/kaduvercosa/deezer-dl-ultra/blob/main/skills/deezer-dl-ultra/SKILL.md)

O amazon-music-ultra está fora do foco atual e não tem pasta `skills/`
nesta fatia; o limite dele (credencial Widevine `.wvd` para Ultra HD)
está registrado na skill compartilhada, sem prometer contorno.

## Como usar numa atualização

1. Leia a skill do repositório que vai mudar e a
   [ultra-compartilhado](ultra-compartilhado/SKILL.md).
2. Confira no código o que a skill afirma (comando, flag, chave de config,
   módulo) antes de confiar: skill desatualizada é defeito, corrija junto.
3. Ao terminar, atualize a skill afetada, o SKILL.md da raiz (registro de
   alterações), README/docs quando visível ao usuário e o CHANGELOG na
   seção ainda não lançada, sem anunciar como lançado o que não saiu.
