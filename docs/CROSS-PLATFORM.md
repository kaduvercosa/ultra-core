# Cross-platform: Windows, macOS, Linux, iOS/a-Shell e Termux

Primitivas em `ultra_core/plataforma.py` (+ `ultra_core/cache.py`),
para os três programas se comportarem igual em todo sistema. Só
biblioteca padrão; simulação por parâmetro (`sistema`/`env`/`casa`)
permite testar Windows/Termux rodando no Linux.

## Comando em texto e executável (Windows)

- `dividir_comando`/`juntar_comando`/`citar_argumento`: no Windows,
  regra do `CommandLineToArgvW`/`list2cmdline` — `C:\Users\...` não
  perde as barras para o `shlex` POSIX e nada sai com aspa simples
  (CMD não executa, PowerShell pede `&`). Vale para
  `executavel_qobuz`/`executavel_tidal`, `flags_qobuz`/`flags_tidal`,
  `--simular` e avisos de instalação/reparo.
- `resolver_executavel`: expande `%USERPROFILE%`/`~`, aceita caminho
  entre aspas com espaço e procura `qdl.exe`/`.bat`/`.cmd`/`.com`
  pelo `PATHEXT` seguro. No Windows, nome **sem extensão só casa via
  `PATHEXT`**: um arquivo pelado `qdl` ao lado não sombreia mais o
  `qdl.exe` (PR #36; caminho explícito configurado continua aceito
  pelo fallback do orquestrador). Lançador `.bat`/`.cmd` roda via
  `cmd /c` (o `CreateProcess` não executa batch direto). PATH
  vazio no ambiente dado é "sem PATH": nunca vaza para o PATH
  real do processo nem para a pasta atual.
## FFmpeg/ffprobe (`ultra_core.ffmpeg`, desde a 0.10.1 publicada)

> Estado: a 0.10.9 está preparada na `master`, sem tag/release;
> PyPI serve a 0.10.8 (2026-12-29, release `v0.10.8`). A 0.10.9
> tira o cache persistente do MusicBrainz e a checagem da raiz
> do scan do laço de eventos e traz as letras LRC/Neutron do
> núcleo; a 0.10.8 publicada corrige a
> leitura de tags quando o áudio ainda não existe; a
> 0.10.6 trouxe formato/local das letras, e a API abaixo veio
> na 0.10.1 e a
> restauração de handler de sinal descrita abaixo, na
> 0.10.2. O progresso escalonado do Atalho da 0.10.4/0.10.5
> é texto puro de até 32 caracteres no banner do a-Shell
> (`progress` do dono delegado), sem mecanismo novo de terminal.

Descoberta única para os três programas, nesta ordem:
`ffmpeg_location` explícito estilo yt-dlp (pasta ou arquivo,
`~`/`$VAR`/`%VAR%` expandidos; chave comum `ffmpeg_location` do
`config.ini`, vazia por padrão) > `ULTRA_CORE_FFMPEG_LOCATION` >
`$APPDIR/bin` (AppImage) > `PATH` seguro. PATH seguro é busca
manual: sem o cwd implícito do Windows, sem entradas vazias/`.`
do PATH, `PATHEXT` seguro (`.exe`/`.bat`/`.cmd`/`.com`), batch
via `cmd /d /s /c`, argv em lista sem shell. Explícito inválido é
motivo claro e não cai para o PATH em silêncio. O `ffprobe` vem
ao lado do ffmpeg, depois de `$APPDIR/bin`/PATH (ausente é aviso,
é opcional). No a-Shell, `~/Documents/bin/ffmpeg.wasm` tem
prioridade no shell do aparelho mas é invisível para o Python
(`subprocess` não executa `.wasm`): havendo nativo, o aviso nomeia
os dois caminhos; só wasm, o motivo explica a invisibilidade em
vez de "não encontrado". `sondar_ffmpeg` lê `-version`,
`-encoders` e `-filters` uma vez por executável (cache por
caminho+mtime+tamanho) com versão/recursos parseados
(`tem_filtro("ebur128")`, `tem_encoder("flac")`); falha vira
motivo/aviso, nunca exceção. O ReplayGain usa a API com
`timeout` como orçamento total das tentativas, backoff curto,
sem repetir erro determinístico e log com teto
(`framelog=verbose` com fallback, `resumir_log_ffmpeg`).


## Caminho: orçamento total, bytes e colisão

- `ajustar_caminho_total(base, relativo)`: no Windows o caminho
  **total** cabe em 260 caracteres (trunca o componente relativo mais
  longo, extensão curta preservada e progresso garantido a cada
  corte -- componente multibyte com ponto não trava o ajuste; base
  sozinha longa demais é erro claro, nunca truncar a base e baixar
  em outra pasta). Cada componente cabe
  em 255 **bytes** UTF-8 — 120 caracteres fullwidth/emoji estouram
  contando caractere. `biblioteca.nomes.caminho_final` é a porta dos
  programas; truncamentos de pasta/faixa também respeitam os bytes.
- `chave_colisao`/`resolver_colisao`: `Álbum.flac` NFC, NFD e
  `álbum.FLAC` são o mesmo arquivo no Windows/macOS. Colisão ganha
  ` (2)`, ` (3)`... antes da extensão, sem apagar nada. Em lote na
  mesma pasta, `IndiceColisao` lê a pasta uma vez e
  `resolver_e_registrar` faz cada destino escolhido contar como
  ocupado para o próximo.

## Escrita atômica em todos os escritores

`atomic_writer` (com `privada=True` → 0600 POSIX/ACL Windows quando
viável), `atomic_write_text/json/bytes`, `atomic_copy` e
`anexar_texto` (diário JSONL/log: linha inteira, LF, flush+fsync).
Usam: relatório + `report.html`, Tracklist, sentinela, backup do
banco de dedup, `.lrc`, diário de capas, config dos programas, config
e fila do `udl`, cache compartilhado. Processo morto no meio nunca
deixa arquivo parcial com o nome final.

## Config nativa por sistema, migração e backup

| Sistema | Config do `udl` | Cache |
|---|---|---|
| Windows | `%APPDATA%\ultra-dl` | `%LOCALAPPDATA%\ultra-dl\Cache` |
| macOS | `~/Library/Application Support/ultra-dl` | `~/Library/Caches/ultra-dl` |
| Linux | `$XDG_CONFIG_HOME/ultra-dl` ou `~/.config/ultra-dl` | `$XDG_CACHE_HOME/ultra-dl` ou `~/.cache/ultra-dl` |
| Termux | `~/.config/ultra-dl` | `~/.cache/ultra-dl` |
| iOS/a-Shell | `Documents/.ultra-dl` | `Documents/.ultra-dl/cache` |

`ULTRA_DL_CONFIG_DIR` continua mandando em tudo. O legado
`~/.config/ultra-dl/config.ini` (Windows/macOS) migra uma vez na
primeira leitura: cópia atômica e privada, destino existente manda,
origem fica onde estava. Programas irmãos usam
`configuracao.caminho_config_nativo(programa)` +
`migrar_config_legada(origem, destino)` do mesmo jeito.

Backup sem segredos: `udl config backup [destino]` (e
`configuracao.backup_sem_segredos` para os irmãos) troca valor de
chave sensível (`password`, `*_token`, `*_secret`, `proxy` com
senha na URL, `webhook_url`, `ntfy`...) por `<redacted>` --
inclusive com separador `:` e continuação multilinha, que vira
`<redacted>` recuado e mantém o backup um INI legível. Sem destino
grava `config.ini.backup.ini` ao lado do config (ocupado ganha
` (2)`, ` (3)`...), privado (0600/ACL) e com criação exclusiva:
nunca sobrescreve backup anterior; destino explícito existente é
erro claro.

## Lixeira do a-Shell/iOS (0.10.7 publicada)

`ultra_core.lixeira` limpa `~/Documents/.Trash` (e `~/.Trash`) só
no iOS/a-Shell detectado; fora disso é no-op com motivo. Candidata
válida: existe, é diretório, não é symlink, nome exatamente
`.Trash` e pai resolvido conferindo. Só conteúdos de primeiro
nível saem, como unidade; symlink interno apaga só o link e o
tamanho recursivo não segue symlink. Chaves comuns:
`trash_auto_clean=true`, `trash_retention_days=7` (0-365) e
`trash_max_size_mb=1024` (0 = sem teto); completar só acrescenta
faltante. Retenção apaga o vencido; teto apaga as mais antigas
até caber, nunca entrada com menos de 1 hora. Throttle pelo
marcador `~/Documents/.ultra-dl/.trash-auto-clean` (1x/24h;
espaço livre < 2 GiB ou força explícita destravam; marcador que
não grava não quebra). `ULTRA_TRASH_AUTO_CLEAN=0/1` sobrescreve o
ligado. Erro por entrada é coletado, não derruba a varredura.
API incluída no PyPI desde a 0.10.7; validação no aparelho pendente.

## Termux

Detecção por `TERMUX_VERSION`/`PREFIX`/`com.termux` na casa ou
plataforma `android`. Config/cache dentro do HOME do app (sobrevive
sem `termux-setup-storage`); destino padrão de download é
`~/storage/shared/Download` quando `~/storage` existe, senão
`~/Downloads`. Instalação: `pkg install python` + `pip install -U`.
Tudo simulado em teste; aparelho real continua pendente de validação.

## PowerShell, UTF-8 e VT

- `udl completion powershell` (ou `pwsh`): `Register-ArgumentCompleter`
  para colar no `$PROFILE`. Bash/zsh/fish continuam.
- `preparar_terminal()` na entrada do `udl`: fluxos em UTF-8 com
  `errors="replace"` (acento/emoji sem `UnicodeEncodeError` no CMD em
  cp1252) e VT (`ENABLE_VIRTUAL_TERMINAL_PROCESSING`) no console do
  Windows, para cor e OSC 8 funcionarem.
- Hooks: `udl hooks exemplos` mostra PowerShell/CMD/bash/Termux. O
  caminho vai por variável de ambiente (`ULTRA_CAMINHO`), nunca
  interpolado na linha de comando.

## Doctor expandido

`udl doctor` mostra dispositivo, Python/arquitetura, config, pasta de
downloads padrão, cache, terminal (encoding/VT/`NO_COLOR`) e os dois
programas. `udl doctor --json` entrega a mesma fonte estruturada
(`sistema`, `config`, `pastas`, `terminal`, `fila`, `programas` com
estado/comando/versão/falha, `ok`); `--completo` roda também o
`doctor` de cada programa instalado (capturado no modo JSON, com
código e saída). Argumento desconhecido é erro de uso, não silêncio.

## OSC 8 completo

`hiperlink` só clica esquema seguro (`http`/`https`/`file`/`mailto`;
`javascript:`/`data:` de tag vira texto), aceita `id=` para segmentos
do mesmo link e terminador BEL para terminal antigo. `link_arquivo`
monta `file://` com escape correto (espaço, acento, `C:\...`).
`extrair_links`/`remover_osc8` leem de volta. Painel LINKS e COMMENT
destrinchado/agrupado por categoria (01--08, cabeçalho só no painel,
coluna de valores fixa): segmento visual com a URI inteira dentro do
retângulo; sem cor/TTY, URL íntegra copiável.

## Cache compartilhado, fila com retry, SIGTERM, notificação

- `CacheCompartilhado`: um JSON por entrada na pasta de cache nativa,
  TTL, escrita atômica, chave que parece credencial recusada.
- `udl fila rodar --tentativas N --espera SEGUNDOS`: retry com
  backoff exponencial (teto de 300s); falha registra
  `tentativas`/`ultimo_erro` no item, que continua na fila.
- SIGTERM/SIGINT durante programa irmão: repassa `terminate` ao
  filho e sai 143/130 — sem download órfão. Desde a 0.10.2,
  `sinais_encerramento` restaura o handler anterior --
  callable, `SIG_DFL` ou `SIG_IGN` -- só se ainda for o instalado
  pelo bloco; troca feita dentro do bloco (callable/`SIG_DFL`/
  `SIG_IGN`) é respeitada, sinal repetido não vaza o handler do
  bloco e anterior `None` (posto fora do Python) cai para
  `SIG_DFL`. Filho morto por sinal
  entrega `128 + sinal` (143 no SIGTERM, 137 no SIGKILL), nunca
  código de saída negativo (`-15`/`-9`); sinal só no filho não
  cancela o lote nem a fila (PR #36).
- Notificação é **opt-in**: `udl config set notificar true` liga o
  aviso de fim de fila (`termux-notification`/`osascript`/
  `notify-send`/toast do PowerShell, best-effort). Padrão: desligada.

## Programa irmão: detecção e reparo (PR #36)

- `find_spec` com guarda: módulo com `__spec__` None em
  `sys.modules` levantava `ValueError` na detecção do irmão e na
  fábrica HTTP (`h2`); agora vira "não instalado"/HTTP/2 desligado,
  sem traceback.
- Dica de reparo editável cita o interpretador do dispositivo
  quando o Python do irmão é desconhecido: `py -m pip` no Windows
  (na forma do shell, PowerShell inclusive), `python3 -m pip` no
  macOS/Linux, o interpretador atual em venv; `pip` pelado só no
  a-Shell/Termux, que têm pip próprio.

## CI Windows/macOS

`.github/workflows/tests-crossplatform.yml` roda Windows em push/PR
e macOS arm64 (`macos-latest`) só no semanal (segunda 06:00 UTC) e
no botão manual, em Python 3.10 e 3.13 — decisão de 2026-12-22,
porque os jobs macOS ficavam na fila do GitHub e cancelavam sem
rodar, travando merge. Eduardo colou o modelo novo no workflow
ativo em 2026-12-22 (main `8b2f1a4`; o app do GitHub não grava
workflows) e o modelo em `docs/ci-colavel/` fica idêntico a ele; o
teste `test_workflow_colavel_existe_e_nao_finge_ci` exige isso. Verde
no Windows/macOS só vale pelo resultado dos jobs na aba Actions.
Nenhum workflow força `PYTHONUTF8`/`PYTHONIOENCODING` -- forçar
UTF-8 no CI mascararia o cp1252 real do Windows; quem pede UTF-8 é
o código ao filho delegado (sonda, versão, execução herdada e
capturada, fila), com regressão simulando pai cp1252 em
`tests/test_encoding_e_apis.py`, e o Ruff barra leitura/escrita de
texto sem encoding (`PLW1514`, baseline zerado). Python futuro
(3.15t free-threaded + 3.16-dev allow-failure, só semanal/manual,
instalação mínima `--only-binary=:all:` sem extras pesados e
`filterwarnings=error::DeprecationWarning:^ultra_core(\.|$)`) é modelo colável em
`docs/ci-colavel/python-futuro.yml`, destino
`.github/workflows/python-futuro.yml`, **ativo desde
2026-12-24** (terça 06:00 UTC/manual, nunca em PR/push), idêntico ao modelo.
A primeira execução Windows (2026-12-21) falhou e cortou o log sem
nomes; o modelo foi atualizado com `pytest -ra --tb=short` e upload
do JUnit com `if: always()` -- recolando o arquivo, cada falha sai
com nome e erro no log. Correções dessa rodada: sonda de importação
e `versao` do `udl` executam `.bat`/`.cmd` via `cmd /c` e leem a
saída em UTF-8; conexão SQLite somente-leitura monta a URI com
escape (`Path.as_uri()`), válida para caminho Windows.
