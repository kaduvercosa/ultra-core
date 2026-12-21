# Cross-platform (Windows, macOS, Linux, iOS e Termux)

> Página preparada para a wiki do ultra-core. Publicação é manual
> (workflow **Publicar wiki**); esta cópia em `docs/wiki/` é a fonte
> pronta para colar, sem tocar na branch `wiki-publicacao-temp`.

O núcleo trata todo sistema do mesmo jeito, divergindo só onde a
plataforma impõe:

- **Windows**: executável/flags sem perder as barras de
  `C:\Users\...`, `qdl.exe`/`.bat` achados pelo `PATHEXT`, caminho
  total dentro de 260 caracteres e componente em 255 bytes, config em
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

Detalhe completo: `docs/CROSS-PLATFORM.md` no repositório.
