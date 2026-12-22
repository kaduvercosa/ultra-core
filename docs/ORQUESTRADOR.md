# udl — orquestrador único (qobuz-dl-ultra + tidal-dl-ultra)

Um comando só para os dois programas. O `udl` reconhece pela URL qual
programa usar e repassa comandos e flags fiéis ao programa instalado.
Ele não baixa nada por conta própria: quem baixa continua sendo o
qobuz-dl-ultra ou o tidal-dl-ultra, com login, config e biblioteca
próprios.

O comando mora no ultra-core como entry point opcional
(`udl`/`ultra-dl`): os dois programas já dependem do núcleo, então o
comando chega junto, sem repositório nem pacote novo. Importar a
biblioteca (`import ultra_core`) não carrega a CLI. Sem o entry
point no PATH (por exemplo, no a-Shell antes de reinstalar o pacote
editável), `python3 -m ultra_core` abre a mesma CLI, com os mesmos
comandos, flags e códigos de saída do `udl`.

## Home inicial

Sem argumentos ou com `--help`/`-h` (no `udl`, no `ultra-dl` e no
`python3 -m ultra_core`), o orquestrador abre a mesma tela inicial
dos programas irmãos: logo em bloco `ULTRA`/`CORE` em
`accent_color`, a versão (`ultra-core vX.Y.Z`) em cinza logo abaixo,
`Uso: udl [FLAGS] COMANDO [ARGUMENTOS]...`, o painel **Início
rápido** (`udl dl <url>` reconhecendo Qobuz/Tidal pela URL,
`udl doctor`, `udl rotear <url>` e `udl search <termo>`), os
**Comandos**, as **Flags globais** e as **Dicas** — onde entra o
estado dos dois programas (instalado/não instalado), o perfil ativo
quando há um, o caminho `python3 -m ultra_core` e o repasse de flags
depois das URLs.

Só comandos e rótulos antes de `:` levam `accent_color` (o logo é a
marca); explicações, bordas e títulos ficam na cor padrão do
terminal. Com `NO_COLOR` ou saída sem TTY não sai ANSI nenhum e o
texto continua legível. Em terminal estreito (40 colunas inclusive)
o logo em bloco ainda cabe e os painéis quebram dentro da largura;
abaixo disso o logo degrada para o texto `ULTRA-CORE`. Nos comandos
próprios do orquestrador (`rotear`, `doctor`, `config`, `fila`,
`completion`, `update`), `-h`/`--help` também abre esta home em vez
de executar a ação — pedir ajuda nunca apaga a fila; argumento
inesperado em `fila listar|rodar|limpar` é erro de uso. Nos comandos
de repasse/compartilhados, `--help` é do programa irmão e vai fiel.

## Uso

```text
udl https://www.qobuz.com/album/...        # baixa pelo qobuz-dl-ultra
udl https://tidal.com/album/.../u          # baixa pelo tidal-dl-ultra
udl dl <url-qobuz> <url-tidal> --multi-tags
udl dl @lista.txt                          # um link por linha
udl search artista álbum                   # pergunta Qobuz/Tidal/Ambos
udl search artista --em tidal              # busca direto no Tidal
udl comparar artista álbum                 # mesma busca nos dois
udl qobuz config show                      # repasse fiel ao qdl
udl tidal doctor                           # repasse fiel ao tdl
udl tags pasta --em tidal                  # modo compartilhado escolhido
udl doctor                                 # diagnóstico dos dois
udl rotear <url|id|isrc>                   # só mostra para onde iria
```

Na busca sem `--em`, um painel pergunta **Buscar onde?**
(1 Qobuz, 2 Tidal, 3 Ambos); `comparar` busca nos dois direto. O termo
vai posicional ao tidal; ao qobuz não vai, porque o `search` dele é
interativo e não aceita termo posicional -- só as flags dele
(`-l/-sd/-sq/--filter-label`) são repassadas, e o painel avisa para
digitar o termo na tela do Qobuz.

Flags depois das URLs são do programa do link e vão repassadas sem
interpretação. Flags do orquestrador: `--em qobuz|tidal|ambos`,
`--simular` (imprime o comando que rodaria, sem executar) e
`--perfil NOME` antes do comando. Depois de `--`, tudo é do programa.

## Roteamento: só o inequívoco vai sozinho

| Referência | Rota |
| :--- | :--- |
| URL `qobuz.com`/`play.`/`open.`/`www.` | qobuz-dl-ultra |
| URL `tidal.com`/`listen.`/`www.` (inclusive sufixo `/u`) | tidal-dl-ultra |
| `qobuz:<id>` / `tidal:<id>` | programa do prefixo, ID repassado pelado |
| ISRC | existe nos dois: pede `--em` ou `isrc_padrao` no config |
| ID pelado | pode ser dos dois: pede prefixo, `--em` ou `id_padrao` |

Nada de chute: referência ambígua é erro claro pedindo a escolha.

## Fila unificada

```text
udl fila adicionar <url> [url...] [flags]
udl fila listar
udl fila rodar        # item que falha continua na fila
udl fila remover 2
udl fila limpar
```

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
`id_padrao`, `executavel_qobuz`, `executavel_tidal`, `flags_qobuz`,
`flags_tidal` (flags extras anexadas a toda chamada daquele programa),
`notificar` (`true` liga a notificação de fim de fila, opt-in).

## Como o programa irmão é encontrado

1. `executavel_qobuz`/`executavel_tidal` do config;
2. `ULTRA_DL_QOBUZ_CMD`/`ULTRA_DL_TIDAL_CMD` do ambiente;
3. `qdl`/`qobuz-dl` ou `tdl`/`tidal-dl` no PATH;
4. módulo Python instalado (`python -m qobuz_dl`/`tidal_dl`), caminho
   do a-Shell quando o script de entrada não está no PATH.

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

Para o tidal, troque o pacote por `tidal-dl-ultra`. Depois de
instalar, confira com `udl doctor`. Se o programa já estiver
instalado fora do PATH, aponte com
`udl config set executavel_qobuz <caminho>` (ou `executavel_tidal`).

## Novidades sugeridas (não implementadas)

- `udl sync-favorites --em ambos` já funciona pelo repasse; falta
  deduplicar entre catálogos por ISRC na biblioteca comum.
- Comparação de qualidade real do mesmo álbum nos dois antes de
  baixar (exige os programas exporem inspeção em JSON).
- Histórico unificado de downloads a partir dos `.report.json` dos
  dois, que já têm o mesmo formato.


## Programa instalado, mas quebrado

Se o programa da URL está instalado mas falha ao importar
(dessincronia com o ultra-core, em modo editável ou não), o `udl`
avisa nomeando o erro e como atualizar os dois juntos, sem
traceback cru e sem bloquear o outro programa no lote misto. O
`udl doctor` mostra esse estado. A dica de reparo editável cita o
interpretador do dispositivo quando o Python do irmão é
desconhecido (PR #36): `py -m pip` no Windows (na forma do shell,
PowerShell inclusive), `python3 -m pip` no macOS/Linux, o
interpretador atual em venv; `pip` pelado só no a-Shell/Termux, que
têm pip próprio.

## Doctor, completion, hooks e fila com retry

- `udl doctor [--completo] [--json]`: dispositivo, Python, config,
  downloads padrão, cache, terminal e os dois programas; `--json`
  entrega estruturado e `--completo` roda o doctor de cada programa.
- `udl completion bash|zsh|fish|powershell`: PowerShell sai como
  `Register-ArgumentCompleter` para colar no `$PROFILE`.
- `udl hooks exemplos`: hook por shell (PowerShell/CMD/bash/Termux),
  caminho sempre por variável de ambiente.
- `udl fila rodar --tentativas N --espera SEGUNDOS`: retry com
  backoff exponencial; falha registra tentativas/erro e o item fica.
- SIGTERM/SIGINT são repassados ao programa irmão (sai 143/130).
  Filho morto por sinal entrega `128 + sinal` (143/137), nunca
  código de saída negativo; sinal só no filho não cancela o lote
  nem a fila (PR #36).
