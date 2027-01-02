# ULTRA-CORE

[![Versão PyPI](https://img.shields.io/pypi/v/ultra-core.svg)](https://pypi.org/project/ultra-core/) [![Downloads PyPI](https://static.pepy.tech/personalized-badge/ultra-core?period=total&units=INTERNATIONAL_SYSTEM&left_color=BLACK&right_color=GREEN&left_text=downloads)](https://pepy.tech/projects/ultra-core)  [![codecov](https://codecov.io/gh/kaduvercosa/ultra-core/branch/master/graph/badge.svg)](https://codecov.io/gh/kaduvercosa/ultra-core)

Núcleo compartilhado do **qobuz-dl-ultra**, **tidal-dl-ultra** e **deezer-dl-ultra**: o código
que os três programas têm em comum, num pacote só, para parar de portar
melhorias à mão de um para o outro.

## Instalação

```bash
pip install ultra-core
```

Python 3.10 a 3.15, só dependências Python puras (instala no
a-Shell sem compilar). Quem usa o qobuz-dl-ultra, o
tidal-dl-ultra ou o deezer-dl-ultra já recebe o núcleo como
dependência deles, junto com o comando `udl`/`ultra-dl`.

## O que tem aqui (0.10.9)

> **Estado:** a 0.10.9 está preparada na `master`, ainda sem
> tag/release; o PyPI serve a 0.10.8 (2026-12-29, release
> `v0.10.8`). A 0.10.9 traz a auditoria semanal compartilhada
> dos repositórios ultra (reutilizável + chamador, foco em
> assincronicidade, exceções async documentadas e validadas),
> o cache persistente do MusicBrainz e a checagem da raiz do
> scan fora do laço de eventos e o prazo da busca de nome da
> fila sem passar do orçamento concedido e as letras
> LRC/Neutron do núcleo (padrão `lrc`+`embutida`,
> `save_lrc` legado fora do completar e derivado do local,
> upgrade bilíngue intercalado e conversão local no
> `--force`). A **0.10.8
> publicada** corrige a leitura de tags quando o áudio não
> existe; sidecars
> `.lrc` e `.ttml` continuam disponíveis. Na `master` sem
> publicar, só letra sincronizada é aceita em qualquer hipótese:
> `only_synced_lyrics=false` antigo não reabre a plana (nem a
> nativa; leitura/`completar`/`definir` normalizam para `true`),
> existente plana não completa e só sobe com sincronizada segura,
> sem sincronizada nada novo grava. Word-by-word é
> `lyrics_word_sync=false` por padrão (ausência, config
> exemplo/completar e docs); só `true` explícito preserva palavra,
> senão LRC estendido/TTML vira linha preservando timestamp da
> linha e tradução no mesmo timestamp. Representação da tradução
> na `master` sem publicar: `lyrics_separate_translation=false`
> (padrão, juntas) grava original+tradução intercalados em `LYRICS`
> com timestamps iguais (formato que Neutron, Poweramp e
> OpenLyrics leem), sem campo; `true` (separadas, opt-in de
> arquivo) grava original só em `LYRICS` e tradução só em
> `LYRICS-<LANG>`, sem duplicar, só com LRC embutida na matriz
> formato x local. **Aviso:** nenhum player comum lê
> `LYRICS-<LANG>`; nas separadas a tradução pode não aparecer.
> Migração de representação existente é só com `--force`,
> preservando alternativa diferente. A **0.10.7 está publicada** (2026-12-29,
> release `v0.10.7` com notas integrais do changelog
> automático). A 0.10.6 trouxe o
> **formato/local das letras** no papel do núcleo: a
> principal continua o LRC intercalado de sempre (original
> e tradução no mesmo timestamp, como o Neutron mostra),
> o campo `LYRICS-<LANG>` só da tradução acompanha o embed
> por padrão sem deslocar a principal (FLAC campo Vorbis,
> MP3 TXXX com a principal como único USLT, M4A freeform)
> e formato/local são independentes
> (`lyrics_format=lrc|ttml|ambos`,
> `lyrics_location=embutida|arquivo|ambos`; padrão
> `lrc`+`embutida`; TTML embutido no campo `LYRICS_TTML`,
> arquivo é sidecar; `lyrics_ttml=true` legado migra para
> ambos/ambos), com tradução no
> `<head>` (`ttm:translation type="subtitle"`,
> `automaticallyCreated` só na automática), spans de
> palavra da fonte e retroativo sem rede que só acrescenta
> o derivável inequívoco, sem apagar nada. A 0.10.5 traz
> o **buffer ordenado do Atalho** no papel do núcleo: etapas
> completas de um item antes das do próximo, na ordem total
> (numeração geral no misto), 1 s por tela, sem intercalar e
> sem descartar/coalescer etapa (`FilaTelasEtapa` com
> `registrar_item`, barreira do item incompleto e liberação
> sem descarte na troca de link; `Pronta ✓`/`Falha` na ordem
> do item, letra como provedor + sincronia, nome + etapa
> ≤ 32, heartbeat só no Atalho e anel cumulativo sem reset).
> A 0.10.4 traz o **progresso escalonado do Atalho
> no papel do núcleo** (`[01/10] Blue Moon - Download/Capa/
> Letra/LRCRED - sincronizada/Tags/Pronta ✓` (provedor +
> sincronia numa tela só), nome cortado com
> `…`, etapa inteira, ≤ 32, um evento real por vez sem
> descartar Pronta/Falha; quem emite é o programa dono,
> inclusive delegado, e o núcleo não sobrescreve o andamento
> nem zera o anel -- primitivas em `ultra_core.atalho` e
> andamento compartilhado preservando a etapa). A 0.10.3 traz
> o **anel do Atalho cumulativo na rodada**
> (fila/direto/retry não zeram o anel entre links -- era o
> timeout do álbum pelo Atalho; base ao delegado em
> `ULTRA_DL_FILA_ANEL`, reserva de denominador estável, fração
> sem recuar sem consumir a reserva dos pendentes e piso do
> já enviado). A 0.10.2 traz o
> **mix do Tidal**
> (`tidal.com/mix/<id>` e `tidal.com/browse/mix/<id>`) roteando
> para o tidal-dl-ultra com paridade de playlist na fila, no
> nome, no retry, no Atalho e no terminal (etiqueta
> `[ TIDAL · MIX ]`), e a restauração de handler de sinal sem
> atropelar troca feita dentro do bloco. A 0.10.1 traz a **API
> compartilhada de FFmpeg** (`ultra_core.ffmpeg`, descrita junto
> do ReplayGain abaixo) e o repin do changelog automático para
> `e83b2578`. A 0.10.0 reuniu o acumulado desde a 0.9.4:
> fila única compartilhada com retry que baixa o que faltou,
> download direto do Atalho com resumo total único sem consumir
> a fila, banner do Atalho iOS em 32 caracteres com nome em
> qualquer porta, COMMENT com categorias e endereço fixo,
> desempenho dos outros modos, cobertura reforçada, canário de
> Python futuro ativo, artifact do changelog automático, Ruff
> unificado + pre-commit, modelos coláveis de todos os workflows
> e o **aviso de demora** abaixo. Quem instala do PyPI recebe
> a 0.10.8 publicada, que já inclui o reconhecimento/roteamento
> do Deezer no `udl` (host, link curto, `deezer:<id>`, `--em deezer`,
> busca/doctor/home/config) e integra a fila única, o Atalho, nome
> e retry no mesmo contrato dos irmãos.

A **limpeza automática da lixeira do a-Shell/iOS**
(`ultra_core.lixeira`, incluída na 0.10.7 publicada no
PyPI): no iPhone/iPad, apagar no a-Shell ou
no Arquivos manda o conteúdo para `~/Documents/.Trash` e nada
esvazia essa pasta -- ela já chegou a 13 GB. O núcleo varre essa
lixeira (e `~/.Trash`) só no iOS detectado, no máximo 1x/24h
(marcador compartilhado em `Documents/.ultra-dl/`; espaço livre
baixo ou `udl doctor --fix` destravam), apagando o que passou da
retenção (`trash_retention_days=7`) e, acima do teto
(`trash_max_size_mb=1024`, 0 = sem teto), as entradas mais antigas
até caber, com graça de 1 hora. `trash_auto_clean=false` ou
`ULTRA_TRASH_AUTO_CLEAN=0` desliga. Symlink nunca é seguido (a
própria `.Trash` symlink é recusada e link interno apaga só o
link), a pasta `.Trash` nunca some e fora do iOS é no-op. O `udl`
varre antes de delegar download/fila/retry e mostra o item
**Lixeira** no `doctor` (objeto `trash` no `--json`; `--dry-run`
só simula).

A **UI/terminal compartilhada** (`ultra_core.ui`, desde a 0.4.0) e a **base de configuração unificada** (`ultra_core.configuracao`): o mesmo terminal nos dois programas -- caixas coloridas com `accent_color` (`R;G;B` ou nome de cor, ex.: `red`/`vermelho`; inválido degrada para o padrão com aviso, sem bloquear comando), árvore de downloads paralelos com bloco atômico, home/help/doctor em painéis -- e uma tabela única de chaves de `config.ini` com migração das chaves antigas dos dois. Toda chave comum tem `descricao` na tabela (`CHAVES_COMUNS`, inventário testado) e o `config completar` grava cada chave acrescentada com a explicação como comentário `# chave: descrição` no próprio `config.ini` -- é onde o usuário lê o que cada opção faz; as específicas de cada programa entram como `extras` com a mesma descrição. O específico de cada serviço (nome do programa, comandos, qualidade, métricas, env de caixa) entra como parâmetro; o núcleo não lê env de programa nem ganha dependência nova (sem colorama/prompt_toolkit: ANSI à mão, tema do seletor como dict).

```python
from ultra_core.configuracao import ler_config, ler_valores
from ultra_core.ui import Renderer, escolher_accent

valores = ler_valores(ler_config("config.ini"), "meuservico")
# Renderer é a API única dos três programas: blocos/painel/faixa/linha
# viva com o espaçamento do núcleo (painel um branco antes/depois,
# bloco de faixa sem branco interno/entre blocos, seção um respiro
# inclusive antes do primeiro Baixando, linha viva num slot só).
# Download paralelo sai à medida que acontece, sem ordenar entre
# faixas; só a mesma faixa é coerente (Baixando antes do Concluído).
# Programa não emite branco/separator próprio.
tela = Renderer(accent=valores["accent_color"], estilo_caixa="round")
tela.cabecalho("ÁLBUM", [("Título", titulo), ("Qualidade", qualidade)])
with tela.bloco_faixa("01/15", paralelo=True) as faixa:
    faixa.baixando("Baixando: Faixa")
    faixa.concluir("Faixa")  # bloco Arquivo/Origem/Letras
ui = tela.terminal  # TerminalUI/Apresentacao seguem como compatibilidade
# no assistente de configuração (os dois programas):
accent_color = escolher_accent()  # presets + RGB/nome de cor, preview escuro/claro
```

A **apresentação unificada** (`ultra_core.ui.apresentacao`, desde a 0.6.0): o desenho único de todos os modos dos dois programas --
painel com conteúdo (título na borda, corpo dentro, teto único de 72 colunas; sem corpo, sem caixa), pares `rótulo: valor` com o rótulo em `accent_color` e valor/explicação na cor padrão, legenda de cores, bloco por item com status (`[+]`/`[-]`/`[!]`) e diff por campo, resumo explicado com conclusão e comando sugerido em accent, e respiros padronizados pelo renderer (`ultra_core.ui.renderer`: `Bloco`/`TipoBloco`/`juntar_blocos`/`Renderer.emitir` -- uma linha em branco entre seções/painéis e entre seção (ex.: conclusão do Digital Booklet) e o primeiro `Baixando` mesmo em chamadas separadas, nenhuma entre blocos de faixa nem dentro deles; download paralelo sem segurar/ordenar entre faixas, com flush imediato e coerência só da mesma faixa (`Baixando` sempre antes do `Concluído`, largada sintetizada se o fechamento chegar antes e `Baixando` tardio suprimido; ordenação por álbum é só do `tags`, via `Renderer.emissor_ordenado`); painel/caixa e resumo com exatamente uma antes e uma depois, sem duplicar branco já impresso -- a linha da capa após o painel não sai agarrada na borda).  
A heurística do `:` é única e não colore fragmento de explicação (`a 4; padrão:`, `socks5 exige:`).  
Desde a 0.7.0 o **resumo final de download** também é esse desenho (`Apresentacao.resumo_download`, que `ui.summary_downloads` desenha): painel de até 72 colunas com pares `rótulo: valor`, itens resumidos (primeiros 5 + `… e mais N faixas`; falhas/puladas sempre todas), qualidade/diagnóstico em frase única e decimais com vírgula -- nada de caixa de 48 com notas em texto livre cinza.
O **painel LINKS** (`Apresentacao.painel_links` + `LinkPainel`) mostra o rótulo legível em `accent_color` e, abaixo dele, cada URL dentro do retângulo, na largura única do painel (nunca alargado para caber): com clique (cor/TTY), a URL quebra só visualmente em segmentos que cabem na largura interna e cada segmento fecha/reabre o OSC 8 (terminador ST) com a URI inteira e o mesmo `id` derivado da URL -- um link só, sem vazar da borda; tocar qualquer trecho, inclusive a continuação no iPhone estreito, abre o endereço completo, e concatenar os trechos devolve a URL exata; com `NO_COLOR`/sem TTY/espelho do Atalho não há retângulo nem ANSI nenhum e a URL vai pura e íntegra numa linha só, fora da caixa, pronta para copiar. Esquema não-web nunca vira clique. O **COMMENT destrinchado e agrupado** (`partes_comentario` + `Apresentacao.linhas_comentario`) mostra o COMMENT técnico com cada parte na própria linha, agrupada pela categoria do registro único (`01 ORIGEM` ... `08 NOTAS`, cabeçalho só no painel), na ordem dos endereços fixos, rótulo em `accent_color` e coluna de valores fixa no maior rótulo canônico (sem `Máx.`, a coluna não anda) -- no painel de pares, no `Painel.kv` do inspect (OUTRAS TAGS) e no diff de tags, nunca como uma massa só; link do COMMENT segue a mesma regra de segmentos do painel LINKS, dentro do retângulo. O **painel OPÇÃO ALTERADA** (`Apresentacao.painel_opcao_alterada`) é o recibo do `config set`: pares `Opção`/`Antes`/`Agora` no mesmo desenho (valor vazio sai como `(vazio)`).

```python
from ultra_core.ui import BlocoItem, DiffCampo, ItemResumo, LinhaResumo, LinkPainel

ap = ui.apresentacao()  # ui: TerminalUI do programa
ap.emitir(
    ap.painel("TAGS RETROATIVAS", pares=[("Pasta", pasta), ("Arquivos", total)]),
    ap.legenda_cores(),
    ap.bloco_item(
        BlocoItem(
            "02 - Segunda.flac",
            status="alterado",
            indice=(2, 5),
            detalhes=[("Capa", "não pesquisada")],
            diffs=[DiffCampo("ARTIST", antigos="A, B", novos=["A", "B"])],
        )
    ),
    ap.resumo(
        "Resumo",
        [LinhaResumo("Atualizados", 1, "tags alteradas", tom="verde")],
        conclusao="Simulação concluída.",
        comando="meu-dl tags",
    ),
)
# resumo final do download (ou direto: ui.summary_downloads(..., itens=...)):
ap.emitir(
    ap.resumo_download(
        "RESUMO DO ÁLBUM",
        subtitulo=album,
        pares=[("Baixadas", "15/15", "", "verde"), ("Tempo total", "42,0 s")],
        itens=[ItemResumo(titulo) for titulo in titulos],  # status="falha" sai sempre
        qualidade="24bit/44,1kHz · 15 faixas",
        diagnostico="15 faixas no limite do catálogo, confirmado pelo playback.",
    )
)
# links clicáveis (OSC 8) e recibo de config set, no mesmo desenho:
ap.emitir(
    ap.painel_links([LinkPainel("Álbum", url_album, "página do álbum")]),
    ap.painel_opcao_alterada("accent_color", "95;168;211", "vermelho"),
)
```

A **qualidade real do conteúdo** (`ultra_core.qualidade`, desde a 0.8.0): bits/taxa/bitrate só aparecem quando são reais e conhecidos -- nunca o teto do nível configurado como se fosse do conteúdo; sem fonte confiável, `qualidade desconhecida` e pasta sem qualidade falsa. `QualidadeReal` traz os rótulos únicos dos dois programas (`rotulo_curto` `24bit/96kHz`/`AAC 320 kbps`/`Dolby Atmos` para
terminal/resumo, `rotulo_longo` `FLAC 24-bit / 96 kHz` para tags/COMMENT,  
`rotulo_pasta` `FLAC 24/96` com ponto decimal), `agregar_qualidades` junta álbum/playlist misto sem mentir (`[FLAC 24/96 · 16/44.1]` até 3 distintas, `[FLAC misto]`/`[misto]` acima disso, resumo agrupado `FLAC 24bit/96kHz · 10 faixas`, bits/taxa uniformes só quando uniforme de verdade) e `sondar_qualidade` lê a qualidade do arquivo real com mutagen (sem ffprobe; ilegível devolve `None`). O probe nunca deduz Atmos do contêiner: `ec-3` volta `EAC3`, porque o mutagen não distingue Dolby Digital Plus comum de Atmos/JOC -- quem sabe pela API constrói `QualidadeReal(atmos=True)`.

```python
from ultra_core.qualidade import QualidadeReal, agregar_qualidades, sondar_qualidade

agregado = agregar_qualidades(sondar_qualidade(p) for p in arquivos_baixados)
pasta = f"{album} {agregado.tag_pasta}"  # "Álbum [FLAC 24/96 · 16/44.1]"
resumo = agregado.texto_resumo()  # "FLAC 24bit/96kHz · 10 faixas · ..."
qualidade = QualidadeReal(formato="FLAC", bits=24, taxa_hz=96000)
qualidade.rotulo_curto, qualidade.rotulo_longo  # "24bit/96kHz", "FLAC 24-bit / 96 kHz"
```

A **pasta padrão** (template do qobuz, igual nos três) sai do cálculo
central do núcleo: `nome_pasta_album` deriva `[FLAC 24/48]`/`[AAC 320]`
do registro (taxa em kHz ou Hz) e, recebendo `qualidades`/
`agregado_qualidade` reais por faixa, o agregado vence qualquer
`quality_tag` velho/teto -- misto lista as distintas sem prometer a
maior. No organize/retroativo, `nome_pasta_album_de_arquivos` (e
`agregar_qualidades_de_arquivos`) sonda os arquivos da pasta e nomeia
pelo que está no disco, sem dividir o álbum. Conversões únicas p/ os
irmãos consumirem: `qualidade_de_registro`, `taxa_para_hz`,
`valores_template_faixa`/`valores_template_agregado`; resumo misto em
árvore indentada via `agregado.linhas_arvore()`.
```

A **análise local de ReplayGain** (`ultra_core.replaygain`, desde a
0.8.2) mede cada arquivo com FFmpeg/EBU R128, sem alterar o áudio. O ganho
de faixa é calculado em relação a -18 LUFS e o pico em dBFS é convertido
para a escala linear usada por `REPLAYGAIN_TRACK_PEAK`. FFmpeg não é
dependência: sem o executável ou sem medidas úteis, a análise retorna
`None`. O programa consumidor decide quando preencher tags e como
preservar valores já existentes.

```python
from ultra_core.replaygain import analisar_replaygain

medicao = analisar_replaygain("faixa.flac")
if medicao is not None:
    ganho_db = medicao.ganho_db
    pico_linear = medicao.pico
```

Desde a 0.10.1 publicada no PyPI, a descoberta do executável é
a **API compartilhada** `ultra_core.ffmpeg`, a mesma para os três
programas: `ffmpeg_location` explícito estilo yt-dlp (pasta ou
arquivo, `~`/`$VAR`/`%VAR%` expandidos; chave comum
`ffmpeg_location` do `config.ini`, vazia por padrão) >
`ULTRA_CORE_FFMPEG_LOCATION` > `$APPDIR/bin` (AppImage) > `PATH`
seguro -- busca manual, sem o cwd implícito do Windows e sem
entradas vazias/`.` do PATH, com `PATHEXT` seguro
(`.exe`/`.bat`/`.cmd`/`.com`) e batch via `cmd /d /s /c`, argv em
lista sem shell. Explícito inválido é motivo claro, sem cair para
o PATH em silêncio. O `ffprobe` é procurado ao lado do ffmpeg,
depois em `$APPDIR/bin`/PATH (ausente é aviso, é opcional). No
a-Shell, `~/Documents/bin/ffmpeg.wasm` tem prioridade no shell do
aparelho mas é invisível para o Python: havendo nativo, o aviso
nomeia os dois caminhos; só wasm, o motivo diz isso em vez de um
genérico "não encontrado". `sondar_ffmpeg` lê `-version`,
`-encoders` e `-filters` uma vez por executável (cache por
caminho+mtime+tamanho) e devolve versão/recursos parseados
(`tem_filtro("ebur128")`, `tem_encoder("flac")`); falha vira
motivo/aviso, nunca exceção. O ReplayGain usa essa API
(`ffmpeg_location=`, `on_aviso=`), com `timeout` como orçamento
**total** das tentativas (antes a tolerante dobrava para ~600 s),
backoff curto antes da tolerante, sem repetir erro determinístico
(recurso ausente na build, silêncio) e log com teto: o log por
frame do ebur128 sai abaixo do nível padrão (`framelog=verbose`, com
fallback para build antiga sem a opção) e o log retido guarda só
as últimas linhas (`resumir_log_ffmpeg`).

```python
from ultra_core.ffmpeg import descobrir_ffmpeg, sondar_ffmpeg

descoberta = descobrir_ffmpeg(valores["ffmpeg_location"] or None)
sonda = sondar_ffmpeg(descoberta)
if sonda.tem_filtro("ebur128"):
    medicao = analisar_replaygain("faixa.flac", ffmpeg_location=descoberta.ffmpeg)
```

A **capa Apple HQ + links Apple Music** (`ultra_core.apple`, desde a
0.5.0), os **arquivos auxiliares** (`ultra_core.auxiliares`:
`<Álbum> - Tracklist.txt`, `.report.json` + `report.html`,
`collection_index.jsonl`) e os **IDs do MusicBrainz**
(`ultra_core.musicbrainz`, opt-in): extraídos do qobuz-dl-ultra com o
específico de cada serviço parametrizado (`VocabularioApple`: nome nas
mensagens, variáveis de ambiente, pasta do diário de erros), para Qobuz
e Tidal buscarem a capa com a mesma prova de identidade por UPC/ISRC e
gerarem os mesmos arquivos. Chaves comuns: `og_cover`, `no_credits`,
`musicbrainz`. Pillow é opcional (sem ele a imagem não é verificada,
mas duração/posição continuam vetando). A 0.10.7 publicada no PyPI
canoniza o sufixo de edição do título ("(Deluxe Edition)" =
"(Deluxe)"), conta vídeos à parte do total de faixas
(`album_video_count`) e aceita edição/tipo/contagem divergentes
(Deluxe x padrão, single x álbum) só como reserva no fim da busca,
com a imagem provada a mesma arte da capa de referência. Também na
0.10.7 publicada: a busca tem teto único de 30 s
(`PRAZO_BUSCA_CAPA_APPLE_S`, em `ultra_core.pipeline` e
`ultra_core.apple`; 15 s era pouco e cortava busca lenta que
entregaria), vencido com motivo nomeado sem travar, e o **diário de
erros que aprende** (`ultra_core.diario_erros`, arquivo
`diario_erros.json` ao lado do `apple_cover_erros.json`, que fica
intacto): fonte que falhou/demorou em letras e capa é anotada com
motivo sanitizado (sem URL/token/cookie/segredo; identidade só em
hash), prazo, duração e fallback que funcionou; falha temporária
repetida é pulada dentro do backoff (primeira só reduz prazo),
sucesso limpa, ausência legítima não penaliza e
`ULTRA_DIARIO_ERROS=off` desliga. O diário está no PyPI desde
a 0.10.7.

Desde a 0.8.4, `ultra_core.auxiliares.destinos` oferece o mecanismo neutro de
preflight de diretórios usado pelos dois programas: cria uma pasta ausente,
testa gravação real com um arquivo temporário exclusivo e tenta o fallback
fornecido pelo consumidor somente se o destino preferido falhar. O core não
escolhe defaults nem interpreta configuração, iCloud ou plataforma; cada
programa resolve seus caminhos e recebe o caminho efetivo, o indicador de
fallback e a causa para informar ao usuário.

```python
from ultra_core.auxiliares.destinos import prepare_download_directory

destino = prepare_download_directory(
    preferred=caminho_escolhido,
    fallback=default_do_programa_para_este_runtime,
)
print(destino.path, destino.fallback_used, destino.reason)
```

O **pool com backpressure** (`ultra_core.pool`, desde a 0.9.0; contrato
de erro fatal/cancelamento fechado na 0.9.1):
`run_pool(items, worker, workers=8, queue_size=None, is_fatal=None)` roda
`workers` consumidores fixos sobre uma fila limitada interna
(`queue_size=None` vira `workers * 2`); o produtor espera quando a fila
enche, então um lote grande nunca vira uma task/coroutine por item --
entram os itens + a função `worker(indice, item)`, chamada sob demanda.
O resultado volta na ordem original e a `Exception` comum de um item
volta na posição dele sem cancelar o lote. É fatal -- encerra o lote,
para de puxar/começar itens, cancela os em voo uma única vez, aguarda a
limpeza assíncrona e propaga como ele mesmo, sem `ExceptionGroup` nem
`KeyError` -- `KeyboardInterrupt`/`SystemExit`/outro `BaseException` do
worker ou do iterável, erro do iterável, `CancelledError` espontâneo ou
autocancelamento, e a `Exception` de item que o predicado opcional
`is_fatal(excecao)` marcar (ex.: disco cheio, autenticação expirada).
Cancelamento externo propaga como `CancelledError` depois da limpeza,
mesmo se chegar durante a limpeza de um erro fatal, e cancelamentos
repetidos não interrompem a limpeza dos workers; item que estava na
fila não começa depois de fatal/cancelamento e nenhuma task fica órfã.
Não capture o `CancelledError` do pool como falha comum: relance-o para
o `asyncio.run` traduzir o Ctrl+C em `KeyboardInterrupt` no topo. Só
biblioteca padrão: Python 3.11+ (a-Shell inclusive) orquestra com
`asyncio.TaskGroup` e o Python 3.10 cai para o caminho manual
equivalente, com o mesmo contrato nos dois (suporte declarado:
Python 3.10 a 3.15). Lote de tamanho conhecido (`list`/`tuple`/
`range`) vazio volta sem criar task e não cria consumidores além do
número de itens. O overhead medido e o benchmark reproduzível estão
em `benchmarks/bench_assincrono.py`: na fatia de desempenho de
2026-12-20, 10 mil itens triviais com 8 workers caíram de 38,8 ms
para 22,0 ms e o registro de 500 faixas no relatório de 8,75 s para
4,46 s (o `.report.json` oculto passou a ser gravado compacto, com
os mesmos dados; a vitrine legível continua sendo o `report.html`).
Em download real quem manda é rede/disco (segundos por faixa): o
ganho é overhead de lote e de relatório, não velocidade de rede.

```python
from ultra_core.pool import run_pool


async def baixar(indice, faixa): ...


resultados = await run_pool(
    faixas,
    baixar,
    workers=8,
    is_fatal=lambda exc: isinstance(exc, (OSError, ErroDeAutenticacao)),
)
for faixa, resultado in zip(faixas, resultados):
    if isinstance(resultado, Exception):
        ...  # falha desta faixa; o lote seguiu
```

O **pipeline de download compartilhado** (`ultra_core.pipeline`,
incluído na 0.10.7 publicada; a 0.10.8 publicada corrige o caso
de áudio ainda inexistente): contrato único
dos três programas, plano/índice -> capa antes do áudio (prazo de 30 s, informação
primeiro) + letra em paralelo -> download -> entrega capa/letra -> tags/COMMENT ->
organizar -> resumo/Atalho, com ganchos da plataforma
(`GanchosPipeline`) sobre o pool acima. Existente completo pula sem
pré-busca, incompleto só completa e `--force` rebaixa; Matriz `--force` das rotas compartilhadas (auditoria 2026-12-30): download existente completo pula, incompleto completa e `--force` rebaixa pela configuração atual (`decisao_existente`); retry refaz só falha/parcial; letra sobrescreve plana por sincronizada válida, empate renova só no force, boa/humana nunca rebaixa e sem substituto a existente fica; conversão local completa/sobe formato/local da configuração sem tocar destino fora da matriz; tags sobrescrevem com valor novo e valor vazio nunca apaga (remover é `remover_chaves`, limpeza total é `preservar_desconhecidas=False`, ambas opções destrutivas explícitas); `config completar` só acrescenta faltante e `config definir` sobrescreve só a chave nomeada; lixeira só limpa em `doctor --fix`/`cleanup` (flag própria, `--force` só ignora o throttle); `udl` delega `--force` fiel ao programa dono. Dry-run não grava, JSON/quiet/Atalho seguem os contratos de saída e repetir a mesma operação é idempotente. Capa é uma
busca por `ItemPlano.grupo_capa` (álbum uma vez reaproveitada,
playlist agrupada pelo álbum de cada faixa, avulsa só a dela);
falha de pré-busca é aviso do item (único por grupo), falha de
download é isolada por item e
falha no pós é `parcial` (retry refaz, áudio entregue não some).
`workers=1` é a barra sequencial; `workers>1` é a árvore paralela e
libera a vaga de download ao entrar no pós (`vagas_pos`). A ordem de
provedores de letra é a mesma nos três: nativa da plataforma, LrcRed,
BetterLyrics, BiniLyrics, Musixmatch, Unison, LyricsPlus, SimpMusic,
LRCLIB, KuGou, Megalobiz (`ordem_provedores_de_letra(nativa)`).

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
- **Explícito 🅴 único e sempre no final** (`ultra_core.explicito`,
  master não lançado): parsing robusto (`false/0/não/off` em texto é
  limpo, iTunes `2` é clean) e o 🅴 como último token do título/nome
  de arquivo, independente do que estiver ativado -- `{explicit}` no
  meio do template, sufixo de versão/ISRC/qualidade/ano depois do
  título e marcador existente em qualquer posição movem para o fim
  (antes da extensão); faixa limpa não tem marcador em posição
  nenhuma. Advisory canônico igual em FLAC/MP3/M4A
  (`EXPLICIT`/`ITUNESADVISORY`/`RATING`; `rtng` limpo/0 nunca vira 1)
  manda no `TITLE`/`TITLESORT` na gravação; remover o advisory apaga
  só ele, sem tirar o 🅴 do `TITLE`. Pasta de álbum/playlist e
  Tracklist (conteúdo e nome do arquivo) seguem a mesma regra e a
  saída nunca é `[E]` -- só entrada legada para dedup/mover/remover.
- **COMMENT com endereço fixo** (`ultra_core.comentario`, reexportado em
  `ultra_core.tags`): categorias 01 ORIGEM, 02 QUALIDADE, 03 FAIXA,
  04 LINKS DO SERVIÇO, 05 LINKS EXTERNOS, 06 CAPA, 07 LETRA e 08 NOTAS.
  `montar_comentario(valores, servico=...)` monta a espinha,
  `mesclar_comentario(antigo, novo, servico=...)` troca só os slots que
  a execução trouxe (sem valor novo mantém o antigo; vazio nunca apaga;
  excedente de outro serviço no mesmo slot, na biblioteca mista
  qobuz+tidal, é preservado na 08 e segue alimentando a tag de link
  derivada dele; nota do usuário fecha em 08) e
  `comparar_comentarios` compara por slot (só reordenar não é diff).
  Cabeçalho de categoria só no painel;
  slot vazio colapsa. É o caminho de download, retroativo e parcial dos
  dois programas -- ninguém anexa linha no fim à mão.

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

E a **biblioteca compartilhada** (`ultra_core.biblioteca`, desde a
0.3.0): a organização em disco e os arquivos de estado dos dois
programas num desenho só. Quem chama descreve o próprio vocabulário
(`VocabularioBiblioteca`: `source`, chaves de ID de tag, nome do arquivo
de dedup) e o resto é igual:

- `catalogo.LibraryDB`: `library.db` com schema único v6 (base no v5 do
  qobuz: `albums` 21 colunas, `sync_runs`, `followed_artists`/
  `artist_releases`, WAL, índices). Banco tidal v1 e qobuz v5 migram
  sem perda (aditivo, ida e volta).
- `dedup`: banco de dedup único (PK `(id, media_type, quality)`),
  migração sem perda dos dois formatos atuais, nome do arquivo por
  programa (`qobuz_dl.db`/`tidal_dl.db`), só `sqlite3` da stdlib.
- `sentinela`: `.streamrip.json` com payload único (`success` real +
  `path`; `quality` com `format`/`bit_depth`/`sampling_rate`/`tier`
  opcionais), leitura compatível com os payloads antigos dos dois.
- `nomes`: templates padrão, sanitização fullwidth + reservados do
  Windows, truncamento no meio, explícito, título base, playlist
  singular sem índice, release type e sufixo de qualidade únicos.
- `scan`: varredura completa disco ⇄ catálogo (ID de tag, UPC, nome,
  fuzzy para revisão, multi-disco, adoção, reconciliação de
  sentinelas), parametrizada pelo vocabulário.

```python
from ultra_core.biblioteca import LibraryDB, VocabularioBiblioteca, run_scan

vocabulario = VocabularioBiblioteca(
    source="meuservico",
    chaves_id_album=("MEUSERVICOALBUMID",),
    nome_arquivo_dedup="meuservico_dl.db",
)
lib = LibraryDB("library.db", vocabulario)
relatorio = await run_scan(lib, "~/Musica", vocabulario=vocabulario)
```

Os nomes históricos que os programas já usam (`LibraryDB`,
`build_payload`, `run_scan`, `is_downloaded`, `handle_download_id`...)
foram mantidos de propósito: adotar é trocar o import. A API pública
completa está em `ultra_core/biblioteca/__init__.py` (`__all__`) e nos
docstrings de cada módulo.

E a **pilha de letras sincronizadas**, extraída do qobuz-dl-ultra:

- Cascata de 11 fontes: Qobuz, LrcRed, BetterLyrics, BiniLyrics, Musixmatch,
  Unison, LyricsPlus, SimpMusic, LRCLIB, KuGou e Megalobiz. Só letra
  sincronizada é aceita; letra plana é sempre descartada, em
  qualquer hipótese (download/fila/retry/Atalho/delegado via
  núcleo, `lyrics`/`tags`/`--force`/existente/sidecar/
  `UNSYNCEDLYRICS`; LRCLIB `plainLyrics`, TTML sem tempos, nativa
  sem sincronia e Google sobre plana recusados). Na `master` sem
  publicar, `only_synced_lyrics=false` antigo não reabre nada:
  leitura normaliza para `true`, `config completar` corrige para
  `true`, `definir false` grava `true` e
  `OpcoesLetra(only_synced_lyrics=False)` vira `True`. Sem
  sincronizada nada novo grava e existente plana não completa
  (`kept_existing=False`), mas fica intacta até uma sincronizada
  segura substituí-la (upgrade seguro; principal sincronizada
  aposenta o `UNSYNCEDLYRICS` ao lado dela). No `--force`
  (`fetch_and_inject(forcar=True)`) a plana é
  sobrescrita por sincronizada válida e sincronizada boa nunca
  é rebaixada (empate renova só no force), com teto por destino:
  destino vazio é preenchido sem herdar o teto do outro e a
  candidata grava só onde não rebaixa a gravada --
  `decidir_substituicao_letra` é a regra compartilhada. Tradução
  humana/de provedor vence sem Google; o Google Tradutor é só
  último recurso após a cascata humana completa (teto de 15 s).
  ISRC/UPC provam a gravação: divergente conhecido rejeita, certo
  aceita, parâmetro só onde a API aceita e validação local nos
  demais; identidade forte (ISRC exato, ou título+artista+álbum
  conferindo) vence duração divergente -- caso LrcRed arquivo
  2:12 x declarado 2:28 -- e sem ela a tolerância recusa
  homônimo. TTML sem tempos não
  vira campo `LYRICS_TTML`, sidecar nem derivado do retroativo,
  nem com `only_synced_lyrics=False` antigo.
  O idioma rotulado é o da letra entregue: detecção confiante pelo
  texto vence o metadado do provedor (PT rotulada EN vira PT no
  COMMENT/`LYRICS_LANG`/campo `LYRICS-<LANG>`; bilíngue detecta
  original e tradução separados; sem evidência, `unknown` fica
  `unknown`, sem chute).
- Traduções TTML associadas às linhas (BiniLyrics e afins) e tradução do
  Musixmatch com checagens de completude, versão e idioma.
- **Prioridade do idioma alvo** (`lyrics_translation_lang`, padrão
  `pt-BR` quando ausente; explícito preservado): PT humana > PT
  automática opt-in > EN/outra humana > monolíngue, por classe de
  idioma antes do rank da fonte, na cascata, no retroativo e no
  `--force`. Bilíngue fora do alvo é reserva (não encerra a busca;
  TTML EN rotulado PT idem, e adaptadores TTML devolvem humana fora
  do alvo como reserva quando não há PT), o Qobuz só entrega
  tradução no alvo, existente es+en sobe p/ PT e PT gravada nunca é
  rebaixada. Sidecar/TTML/campo PT humana local vence principal EN
  sem rede e sem `--force`, só nos destinos pedidos; bilíngue
  `en+unknown` pode já ser PT e não é apagada por automática
  opt-in nem humana fora do alvo; automática PT de TTML sem opt-in
  não promove sobre humana (só último recurso) e a já gravada fica
  protegida; fonte sem tradução (LRCLIB) não é pulada, pois
  original PT vence a reserva. Ficou fora do alvo provado, o
  resultado marca `translation_pending` e
  `pendencia_traducao_letra()` sinaliza p/ o modo `tags`, sem rede.
- Tradução automática **opt-in** (`lyrics_auto_translation`, desligada por
  padrão): sem tradução humana de nenhuma fonte, a melhor letra ganha
  tradução do Google Tradutor web não oficial -- as linhas da letra são
  enviadas ao Google, original e tradução vão no mesmo timestamp, o
  COMMENT nomeia `tradução automática` e qualquer falha/429 mantém só a
  original, sem travar o download. O Google tem teto total próprio de
  15 s (ou `network_budget`, se menor), compartilhado entre a espera do
  semáforo de 2 traduções simultâneas e todos os lotes sequenciais --
  lote seguinte só recebe o timeout que restou; com
  `total_budget=45`, vale o menor entre os 15 s e o restante da
  cascata, e prazo vencido entrega a original sem tradução. Música já
  no idioma de destino não duplica, e a automática não ganha o rank da
  humana (o retroativo pode trocá-la por uma humana depois).
- Gravação no metadata (FLAC/MP3/M4A, idioma correto no frame USLT,
  `UNSYNCEDLYRICS` novo nunca gravado e o existente só sai ao
  lado de principal sincronizada válida) e em
  arquivo `.lrc`, com pausas instrumentais `♪ ♪ ♪`. Representação
  da tradução: `lyrics_separate_translation=false` (padrão, juntas)
  intercala original+tradução em `LYRICS` com timestamps iguais, sem
  campo; `true` (separadas) grava original só em `LYRICS` e tradução
  só em `LYRICS-<LANG>` (ex.: `LYRICS-PT`), sem duplicar, só com LRC
  embutida. Juntas (mesmo timestamp) é o padrão compatível com
  Neutron/Poweramp/OpenLyrics; separadas é opt-in de arquivo e
  nenhum player comum lê `LYRICS-<LANG>`, então a tradução pode não
  aparecer no player. O COMMENT
  (slot 07) nomeia `campo LYRICS-PT` só quando ele existe de fato.
- **Formato x local independentes** (`lyrics_format=lrc|ttml|ambos`,
  `lyrics_location=embutida|arquivo|ambos`, padrão `lrc`+`embutida`;
  `lyrics_word_sync=false` por padrão e independente (ausência,
  config exemplo/completar e docs; explícito `true` preservado);
  `lyrics_ttml=true` legado migra
  para ambos/ambos sem apagar nada): LRC embutida segue juntas
  (intercalada, padrão) ou separadas (original + `LYRICS-<LANG>`,
  `lyrics_separate_translation=true`), TTML embutido vai no campo
  `LYRICS_TTML` (FLAC Vorbis, MP3 TXXX, M4A freeform), arquivo é
  sidecar `.lrc`/`.ttml`; destino fora da matriz nunca apaga o
  existente. TTML com
  `xml:lang` original na raiz, tradução no `<head>` como
  `ttm:translation type="subtitle"` (`automaticallyCreated` só na
  automática, humana vence), `xml:id`/`for` por linha, `end` só
  conhecido ou da próxima linha e spans de palavra só com
  `lyrics_word_sync=true` explícito (padrão `false`: TTML/campo/
  sidecar também por linha). Retroativo sem rede/Google
  (`aplicar_derivados_letra`) completa o destino que falta a partir
  de principal+campo, TTML embutido/arquivo e sidecar `.lrc`, sobe
  principal/sidecar monolíngue ou plano para a bilíngue intercalada
  de timestamps iguais sem rebaixar, e com `forcar=True` converte
  campo/intercalada com timestamps diferentes pareando pela ordem;
  com o opt-in desligado, `forcar=True` também remove campo antigo
  só se exatamente igual à tradução já na principal final
  (alternativa diferente preservada, inclusive multivalor/outro
  idioma); campo/TTML/sidecar fora do destino nunca é apagado,
  idempotente.
  `save_lrc` é legado: não entra no `config completar` e o valor
  lido deriva de `lyrics_location` (embutida = `false`), sem vazar
  destino arquivo; explícito antigo sem local migra o local.
  Neutron é linha por linha: word-sync da candidata/existente é
  convertido para linha na entrega/conversão/`--force` no padrão
  `lyrics_word_sync=false`, preservando timestamp da linha e
  tradução no mesmo timestamp, e só fica com
  `lyrics_word_sync=true` explícito;
  `.ttml` é relacionado da faixa no `organize`
  (`relacionados_letra`/`destino_relacionado`).
- HTTP resiliente (cooldown de 429, orçamento de espera por fonte).

## Orquestrador `udl` (comando único)

Entry point opcional do pacote: `udl`/`ultra-dl` reconhece pela URL
qual programa usar e repassa comandos/flags fiéis ao qobuz-dl-ultra,
ao tidal-dl-ultra ou ao deezer-dl-ultra instalado -- ou, sem
instalação registrada, ao clone validado de qualquer um dos três
irmão do ultra-core ou em `~/<programa>-dl-ultra` (último recurso,
`PYTHONPATH` clone+ultra; explícito/PATH/módulo vencem; doctor
mostra a origem) --, sem
duplicar lógica de download.
Desde a 0.10.2 publicada no PyPI, URL de
**mix do Tidal** -- `tidal.com/mix/<id>`,
`tidal.com/browse/mix/<id>`, `listen.tidal.com/mix/<id>/u`,
`tidal://mix/<id>` do app (normalizado p/ a URL HTTPS ao delegar,
nunca confundido com o prefixo `tidal:<id>`) e as mesmas formas
sem esquema -- é tipo próprio `mix` com paridade de
playlist: delega ao tidal-dl-ultra no terminal/direto/fila/retry,
nome perguntado ao dono e gravado em `nomes.json` como
`tidal:mix:<id>` (sem mesclar com playlist de mesmo id), etiqueta
`[ TIDAL · MIX ]` em adicionar/listar/nome e nos resumos do
Atalho/retry, e coleção como a playlist (álbum de dentro, mesmo
único, não vira o nome do mix). Busca e
comparação nos três, fila única compartilhada com os três programas
(`udl fila adicionar|listar|nome|repetir|retry|limpar|baixar|remover`
e o atalho solto `udl adicionar <url>`/`add` -- idem `ultra-dl` e
`python3 -m ultra_core adicionar "LINK"`, mesma fila e mesma
confirmação com o nome --,
`udl dl --atalho @fila`; quem consome esvazia tudo delegando o link
dos outros programas ao dono, com `--tentativas`), modo retry da fila
(`udl retry [N] [--atalho] [--simular]`: baixa de novo só o que
faltou/falhou — parcial inclusive — delegando ao dono, que pula as
prontas; `repetir` continua existindo, mas só devolve para pendente),
doctor dos três (`--json` expandido), banner do Atalho iOS em 32
caracteres (`ultra_core/atalho.py`: progresso escalonado
`[01/10] Nome - Etapa` com etapa inteira e Pronta/Falha sem
descarte, emitido pelo programa dono inclusive delegado; atual
nunca maior que total -- par inconsistente tipo faixa 8 do álbum
com total 1 da fila (`08/01`) perde o total/prefixo e mostra
`[08]`, sem clamp; sem
evento de etapa, sem `Fila 1/1`, rotação de 2,5 s com progresso
como tela-casa, nome com corte no meio, etapa de mapa curto,
sequencial com faixa atual + %, paralelo com agregado/em
voo/última pronta rotulada; consumidor lê o JSON do
dono mesmo com código 1 -- parcial `12/13` com nome, faixa que
faltou e motivo curto, item em `.falhou` para `udl retry` baixar só
o que faltou, nome nunca só ID -- adicionar/listar/nome sem cache/slug perguntam
`Artista — Título` ao módulo leve do dono (4 s/consulta, 8 s/comando,
gravado em `nomes.json`; sem dono/rede, tipo+id + motivo curto) --
e resultado do Atalho só o resumo total da fila em texto puro,
sem barra/aviso/log intermediário em stdout/stderr),
modos compartilhados delegados ao dono (`tags` e irmãos: ajuda
sem destino abre a home em vez de erro, `--perfil` global —
`--perfil NOME` ou `--perfil=NOME` — também vai ao dono p/ a
sessão/config ser a do perfil, `--em` sem valor/inválido e link
no lugar da pasta do `tags` são recusa nomeada sem delegar, e
modo que não baixa não roda no Atalho: recusa limpa pedindo o
terminal, sem pergunta pendurada, canal sem banner nem progress
falso; no repasse direto o canal do pai só abre em download),
config/perfis na pasta nativa
de cada sistema (com backup sem segredos) e completion
(bash/zsh/fish/PowerShell). Programa ausente avisa com o dispositivo detectado
(iOS/a-Shell, Android/Termux, Windows, macOS ou Linux) e o comando
literal para baixar naquele aparelho, sem bloquear os outros programas.
Programa instalado mas quebrado (import falhando, inclusive módulo
com `__spec__` None, que conta como não instalado sem traceback)
avisa com a dica de reparo citando o interpretador do dispositivo
(`py -m pip` no Windows, `python3 -m pip` no macOS/Linux, o
interpretador atual em venv; `pip` pelado só no a-Shell/Termux) —
caça a bugs do PR #36. Filho morto por sinal entrega `128 + sinal`
(143/137), nunca código de saída negativo.
Chega junto porque os três programas já dependem do
núcleo; `import ultra_core` não carrega a CLI. Sem argumentos ou com
`--help`, abre a home/ajuda completa da família (publicada no
PyPI desde a 0.10.7): logo em bloco
`ULTRA`/`CORE` em `accent_color`, versão em cinza logo abaixo,
`Uso: udl ...`, início rápido, comandos, modos compartilhados,
subcomandos, todas as flags por contexto e dicas (com o estado dos
três programas) — nenhum comando/alias/flag escondido, descrição
concisa em cada item, só comandos/flags e rótulos antes de `:` em
accent, explicações na cor padrão, sem ANSI com `NO_COLOR`/sem TTY
e legível no iPhone estreito. Detalhes em
[`docs/ORQUESTRADOR.md`](docs/ORQUESTRADOR.md).

```text
udl                                   # home inicial (logo, início rápido, comandos)
udl https://www.qobuz.com/album/...   # qobuz-dl-ultra
udl https://tidal.com/album/.../u     # tidal-dl-ultra
udl https://tidal.com/browse/mix/...  # mix do Tidal: idem (desde a 0.10.2)
udl dl <url-qobuz> <url-tidal> <url-deezer>  # lote misto agrupado
udl comparar artista álbum            # busca nos três catálogos
udl fila adicionar <url>              # fila única udl/Qobuz/Tidal/Deezer
udl adicionar <url>                   # atalho: mesmo fila adicionar (add idem)
python3 -m ultra_core adicionar "LINK"  # mesma porta, sem entry point
udl dl --atalho @fila                 # esvazia a fila (Atalho iOS)
udl dl --atalho <url> [<url>...]      # direto: resumo total único, fila intocada
udl retry --atalho                    # baixa só o que faltou/falhou (Atalho iOS)
python3 -m ultra_core doctor          # mesma CLI, sem entry point no PATH
```

**Download direto no Atalho** (`udl dl --atalho LINK`, desde a
0.10.0 publicada no PyPI): sem `@fila`, o `--atalho` pode vir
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

## Cross-platform

`ultra_core.plataforma` concentra o que muda por sistema: comando em
texto/executável do Windows (`C:\...`, `PATHEXT` — nome sem
extensão só casa via `PATHEXT`, arquivo pelado não sombreia o
`.exe` —, `.bat` via `cmd /c`), orçamento de caminho total (260 no Windows, componente em
255 bytes), colisão case-insensitive/NFC-NFD, pastas nativas de
config/cache (Windows `%APPDATA%`, macOS Application Support, Linux
XDG, Termux, iOS Documents) com migração sem perda, UTF-8/VT,
permissão privada 0600/ACL, notificação opt-in e SIGTERM repassado
ao filho (desde a 0.10.2: ao sair do bloco de
sinais, o handler anterior -- callable, `SIG_DFL` ou `SIG_IGN` --
é restaurado só se ainda for o instalado pelo bloco; troca feita
dentro do bloco não é atropelada). Escrita atômica em todos os escritores do núcleo, OSC 8 só
com esquema seguro e cache compartilhado com TTL. Detalhes em
[`docs/CROSS-PLATFORM.md`](docs/CROSS-PLATFORM.md); CI
Windows (Python 3.10+3.13) em push/PR e macOS arm64 só no semanal
(segunda 06:00 UTC) e no botão manual — os jobs macOS ficavam na
fila do GitHub e cancelavam sem rodar. O workflow ativo
(`.github/workflows/tests-crossplatform.yml`, colado em 2026-12-21)
já traz o macOS só semanal/manual (colado em 2026-12-22); o modelo
em [`docs/ci-colavel/`](docs/ci-colavel/README.md) fica idêntico a
ele. A delegação ao programa dono pede UTF-8 ao filho
(`PYTHONIOENCODING=utf-8`, decodificação `utf-8`/`replace`), sem
depender do locale cp1252 do Windows, e o Ruff barra
`open`/`read_text`/`write_text` sem encoding (`PLW1514`). O canário
semanal/manual de Python futuro (3.15t free-threaded + 3.16-dev
allow-failure) está **ativo** em
`.github/workflows/python-futuro.yml` desde 2026-12-24 (terça
06:00 UTC e botão manual, nunca em PR/push), idêntico ao modelo
em `docs/ci-colavel/python-futuro.yml`. O changelog automático
da release publica o resultado como artifact `changelog-<tag>`
com um único `changelog.md` integral, para virar o corpo da
release sem descrição manual; o reutilizável do qobuz é fixado
por SHA (`75e5979`, reutilizável 2.8.2 do qobuz via bump do
Dependabot; checkout do gerador por `job.workflow_sha` e
provedor muse primeiro desde o pin `e83b2578` -- o pin anterior
a ele falhou no checkout na
tag `v0.10.0`, cuja release nasceu com o corpo vazio e recebe as
notas regeradas pelo botão manual).

## Aviso de demora (`ultra_core.demora`, desde a 0.10.0 publicada no PyPI)

Nenhuma espera possível fica muda — e nenhuma linha de estado é
longa. O vigia do núcleo (sem thread nova: tarefa no laço
principal no caminho assíncrono, fatias de sono no síncrono,
executor existente para o bloqueante) avisa curto, sem repetir o
que a tela já mostra: o título/item da largada nunca volta,
etapa e provedor aparecem uma vez só (`Capa: Apple · 5s`,
`Aguardando: MusicBrainz · 17s`, `Letra: Musixmatch · 6s`) e
motivo/tentativa só quando informam algo novo (`limite (429)`,
`2/4`). Nunca token, URL com código/query ou segredo. A 0.10.7
publicada já inclui estas linhas curtas no PyPI:

- 0–4 s: nada. Aos 5 s: linha viva transitória sobrescritível em
  TTY, 1x/s, com flush, some ao terminar; rótulo antes de `:` em
  `accent_color`, resto na cor padrão. Etapa (`step_inline`) e
  demora dividem a mesma linha física: quem escreve depois
  atualiza no mesmo lugar, com exatamente um branco antes e a
  próxima saída permanente ocupando o lugar dela — sem duplicar,
  saltar ou deixar branco a mais ao sair (a-Shell/iPad). Dentro
  do bloco da faixa (`Baixando: nome` ... `Concluído: nome`) não
  há branco interno: a viva nasce colada, vira a permanente
  (`Capa salva`) na mesma linha e o respiro só volta entre
  blocos/painel. Faixa aberta há 5 s sem nenhuma saída
  permanente ganha a mesma linha viva nomeando a espera
  (`Aguardando: [01/15] Título · sem atualização há 7s`), mesmo
  numa espera que nenhum instrumento registrou -- o terminal
  nunca parece travado; se a demora já ocupa o slot nomeando o
  motivo, a vigia da faixa cede. Timeout/cancelamento de vigia
  limpa a viva e pode religar, sem congelar o display.
- Espera conhecida >= 4 s (Retry-After/cooldown/pausa): aviso
  imediato com regressiva curta (`tenta em 20s`), sem somar o
  decorrido na mesma linha.
- Aos 30 s: linha permanente `[!]` no mesmo formato curto;
  depois no máximo 1/min, fechamento curto (`Encerrada: ...`) e
  resumo das esperas >= 30 s, também curto.
- Paralelo: um aviso agregado (`2 esperas: MusicBrainz · 17s`);
  barra sem bytes há 5 s ganha `sem dados · Xs`
  (`postfix_sem_dados`).
- Qualquer largura, inclusive iPhone estreito: uma linha física
  só, sem ocupar a última coluna; truncamento por células
  contando o prefixo derruba motivo/tentativa primeiro e preserva
  etapa, provedor e tempo. A largura viva do terminal vence
  `COLUMNS`/largura do boot maiores que a janela atual (Split
  View/rotação no iPad), p/ a linha nunca quebrar e duplicar a
  cada redesenho. Não-TTY: só permanentes, sem ANSI.
  JSON: stdout intocado, evento estruturado (item/motivo
  completos) só no canal de eventos. `quiet`: nada até 60 s.
  `NO_COLOR`/sem Unicode: ASCII. Login/QR: espera do usuário não
  é demora incomum, com validade curta (`válido 3min`) quando
  informada. Atalho: heartbeat em texto puro <= 32 caracteres,
  sem linha extra nem vazamento para o terminal.

O núcleo já instrumenta o que controla: HTTP resiliente
(retry/429/503/cooldown, inclusive letras/Apple/MusicBrainz que
passam por ele), busca de capa Apple, semáforo/limitador do
MusicBrainz, trava de arquivo, lock do relatório, SQLite da
biblioteca, sonda `--version`/update do `udl`, backoff da fila
e batimento do consumidor. Os programas configuram a superfície
uma vez e adaptam os modos deles (download, organize, hooks,
watch/sync, login) com a mesma API:

```python
from ultra_core.demora import configurar_demora, vigiar, vigiar_async

configurar_demora(accent=settings.accent_color, quiet=quiet, json_modo=json_modo, eventos=emitir_evento)
async with vigiar_async("buscando capa", servico="Apple", item=album) as espera:
    espera.atualizar(motivo="limite", tentativa=2, total_tentativas=4, proxima_em=30)
with vigiar("executando hook", motivo="hook"):
    ...
```

Sem configurar, o vigia padrão escreve em stderr respeitando
`NO_COLOR` e `ULTRA_CORE_DEMORA=off|quiet|json`.

## Uso

```python
from ultra_core.letras import LyricsEngine, OpcoesLetra

engine = LyricsEngine(
    # lyrics_auto_translation=True liga a tradução automática opt-in
    # (Google Tradutor web não oficial; padrão é desligado).
    # lyrics_format/lyrics_location: lrc|ttml|ambos x embutida|arquivo|ambos
    # (padrão lrc+embutida; lyrics_ttml=True legado migra para ambos/ambos).
    # Só sincronizada, sempre: only_synced_lyrics=False antigo é
    # normalizado para True e não libera plana nenhuma.
    # lyrics_word_sync=False é o padrão; True explícito mantém palavra.
    # lyrics_separate_translation=False é o padrão (juntas em LYRICS,
    # timestamps iguais); True = separadas (original em LYRICS,
    # tradução em LYRICS-<LANG>, sem duplicar).
    settings=OpcoesLetra(lyrics_translation_lang="pt-BR"),
    # fetch_and_inject(..., total_budget=45) põe um prazo total opcional
    # na cascata (provedores + tradução automática): timeout de cada
    # requisição limitado ao restante e reserva sincronizada entregue
    # ao vencer o prazo. Sem total_budget, os provedores seguem sem
    # teto total, mas o Google mantém o teto próprio de 15 s
    # (semáforo + lotes); com total_budget, vale o menor restante.
    # on_provider=callback avisa o rótulo da fonte antes de consultar
    # (inclusive "Google Tradutor" na consulta real de tradução).
    user_agent="meu-programa/1.0 (https://exemplo.invalid)",
    # terminal=meu_modulo_de_ui,  # opcional; padrão é um terminal neutro
    # session=meu_cliente_httpx,  # opcional
)
```

Fora o orquestrador (só roteamento por host/comando, sem API nem download), o núcleo não conhece nenhum serviço de streaming: quem chama traduz suas
faixas, resolve a própria configuração e entrega `OpcoesLetra` prontas
(qualquer objeto com `lyrics_providers`, `lyrics_word_sync` e
`lyrics_translation_lang` serve).

## Regras

- Só dependências Python puras (`httpx[http2,socks]`, `aiolimiter`,
  `filelock`, `wcwidth`, `mutagen`, `tqdm`): instala no a-Shell
  (iOS/iPadOS) sem compilar nada. As três utilidades novas moram em
  `ultra_core.utilidades` (limitador de taxa, trava entre processos
  e largura em células de painéis/árvore/resumo), cada uma com
  reserva só-stdlib quando o pacote falta.
- O núcleo não lê `config.ini` nem credenciais por conta própria: a
  base de configuração recebe caminho/seção de quem chama, e
  credenciais ficam fora da tabela e do `set` genérico. Variáveis de ambiente
  aceitas: `ULTRA_CORE_MXM_TRADUCAO=off`,
  `ULTRA_CORE_MXM_ISRC=off` (os nomes antigos `QOBUZ_DL_MXM_*`
  continuam aceitos) e `ULTRA_CORE_DEMORA=off|quiet|json`.
- Testes nunca tocam a rede real.

## Desenvolvimento

```
pip install -e ".[dev]"
pytest
ruff check .
ruff format --check .
mypy ultra_core
vulture ultra_core --min-confidence 80
```

Para acelerar atualizações, as skills do projeto ficam em [`skills/`](skills/README.md): a do núcleo e a compartilhada dos programas ultra (fonte única das regras comuns, que qobuz, tidal e deezer apontam em vez de copiar).

O Ruff mora num workflow só (`.github/workflows/ruff.yml`, modelo
em `docs/ci-colavel/ruff.yml`): em push/PR ele confere
`ruff check .` + `ruff format --check .`; o disparo manual com
`corrigir: true` ordena imports (`ruff check --select I --fix`),
aplica o autofix geral e formata (`ruff format .`), commitando na
branch e redisparando a validação nela. Local, o equivalente do corrigir é rodar esses três
comandos na ordem -- ou deixar o hook fazer: o
`.pre-commit-config.yaml` (rev `v0.17.8`, a mesma versão do piso
`ruff>=0.17.8` do extra `dev`; subir os dois juntos) roda
`ruff-check --fix` + `ruff-format` a cada commit depois de
`pre-commit install` (o `pre-commit` vem no extra `dev`). O CI
segue instalando o Ruff mais novo sem pin, então o hook local
antecipa o portão, não o substitui. mypy e Vulture seguem no
`qualidade.yml`.
Todos os workflows usam `actions/checkout@v7` (o
`publicar-wiki.yml` foi o último a sair do `@v4`, em
2026-12-24, com modelo idêntico em
`docs/ci-colavel/publicar-wiki.yml`); o Dependabot semanal
(pip + github-actions) etiqueta os PRs com
`dependencies`/`github-actions`/`python`.

A **auditoria semanal compartilhada** mora aqui
(`.github/workflows/auditoria-reutilizavel.yml` +
`tools/auditoria_semanal.py`, só biblioteca padrão): cada
repositório ultra tem só o chamador `auditoria-semanal.yml`
(segunda 09:00 America/Recife + manual, fora de PR/push; os
programas fixam o reutilizável por SHA). Com foco principal em assincronicidade (bloqueios no laço de
eventos, pools/filas sem teto, tasks e offload com
`to_thread`/`rodar`, com inventário async no relatório), ela
verifica também documentação x versão do código, marcadores
pendentes, workflows
sem `permissions:`/action em branch móvel e pin do ultra-core sem
faixa, relata novidades externas deduplicadas (PyPI/OSV faixa x versão nova,
vulnerabilidade, requires-python e wheel pura p/ o a-Shell; Python
série nova/EOL e API depreciada; Actions major nova/branch
móvel/write-all/pin atrasado; a-Shell release/commit recente em
Python/subprocesso/Atalho/pip; streaming sem fonte oficial
automatizável vira limitação registrada) numa issue única por
programa, atualizada só quando o fingerprint muda, sem
auto-update e com mudança/impacto/risco/teste/recomendação por
item; aplica só correções seguras do Ruff e, havendo diff, abre
ou atualiza um PR `auditoria/semanal` com motivo, melhoria e
evidência de cada achado -- nunca merge automático; sem diff,
nenhum PR, só o relatório no resumo do job. Ocorrência async
justificada pode ser anotada no código com
`# async-audit: accept[<categoria>] — motivo` (categoria
conhecida e motivo útil obrigatórios; a exceção aceita aparece
no inventário do relatório).

Licença: GPL-3.0-or-later (ver `LICENSE`).
