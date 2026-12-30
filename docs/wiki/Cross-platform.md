# Cross-platform (Windows, macOS, Linux, iOS e Termux)

> Página preparada para a wiki do ultra-core, espelhada em
> `wiki-temp/Cross-platform.md` da branch `wiki-publicacao-temp`
> quando o staging é recriado completo (10 páginas). Publicação
> é manual: rodar o workflow **Publicar wiki**, que publica a
> partir da branch temporária e a apaga após o sucesso (foi o
> caminho da republicação completa na 0.10.4, em 2026-12-25).

> Estado: a **0.10.9 está preparada** na `master`, ainda sem
> tag/release; quem instala do PyPI recebe a **0.10.8 publicada**
> (2026-12-29, release `v0.10.8`). A 0.10.9 tira o cache
> persistente do MusicBrainz e a checagem da raiz do scan do
> laço de eventos, traz a auditoria semanal compartilhada e as
> letras LRC/Neutron do núcleo; a
> 0.10.8 publicada inclui o fix de letras para áudio ausente; a
> 0.10.6 trouxe formato/local e a 0.10.5, o buffer ordenado do
> Atalho. Com a API compartilhada de
> FFmpeg da
> 0.10.1 descrita abaixo e a restauração de handler de sinal
> sem atropelar troca feita dentro do bloco (callable,
> `SIG_DFL` ou `SIG_IGN` anterior restaurado só se o handler
> do bloco ainda estiver instalado).

O núcleo trata todo sistema do mesmo jeito, divergindo só onde a
plataforma impõe:

- **Windows**: executável/flags sem perder as barras de
  `C:\Users\...`, `qdl.exe`/`.bat` achados pelo `PATHEXT` (arquivo
  sem extensão não sombreia o `.exe`), caminho total dentro de 260
  caracteres e componente em 255 bytes, config em
  `%APPDATA%\ultra-dl`, cache em `%LOCALAPPDATA%`, completion do
  PowerShell (`udl completion powershell`), UTF-8 + VT no console.
- **macOS**: config em `~/Library/Application Support/ultra-dl`,
  cache em `~/Library/Caches/ultra-dl`, colisão de nome
  case-insensitive/NFC-NFD resolvida com sufixo.
- **Linux**: XDG (`~/.config`, `~/.cache`) respeitado.
- **iOS/a-Shell**: `Documents/.ultra-dl`, como sempre. Desde a
  0.10.7 publicada no PyPI, a API limpa
  `~/Documents/.Trash` automaticamente só no iOS
  (`trash_auto_clean=true`, retenção de 7 dias, teto de 1024 MB
  com graça de 1 hora, no máximo 1x/24h; `udl doctor --fix`
  força e `--dry-run` só simula). Fora do iOS, nada é tocado.
- **FFmpeg/ffprobe** (API `ultra_core.ffmpeg` desde a 0.10.1
  publicada no PyPI):
  `ffmpeg_location` explícito (pasta/arquivo, chave comum do
  `config.ini`) > `ULTRA_CORE_FFMPEG_LOCATION` > `$APPDIR/bin` >
  PATH seguro sem cwd implícito do Windows, PATHEXT seguro e
  batch via `cmd /d /s /c`; ffprobe ao lado; sonda
  versão/encoders/filtros com cache. No a-Shell,
  `~/Documents/bin/ffmpeg.wasm` tem prioridade no shell mas é
  invisível para o Python: o programa avisa nomeando o nativo
  que ele usa, ou explica a invisibilidade quando só há wasm.
- **Termux**: detecção automática, config no HOME do app, download
  padrão em `~/storage/shared/Download` após `termux-setup-storage`.

Migração do config antigo (`~/.config/ultra-dl`) é automática, uma
vez, sem apagar a origem. `udl doctor --json` mostra o diagnóstico
estruturado; `udl config backup` gera `config.ini.backup.ini` sem
segredos (proxy/webhook/ntfy e continuação multilinha redigidos,
sem sobrescrever backup anterior);
`udl fila rodar --tentativas N` repete item que falhou com espera
crescente; notificação de fim de fila é opt-in
(`udl config set notificar true`).

Caça a bugs do PR #36 (na 0.9.3): a dica de reparo
editável cita o interpretador do dispositivo (`py -m pip` no
Windows, `python3 -m pip` no macOS/Linux; `pip` pelado só no
a-Shell/Termux); programa com `__spec__` None conta como não
instalado, sem traceback; filho morto por sinal entrega
`128 + sinal` (143/137), nunca código de saída negativo.

**CI:** Ubuntu testa Python 3.10–3.15; Windows testa 3.10 e 3.13 em
push/PR e macOS arm64 testa 3.10 e 3.13 só no semanal (segunda
06:00 UTC) e no botão manual (`tests-crossplatform.yml`; os jobs
macOS em PR ficavam na fila do GitHub e cancelavam sem rodar).
iOS/a-Shell e Termux não têm matriz no CI: validação é no aparelho
real. A delegação ao programa dono pede UTF-8 ao filho
(`PYTHONIOENCODING=utf-8`) em vez de depender do locale cp1252 do
Windows, e o CI não força UTF-8 (mascararia o comportamento real).
Python futuro (3.15t sem GIL + 3.16-dev) está **ativo** desde
2026-12-24 em `.github/workflows/python-futuro.yml` (terça
06:00 UTC/manual, nunca em PR/push), idêntico ao modelo em
`docs/ci-colavel/python-futuro.yml`. No desenvolvimento local, o
`.pre-commit-config.yaml` (rev `v0.17.8`, piso `ruff>=0.17.8` do
extra `dev`) roda `ruff-check --fix` + `ruff-format` a cada
commit, em paridade com os programas; o CI segue com o Ruff mais
novo sem pin.

**Utilidades puras (na 0.9.3):** `httpx[http2,socks]`
declarado (HTTP/2 e proxy `socks5://` sem instalar nada a mais) e
`ultra_core.utilidades` com limitador de taxa (`aiolimiter`, usado
no MusicBrainz a 1 req/s), trava entre processos (`filelock`, no
`.report.json`, com timeout, lock órfão sem bloquear e degradação
com aviso) e largura em células (`wcwidth`, painéis/árvore/resumo
sem mudar o desenho) — todos Python puro, com reserva só-stdlib
quando o pacote falta.

Detalhe completo: `docs/CROSS-PLATFORM.md` no repositório. Veja
também [[Instalação e uso]] e [[Desenvolvimento e versões]].
