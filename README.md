# ultra-core

Núcleo compartilhado do **qobuz-dl-ultra** e do **tidal-dl-ultra**: o código
que os dois programas têm em comum, num pacote só, para parar de portar
melhorias à mão de um para o outro.

## O que tem aqui (0.1.0)

A **pilha de letras sincronizadas**, extraída do qobuz-dl-ultra:

- Cascata de 11 fontes: Qobuz, LrcRed, BetterLyrics, BiniLyrics, Musixmatch,
  Unison, LyricsPlus, SimpMusic, LRCLIB, KuGou e Megalobiz. Só letra
  sincronizada é aceita; letra plana é sempre descartada.
- Traduções TTML associadas às linhas (BiniLyrics e afins) e tradução do
  Musixmatch com checagens de completude, versão e idioma.
- Gravação no metadata (FLAC/MP3/M4A, idioma correto no frame USLT) e em
  arquivo `.lrc`, com pausas instrumentais `♪ ♪ ♪`.
- HTTP resiliente (cooldown de 429, orçamento de espera por fonte).

## Uso

```python
from ultra_core.letras import LyricsEngine, OpcoesLetra

engine = LyricsEngine(
    settings=OpcoesLetra(lyrics_translation_lang="pt"),
    user_agent="meu-programa/1.0 (https://exemplo.invalid)",
    # terminal=meu_modulo_de_ui,  # opcional; padrão é um terminal neutro
    # session=meu_cliente_httpx,  # opcional
)
```

O núcleo não conhece nenhum serviço de streaming: quem chama traduz suas
faixas, resolve a própria configuração e entrega `OpcoesLetra` prontas
(qualquer objeto com `lyrics_providers`, `lyrics_word_sync` e
`lyrics_translation_lang` serve).

## Regras

- Só dependências Python puras (`httpx`, `mutagen`, `tqdm` — as que os dois
  programas já usam): instala no a-Shell (iOS/iPadOS) sem compilar nada.
- O núcleo não lê `config.ini` nem credenciais. Variáveis de ambiente
  aceitas: `ULTRA_CORE_MXM_TRADUCAO=off` e `ULTRA_CORE_MXM_ISRC=off`
  (os nomes antigos `QOBUZ_DL_MXM_*` continuam aceitos).
- Testes nunca tocam a rede real.

## Desenvolvimento

```
pip install -e ".[dev]"
pytest
ruff check .
mypy ultra_core
vulture ultra_core --min-confidence 80
```

Licença: GPL-3.0-or-later (ver `LICENSE`).
