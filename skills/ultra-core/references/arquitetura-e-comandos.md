# ultra-core - arquitetura e comandos

Volte para a [skill do ultra-core](../SKILL.md). Confira no código antes
de confiar: este mapa acelera a leitura, não substitui `ultra_core/`.

## Mapa de módulos (`ultra_core/`)

| Área | Onde | O que guarda |
| :--- | :--- | :--- |
| Orquestrador | `orquestrador/` (`cli.py`, `home.py`, `clone.py`, `consumo.py`, `fila.py`, `config.py`) | `udl`/`ultra-dl`, roteamento por URL, descoberta de irmão instalado/editável/clone, consumo da fila delegando ao dono |
| Fila única | `fila.py`, `orquestrador/fila.py` | itens compartilhados entre portas, perfil gravado no item, nome humano, retry |
| Atalho | `atalho.py` | telas de 32, buffer ordenado por item, anel cumulativo, resumo total em texto puro |
| Letras | `letras/` | cascata só sincronizada em qualquer hipótese (`only_synced_lyrics=false` antigo normalizado p/ `true`, existente plana não completa/upgrade seguro, identidade forte LrcRed vence duração divergente), tradução automática opt-in (nunca sobre plana), formato/local (`lrc`/`ttml` x embutida/arquivo, padrão `lrc`+`embutida`, `lyrics_word_sync=false` padrão na ausência/config exemplo/docs e `true` explícito preservado), `save_lrc` legado derivado do local e fora do completar, upgrade bilíngue intercalado (Neutron), tradução juntas/separadas sem duplicar (`lyrics_separate_translation=false` padrão juntas em `LYRICS` timestamps iguais; `true` separadas original em `LYRICS` + tradução em `LYRICS-<LANG>`, só com LRC embutida; migração existente só com `--force`, alternativa preservada) e conversão local no `--force` (TTML/campo/sidecar) |
| Tags e COMMENT | `tags/`, `comentario.py` | escrita FLAC/MP3/M4A, COMMENT em 8 categorias com slot fixo, preservação (vazio nunca apaga) |
| Biblioteca | `biblioteca/` | catálogo `library.db`, dedup, sentinela, nomes, scan |
| UI e config | `ui/`, `configuracao.py` | accent, painéis home/help/doctor, árvore de downloads, seletor, tabela única de chaves + migração |
| Lixeira iOS | `lixeira.py` | limpeza automática segura de `~/Documents/.Trash` só no iOS/a-Shell (retenção/teto/graça 1h, throttle 24h por marcador, symlink nunca seguido; chaves `trash_*`; desde a 0.10.7 publicada) |
| Capa Apple | `apple/` | capa HQ + links, prova de identidade por UPC/ISRC e total real do álbum; busca com teto único `PRAZO_BUSCA_CAPA_APPLE_S=30` (desde a 0.10.7 publicada) |
| Diário que aprende | `diario_erros.py` | falha/demora por operação/fonte/chave-hash, backoff/validade, fallback vencedor, motivo sanitizado sem segredo; integrado em letras e capa, downloads adotam pela API (desde a 0.10.7 publicada) |
| Qualidade real | `qualidade.py` | `QualidadeReal`, agregação de misto, sondagem do arquivo entregue |
| Concorrência e rede | `pool.py`, `executores.py`, `http_cliente.py`, `http_resiliente.py`, `http_streaming.py`, `cache.py` | pool com backpressure, HTTP compartilhado, streaming com retomada |
| Auxiliares | `auxiliares/`, `demora.py`, `ffmpeg.py`, `replaygain.py`, `musicbrainz.py`, `plataforma.py`, `utilidades.py`, `criptografia.py` | Tracklist/relatórios/destinos, aviso de demora, descoberta do FFmpeg, ReplayGain, IDs opt-in, caminhos por plataforma |

Fora de `ultra_core/`: `tools/auditoria_semanal.py` +
`.github/workflows/auditoria-reutilizavel.yml` são a auditoria
semanal compartilhada dos repositórios ultra (0.10.9 preparada na
`master`, PyPI 0.10.8 ainda sem ela); cada programa tem só o
chamador `auditoria-semanal.yml` fixado por SHA deste repositório.

Testes em `tests/` (um arquivo por contrato: fila, Atalho, COMMENT,
qualidade, pool, demora, orquestrador, sincronia de versão etc.).

## Comandos do orquestrador

Referência completa em [docs/ORQUESTRADOR.md](../../../docs/ORQUESTRADOR.md);
resumo do que não pode quebrar:

```text
udl <url>                       # reconhece qobuz/tidal/deezer pela URL e delega
udl dl <url> <url> --multi-tags # lote misto; flags depois da URL são do dono
udl dl @lista.txt               # um link por linha
udl search <termo>              # pergunta a plataforma; --em tidal|qobuz|deezer
udl comparar <termo>            # busca nos programas
udl qobuz config show           # repasse fiel ao programa irmão
udl doctor [--fix] [--dry-run]  # diagnóstico + item Lixeira (fix força a varredura)
udl rotear <url|id|isrc>        # só mostra para onde iria
udl fila ...                    # mesma fila de qualquer porta
python3 -m ultra_core adicionar "LINK"   # mesma CLI sem entry point no PATH
```

- Roteamento só do inequívoco: URL do serviço e prefixo
  `qobuz:`/`tidal:`/`deezer:` vão sozinhos; ISRC e ID pelado pedem `--em`
  ou padrão no config, nunca chute. Link curto do Deezer e `deezer://`
  também roteiam (na `master`; confira o que a versão publicada conhece).
- Flags do orquestrador: `--em`, `--simular` (imprime o comando, não
  executa) e `--perfil` antes do comando; depois de `--`, tudo é do
  programa. Home sem argumentos igual à dos irmãos (logo em accent, versão
  em cinza, só comandos/rótulos coloridos); pedir ajuda nunca executa ação
  nem apaga a fila.
- Config do orquestrador em `Documents/.ultra-dl` no a-Shell (matriz de
  caminhos por plataforma em `plataforma.py` e
  [docs/CROSS-PLATFORM.md](../../../docs/CROSS-PLATFORM.md)).

## Armadilhas conhecidas

- Versão do código, do PyPI e da `master` são três fatos: sincronia
  testada em `tests/test_sincronia_versao.py`, mas o anúncio de estado se
  confere ao vivo (tag, release, PyPI) antes de afirmar.
- Editável do dono pode carregar núcleo diferente do instalado: diagnose o
  que a pasta dele realmente importa antes de atribuir sintoma à versão.
- Estado global (watcher, quiet, consumidor, JSON) isolado entre testes e
  entre itens; motivo de timeout determinístico e nunca vazio.
- Dependência nova precisa instalar no a-Shell (Python puro); major que só
  vem como fonte lá pede teto, como já aconteceu com dependência dos
  programas.
