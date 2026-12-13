# ultra-core

Núcleo compartilhado do **qobuz-dl-ultra** e do **tidal-dl-ultra**: o código
que os dois programas têm em comum, num pacote só, para parar de portar
melhorias à mão de um para o outro.

## O que tem aqui (0.2.0)

As **tags/metadados genéricos** (`ultra_core.tags`, desde a 0.2.0):

- `gravar_tags`/`ler_tags`/`ler_capa` para FLAC, MP3 e M4A a partir de um
  dicionário estilo Vorbis, com capa embutida nos três formatos, USLT com
  idioma, campos multivalorados (quebra protegida de nomes com vírgula) e
  tags de link derivadas do COMMENT.
- **Preservação por padrão:** gravar não apaga tags existentes fora do
  dicionário -- nem chaves desconhecidas, nem IDs/links de outro serviço,
  nem a capa. Limpeza total só com
  `OpcoesTags(preservar_desconhecidas=False)`.
- O que é de cada serviço (nome da fonte, chaves de ID, links) entra como
  `VocabularioServico`; o núcleo não conhece nenhum serviço.

```python
from ultra_core.tags import OpcoesTags, VocabularioServico, gravar_tags

vocabulario = VocabularioServico(
    nome_fonte="MeuServico",
    chave_id_faixa="MEUSERVICOTRACKID",
    links=(("Faixa MeuServico:", "MEUSERVICO_TRACK_URL", "MeuServico (faixa)"),),
)
gravar_tags(
    "faixa.flac",
    {"TITLE": "Faixa", "ARTIST": "A, B", "MEUSERVICOTRACKID": "123"},
    capa=bytes_da_capa,
    opcoes=OpcoesTags(idioma_uslt="pt"),
    vocabulario=vocabulario,
)
```

E a **pilha de letras sincronizadas**, extraída do qobuz-dl-ultra:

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
