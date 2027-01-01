# udl — orquestrador único (qobuz-dl-ultra + tidal-dl-ultra + deezer-dl-ultra)

Um comando só para os três programas. O `udl` reconhece pela URL qual
programa usar e repassa comandos e flags fiéis ao programa instalado.
Ele não baixa nada por conta própria: quem baixa continua sendo o
qobuz-dl-ultra, o tidal-dl-ultra ou o deezer-dl-ultra, com login,
config e biblioteca próprios.

> Estado: a 0.10.9 está preparada na `master`, ainda sem tag/release.
> O PyPI serve a 0.10.8, que já reconhece e roteia Deezer,
> incluindo fila, Atalho, nome e retry. A 0.10.9 limita o prazo
> da busca de nome da fila ao orçamento concedido (#109) e traz
> a auditoria semanal compartilhada e as letras LRC/Neutron do
> núcleo; não muda o contrato de integração do `udl`.

O comando mora no ultra-core como entry point opcional
(`udl`/`ultra-dl`): os três programas já dependem do núcleo, então o
comando chega junto, sem repositório nem pacote novo. Importar a
biblioteca (`import ultra_core`) não carrega a CLI. Sem o entry
point no PATH (por exemplo, no a-Shell antes de reinstalar o pacote
editável), `python3 -m ultra_core` abre a mesma CLI, com os mesmos
comandos, flags e códigos de saída do `udl`.

## Home inicial / ajuda completa

Sem argumentos ou com `--help`/`-h` (no `udl`, no `ultra-dl` e no
`python3 -m ultra_core`), o orquestrador abre a ajuda completa no
desenho da família (a home completa está no PyPI desde a 0.10.7;
a 0.10.9 não altera a CLI): logo em bloco `ULTRA`/`CORE` em `accent_color`, a
versão (`ultra-core vX.Y.Z`) em cinza logo abaixo,
`Uso: udl [FLAGS] COMANDO [ARGUMENTOS]...`, **Início rápido**,
**Comandos**, **Modos compartilhados** (todos, não só
tags/lyrics/library), **Subcomandos** (fila/config/completion/
hooks, com aliases), **Flags globais** e flags por contexto
(download/fila, busca/doctor, config/portas leves) e **Dicas** —
nenhum comando, subcomando, alias ou flag do orquestrador fica
escondido, cada item com descrição concisa e uso curto, provado por
teste de inventário parser x ajuda. As portas leves
(`python3 -m ultra_core.fila`, `report_viewer`) têm `--help`
próprio em pt-BR, com toda flag/posicional descrito.

Só comandos/flags e rótulos antes de `:` levam `accent_color` (o
logo é a marca); explicações, bordas e títulos ficam na cor padrão
do terminal, com separação entre itens. Com `NO_COLOR` ou saída sem
TTY não sai ANSI nenhum e o texto continua legível. Em terminal
estreito (37–40 colunas inclusive) o logo em bloco ainda cabe e os
painéis quebram dentro da largura, sem última coluna; abaixo disso
o logo degrada para o texto `ULTRA-CORE`. Nos comandos próprios do
orquestrador (`rotear`, `doctor`, `config`, `fila`, `adicionar`,
`retry`, `completion`, `hooks`, `update`, `perfil`), `-h`/`--help`
também abre esta home em vez de executar a ação — pedir ajuda nunca
apaga a fila; argumento inesperado em `fila listar|baixar|limpar` é
erro de uso. Nos comandos de repasse/compartilhados, `--help` é do
programa irmão e vai fiel quando o destino é conhecido (`--em`,
URL ou `programa_padrao`); sem destino, `udl tags --help` abre
esta home em vez de erro de uso — pedir ajuda nunca é erro.

## Uso

```text
udl https://www.qobuz.com/album/...        # baixa pelo qobuz-dl-ultra
udl https://tidal.com/album/.../u          # baixa pelo tidal-dl-ultra
udl https://tidal.com/browse/mix/...       # mix do Tidal: idem (desde a 0.10.2)
udl dl <url-qobuz> <url-tidal> <url-deezer> --multi-tags
udl dl @lista.txt                          # um link por linha
udl search artista álbum                   # pergunta Qobuz/Tidal/Deezer/Todos
udl search artista --em tidal              # busca direto no Tidal
udl comparar artista álbum                 # busca nos três
udl qobuz config show                      # repasse fiel ao qdl
udl tidal doctor                           # repasse fiel ao tdl
udl tags pasta --em tidal                  # modo compartilhado escolhido
udl doctor                                 # diagnóstico dos três
udl rotear <url|id|isrc>                   # só mostra para onde iria
```

Na busca sem `--em`, um painel pergunta **Buscar onde?**
(1 Qobuz, 2 Tidal, 3 Deezer, 4 Todos); `comparar` busca nos três diretamente. O termo
vai posicional ao Tidal e ao Deezer; ao Qobuz não vai, porque o `search` dele é
interativo e não aceita termo posicional -- só as flags dele
(`-l/-sd/-sq/--filter-label`) são repassadas, e o painel avisa para
digitar o termo na tela do Qobuz. Ao Deezer, `--type` vira
`--tipo` e `-l` vira `--limit` (são os nomes que o `search` dele
aceita); flag só do Qobuz não vai aos outros.

Flags depois das URLs são do programa do link e vão repassadas sem
interpretação. Flags do orquestrador: `--em qobuz|tidal|deezer|ambos`
(sem valor, vazio ou inválido é erro nomeado, sem delegar),
`--simular` (imprime o comando que rodaria, sem executar) e
`--perfil NOME`/`--perfil=NOME` antes do comando — nos modos
compartilhados (`tags` inclusive) o perfil também vai ao programa
dono, p/ a sessão/config ser a do perfil; perfil explícito
digitado ou nas `flags_<programa>` vence sem duplicar. Depois de
`--`, tudo é posicional do programa (o `--perfil` repassado entra
antes dele). Modo compartilhado que não baixa (`tags`, `lyrics`,
`organize`, `login`...) não roda no Atalho: `--atalho`/
`--atalho-json` nele é recusa limpa pedindo o terminal, sem
pergunta pendurada no Long Command, sem canal de progresso aberto
sem banner e sem progress falso; `--atalho` vale p/ `dl`,
`fila baixar`, `retry` e os compartilhados que baixam
(`sync-playlist`, `import-playlist`, `sync-favorites`, `lucky`).
No repasse direto (`udl tidal tags pasta --atalho`) o canal do pai
também não abre: repasse fiel, o dono recusa/responde como no
direto dele. `udl tags` corrige pasta já baixada: link no lugar
da pasta é recusa nomeada, não posicional repassado.

## Roteamento: só o inequívoco vai sozinho

| Referência | Rota |
| :--- | :--- |
| URL `qobuz.com`/`play.`/`open.`/`www.` | qobuz-dl-ultra |
| URL `tidal.com`/`listen.`/`www.` (inclusive sufixo `/u`) | tidal-dl-ultra |
| URL `deezer.com`/`www.`/`open.`, link curto `link.deezer.com`/`deezer.page.link`/`dzr.page.link` e `deezer://track/<id>` do app | deezer-dl-ultra |
| `qobuz:<id>` / `tidal:<id>` / `deezer:<id>` | programa do prefixo, ID repassado pelado |
| ISRC | pode existir nos três: pede `--em` ou `isrc_padrao` no config |
| ID pelado | pode existir nos três: pede prefixo, `--em` ou `id_padrao` |

Nada de chute: referência ambígua é erro claro pedindo a escolha.

## Fila única compartilhada (udl + Qobuz + Tidal + Deezer)

Adicionar, listar, nome, repetir, limpar, remover, baixar e retry
enxergam exatamente os mesmos itens, não importa a porta (`udl
fila`, `qobuz-dl fila`, `tidal-dl fila`, `deezer-dl fila` ou o
módulo leve `python3 -m ultra_core.fila`, sem login aqui, que
aceita links do Qobuz, Tidal e Deezer roteando pelo host --
inclusive link curto do Deezer, com etiqueta `[ DEEZER · LINK ]`
até o dono resolver o destino). Cada item sabe qual programa é
dono do link e com qual perfil foi adicionado (perfil não cria
fila separada: fica gravado no item). Quem consome delega cada
link ao programa dono no contrato de sessão JSON compartilhada
(`--atalho-json`); o Deezer detalha por faixa (`baixadas`/
`existentes`/`falhas`/`itens` com `estado`), e o núcleo agrega
no mesmo resumo total único em texto puro do Atalho, com a faixa
que faltou e o motivo no parcial.

```text
udl fila adicionar <url> [url...] [flags]
udl adicionar <url> [url...] [flags]  # atalho solto (add idem; ultra-dl idem)
python3 -m ultra_core adicionar "LINK"  # mesma porta, sem entry point
udl fila listar
udl fila nome <url>
udl fila repetir      # devolve os que falharam (não baixa)
udl retry             # baixa de novo só o que faltou/falhou
udl retry 2           # só o 2º falho da lista
udl retry --simular   # lista o que tentaria, sem baixar
udl retry --atalho    # retry no Atalho do iOS (Long Command, texto puro)
udl fila limpar [tudo|pendentes|falhos]
udl fila baixar       # esvazia a fila (rodar é apelido antigo)
udl fila remover 2
udl dl --atalho @fila # baixar no Atalho do iOS (Long Command)
udl dl --atalho <url> [<url>...] # direto: resumo total único, fila intocada
udl dl <url> @fila    # link direto primeiro, depois a fila
python3 -m ultra_core.fila adicionar "LINK"   # Atalho rápido (add idem)
```

Nome ao adicionar/listar/nomear, por qualquer porta (inclusive a
solta `adicionar`/`add`, que é o mesmo `fila adicionar`: mesma
fila, `--perfil` global, `--em` e flags guardadas no item): sem cache e
sem trecho legível no link (`play.qobuz.com/album/<id>`), o núcleo
pergunta `Artista — Título` ao módulo leve do programa dono
(pipx em ambiente separado: reserva `<dono> fila nome` capturada;
prazo de 4 s por consulta, orçamento de 8 s por comando) e grava
o nome real no `nomes.json` compartilhado; slug é só exibição.
Sem o dono/rede, degrada p/ tipo+id com `Sem o nome: <motivo
curto>` em texto puro, sem travar a fila nem inventar nome
(`ULTRA_DL_FILA_REDE=0` desliga a consulta).

Quem consome esvazia a fila inteira na ordem global de chegada, um
link por vez (anel cumulativo na rodada, nunca zerando entre
links -- ver abaixo; `Fila i/N` no título do banner só
quando a rodada tem mais de 1 link -- desenho de 32 caracteres),
baixando os próprios e delegando os do outro programa ao dono em
sessão externa do Atalho: ambiente `ULTRA_DL_FILA_SESSAO=1`,
`ULTRA_DL_FILA_POSICAO=i/N`, `ULTRA_DL_FILA_EXECUTADOS=i/N`
(posição na rodada executada: `retry 1` com 2 falhas manda
posição `1/2` p/ o título e executados `1/1` p/ o `--done`;
dono novo sem canal/SEM_DONE só suprime o fechamento com
executados `i < N` e, sem o sinal de consumidor antigo, fecha
em vez de pendurar o banner -- no multi-item antigo fecha entre
itens e o próximo reabre com as telas dele),
`ULTRA_DL_FILA_SEM_DONE=1` (quem consome é dono do banner e fecha
só no fim da rodada; o delegado não manda `--done` no meio --
consumidores irmãos sem canal de arquivo usam o mesmo sinal).
Banner aberto sempre fecha exatamente uma vez em qualquer saída
(erro de sintaxe/validação, dry-run/simulação tardia, exceção,
ajuda tardia), sem fechar o banner do pai delegado; dry-run
detectável antes não abre, tardio fecha sem telas, resumo mantido.
Ajuda/versão global antes do subcomando no repasse (`udl deezer
--help dl --atalho LINK`, `--version`, abreviações `--he`/`--vers`
do qobuz/tidal) é pedido terminal do dono e não abre banner;
`--help` depois do `dl` segue vetado e termo depois do `--` é dado
(o dono escreve cada tela `progress ...` nesse arquivo e quem
consome -- primeira thread do processo, a única que o ios_system
do a-Shell registra -- reemite no banner na ordem, com piso de
anel e heartbeat de 2 s sem tela nova; da thread do filho o
comando nativo se perdia e o banner ficava em 0% até o timeout),
`<PROGRAMA>_DL_ATALHO=1` (protocolo novo, coordenado com os PRs
dos programas donos e ainda não publicado no PyPI: dono antigo,
sem o arquivo, degrada p/ o heartbeat do pai) e, com mais de 1
link na rodada,
`ULTRA_DL_FILA_ANEL=feito/total` -- a base cumulativa do anel do
Atalho (desde a 0.10.3 publicada no PyPI):
o anel nunca zera entre links da fila/direto/retry, porque o
a-Shell guarda o maior `done` do `progress` e rejeita menor
(era o timeout do álbum pelo Atalho). O denominador nasce com
reserva de 20 faixas por link não descoberto (estável, fração
sem recuar sem consumir a reserva dos pendentes -- numerador
e denominador calculados juntos, sem fechar 100% com link por
baixar) e quem consome adota o total final do anel do
delegado (JSON interno `anel.feito/total`) como piso do próximo
link, com defesa de piso/fração do já enviado. Heartbeat/
"processando a fila" é só do Atalho (banner), nunca do terminal.
Comando `<programa> dl LINK [flags do
item] [--perfil NOME] --atalho --atalho-json`. O dono prefixa o
banner com `Fila i/N ·` (só com mais de 1 link), suprime o resumo
do link e devolve a linha JSON para quem consumiu agregar no
resumo final único, com o programa em cada item
(`[ QOBUZ · ÁLBUM ]`, `[ TIDAL · PLAYLIST ]`, `[ TIDAL · MIX ]`, `[ DEEZER · ÁLBUM ]`,
`[ LINKS QUE FALHARAM ]`). No modo Atalho o JSON é canal interno
capturado sempre (o resultado devolvido é só o resumo total da
fila em texto puro, sem barra/aviso/log intermediário em
stdout/stderr, qualquer que seja o tipo de conteúdo) e é lido
mesmo com código de saída 1: parcial aparece como
`⚠ Parcial · 12/13 faixas` com nome, faixa que faltou e motivo
curto -- nunca `saiu com código 1` nem só o ID (nome: JSON do dono
> `nomes.json` > nome aprendido gravado no item > ID com motivo).
Item parcial vai para `.falhou`: `udl retry` baixa só o que faltou e
as prontas são puladas. As telas do banner (≤ 32 caracteres)
moram em `ultra_core/atalho.py` para os três programas: com
evento real de etapa, o progresso é escalonado igual ao terminal
(`[01/10] Blue Moon - Download/Capa/Letra/LRCRED - sincronizada/
Tags/Pronta ✓`, nome cortado com `…`, etapa inteira, um evento
com buffer ordenado por item na ordem total no paralelo --
etapas completas de um item antes das do próximo, numeração
geral no misto, 1 s por tela, sem intercalar e sem descartar/
coalescer etapa, Pronta/Falha na ordem do item; `%` só no
anel). Quem exibe no banner é quem consome (partida já na
importação pela porta do udl, fases carregando/configuração/
preparando/delegando, telas do dono reemitidas do arquivo de
progresso sem atraso, heartbeat sem tela nova e `--done` só no
fim da rodada): o núcleo não intercala tela própria por cima
do buffer do dono nem zera o anel cumulativo (progresso
escalonado desde a 0.10.4 publicada no PyPI em 2026-12-25;
buffer ordenado na 0.10.5 publicada no PyPI em 2026-12-25;
a 0.10.6 publicada traz formato/local das letras). Sem evento de etapa, vale a rotação de 2,5 s com
progresso como tela-casa, nome com corte no meio, etapa de mapa
curto, sequencial com faixa atual + % e paralelo com agregado/em
voo por fase/última pronta rotulada. Heartbeat/"processando a
fila" é só do Atalho, nunca do terminal. Um consumidor só por vez (marca `ativo`
compartilhada, válida por 30 s): se outro já está rodando, o comando
avisa `Outro download da fila já está rodando` e sai; link
adicionado durante a rodada entra na mesma rodada. Item que falha
vai para `.falhou` com o motivo e a rodada segue; Ctrl+C devolve o
link atual à fila. Programa dono não instalado: o item falha com a
instrução de instalação e os demais seguem.

**Download direto no Atalho** (`udl dl --atalho LINK`, desde a
0.10.0 publicada no PyPI; forma sem `dl` -- `udl --atalho LINK`
ou `udl LINK --atalho` -- reconhece na partida toda referência
válida do roteador: host sem esquema, app link, prefixo
`programa:<id>`, `@fila` e ISRC/ID com `--em`/padrão do config): sem `@fila`, o `--atalho` pode vir
antes, entre ou depois dos links, misto Qobuz+Tidal+Deezer inclusive, e o
resultado é **um resumo total único** em texto puro com
`Artista — Título` em sucesso, parcial, falha e já existia
(ex.: `✓ [ TIDAL · ÁLBUM ] Artista — Disco · 13/13 prontas · 13
novas`), com prontas/total, novas, já estavam, falhas, duração e
todos os nomes de playlist/mix/artista -- nunca um resumo por programa.
O direto **não consome pendentes** da fila: sucesso não enfileira,
falha/parcial registra `.falhou` (sem duplicar o mesmo pedido:
link+perfil+flags; mesmo link com outro perfil/flags é pedido
distinto e ganha item próprio) para
`udl retry` baixar só o que faltou, com perfil/flags do pedido
preservados; `--simular` lista sem baixar nem consumir; programa
ausente/quebrado vira bloco de falha com a instrução de
instalação/reparo dentro do resumo (nunca stderr solto no Atalho) e
os demais links seguem. O `udl retry` sem `--perfil` usa a config do perfil gravado no
item (executável e flags extras dele) p/ delegar, validar,
diagnosticar e simular. Playlist/mix/artista sem nome próprio no
JSON preserva o nome conhecido (o álbum de dentro, mesmo único,
não vira nome da coleção no cache/resumo) e login expirado traz
`udl login --em <programa>` antes da recomendação de retry, sem
duplicar instrução entre motivo do dono e erro gravado; com perfil
efetivo o comando é `udl --perfil <nome> login --em <programa>`
(executável e sessão do perfil, igual ao retry que volta a ele). Banner `Download i/N ·` só com mais de 1
link (`ULTRA_DL_FILA_MODO=direto` p/ o dono); código 0 com JSON
dizendo que faltou -- inclusive só contagens conhecidas de
prontas abaixo do total (contagem completa, ou falta comprovada
dentro de um álbum da playlist mesmo com outro item sem
contagem), sem `ok: false`/`falhas`/`faltaram` -- conta como
parcial/falha registrável p/ retry, não sucesso; soma parcial
(item de playlist sem contagem) não marca concluída como falha,
e prontas sem contagem completa são limite inferior ("pelo
menos X prontas", nunca fração falsa nem falha total). Item sem perfil
baixado numa rodada `--perfil <nome>` delega com esse perfil
(mesmo destino efetivo do pedido com o perfil gravado: executa
uma vez no perfil, nenhum pedido some sem executar). No
terminal, sem `--atalho`, nada muda: repasse rico agrupado por
programa. Com `@fila`, links diretos primeiro e depois a fila
inteira, resumo único da fila.

**Retry** (`udl retry`, desenho aprovado em 2026-12-23) é o passo
seguinte do parcial/falha: pega só os `.falhou` (parcial e falha
total) na ordem original, um por vez, delegando ao dono com o
perfil do item e ambiente `ULTRA_DL_FILA_MODO=retry` +
`ULTRA_DL_FILA_POSICAO=i/N` (posição entre os falhos; o dono
prefixa o banner com `Retry i/N ·`, telas de no máximo 32
caracteres, e pula as prontas pela verificação já-existe dele --
arquivo apagado depois volta a baixar). Pendentes não são tocados.
Completou, o item sai da fila; faltou/falhou de novo, continua
`.falhou` atualizado com a falta e o motivo real em pt-BR e
tentativas incrementadas: o JSON parcial do dono (`--atalho-json`,
canal interno capturado) é lido mesmo com código 1, o nome
aprendido e o parcial ficam gravados no item (vazio nunca apaga) e
o resumo mostra nome, nunca só ID nem "saiu com código 1". Uma
passada por item/comando, sem loop infinito; se ainda faltar, o
resumo diz para rodar `udl retry` de novo depois. Sem falha
nenhuma: `Nenhuma falha para repetir.` e código 0. Login expirado
ou programa dono ausente: o item fica falho com a instrução e os
outros seguem; outro consumidor ativo: avisa e sai sem mexer;
Ctrl+C devolve o item atual a falho, sem perder os demais. Resumo
final é só o resumo total do retry em texto puro no Atalho
(sem barra/aviso/log intermediário em stdout/stderr;
`✓ Retry · 13/13 faixas` e um bloco por item,
ex.: `[ TIDAL · ÁLBUM ] ✓ KATSEYE — WILD · 1 nova · 12 já
estavam`), no terminal e no Atalho; o resumo de parcial/falha do
baixar indica o retry. `repetir` continua existindo (só devolve
para pendente, sem baixar), mas o resumo parou de indicá-lo. Nas
portas dos irmãos, `qobuz-dl retry`/`tidal-dl retry`/`deezer-dl
retry` fazem o mesmo sobre a mesma fila (nativo no próprio,
delegando o dos outros), com
o consumidor de falhos sync/async de `ultra_core.fila`.

A fila mora em `<config ultra-dl>/fila`, um arquivo por item
(`.link`/`.andamento`/`.falhou`, JSON com link, programa, perfil,
flags, tentativas, erro, criado_em e o nome aprendido quando
houve), com a marca `ativo` e o cache
`nomes.json` compartilhados. `ULTRA_DL_FILA_DIR` muda o lugar para
todos de uma vez; as variáveis antigas `QOBUZ_DL_FILA_DIR`/
`TIDAL_DL_FILA_DIR`/`DEEZER_DL_FILA_DIR` apontam para o mesmo lugar.

Na primeira execução, as filas antigas (`fila.json` do udl, as
pastas `fila/` do Qobuz e do Tidal e o `fila.json` do Deezer na
pasta de config dele -- `Documents/.deezer-dl-ultra` no iOS,
`~/.config/deezer-dl-ultra` fora dele, perfis inclusive) são fundidas
na fila única na ordem original de chegada, preservando pendentes,
falhos, flags, tentativas e perfis; link repetido entra uma vez só,
na posição mais antiga, e `.andamento` órfão volta a pendente. As
pastas antigas ficam como backup com marca de migradas. A migração
só roda sem consumidor ativo, é idempotente e, se uma versão antiga
ainda gravar na fila velha, a próxima leitura importa só os itens
novos.

## Configuração e perfis

Pasta nativa de cada sistema: `Documents/.ultra-dl` no iOS/a-Shell,
`%APPDATA%\ultra-dl` no Windows, `~/Library/Application
Support/ultra-dl` no macOS, `~/.config/ultra-dl` no Linux (XDG) e no
Termux. O legado `~/.config/ultra-dl/config.ini` migra uma vez sem
perda (origem fica). `ULTRA_DL_CONFIG_DIR` manda em tudo. Só
preferências de roteamento, nunca credencial. Backup sem segredos:
`udl config backup [destino]`.

```text
udl config show
udl config set isrc_padrao tidal
udl config set programa_padrao qobuz
udl config set flags_tidal --multi-tags
udl config set --perfil casa programa_padrao tidal
udl --perfil casa tags pasta
```

Chaves: `accent_color`, `programa_padrao`, `isrc_padrao`,
`id_padrao`, `executavel_qobuz`, `executavel_tidal`,
`executavel_deezer`, `flags_qobuz`, `flags_tidal`, `flags_deezer`
(flags extras anexadas a toda chamada daquele programa),
`notificar` (`true` liga a notificação de fim de fila, opt-in).

## Como o programa irmão é encontrado

1. `executavel_qobuz`/`executavel_tidal`/`executavel_deezer` do config;
2. `ULTRA_DL_QOBUZ_CMD`/`ULTRA_DL_TIDAL_CMD`/`ULTRA_DL_DEEZER_CMD` do ambiente;
3. `qdl`/`qobuz-dl` ou `tdl`/`tidal-dl` ou `dzdl`/`deezer-dl` no PATH;
4. módulo Python instalado (`python -m qobuz_dl`/`tidal_dl`/`deezer_dl`, editável
   registrado inclusive), caminho do a-Shell quando o script de entrada não
   está no PATH;
5. último recurso igual para os três: clone validado irmão do clone do
   ultra-core (`<pai do ultra-core>/<programa>-dl-ultra`) ou em
   `~/<programa>-dl-ultra`, porque no a-Shell eles vivem como clones
   editáveis lado a lado, sem PATH nem módulo registrado. O clone só vale
   com `pyproject.toml` (nome do pacote em `[project]`) e os marcadores
   `<modulo>/__init__.py`, `__main__.py` e o módulo leve de fila
   (`auxiliares/fila.py` no qobuz/tidal, `fila.py` no deezer); nunca a
   pasta atual. O filho (sonda e execução, direto/fila/Atalho/retry/nome/
   doctor) roda `python -m <modulo>` com `PYTHONPATH` = clone + raiz do
   ultra-core, então funciona sem instalação editável registrada, igual
   ao instalado em toda porta. Explícito, PATH e módulo instalado
   continuam vencendo o clone, e explícito quebrado não cai para ele.

No Windows, nome sem extensão só casa via `PATHEXT`: um arquivo
pelado `qdl`/`tdl` não sombreia mais o `qdl.exe`/`tdl.exe` (PR #36;
caminho explícito configurado continua aceito). A detecção do módulo
usa `find_spec` com guarda: `__spec__` None conta como não
instalado, sem traceback.

## Programa não instalado

Se o programa do link não estiver instalado, o `udl` avisa nomeando o
programa e o dispositivo detectado, e mostra o comando literal para
baixar naquele aparelho. O aviso aparece no download, na busca, no
`udl rotear`, no `udl doctor` (com o dispositivo detectado e um painel
de instalação por programa faltante), na home e ao adicionar à fila.
Um programa ausente nunca bloqueia o outro: num lote misto, o grupo
instalado baixa e só o grupo ausente falha, com o aviso.

| Dispositivo | Instalar (exemplo qobuz) |
| :--- | :--- |
| iOS/a-Shell | `pip install -U qobuz-dl-ultra` |
| Android/Termux | `pkg install python`, depois `pip install -U qobuz-dl-ultra` |
| Windows | `py -m pip install -U qobuz-dl-ultra` |
| macOS | `python3 -m pip install -U qobuz-dl-ultra` |
| Linux | `python3 -m pip install --user -U qobuz-dl-ultra` (ou `pipx install qobuz-dl-ultra`) |

Para o tidal, troque o pacote por `tidal-dl-ultra`. O Deezer ainda
não está no PyPI: nenhum aviso manda `pip install deezer-dl-ultra`;
sem clone reconhecido, o aviso aponta deixar o clone em
`~/deezer-dl-ultra` ao lado do ultra-core (ou apontar
`executavel_deezer`), e o `.falhou` grava esse próximo passo com
`udl retry`. Depois de instalar, confira com `udl doctor` -- ele
mostra a origem de cada programa (`configurado`/`path`/`modulo`/
`clone`, com a pasta do clone). Clone editável ao lado do ultra-core
ou em `~/<programa>-dl-ultra` também é reconhecido sozinho. Se o
programa já estiver instalado fora do PATH, aponte com
`udl config set executavel_qobuz <caminho>` (ou
`executavel_tidal`/`executavel_deezer`).

## Novidades sugeridas (não implementadas)

- `udl sync-favorites --em ambos` já funciona pelo repasse; falta
  deduplicar entre catálogos por ISRC na biblioteca comum.
- Comparação de qualidade real do mesmo álbum nos três antes de
  baixar (exige os programas exporem inspeção em JSON).
- Histórico unificado de downloads a partir dos `.report.json` dos
  programas, que já têm o mesmo formato.


## Programa instalado, mas quebrado

Se o programa da URL está instalado mas falha ao importar
(dessincronia com o ultra-core, em modo editável ou não), o `udl`
avisa nomeando o erro e como atualizar programa e núcleo juntos,
sem traceback cru e sem bloquear os outros programas no lote misto. O
`udl doctor` mostra esse estado. A dica de reparo editável cita o
interpretador do dispositivo quando o Python do irmão é
desconhecido (PR #36): `py -m pip` no Windows (na forma do shell,
PowerShell inclusive), `python3 -m pip` no macOS/Linux, o
interpretador atual em venv; `pip` pelado só no a-Shell/Termux, que
têm pip próprio.

## Doctor, completion, hooks e fila com retry

- Antes de delegar download/fila/retry (e no `cleanup`
  compartilhado, como força), o `udl` varre a lixeira do
  a-Shell/iOS (`ultra_core.lixeira`, incluída na 0.10.7 publicada):
  fora do iOS é no-op; no terminal humano, linha concisa só quando
  libera algo (aviso antes se o volume é grande); Atalho/JSON/
  `--quiet` nunca recebem a linha e `--dry-run` nunca apaga.
  Chaves no config do orquestrador: `trash_auto_clean`,
  `trash_retention_days`, `trash_max_size_mb`.
- `udl doctor [--completo] [--json] [--fix] [--dry-run] [--quiet]`:
  dispositivo, Python, config,
  downloads padrão, cache, terminal e os três programas, cada um com
  a origem da resolução (`origem`/`clone` no JSON; `clone em
  ~/<programa>-dl-ultra` no painel/home/rotear); `--json` entrega
  estruturado, o item **Lixeira** mostra tamanho/itens/regra e o
  que liberou (objeto `trash` no JSON; `--fix` força a varredura
  ignorando o throttle de 24h, `--dry-run` só simula) e
  `--completo` roda o doctor de cada programa (pela
  rota clone inclusive). `udl update --check` não consulta o PyPI
  pelo Deezer, que ainda não está lá.
- `udl completion bash|zsh|fish|powershell`: PowerShell sai como
  `Register-ArgumentCompleter` para colar no `$PROFILE`.
- `udl hooks exemplos`: hook por shell (PowerShell/CMD/bash/Termux),
  caminho sempre por variável de ambiente.
- `udl fila baixar --tentativas N --espera SEGUNDOS` (apelido
  `rodar`): retry com backoff exponencial; falha registra
  tentativas/erro e o item fica como `.falhou` para o `repetir`.
- SIGTERM/SIGINT são repassados ao programa irmão (sai 143/130).
  Desde a 0.10.2 publicada, ao sair
  do bloco de sinais o handler anterior -- callable, `SIG_DFL`
  ou `SIG_IGN` -- é restaurado só se ainda for o instalado pelo
  bloco; troca feita dentro do bloco não é atropelada.
  Filho morto por sinal entrega `128 + sinal` (143/137), nunca
  código de saída negativo; sinal só no filho não cancela o lote
  nem a fila (PR #36).
