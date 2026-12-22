# Cross-platform (Windows, macOS, Linux, iOS e Termux)

> Página preparada para a wiki do ultra-core. A base veio de
> `wiki-temp/Cross-platform.md` da branch `wiki-publicacao-temp`
> (conferida em 2026-12-22); esta cópia acrescenta o parágrafo da
> caça a bugs do PR #36, que a branch temporária ainda não tem.
> Publicação é manual: atualizar a branch temporária com este
> conteúdo (sem esta nota) e rodar o workflow **Publicar wiki**,
> que publica a partir dela e a apaga após o sucesso.

> Estado: o cross-platform do núcleo está na branch `main`, ainda
> **não publicado** no PyPI (publicada é a 0.9.2, anterior a ele).
> Quem usa o núcleo editável já o tem; quem instala do PyPI recebe
> numa publicação futura.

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
- **iOS/a-Shell**: `Documents/.ultra-dl`, como sempre.
- **Termux**: detecção automática, config no HOME do app, download
  padrão em `~/storage/shared/Download` após `termux-setup-storage`.

Migração do config antigo (`~/.config/ultra-dl`) é automática, uma
vez, sem apagar a origem. `udl doctor --json` mostra o diagnóstico
estruturado; `udl config backup` gera backup sem segredos;
`udl fila rodar --tentativas N` repete item que falhou com espera
crescente; notificação de fim de fila é opt-in
(`udl config set notificar true`).

Caça a bugs do PR #36 (na `main`, sem publicar): a dica de reparo
editável cita o interpretador do dispositivo (`py -m pip` no
Windows, `python3 -m pip` no macOS/Linux; `pip` pelado só no
a-Shell/Termux); programa com `__spec__` None conta como não
instalado, sem traceback; filho morto por sinal entrega
`128 + sinal` (143/137), nunca código de saída negativo.

**CI:** Ubuntu testa Python 3.10–3.15; Windows e macOS arm64 testam
3.10 e 3.13 (`tests-crossplatform.yml`, 4 jobs). iOS/a-Shell e
Termux não têm matriz no CI: validação é no aparelho real.

Detalhe completo: `docs/CROSS-PLATFORM.md` no repositório. Veja
também [[Instalação e uso]] e [[Desenvolvimento e versões]].
