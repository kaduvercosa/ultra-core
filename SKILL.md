# SKILL.md — memória do projeto ultra-core

> Memória oficial do projeto (mesma convenção do qobuz-dl-ultra e do
> tidal-dl-ultra): ao alterar, atualize as seções afetadas e acrescente uma
> linha ao registro no fim. Não invente fatos.
> Camada curta para acelerar atualizações: [`skills/`](skills/README.md)
> (skill do núcleo + skill compartilhada dos programas ultra, fonte única
> das regras comuns que os programas apontam em vez de copiar).

## 1. O que é

Pacote `ultra-core` (versão `0.10.9` no código, **preparada para
release** na `master`, ainda sem tag/release; a última publicada
no PyPI é a `0.10.8`, de 2026-12-29, release `v0.10.8`). A
0.10.9 reúne o acumulado desde a 0.10.8: auditoria semanal
compartilhada dos repositórios ultra (#104-#106, exceções async
documentadas no #108), cache persistente do MusicBrainz e
checagem da raiz do scan fora do laço de eventos (#107), prazo
da busca de nome da fila limitado ao orçamento (#109) e letras
LRC/Neutron do núcleo (save_lrc legado fora do completar e
derivado do local, upgrade bilíngue intercalado, conversão local
no --force a partir de TTML/campo/sidecar). A 0.10.8
publicada inclui a correção do #102:
antes de ler tags embutidas em FLAC/MP3/M4A, o motor confere se o
áudio existe; sidecars continuam sendo lidos. A 0.10.7 publicada
trouxe o roteamento do Deezer no `udl` e na fila; a 0.10.6 trouxe
formato/local das letras e o campo `LYRICS-<LANG>` só da tradução
no papel do núcleo; release `v0.10.6` com notas integrais do
artifact do changelog automático; a 0.10.5 trouxe o buffer
ordenado do Atalho; a
0.10.3, também publicada em
2026-12-25, trouxe o anel do Atalho cumulativo na rodada contra
o timeout do álbum; a
0.10.2 traz o mix do Tidal com paridade de
playlist e a restauração de handler de sinal sem atropelar
troca; release `v0.10.2` com corpo vazio na criação e notas
integrais do artifact do changelog automático; a 0.10.1
traz a API compartilhada de FFmpeg do PR #68 e o repin do
changelog automático para `e83b2578`; antes, 0.9.4 em
2026-12-22,
0.9.3 também em 2026-12-22, 0.9.2 em 2026-12-21 e 0.9.1/0.9.0 em
2026-12-20; a 0.9.4 traz a correção da raiz do caminho
multibyte e do backup sem segredos do PR #43. A 0.10.0 reúne o
acumulado desde a 0.9.4: fila única/retry/Atalho 32/nome em
qualquer porta, COMMENT com categorias, desempenho, cobertura,
canário de Python futuro ativo, artifact do changelog
automático, Ruff unificado + pre-commit, modelos coláveis de
todos os workflows e aviso de demora -- README/docs/wiki
distinguem sempre a versão publicada no PyPI da `master`
quando ela tiver código não lançado -- a 0.10.9 está preparada
na `master`, ainda sem tag/release; o PyPI segue em 0.10.8 até a
publicação. A 0.10.7 inclui reconhecimento/roteamento do Deezer
e a integração dele à fila única/Atalho/nome/retry; a 0.10.8 inclui
a correção do #102 para áudio ainda inexistente), núcleo compartilhado do qobuz-dl-ultra, do
tidal-dl-ultra e do deezer-dl-ultra. Nasceu na
Fase 1 do plano do núcleo compartilhado (2026-12-13), com a pilha de
letras extraída do qobuz-dl-ultra; a Fase 2a (2026-12-13) acrescentou o
subpacote `ultra_core.tags` (tags/metadados genéricos FLAC/MP3/M4A) e a
Fase 3 (2026-12-13) o subpacote `ultra_core.biblioteca` (catálogo
`library.db`, banco de dedup, sentinela, nomes e scan únicos) e a
Fase 4 (2026-12-13) o subpacote `ultra_core.ui` (accent, caixas, árvore
de downloads, painéis home/help/doctor, base do seletor) mais
`ultra_core.configuracao` (tabela única de chaves + migração).
Os lotes 4/5 da paridade (2026-12-13) acrescentaram
`ultra_core.apple` (capa Apple HQ + links, prova de identidade por
UPC/ISRC), `ultra_core.auxiliares` (Tracklist.txt, .report.json/
report.html, collection_index.jsonl) e `ultra_core.musicbrainz` (IDs
opt-in), extraídos do qobuz-dl-ultra com vocabulário parametrizado, +
as chaves comuns `og_cover`/`no_credits`/`musicbrainz`. A 0.4.1 (cor só
em comandos/rótulos na home/ajuda) e a 0.5.0 foram publicadas no PyPI
em 2026-12-13 e adotadas pelos dois programas. A 0.8.0
(2026-12-15, fatia "qualidade real em tudo", só o núcleo) acrescentou
`ultra_core.qualidade`: `QualidadeReal`/`agregar_qualidades`/
`sondar_qualidade` como base única de terminal/tags/resumo/pasta dos
dois programas; adoção em cada programa é a fatia seguinte (a 0.7.0 do
resumo estruturado não teve tag nem PyPI: saiu junto da 0.8.0). A 0.8.1
(2026-12-16) trouxe o workflow de changelog automático da release e
anotações de tipo no engine de letras, sem mudança de comportamento.
A 0.8.2 (2026-12-17) acrescenta `ultra_core.replaygain`, medição local
opcional com FFmpeg/EBU R128 e cálculo puro das tags de faixa, sem
dependência Python nova. A 0.8.3 (2026-12-19) ajusta letras bilíngues
e a captura/diagnóstico do ReplayGain; a 0.8.4 (2026-12-19) acrescenta
`ultra_core.auxiliares.destinos` (preflight de diretório de download
com fallback do consumidor). A 0.9.0 (2026-12-20) acrescenta
`ultra_core.pool` (`run_pool` com backpressure), para os dois
programas pararem de criar task/coroutine por faixa. A 0.9.1
(2026-12-20, mergeada no PR #20 e publicada no PyPI) fecha o contrato
de erro fatal/cancelamento do pool (`is_fatal` opcional), corrigindo
travamento com fila cheia,
autocancelamento virando `KeyError`, limpeza interrompida/perdida e
Ctrl+C genérico, para os programas removerem as proteções locais.
A 0.9.2 (2026-12-21, publicada no PyPI nesse dia) reúne o acumulado desde a 0.9.1: orquestrador `udl`/`ultra-dl`
com home de logo, busca perguntando a plataforma e
`python3 -m ultra_core`; `accent_color` nomeado sem bloquear; painel
LINKS com links segmentados clicáveis dentro do retângulo, COMMENT
destrinchado e painel OPÇÃO ALTERADA; compatibilidade dos shims;
portões de qualidade bloqueantes com matriz CI Python 3.10--3.15; e o
desempenho medido (pool com fila interna, executores dedicados,
relatório com cache/coalescência, capa Apple com dedup/cache e teto
em streaming, SQLite/scan/texto rápidos). A 0.9.3 (publicada no PyPI
em 2026-12-22) reúne o acumulado desde a 0.9.2: o
cross-platform do núcleo (mergeado em 2026-12-21): `ultra_core/plataforma.py` +
`ultra_core/cache.py` para Windows/macOS/Linux/iOS-a-Shell/Termux --
comando/executável na regra do Windows (`PATHEXT`, `.bat` via
`cmd /c`), orçamento de caminho total/bytes e colisão
case-insensitive/NFC-NFD, config/cache nativos por sistema com
migração sem perda, Termux detectado, PowerShell/UTF-8/VT, doctor
expandido (`--json`/`--completo`), OSC 8 completo, escrita atômica
em todos os escritores, cache compartilhado com TTL, fila com retry,
SIGTERM repassado e notificação opt-in; CI Windows/macOS arm64
Python 3.10+3.13 ativo em `.github/workflows/tests-crossplatform.yml`
desde 2026-12-21 (modelo em `docs/ci-colavel/`, alinhado byte a
byte ao ativo após a colagem de 2026-12-22). Quem instala do PyPI
(0.10.4 publicada) já recebe o
cross-platform e a correção da raiz do
caminho multibyte/backup sem segredos (PR #43).
A caça a bugs do PR #36 (mergeado em 2026-12-22) corrigiu quatro
achados: dica de reparo
editável com o interpretador do dispositivo (`py` no Windows,
`python3` no macOS/Linux, interpretador atual em venv; `pip` pelado
só no a-Shell/Termux), arquivo sem extensão não sombreando o `.exe`
do `PATHEXT` no Windows, `find_spec` com guarda (`__spec__` None
vira "não instalado"/HTTP/2 desligado, sem traceback) e filho morto
por sinal entregando `128 + sinal`, nunca código de saída negativo.
Depois, a fatia de pacotes PyPI prioridade 1+2 no núcleo:
`httpx[http2,socks]` declarado e novo
`ultra_core.utilidades` (`aiolimiter` no MusicBrainz a 1 req/s e
para as APIs dos programas, `filelock` na trava do `.report.json`
com timeout/órfão/degradação, `wcwidth` na largura de
painéis/árvore/resumo sem mudar o desenho; todos Python puro com
reserva só-stdlib) e a tradução automática opt-in das letras
(`lyrics_auto_translation`, desligada por padrão; regras na §2) --
é a fatia que a ponte
`auxiliares/utilidades.py` do qobuz (PR #86) esperava, procurando
`AsyncLimiter`/`FileLock`/`largura_celulas` neste módulo. Na mesma
fatia, macOS saiu do CI de PR/push (fila do GitHub cancelava sem
rodar): modelo em `docs/ci-colavel/` com macOS só semanal/manual e
Windows em push/PR, colado no workflow ativo em 2026-12-22 (main 8b2f1a4).

## 2. Regras que não se quebram

- **Nenhuma espera possível fica muda** (`ultra_core.demora`,
  desenho aprovado em 2026-12-23, linhas encurtadas em
  2026-12-27 e incluídas na 0.10.7 publicada): 0--4 s nada, linha viva TTY
  aos 5 s (1x/s, curta `Rótulo: provedor · tempo`, sem repetir
  título/item da largada nem etapa/provedor/motivo redundante,
  rótulo antes de `:` em accent e resto padrão), espera
  conhecida >= 4 s imediata só com a regressiva (`tenta em 20s`),
  permanente `[!]` aos 30 s e depois <= 1/min no mesmo formato,
  fechamento/resumo >= 30 s curtos, paralelo agregado
  (`2 esperas: MusicBrainz · 17s`), barra sem bytes com
  `sem dados · Xs`, qualquer largura sem última coluna
  (truncamento por células com prefixo, motivo/tentativa caem
  antes de etapa/provedor/tempo), não-TTY só permanentes sem
  ANSI, JSON só evento completo no canal de eventos, quiet nada
  até 60 s, `NO_COLOR`/ASCII, login/QR sem permanente mas com
  validade curta, Atalho texto puro <= 32 sem vazar. Etapa
  (`step_inline`) e demora dividem o mesmo slot físico de linha
  viva: atualização no mesmo lugar, um branco antes (dentro do
  bloco `Baixando`...`Concluído`, colada sem branco interno e
  respiro só entre blocos/painel), permanente
  ocupando o slot sem branco a mais/salto, largura viva do TTY
  vencendo `COLUMNS`/boot maiores que a janela (a-Shell/iPad).
  Motivo é
  vocabulário fechado pt-BR; nunca token/URL query/código. Sem
  thread nova
  (tarefa no laço principal, fatias no síncrono, executor
  existente). O núcleo instrumenta HTTP resiliente, Apple,
  MusicBrainz, trava/relatório/SQLite, sonda/update do `udl`,
  backoff/batimento da fila; programas configuram a superfície
  (`configurar_demora`) e adaptam os modos deles.
- **README/docs nunca vencidos**: mesmo após lançar versão,
  atualizar README inteiro e informações relacionadas (docs,
  wiki fonte/publicada, CHANGELOG, SKILL, modelos ci-colavel),
  distinguindo versão publicada no PyPI de `master` não lançada
  (regra de Eduardo, 2026-12-24).

- Só dependências Python puras: `httpx[http2,socks]`, `aiolimiter`,
  `filelock`, `wcwidth`, `mutagen`, `tqdm`, com pisos conservadores
  (`httpx[http2,socks]>=0.24`, `aiolimiter>=1.1`, `filelock>=3.13`,
  `wcwidth>=0.2.5`, `mutagen>=1.45`, `tqdm>=4.62`) -- a
  documentação do a-Shell (holzschu/a-shell) só permite pacote puro
  via pip, e os três de `ultra_core.utilidades` ainda degradam para
  reserva só-stdlib sem o pacote. Nada que quebre o a-Shell. FFmpeg é opcional
  (`ultra_core.ffmpeg` descobre/sonda, `ultra_core.replaygain` mede;
  desde a 0.10.1 publicada no PyPI), injetável via `ffmpeg_location` e não é dependência
  Python; sem ele, a análise retorna `None` com motivo claro. Recursos compilados só como extras opcionais com degradação
  elegante, nos nomes dos programas e sem piso de versão:
  `covers` (Pillow, prova da capa Apple; sem ele "não verificada") e
  `speed` (rapidfuzz, fuzzy do scan; sem ele `difflib`), mais `all`.
- O núcleo não conhece Qobuz nem Tidal e não lê `config.ini`/credenciais
  -- única exceção estreita: `ultra_core.orquestrador` (entry point
  opcional `udl`/`ultra-dl`, 2026-12-20) e `ultra_core.fila` (fila
  única compartilhada, 2026-12-23) conhecem hosts e nomes de
  comando dos dois só para rotear pela URL, guardar a fila comum e
  chamar o programa instalado como subprocesso, com repasse fiel;
  sem API, sem credencial, sem lógica de download, config própria
  de roteamento (`Documents/.ultra-dl` no a-Shell) e fora do
  `import ultra_core`.
  ISRC/ID pelado nunca roteiam por chute: `--em` ou padrão no config.
  Programa ausente avisa com o dispositivo detectado
  (iOS/a-Shell, Android/Termux, Windows, macOS, Linux) e o comando
  literal de instalação por pip daquele aparelho, sem bloquear o
  outro programa.
  por conta própria (caminho/seção entram como parâmetro; ver Fase 4). Opções entram como `OpcoesLetra` (duck-typed); user-agent,
  terminal e sessão HTTP são injetáveis, com padrões neutros. Nas tags,
  opções entram como `OpcoesTags` e o específico de cada serviço (nome da
  fonte, chaves de ID, links do COMMENT) como `VocabularioServico`.
- `gravar_tags` preserva por padrão tags existentes fora do dicionário de
  entrada (desconhecidas e de outro vocabulário) e a capa existente;
  limpeza total só com `preservar_desconhecidas=False`. Não regredir
  isso: é o critério da Fase 2.
- COMMENT tem endereço fixo por categoria/slot no registro único
  `ultra_core/comentario.py` (reexport em `ultra_core.tags`):
  01 ORIGEM `fonte`; 02 QUALIDADE `qualidade`/`maximo_servico`/`hi_res`;
  03 FAIXA `duracao`/`tipo`/`lancamento`/`trk_id`; 04 LINKS DO SERVIÇO
  `faixa_servico`/`album_servico`/`artista_servico`; 05 LINKS EXTERNOS
  `faixa_apple`/`album_apple`; 06 CAPA `capa_embutida`/`capa`; 07 LETRA
  `letra`; 08 NOTAS (usuário/desconhecidas, ordem relativa). Decisões
  de Eduardo (2026-12-23): cabeçalho de categoria só no painel, slot
  vazio colapsa, notas sempre em 08. Programas montam/mesclam só por
  `montar_comentario`/`mesclar_comentario`/`atualizar_comentario`
  (troca no slot; sem valor novo mantém o antigo; vazio nunca apaga;
  duplicata do mesmo serviço sem novo = primeira ocorrência;
  excedente de outro serviço no mesmo slot (biblioteca mista
  qobuz+tidal) preservado com texto exato na 08, inclusive ocupante
  deslocado por valor novo de outro serviço, e segue alimentando a
  tag de link derivada dele; fragmento preenche depois;
  legado `Cover:`/`Álbum na Apple Music:`/EN/`" | "` reconhecido
  preservando texto até reescrever) e comparam diff por
  `comparar_comentarios` (só reordenar não é diff nos outros
  caminhos; no `tags` retroativo, decisão de Eduardo em 2026-12-23,
  reordenação pura conta como alteração e regrava -- decisão por
  `precisa_canonicalizar_comentario`/
  `forcar_ordem_canonica_comentario`/
  `mesmo_conteudo_fora_de_ordem`, segunda execução sem mudança).
  Ninguém anexa linha de COMMENT no fim à mão em nenhum caminho.
- Só letra sincronizada é gravada; letra plana é sempre descartada.
  Idioma rotulado é o da letra entregue: detecção confiante pelo
  texto vence o metadado do provedor (PT rotulada EN vira PT em
  `language`/estruturada/campo `LYRICS-<LANG>`/COMMENT 07/
  `LYRICS_LANG`; bilíngue original e tradução separados; Qobuz sem
  `lang` é `unknown`, nunca chute `en`; sem evidência, `unknown`
  fica `unknown`).
  Contrato absoluto (2027-01-01, `master` sem publicar; PyPI segue
  anterior): só sincronizada em qualquer hipótese
  (download/fila/retry/Atalho/delegado via núcleo,
  `lyrics`/`tags`/`--force`/existente/sidecar/`UNSYNCEDLYRICS`;
  LRCLIB plain, TTML sem tempos, nativa sem sincronia e Google
  sobre plana recusados). `only_synced_lyrics=false` antigo não
  reabre: leitura normaliza `true`, `completar` corrige p/ `true`,
  `definir false` grava `true`, `OpcoesLetra(False)` vira `True`.
  Sem sincronizada nada novo grava; existente plana não completa
  (`kept_existing=False`) e fica intacta até upgrade seguro.
  Matching LrcRed: identidade forte título/artista/álbum/ISRC
  vence duração divergente (2:12 x 2:28); sem ela, tolerância
  recusa homônimo. Word-by-word desativado por padrão em todos:
  `lyrics_word_sync=false` na ausência, config exemplo/completar
  e docs; explícito `true` preservado; desligado converte LRC
  estendido/TTML palavra->linha preservando timestamp da linha e
  tradução no mesmo timestamp.
  Regra do `--force` (2026-12-27, incluída na 0.10.7 publicada):
  `decidir_substituicao_letra`/`letra_sincronizada_valida` +
  `fetch_and_inject(forcar=True)` -- plana/vazia aceita sincronizada
  válida (verso + duração), sem sincronizada que sirva a existente
  plana fica intacta mas não completa (`kept_existing=False`),
  vazia/plana nunca apaga nem
  rebaixa boa (rank/tipo piores fora, humana não vira automática,
  empate só no force, rank desconhecido = boa); sem `better_than`
  o teto deriva da gravada por destino (embutida/sidecar/TTML):
  destino vazio preenche sem teto do outro, candidata grava só
  onde não rebaixa, fonte do TTML vai no próprio XML
  (`ultra-core:fonte=`, arquivo e embutido); irmãos passam
  `forcar` no `--force`. Matriz `--force` auditada (2026-12-30):
  download completo pula/incompleto completa/force rebaixa pela
  configuração atual; retry só falha/parcial; tags sobrescrevem com
  valor novo e vazio nunca apaga (corrigido: `gravar_tags`/sessão
  apagavam com `""`/`[]`; remover é `remover_chaves`, limpeza total
  é `preservar_desconhecidas=False`); config completar só acrescenta
  faltante, definir só a chave nomeada; lixeira só em
  `doctor --fix`/`cleanup`; `udl` delega fiel; dry-run não grava,
  idempotente (`tests/test_force_matriz.py`).
  Humana primeiro/Google por último + identidade (2026-12-27,
  incluída na 0.10.7 publicada): humana de provedor entrega sem Google;
  Google só após a cascata humana completa (teto 15 s, anúncio só
  na consulta real). `LyricsCandidate` carrega identidade declarada
  (isrc/upc/duration/track/artist/album); barreira
  `_identidade_compativel` rejeita ISRC divergente, UPC divergente
  sem ISRC exato, duração ±4 s, título/versão, artista e álbum
  divergentes; `select_candidate` (Bini/LrcRed) idem. Parâmetro só
  onde a API aceita (Musixmatch `track_isrc`, LrcRed ISRC,
  LyricsPlus `isrc`, Bini seleção com UPC); resto é validação
  local, sem inventar campo.
  Gravar principal sincronizada aposenta o `UNSYNCEDLYRICS` ao
  lado dela (FLAC/MP3/M4A, motor/tags/sessão); sem principal
  sincronizada nova, o existente fica intacto e nenhum novo é
  gravado.
- Formato/local das letras independentes (`lyrics_format=lrc|ttml|ambos`,
  `lyrics_location=embutida|arquivo|ambos`, padrão `lrc`+`embutida`;
  `lyrics_word_sync=false` padrão/independente (ausência, config
  exemplo/completar e docs; `true` explícito preservado);
  `lyrics_ttml=true` legado migra
  para ambos/ambos sem apagar): TTML embutido no campo `LYRICS_TTML`,
  arquivo é sidecar `.lrc`/`.ttml`, destino fora da matriz nunca apaga
  o existente; TTML a partir do modelo
  estruturado (`ultra_core.letras.ttml`, candidata carrega
  `estruturada`), raiz `xml:lang` original, tradução no `<head>`
  `ttm:translation type="subtitle"` com `automaticallyCreated` só na
  automática (humana vence), `xml:id`/`for`, `end` só conhecido ou da
  próxima linha/palavra, spans de palavra só com
  `lyrics_word_sync=true` explícito. Representação da tradução: `lyrics_separate_translation=false`
  (padrão, juntas) intercala original+tradução em `LYRICS` com
  timestamps iguais (Neutron), sem campo; `true` (separadas) grava
  original só em `LYRICS` e tradução só em `LYRICS-<LANG>`, sem
  duplicar, só com LRC embutida na matriz formato x local (FLAC
  Vorbis, MP3 TXXX com principal USLT e tradução USLT preservada,
  M4A freeform; vários USLT de outro programa leem sem colapsar;
  vazio nunca apaga). Juntas (mesmo timestamp) é o padrão que
  Neutron/Poweramp/OpenLyrics leem; separadas é opt-in de arquivo
  e nenhum player comum lê `LYRICS-<LANG>` (tradução pode não
  aparecer) -- aviso na descrição da chave. Migração de
  representação existente é só com
  `--force` nos dois sentidos, preservando alternativa
  diferente/multivalor/outro idioma; sem force, juntas fica juntas
  e separadas fica separada. COMMENT slot 07
  nomeia só o que existe (`campo LYRICS-PT, TTML embutido, TTML
  arquivo`). Retroativo `aplicar_derivados_letra` sem rede/Google
  completa derivável inequívoco conforme matriz/opt-in, sem
  rebaixar, idempotente; `.ttml` é relacionado no `organize`
  (`relacionados_letra`/`destino_relacionado`).
- Tradução automática das letras é opt-in e vem desligada
  (`lyrics_auto_translation = false` na tabela comum e em
  `OpcoesLetra`): ligada pelo usuário (assistente dos programas pergunta
  com aviso explícito), só entra no ponto de entrega, quando nenhuma
  fonte trouxe tradução humana -- a reserva continua buscando humana e
  humana sempre vence, sem chamar o Google. O serviço é o Google Tradutor
  web **não oficial** (`translate_a/single`, `client=dict-chrome-ex`,
  `sl=auto`), com as linhas da letra enviadas ao Google; original +
  tradução no mesmo timestamp, sem trocar letra/tempos, música já no
  idioma de destino não duplica e falha/429/timeout mantém só a original
  (fail-open, tentativa única, nunca trava o download). Teto total do
  Google: 15 s no máximo (ou `network_budget` menor) com
  `limitar_timeout=True`, compartilhado entre fila do semáforo e todos
  os lotes -- lote seguinte só com o timeout restante, resposta tardia
  descartada; com `total_budget` (ex.: 45 s do deezer) vale o menor
  entre 15 s e o restante, sem `total_budget` os 15 s continuam valendo
  e prazo vencido entrega a original sem tradução (nem cache fura).
  `on_provider` anuncia `"Google Tradutor"` só na consulta real (sem
  cache, linhas enviáveis, prazo vivo), antes do semáforo.
  `translation_kind`
  (`""`/`"humana"`/`"automatica"`, TTML marcado como automático inclusive)
  vai na candidata, no resultado e no COMMENT
  (`... bilíngue EN+PT, tradução automática`); rank de bilíngue automática
  não ganha o impulso da humana (Musixmatch 4, Unison 5, Qobuz 2) e o
  retroativo (`better_than` + `current_translation_kind` do COMMENT)
  compara rank e tipo: humana gravada nunca perde para automática/sem
  tradução, automática/sem tradução pode virar humana no empate de rank
  (LrcRed inclusive). Intercalar preserva `[offset:]`/pausa vazia e
  tradução igual a verso de outro horário. Sem dependência nova (sessão
  httpx existente; a-Shell ok).
- Biblioteca (Fase 3): schema único do `library.db` é a v6 (base: v5 do
  qobuz); banco tidal v1 e qobuz v5 migram de forma aditiva sem perda e
  o programa antigo continua abrindo o banco migrado -- não regredir a
  ida e volta. O banco de dedup único (PK `(id, media_type, quality)`)
  migra os dois formatos sem perda, mas o `db.py` antigo do qobuz não
  deve voltar a escrever nele (adoção troca o módulo junto). Sentinela:
  escrita no payload único (`success` real + `path`, `quality`
  unificada), leitura aceitando os payloads antigos dos dois. Nomes:
  templates/sanitização/truncamento/release-type do qobuz + reservados
  do Windows do tidal; sufixo de qualidade sem `[ATMOS ]`. O específico
  de cada serviço entra como `VocabularioBiblioteca` (`source`, chaves
  de ID de tag, nome do arquivo de dedup); os nomes históricos da API
  (`LibraryDB`, `build_payload`, `run_scan`, `is_downloaded`...) foram
  mantidos para a adoção ser trocar o import. Só `sqlite3` da stdlib
  (sem aiosqlite) e rapidfuzz opcional no scan (fallback difflib).
- UI/config (Fase 4): o núcleo não lê env de programa (`QOBUZ_DL_BOX`
  etc. viram parâmetro `estilo_caixa`/`teto_caixa` de `TerminalUI`), não
  lê `config.ini` por conta própria (caminho/seção entram como
  parâmetro) e não ganha colorama/prompt_toolkit -- ANSI à mão, medição
  por células com `unicodedata`, tema do seletor como dict. A tela do
  seletor (key bindings/navegação) continua nos programas nesta fatia.
  Apresentação de operação é um desenho só
  (`ultra_core/ui/apresentacao.py`): teto único de 72 colunas, painel
  com conteúdo (sem corpo, sem caixa -- nada de caixa-título vazia),
  pares `rótulo: valor` com rótulo em accent e valor/explicação na cor
  padrão, legenda de cores, bloco por item `[+]`/`[-]`/`[!]` com diff
  `~ CAMPO:`/`-`/`+`, resumo explicado com conclusão e comando
  sugerido em accent, um respiro entre blocos e nenhum no início. A
  heurística do `:` (`parece_rotulo`/`colorir_rotulo`) é única e não
  colore fragmento de explicação (`a 4; padrão:`, `socks5 exige:`);
  home/ajuda/doctor usam a mesma. Título de painel sem emoji. O
  resumo final de download é o mesmo desenho
  (`Apresentacao.resumo_download` + `ItemResumo`, desenhado por
  `TerminalUI.summary_downloads`/`summary`): painel de até 72, pares
  `rótulo: valor`, itens resumidos (5 + `… e mais N`; falhas/puladas
  sempre todas), qualidade/diagnóstico em frase única empilhados no
  estreito, respiro entre seções, decimais com vírgula e nada de
  `notes` cinza (texto livre só como compatibilidade, na cor
  padrão). `Painel.detail` idem: rótulo/comando em accent, sem cinza
  inteiro. Painéis home/ajuda/doctor usam `terminal - 1`. Resumo
  explicado empilha o par no estreito quando a coluna do valor
  espremeria a explicação. Painel LINKS
  (`Apresentacao.painel_links`/`LinkPainel`/`hiperlink`): rótulo
  legível em accent e URL abaixo dentro do retângulo, na largura
  única do painel (nunca alargado); com clique (cor/TTY, fora do
  espelho do Atalho) cada segmento visual da URL fecha/reabre o
  OSC 8 com terminador ST, a URI INTEIRA e o mesmo `id` derivado
  da URL (um link só, sem vazar da borda; tocar qualquer trecho abre
  o endereço completo; concatenar os trechos devolve a URL
  exata) e a borda fecha em toda linha; `NO_COLOR`/sem TTY/espelho
  degrada sem retângulo nem ANSI nenhum, URL pura e íntegra numa
  linha só fora da caixa e copiável; esquema não-web nunca vira
  clique; escape/controle vindo da plataforma é removido da URL e
  espaço cru vira `%20`.
  COMMENT destrinchado e agrupado (`partes_comentario` +
  `Apresentacao.linhas_comentario`): cada parte do COMMENT técnico
  na própria linha, agrupada pela categoria do registro único
  (01 ORIGEM ... 08 NOTAS, cabeçalho só no painel), ordem dos
  endereços fixos, rótulo em accent e coluna de valores fixa no
  maior rótulo canônico, no painel de pares, no `Painel.kv` (OUTRAS
  TAGS do inspect) e no diff -- nunca a massa agarrada; link do
  COMMENT segue a regra de segmentos dentro do retângulo. Painel
  OPÇÃO ALTERADA
  (`painel_opcao_alterada`): `Opção`/`Antes`/`Agora`, vazio como
  `(vazio)`.
  Config: nome/polaridade/default únicos na tabela `CHAVES_COMUNS`,
  leitura migra as chaves antigas dos dois (nova manda), valor inválido
  é `ErroConfig` claro -- única exceção `accent_color` (cosmético, nunca
  bloqueia comando): nome básico EN/pt-BR (`red`/`vermelho`, tabela
  `ui/cor.CORES_NOMEADAS`, caixa/acento/hífen ignorados) normaliza para
  `R;G;B` canônico na leitura/validação/`set` e na UI/seletor, e valor
  inválido degrada para o padrão com aviso no log, sem `ErroConfig`;
  credencial fora da tabela e do `set` genérico, formato do INI intacto
  (edição preservando comentários, 0600).
- Qualidade real (`ultra_core.qualidade`, 0.8.0): bits/taxa/bitrate só
  quando reais e conhecidos -- nunca o teto do nível configurado (o
  "192 kHz" fixo do tier) como se fosse do conteúdo; sem fonte
  confiável, `qualidade desconhecida` e pasta sem qualidade falsa
  (`rotulo_pasta == ""`). Terminal/tags com vírgula decimal
  (`24bit/96kHz`, `FLAC 16-bit / 44,1 kHz`), pasta com ponto e bits/
  taxa (`[FLAC 24/96]`, misto `[FLAC 24/96 · 16/44.1]` até 3
  distintas, `[FLAC misto]`/`[misto]` acima), AAC/MP3 por bitrate sem
  profundidade PCM, Atmos `Dolby Atmos`/`ATMOS` sem número do
  contêiner. Agregação: `uniforme` só com 1 distinta conhecida e
  nenhuma desconhecida (bits/taxa uniformes só aí; misto devolve
  `None`), ordenação sem perda (bits, depois taxa) > Atmos > com
  perda (bitrate) > desconhecida. Probe (`sondar_qualidade`) só com
  mutagen (sem ffprobe, a-Shell ok), ilegível devolve `None` sem
  exceção, e **nunca** deduz Atmos/AAC do contêiner/extensão: `ec-3`
  volta `EAC3` (o mutagen não distingue DD+ comum de Atmos/JOC);
  Atmos só de quem sabe pela API (`QualidadeReal(atmos=True)`).
  `sufixo_qualidade` delega para `QualidadeReal.rotulo_pasta`
  mantendo o histórico (`ec-3` -> `ATMOS` só nessa função).
- FFmpeg compartilhado (`ultra_core.ffmpeg`, desde a 0.10.1
  publicada no PyPI):
  descoberta única
  `ffmpeg_location` explícito pasta/arquivo (expansão
  `~`/`$VAR`/`%VAR%`, chave comum `ffmpeg_location` vazia por
  padrão) > `ULTRA_CORE_FFMPEG_LOCATION` > `$APPDIR/bin` > PATH
  seguro (manual, sem cwd implícito do Windows, sem entradas
  vazias/`.`; PATHEXT seguro, batch via `cmd /d /s /c`, argv lista
  sem shell), explícito inválido sem fallback silencioso, ffprobe
  ao lado/`$APPDIR/bin`/PATH, aviso/motivo do
  `~/Documents/bin/ffmpeg.wasm` do a-Shell (prioridade no shell,
  invisível ao Python), sonda `-version`/`-encoders`/`-filters`
  com cache caminho+mtime+tamanho (`tem_filtro`/`tem_encoder`),
  `resumir_log_ffmpeg` com teto e `erro_deterministico_ffmpeg`.
  `resolver_executavel` com PATH vazio no env dado não vaza mais
  para o PATH real.
- ReplayGain local (`ultra_core.replaygain`, 0.8.2; API de FFmpeg
  desde a 0.10.1 publicada): `analisar_replaygain` usa FFmpeg/EBU R128
  sem alterar o arquivo, calcula ganho de faixa a -18 LUFS por
  padrão e converte o pico dBFS para amplitude linear;
  `calcular_replaygain` oferece o mesmo cálculo sem executar FFmpeg.
  Sem executável, arquivo decodificável ou medidas úteis, retorna
  `None`. `timeout` é orçamento total das tentativas (antes a
  tolerante dobrava p/ ~600 s), backoff curto, determinístico
  (recurso ausente/silêncio) não repete, `framelog=verbose` com
  fallback p/ build antiga e log retido com teto.
- Pool (`ultra_core.pool`, 0.9.0; contrato fatal/cancelamento 0.9.1):
  `run_pool(items, worker, *, workers=8, queue_size=None,
  is_fatal=None)` -- consumidores fixos sobre fila
  limitada interna (`queue_size or workers*2`, deque + futures;
  `asyncio.Queue` saiu do caminho quente medido), produtor bloqueia
  com a fila cheia (backpressure, inclusive gerador preguiçoso), nunca
  task/coroutine por item, sentinela de parada por worker. Resultado
  na ordem original; `Exception` comum do worker volta na posição do
  item sem cancelar o lote. Fatal (encerra o lote e propaga como ele
  mesmo, sem `ExceptionGroup`/`KeyError`/resultado parcial/órfã):
  `KeyboardInterrupt`/`SystemExit`/outro `BaseException`, erro do
  iterável, `CancelledError` espontâneo/autocancelamento e a
  `Exception` de item que `is_fatal(excecao)` marcar (predicado que
  levanta vira a fatal). Primeiro fatal manda: para de puxar do
  iterável, item na fila não começa, em voo são cancelados uma única
  vez cada e a limpeza assíncrona completa antes de propagar.
  Cancelamento externo propaga `CancelledError` após a limpeza, mesmo
  chegando durante a limpeza de um fatal; cancelamento repetido não é
  repassado aos workers (não interrompe a limpeza) -- em troca a
  propagação espera worker que ignora cancelamento, sem abandonar
  órfã. Encerrar antes do fim fecha o iterador uma vez sem puxar novo.
  Orquestração: `asyncio.TaskGroup` no Python 3.11+ (a-Shell 3.13
  inclusive) e caminho manual equivalente (tasks + `gather`) só no
  3.10, mesmo contrato nos dois -- nenhum erro de filho é entregue ao
  orquestrador (estado compartilhado registra o primeiro fatal e
  `run_pool` relança), e a supervisão roda sob `shield`, senão o
  TaskGroup engole autocancelamento/derruba a principal com
  `KeyboardInterrupt` de filho e o manual trava com fila cheia.
  Contrato fixo para os programas: `worker(indice, item)`; não
  capturar o `CancelledError` do pool como falha comum (relançar para
  o `asyncio.run` virar Ctrl+C em `KeyboardInterrupt` no topo).
- Código, comentários, mensagens, testes e commits em pt-BR.
- Testes nunca tocam a rede real.
- Variáveis de ambiente: `ULTRA_CORE_MXM_TRADUCAO`/`ULTRA_CORE_MXM_ISRC`,
  com os nomes antigos `QOBUZ_DL_MXM_*` aceitos por compatibilidade;
  `ULTRA_CORE_SQLITE_WAL=0` desliga o WAL dos bancos da biblioteca
  (nome antigo `QOBUZ_DL_SQLITE_WAL` aceito).

## 3. Estrutura

- `ultra_core/letras/engine.py`: `LyricsEngine` (cascata, tradução,
  gravação), `LyricsQuery`, `LyricsCandidate`.
- `ultra_core/letras/provedores_extra.py`: LrcRed, BetterLyrics, Unison,
  LyricsPlus, SimpMusic, KuGou, Megalobiz.
- `ultra_core/letras/binilyrics.py`: parser TTML com traduções por linha.
- `ultra_core/letras/ttml.py`: modelo estruturado, render TTML
  opt-in, campo `LYRICS-<LANG>`, derivação/retroativo sem rede e
  primitivas de sidecar relacionado (`.lrc`/`.ttml`).
- `ultra_core/letras/mxm_traducao.py`: checagens da tradução do Musixmatch.
- `ultra_core/letras/traducao_automatica.py`: tradução automática opt-in
  pelo Google Tradutor web não oficial (lotes ~3000 caracteres com
  sentinelas e validação dura, dedup de linhas repetidas, seção sem
  colchetes/reembrulhada, word-sync fora do envio, mesmo idioma e
  proporção inalterada alta descartam, semáforo global 2, cache em
  memória limitado thread-safe, fail-open total).
- `ultra_core/letras/provedores.py`: nomes/rótulos das fontes e
  `OpcoesLetra`.
- `ultra_core/letras/comentario.py`, `idiomas.py`, `terminal.py`
  (terminal neutro padrão).
- `ultra_core/http_resiliente.py`: retries/cooldown/orçamento.
- `ultra_core/http_cliente.py`: fábrica mínima de cliente síncrono.
- `ultra_core/comentario.py`: registro único do COMMENT
  (categorias/slots, montar/mesclar/ordenar/agrupar/comparar por slot,
  legado, largura fixa do painel; puro, só stdlib);
  `ultra_core/tags/comentario.py` é só o reexport junto das tags.
- `ultra_core/explicito.py` (master não lançado): marcador 🅴 único --
  `eh_explicito` (parsing robusto: `false/0/no/não/off/vazio/None`
  limpo, iTunes `1` explícito/`2` clean), `advisory_itunes`/
  `advisory_canonico`/`CHAVES_ADVISORY` (trio `EXPLICIT`/
  `ITUNESADVISORY`/`RATING` canônico igual em FLAC/MP3/M4A, `rtng`
  limpo/0 nunca vira 1), `titulo_com_marcador_explicito`/
  `titulo_sem_marcador_explicito`/`tem_marcador_explicito`/
  `nome_com_marcador_explicito` (🅴/`[E]` em qualquer posição:
  exatamente um como último token se explícito, nenhum se limpo).
  Template de faixa/playlist nunca duplica e o 🅴 sai sempre no fim
  do nome, depois de qualquer sufixo do template; `TITLE`/
  `TITLESORT` seguem o advisory entregue na gravação (explícito põe
  no fim, limpo tira; sem advisory o marcador do título move para o
  fim); remover advisory (`no_explicit_tag`) apaga só o trio.
  Pasta de álbum/playlist idem (🅴 no fim do último componente;
  template sem `{explicit}` e sem marcador de entrada não ganha
  🅴 inventado), Tracklist (conteúdo e nome do arquivo) nunca sai
  com `[E]`, `ALBUM`/`ALBUMSORT` movem o marcador do texto para o
  fim sem advisory inventar, e marcador colado entre palavras não
  cola o título. Busca/terminal/inspect/organize/retroativos dos
  programas usam estes helpers.
- `ultra_core/tags/modelo.py`: `OpcoesTags`, `VocabularioServico`.
- `ultra_core/tags/escrita.py`: `gravar_tags`/`ler_tags`/`ler_capa`
  (FLAC/MP3/M4A, mapeamentos ID3/átomos, preservação, link tags).
- `ultra_core/tags/capa.py`: `image_mime`, dimensões do cabeçalho
  JPEG/PNG/GIF/WebP, `imagem_quadrada` (sem Pillow).
- `ultra_core/tags/valores.py`: quebra multivalorada protegida,
  número/total. `ultra_core/tags/links.py`: URLs do COMMENT por
  vocabulário.
- `ultra_core/pool.py`: `run_pool` (workers fixos + fila limitada com
  backpressure, ordem preservada, exceção comum por item, `is_fatal`
  opcional, primeiro fatal/cancelamento externo encerra sem começar
  item da fila, limpeza completa uma vez, sem task órfã; TaskGroup
  3.11+/manual 3.10 com o mesmo contrato).
- `ultra_core/ffmpeg.py` (desde a 0.10.1 publicada):
  `descobrir_ffmpeg`/
  `DescobertaFFmpeg`, `sondar_ffmpeg`/`SondaFFmpeg` (cache),
  `argv_ffmpeg`, `resumir_log_ffmpeg`, `erro_deterministico_ffmpeg`,
  `ENV_FFMPEG_LOCATION`.
- `ultra_core/replaygain.py`: `analisar_replaygain` (FFmpeg opcional
  via `ultra_core.ffmpeg`, `ffmpeg_location`/`on_aviso`, orçamento
  total, -18 LUFS, sem escrita no áudio) e `calcular_replaygain`
  (cálculo puro); ambos devolvem `None` para medidas inválidas.

- `ultra_core/biblioteca/modelo.py`: `VocabularioBiblioteca`.
- `ultra_core/biblioteca/catalogo.py`: `LibraryDB` (schema único v6,
  migração aditiva v1/v5, WAL parametrizável, artistas seguidos).
- `ultra_core/biblioteca/dedup.py`: `init_db`/`create_db`,
  `is_downloaded`/`mark_downloaded`/`get_record`/`remove_record`/
  `purge`/`get_stats`/`handle_download_id` (+ wrappers `a_*`),
  `caminho_dedup`.
- `ultra_core/biblioteca/sentinela.py`: `build_payload`/
  `write_sentinel`/`read_sentinel`/`discover_sentinels`/
  `validate_folder`/`sentinel_identity`, `normalizar_payload`,
  `montar_qualidade`/`extrair_qualidade`.
- `ultra_core/biblioteca/nomes.py`: templates/placeholders,
  `nome_pasta_album`/`nome_faixa`/`caminho_playlist`/
  `nome_faixa_playlist`/`pasta_disco`, `sanitizar_componente`/
  `limpar_nome`, truncamentos, `classificar_release_type`/
  `rotulo_release_type`, `sufixo_qualidade`, `validar_template`
  (+ aliases históricos dos dois programas).
- `ultra_core/biblioteca/scan.py`: `run_scan`/`classify`/
  `build_library_index`/`find_album_folders`/`read_folder_metadata`/
  `mark_album_downloaded`/`unmark_album_downloaded`/
  `apply_review_choice`/`reconcile_sentinels` (completo, não mínimo).

- `ultra_core/ui/cor.py`: `Accent`/`PRESETS_ACCENT`/`preview_accent`/
  `escolher_accent` (injetável), `analisar_rgb` (aceita `R;G;B` e nome
  básico EN/pt-BR de `CORES_NOMEADAS`), `detectar_cor`/
  `detectar_unicode`.
- `ultra_core/ui/texto.py`: células Unicode ANSI-aware
  (`largura_celulas`/`quebrar_linhas`/`truncar`/`preencher`).
- `ultra_core/ui/terminal.py`: `TerminalUI` (mensagens, caixas
  `box`/`header`/`Painel`/`summary`, árvore sequencial/paralela atômica
  via contextvars, logging) + fachada de módulo (`terminal as ui`,
  `configure`, `estado_temporario`) com os nomes históricos do qobuz.
- `ultra_core/ui/apresentacao.py`: `Apresentacao` (painel com
  conteúdo, painel LINKS `painel_links` com URL segmentada dentro do
  retângulo e OSC 8 por segmento para a URL inteira, COMMENT
  destrinchado/agrupado `linhas_comentario`, painel OPÇÃO ALTERADA
  `painel_opcao_alterada`, pares, legenda de cores, bloco por item,
  resumo explicado, resumo de download estruturado
  `resumo_download`, conclusão, comando sugerido, texto/lista,
  `emitir`/`juntar`),
  `Par`/`LinhaResumo`/`BlocoItem`/`DiffCampo`/`ItemResumo`/
  `LinkPainel`, `hiperlink` (OSC 8 ST; sem cor/espelho, texto puro),
  `partes_comentario` (parser do COMMENT técnico),
  `LinhaLogica` (em `terminal.py`, a caixa não parte a linha),
  `juntar_blocos`, `colorir_rotulo`/`parece_rotulo`,
  `LARGURA_APRESENTACAO=72`; `TerminalUI.apresentacao()` liga ao
  terminal do programa e `summary_downloads`/`summary` desenham o
  resumo estruturado (assinatura posicional histórica mantida).
- `ultra_core/ui/paineis.py`: `render_home`/`render_ajuda_comando`/
  `render_doctor` puros e parametrizados (`ComandoInfo`). Na home/ajuda
  só os comandos, o logo e os rótulos curtos antes de `:` (com os
  dois-pontos) levam accent; bordas/títulos e o texto depois do `:`
  na cor padrão do terminal (`caixa(neutro=True)`; frase longa antes
  do `:` não é rótulo) e a versão logo abaixo do logo em cinza
  (`versao` como `<programa> <versao>`, ou `texto_versao` com a linha
  pronta quando o logo tem outro nome que o do uso). Doctor idem nos
  rótulos com `:`, resto como era; download segue com as caixas accent
  de sempre. A home do `udl` (`ultra_core/orquestrador/home.py`) usa
  esta primitiva: logo em bloco `ULTRA`/`CORE` (glifos 5x5 dos logos
  dos irmãos, `#` sem Unicode, texto `ULTRA-CORE` abaixo da largura
  do bloco), versão cinza centrada, `Uso: udl ...`, início rápido
  (dl/doctor/rotear/search), comandos, flags e dicas com o estado dos
  dois programas; `home_texto` aceita `largura`/`terminal` injetáveis
  (matriz 40/72/80, `NO_COLOR`/sem TTY sem ANSI).
- `ultra_core/ui/seletor.py`: ordenação, layout tabela/cartão/compacto,
  linha compacta/detalhes, tons/tema (dict), `HistoricoBusca`,
  `render_caixa_busca`. Sem prompt_toolkit.
- `ultra_core/configuracao.py`: `CHAVES_COMUNS`/`ChaveConfig`,
  `ler_valores` (migração), `obter`/`definir`/`completar`,
  `validar_valor`, `ErroConfig`.
- `ultra_core/qualidade.py`: `QualidadeReal` (forma canônica,
  `conhecida`, `rotulo_curto`/`rotulo_longo`/`rotulo_pasta`,
  ordenação maior->menor), `agregar_qualidades`/`AgregadoQualidade`
  (`distintas`/`grupos`, `uniforme`/`tem_desconhecida`,
  `tag_pasta` com colchetes e `quality_tag` sem, `linhas_resumo`/
  `texto_resumo`, valores uniformes p/ placeholders) e
  `sondar_qualidade` (probe mutagen FLAC/MP3/MP4-M4A, `None` sem
  exceção, sem deduzir Atmos). `biblioteca/nomes.sufixo_qualidade`
  delega para cá (+ `taxa_hz=`/`bitrate_kbps=` opcionais).

- `ultra_core/atalho.py`: telas do **banner do Atalho iOS em 32
  caracteres** (desenho aprovado por Eduardo em 2026-12-23, módulo
  puro p/ os três): `TITULO_MAX=32`, `ROTACAO_S=2.5` com progresso
  como tela-casa (metade do tempo; falha 8 s/espera/travamento
  preemptam), `prefixo_fila` só com mais de 1 link (sem
  `Fila 1/1`/`Álbum 1/1`), `prefixo_download` idem p/ o direto
  (`Download i/N ·` só com mais de 1 link); atual nunca maior que
  total em nenhuma primitiva -- par inconsistente (`08/01`: faixa
  do álbum contra total da fila/link único) perde total/prefixo e
  mostra `[08]`/`08`, sem clamp, inclusive título de andamento já
  gravado; `nome_curto`
  artista--título com
  orçamento dividido e corte no meio, `etapa_curta` de mapa curto
  (desconhecida = fase genérica, nunca linha crua), sequencial
  `tela_faixa_atual` com % dela, paralelo `tela_progresso` agregado
  + `tela_em_voo` por fase + `tela_ultima_pronta` rotulada +
  falhas na tela, `EstadoBanner`/`telas_banner` (1 em voo =
  sequencial; nomes ativos ciclam em ordem estável) e
  `motivo_curto` pt-BR (nunca `saiu com código N`). Progresso
  escalonado (aprovado 2026-12-25, desde a 0.10.4 publicada;
  buffer ordenado na 0.10.5 publicada):
  `tela_etapa_escalonada`/`FilaTelasEtapa`/`titulo_andamento`/
  `etapa_letra` (provedor + sincronia numa tela só:
  `LRCRED - sincronizada`, `não sincronizada`, `Sem letra`,
  tradução sem mutilar a etapa) --
  `[01/10] Nome - Download/Capa/Letra/LRCRED - sincronizada/Tags/
  Pronta ✓`, nome cortado com `…`, etapa inteira, ≤ 32, buffer
  ordenado por item na ordem total (numeração geral no misto,
  `registrar_item(s)` antes do pool, barreira do incompleto,
  `limpar_link`/`liberar_itens` sem descarte), 1 s por tela, sem
  intercalar e sem descartar/coalescer etapa, Pronta/Falha na
  ordem do item, `%` só no anel; quem emite o banner é o dono (inclusive
  delegado), o núcleo não sobrescreve o andamento durante a
  delegação nem zera o anel cumulativo, e o andamento
  compartilhado preserva a etapa ao caber em 32.
- `ultra_core/fila.py`: dono canônico da **fila única compartilhada**
  do udl, do qobuz-dl-ultra e do tidal-dl-ultra (desenho aprovado por
  Eduardo em 2026-12-23: uma fila só, consumidor esvazia tudo
  delegando o outro programa, perfil gravado no item, anel cumulativo na rodada
  `Fila i/N`). Módulo leve (stdlib + `plataforma` + roteamento, sem
  login/rede/pesado): `python3 -m ultra_core.fila
  adicionar|listar|nome|repetir|retry|limpar|baixar|remover` aceita
  link Qobuz ou Tidal roteando pelo host; desde a 0.10.2 publicada,
  mix do Tidal (`/mix/<id>`, `/browse/mix/<id>`,
  `listen.tidal.com/mix/<id>/u`, `tidal://mix/<id>`) é tipo
  próprio `mix` com paridade de playlist (coleção, etiqueta
  `[ TIDAL · MIX ]`, cache `tidal:mix:<id>` sem mesclar com
  playlist de mesmo id, delegação ao tidal-dl-ultra em
  terminal/fila/retry/Atalho); `FilaCompartilhada`/`Fila`
  é a porta que os irmãos adotam (`adicionar_varios`, `reivindicar`,
  `reivindicar_falho`, `concluir`/`devolver`/`devolver_falho`/
  `falhar`, `repetir`, `limpar`, `remover`, `nomes`/`guardar_nomes`,
  `nome_do_item`/`guardar_detalhe`, andamento com `modo`, marca
  `ativo` de 30 s) e `consumir` (async, p/ os irmãos) /
  `consumir_sincrono` esvaziam na
  ordem global, com link adicionado durante a rodada entrando na
  mesma rodada, falho com motivo, Ctrl+C devolvendo o atual e um
  consumidor só; `somente_iniciais=True` (download direto do
  Atalho) baixa só os iniciais na ordem dada sem reivindicar nem
  contar pendentes -- sucesso não enfileira, falha registra
  `.falhou` via `registrar_falho` (sem duplicar pendente/falho
  existente; instrução inteira preservada). `detalhe_do_resultado`
  é a normalização única do JSON do dono (todos os nomes,
  `nome_link` sem eleger álbum de dentro (mesmo único) como nome de playlist/mix/artista sem nome próprio, `detalhe_incompleto` centralizando incompleto só com contagens conhecidas,
  contagens raiz×itens sem dobrar, faltaram dedup `07 Nome`,
  sanitizado sem ANSI/query/token) p/ baixar/direto/retry. Armazenamento em `<config ultra-dl>/fila`
  (`ULTRA_DL_FILA_DIR` muda p/ os três; `QOBUZ_DL_FILA_DIR`/
  `TIDAL_DL_FILA_DIR` antigas apontam p/ o mesmo lugar), 1 arquivo
  por item `.link`/`.andamento`/`.falhou` com JSON (`link`,
  `programa`, `perfil`, `flags`, `tentativas`, `erro`, `criado_em`;
  legado link+motivo legível), `ativo` e `nomes.json`
  compartilhados (chave `programa:tipo:id`). Migração automática na
  primeira execução (só sem consumidor ativo, idempotente, com
  importação posterior): funde `fila.json` do udl + pastas `fila/`
  dos irmãos (perfis inclusive, caminhos descobertos sem importar os
  irmãos) na ordem de chegada, dedup vale a posição/estado mais
  antigos, `.andamento` órfão volta pendente, falhos/flags/
  tentativas/perfis preservados, fontes ficam como backup com marca
  (`MIGRADA.txt`/`migracao.json`). **Contrato de delegação** (quem
  consome -> dono do link; os irmãos implementam os dois lados):
  ambiente `ULTRA_DL_FILA_SESSAO=1` + `ULTRA_DL_FILA_POSICAO=i/N` +
  `ULTRA_DL_FILA_PROGRESSO=<arquivo>` + `<PROGRAMA>_DL_ATALHO=1`
  (banner é do pai/primeira thread: partida do udl na importação,
  telas do dono sobem pelo arquivo e o pai reemite na ordem com
  piso de anel, heartbeat 2 s sem tela nova, sonda sem ambiente do
  banner, `--done` só do consumidor; `ultra_core/_partida.py`),
  comando `<programa> dl LINK [flags do item] [--perfil NOME]
  [--atalho --atalho-json]`; o dono prefixa o banner com
  `Fila i/N ·` só com mais de 1 link (32 caracteres), suprime o
  resumo do link, mantém o anel cumulativo da rodada (base `ULTRA_DL_FILA_ANEL=feito/total`, reserva de denominador 20 faixas/link, piso/fração do já enviado, fim do delegado adotado do JSON `anel.feito/total`) e devolve a linha JSON do
  `--atalho-json` p/ quem consumiu agregar no resumo final único
  (programa em cada item, bloco `[ LINKS QUE FALHARAM ]`; no Atalho
  o JSON é canal interno capturado sempre e lido mesmo com código
  1 -- parcial X/Y com nome/faixa/motivo curto, item `.falhou` p/
  `udl retry` baixar só o que faltou, nome JSON > `nomes.json` >
  nome gravado no item > ID+motivo, resultado do Atalho só o
  resumo total da fila, sem barra/aviso/log intermediário em
  stdout/stderr; erro fatal sem resumo vira texto final legível);
  dono ausente/quebrado vira `.falhou`
  com a instrução de instalação/reparo e a rodada segue. **Direto
  do Atalho** (`dl --atalho LINK` sem `@fila`, `--atalho`
  antes/entre/depois, misto inclusive): mesmo consumidor com
  `somente_iniciais`, ambiente `ULTRA_DL_FILA_MODO=direto`, banner
  `Download i/N ·`, resumo total único com `Artista — Título`
  (sucesso/parcial/falha/já existia, prontas/total/novas/já
  estavam/falhas/duração/todos os nomes), pendentes intocados,
  simulação sem baixar/consumir, ausente como bloco de falha com
  instrução no resumo e código 0 contradito pelo JSON virando
  parcial/falha; terminal sem `--atalho` mantém repasse rico
  agrupado. No udl:
  `udl fila adicionar|listar|nome|repetir|retry|limpar|baixar|remover`
  (`rodar` = apelido de `baixar`; `queue` = apelido de `fila`),
  atalho solto `udl adicionar|add <url>` = `fila adicionar` em
  `udl`/`ultra-dl`/`python3 -m ultra_core` (uso real do Eduardo:
  `python3 -m ultra_core adicionar "LINK"` confirma com o nome;
  `--perfil` global, `--em` e flags guardadas preservados,
  `--help` antes do link abre a home, depois é flag guardada) e
  `python3 -m ultra_core.fila add` na porta leve, `udl dl --atalho @fila` e
  `udl dl LINK @fila`; `ultra_core/orquestrador/consumo.py` é o
  consumidor/delegação do udl e `orquestrador/fila.py` preserva a
  API antiga sobre a compartilhada (caminho `.json` explícito segue
  no formato antigo). **Retry** (desenho aprovado por Eduardo em
  2026-12-23): `udl retry [N] [--atalho] [--simular]` baixa de novo
  só o que faltou/falhou -- só `.falhou` (parcial e falha total) na
  ordem original, um por vez, delegando ao dono com o perfil do
  item, pendentes intocados, prontas puladas pela verificação
  já-existe do dono; completou sai da fila, faltou de novo continua
  falho atualizado com falta/motivo real pt-BR e tentativas
  incrementadas, uma passada por comando sem loop, sem falha =
  `Nenhuma falha para repetir.` código 0, login expirado/dono
  ausente fica falho com instrução e os outros seguem, outro
  consumidor ativo avisa e sai sem mexer, Ctrl+C devolve o atual a
  falho. Contrato p/ os irmãos (`qobuz-dl retry`/`tidal-dl retry`
  mesma fila, nativo no próprio e delegando o outro):
  `consumir_falhos` (async) / `consumir_falhos_sincrono` em
  `ultra_core.fila`, ambiente `ULTRA_DL_FILA_MODO=retry` +
  `ULTRA_DL_FILA_POSICAO=i/N` (posição entre os falhos), banner
  `Retry i/N · nome` / `Retry · falta 1 faixa` em telas ≤ 32
  (`titulo_retry`/`titulo_falta`/`encurtar_nome`, nome nunca
  cortado só no fim), JSON parcial do dono lido mesmo com código 1
  (`detalhe_do_resultado`/`motivo_do_detalhe`: nome, novas, já
  estavam, prontas/total, faltaram com motivo, login expirado;
  nome aprendido + parcial gravados no item via `guardar_detalhe`,
  vazio nunca apaga), resumo final só texto puro
  (`✓ Retry · 13/13 faixas`, bloco `[ TIDAL · ÁLBUM ] ✓ nome · 1
  nova · 12 já estavam`; parcial indica rodar `udl retry` de novo
  depois) e resumo de parcial/falha do baixar indicando retry, não
  repetir (`repetir` continua existindo, só devolve p/ pendente).
  `orquestrador/retry.py` é o retry do udl; home ganha `retry:
  baixa de novo só o que faltou/falhou na fila` (rótulo accent,
  explicação cor padrão).

Ficou de fora da Fase 2a (fatia seguinte, de propósito): a montagem dos
dicionários a partir das APIs (`_get_tags_to_add`/`retro_tags` do qobuz,
`build_tags` do tidal -- acoplados a API/settings de cada programa), o
COMMENT técnico (qualidade/duração/links montados), tradução de gêneros,
busca de capa Apple e encolhimento de capa com ffmpeg/Pillow. O núcleo
recebe o dicionário e os bytes da capa prontos.

## 4. Qualidade

pytest com cobertura sempre medida (`pytest-cov` no extra `dev`,
`--cov=ultra_core` no `addopts`, piso de 74% em
`[tool.coverage.report]` logo abaixo dos 75,63% medidos em
2026-12-20 -- cair abaixo derruba a suíte; subir o piso quando a
cobertura subir, nunca baixar para acomodar queda). Instrumento fixo `core = "ctrace"` + piso explícito do coverage no extra `dev` (`>=7.18.1` no 3.11+, `>=7.16.2,<7.17` no 3.10, fora do iOS): sysmon do 3.14+ diverge do ctrace que calibrou o piso (coveragepy #2303) e release do coverage não muda o número sozinho; meta intacta. Ruff
`E,W,F,I,B,SIM,C4,RET,PIE,RUF,UP` (fora só RUF001-003, unicode pt-BR
intencional, SIM905 das stopwords e E501 por arquivo nas
strings-conteúdo HTML/TTML; baseline zerado em 2026-12-20; piso
`ruff>=0.17.8` no extra `dev` desde 2026-12-24, mesma versão da
rev do `.pre-commit-config.yaml` -- hooks locais `ruff-check
--fix` + `ruff-format`, `pre-commit` também no extra `dev`, teste
de contrato cobrando a sincronia; CI segue com Ruff mais novo sem
pin), mypy completo sem baseline desde 2027-01-01 (nenhum módulo
fora via `ignore_errors`, `check_untyped_defs` ligado, zero
`type: ignore` em `ultra_core/` com teste-guarda
`tests/test_mypy_completo.py`; extras opcionais Pillow/rapidfuzz com
`ignore_missing_imports`, stubs do tqdm via `types-tqdm` no extra
`dev` e no `qualidade.yml`) e Vulture `--min-confidence 80`, tudo
configurado no `pyproject.toml` e **bloqueante** no CI (sem
`continue-on-error`). Teste de sincronia de versão
(`tests/test_sincronia_versao.py`): `__version__` x título do README
x última seção datada do CHANGELOG x §1 deste arquivo. Workflows em
`.github/workflows/`: `tests.yml` (matriz Python 3.10--3.15;
classifiers 3.14/3.15 declarados junto com a matriz; instalação só
com o necessário para testar -- `pytest`/`pytest-cov`, sem
ruff/mypy/vulture do extra `dev` --, `concurrency` só em PR e JUnit
XML como artefato `junit-py<versão>` só na falha; a cobertura roda
nele via `addopts`, sem flag no workflow),
`ruff.yml` (Ruff unificado desde 2026-12-24: `conferir` em push/PR/semanal/manual sem `corrigir` com `ruff check .` + `ruff format --check .`, `corrigir` só manual com `corrigir: true` rodando `ruff check --select I --fix` + `ruff check . --fix` + `ruff format .` com commit automático; modelo idêntico em `docs/ci-colavel/ruff.yml`), `qualidade.yml` (mypy + Vulture bloqueantes, com cache pip; sem Ruff),
`tests-crossplatform.yml` (Windows em push/PR + macOS arm64 só
semanal/manual, Python 3.10 e 3.13, ativo desde 2026-12-21; modelo
em `docs/ci-colavel/` idêntico ao ativo mínimo colado em
2026-12-22, com a mesma instalação enxuta e JUnit só na falha nos
3 jobs), `publicar-wiki.yml` (manual, `workflow_dispatch`: sparse
checkout só de `wiki-temp/` da branch `wiki-publicacao-temp`
com `actions/checkout@v7` desde 2026-12-24, modelo idêntico em
`docs/ci-colavel/publicar-wiki.yml` com teste de contrato,
publica na wiki com clone `--depth 1` e apaga a branch após o
sucesso), `pypi.yml`
(publica no PyPI ao sair uma release, via trusted publishing,
environment `pypi`, sem `--upgrade pip` e sem cache pip de
propósito; **falha antes do build se a tag não for
`v<__version__>`**, e disparo manual sem tag também falha) e
`changelog.yml` (changelog automático da release em tag e no botão
manual com a tag informada, chamando o workflow reutilizável do
qobuz-dl-ultra **fixado por SHA** `75e5979` (reutilizável 2.8.2,
bump do Dependabot no PR #97), não `@master`; entrou
na 0.8.1 -- o reutilizável faz checkout do gerador por
`job.workflow_sha` e põe o provedor muse primeiro desde o pin
`e83b2578`, que corrigiu a falha de checkout da tag `v0.10.0` com
o pin anterior `12f0d995`; resultado como artifact
`changelog-<tag>` só
com `changelog.md` integral).
Cobertura é medida, tem piso de 74% e sobe ao Codecov pelo
`tests.yml` (`coverage.xml` + resultados de teste, token do
repositório; `codecov.yml` na raiz com project 74%/patch 60%,
branch `master`) -- badge do README aponta para lá. Melhorar
cobertura com testes reais, nunca baixar meta para fechar
check. `python-futuro.yml` está **ativo desde 2026-12-24**
(terça 06:00 UTC/manual, 3.15t + 3.16-dev allow-failure),
idêntico ao modelo em `docs/ci-colavel/`. Desde 2026-12-24
**todos** os 10 workflows ativos têm modelo em `docs/ci-colavel/`
(entraram `auditoria-reutilizavel.yml` + chamador
`auditoria-semanal.yml` da auditoria compartilhada: reutilizável
aqui, chamador semanal/manual em cada repositório ultra fixando o
reutilizável por SHA, ferramentas no mesmo commit via
`job.workflow_sha`, auditoria determinística de
`tools/auditoria_semanal.py` com foco principal em
assincronicidade (bloqueios no laço, pools/filas sem teto, tasks,
offload `to_thread`/`rodar` + inventário async) + correções
seguras do Ruff abrindo
um PR `auditoria/semanal` com motivo/melhoria/evidência, nunca
merge automático)
byte a byte idêntico ao ativo (entraram `tests.yml`,
`qualidade.yml`, `pypi.yml` e `changelog.yml`, que faltavam;
paridade com qobuz/tidal), com teste de contrato
`test_todos_workflows_tem_modelo_colavel_identico` cobrando
modelo presente e idêntico para cada workflow -- atualizar um
workflow é atualizar modelo e ativo juntos. `.github/dependabot.yml` (pip +
github-actions, semanal agrupado, mesmo padrão dos programas;
labels `dependencies`/`github-actions`/`python` criadas nos
três repositórios em 2026-12-24, cores/descrições consistentes)
entrou no lote barato de 2026-12-14; **não há auto-merge do
Dependabot** (sem `dependabot-auto-merge.yml`): PR de dependência
passa pelos mesmos portões e merge é manual. Merge só com tudo
correto: CI verde, apontamentos de review (devin-ai inclusive)
resolvidos ou provados sem defeito, nada pendente conhecido; notas
de release são as do changelog automático, sem descrição manual.

## 5. Registro de alterações

| Data | Alteração | Arquivos principais |
| :--- |:--- |:--- |
| 2026-12-13 | **Criação do pacote 0.1.0 (Fase 1):** pilha de letras extraída do qobuz-dl-ultra após o desacoplamento (user-agent/terminal/opções injetáveis), imports adaptados para `ultra_core`, terminal neutro e cliente HTTP mínimo próprios, variáveis de ambiente renomeadas com compatibilidade, testes de letras copiados e adaptados | `ultra_core/`, `tests/`, `pyproject.toml`, `README.md`, `CHANGELOG.md` |
| 2026-12-13 | **Correção de empacotamento:** removido classifier de licença incompatível com a expressão PEP 639, que fazia o setuptools recusar a instalação e derrubou o CI/publicação da 0.1.0; workflows de CI registrados | `pyproject.toml`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-13 | **Subpacote de tags 0.2.0 (Fase 2a):** `ultra_core.tags` genérico (modelo/opções/vocabulário, escrita/leitura FLAC/MP3/M4A com preservação de desconhecidas e de vocabulário alheio, capa embutida, USLT com idioma, link tags do COMMENT, multi-value protegido, dimensões de imagem), `py.typed`, testes novos com arquivos reais mínimos; sem publicar e sem consumidores ainda | `ultra_core/tags/`, `ultra_core/py.typed`, `tests/test_tags_*.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-13 | **Subpacote de biblioteca 0.3.0 (Fase 3):** `ultra_core.biblioteca` com catálogo `library.db` de schema único v6 (base v5 do qobuz; migração aditiva sem perda do tidal v1 e do qobuz v5, ida e volta com os programas antigos), banco de dedup único PK `(id, media_type, quality)` com migração sem perda dos dois formatos e nome de arquivo por programa, sentinela `.streamrip.json` com payload único (`success` real + `path`, `quality` unificada) e leitura dos payloads antigos, nomes únicos (templates do qobuz, fullwidth + reservados Windows, truncamento no meio, explícito, título base, `Playlist/` singular sem índice, release type único, sufixo sem `[ATMOS ]`) e scan completo parametrizado por `VocabularioBiblioteca` (incl. leitura de ID em M4A); 32 testes novos; sem publicar e sem consumidores ainda | `ultra_core/biblioteca/`, `tests/test_biblioteca_*.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-13 | **Subpacote de UI/terminal + config 0.4.0 (Fase 4, parte 1/3):** `ultra_core.ui` extraído do qobuz (accent `R;G;B` com presets/preview/seletor injetável, desenhista único de caixas/painéis com estilos por parâmetro e fallback ASCII, árvore de downloads sequencial ao vivo e paralela com bloco atômico Arquivo/Origem/Letras via contextvars, home/help/doctor parametrizados, base testável do seletor/busca sem prompt_toolkit) e `ultra_core.configuracao` (tabela única de chaves comuns com polaridade/default únicos, migração das chaves antigas dos dois programas, get/set/completar preservando comentários e 0600, erro claro em valor inválido); nenhuma dependência nova (sem colorama/prompt_toolkit); 49 testes novos; sem publicar e sem consumidores ainda -- adoção é as partes 2/3 | `ultra_core/ui/`, `ultra_core/configuracao.py`, `tests/test_ui_*.py`, `tests/test_configuracao.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-13 | **Cor da home/ajuda 0.4.1:** só comandos (nome/aliases, uso/exemplo, flags, início rápido, dicas), logo e rótulos curtos antes de `:` em accent; bordas/títulos e texto depois do `:` na cor padrão do terminal via `caixa(neutro=True)`; doctor idem nos rótulos com `:`; UI de download intacta | `ultra_core/ui/paineis.py`, `ultra_core/ui/terminal.py`, `tests/test_ui_cor_paineis_seletor.py`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-13 | **Apple + auxiliares + MusicBrainz 0.5.0 (lotes 4/5 da paridade):** `ultra_core.apple` (capa HQ com prova de identidade por UPC/ISRC, diário de erros, links Apple Music; `VocabularioApple` parametriza nome/env/pasta do diário), `ultra_core.auxiliares` (Tracklist.txt, .report.json/report.html, collection_index.jsonl, escrita atômica; eventos injetáveis), `ultra_core.musicbrainz` (IDs opt-in, correspondência estrita, UA/fábrica injetáveis), chaves comuns `og_cover`/`no_credits`/`musicbrainz`; Pillow opcional, nenhuma dependência nova; 12 testes novos offline; sem publicar -- programas declaram `>=0.5.0,<0.6` e o CI deles pode falhar até a publicação | `ultra_core/apple/`, `ultra_core/auxiliares/`, `ultra_core/musicbrainz.py`, `ultra_core/configuracao.py`, `tests/test_apple_auxiliares_musicbrainz.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-14 | **Lote barato (sem subir versão):** CHANGELOG datado (0.5.0 e 0.4.1 publicadas em 2026-12-13, saindo do "Não lançado"), pisos conservadores `httpx>=0.24`/`mutagen>=1.45`/`tqdm>=4.62` (abaixo das versões do a-Shell), extras declarados `covers` (Pillow) e `speed` (rapidfuzz) + `all`, sem piso e com a degradação elegante que o código já tinha, e `.github/dependabot.yml` novo (pip + github-actions, espelhando os programas); classifier Python 3.14 de fora porque a matriz do CI ainda é 3.10--3.13 e workflow não é gravável pela ferramenta | `CHANGELOG.md`, `pyproject.toml`, `.github/dependabot.yml`, `SKILL.md` |
| 2026-12-14 | **Apresentação unificada 0.6.0 (não publicada):** novo `ultra_core/ui/apresentacao.py` com o desenho único de todos os modos (teto de 72 colunas, painel com conteúdo e sem caixa vazia, pares `rótulo: valor` com rótulo em accent, legenda de cores, bloco por item `[+]`/`[-]`/`[!]` com diff, resumo explicado com conclusão/comando em accent, respiros padronizados), heurística do `:` única sem colorir fragmento de explicação (home/ajuda/doctor passam a usá-la), `TerminalUI.apresentacao()`; 21 testes novos; adoção pelos programas é a fatia seguinte | `ultra_core/ui/apresentacao.py`, `ultra_core/ui/__init__.py`, `ultra_core/ui/terminal.py`, `ultra_core/ui/paineis.py`, `tests/test_ui_apresentacao.py`, `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-15 | **Resumo estruturado + preservação UNSYNCEDLYRICS 0.7.0:** resumo final de download sai da caixa antiga de 48 colunas com `notes` cinza para o desenho único (`Apresentacao.resumo_download`/`ItemResumo`: painel até 72, pares `rótulo: valor` com rótulo em accent, itens resumidos 5 + `… e mais N` com falhas/puladas sempre todas, qualidade/diagnóstico em frase única empilhados no estreito, respiro entre seções, decimais com vírgula também em `stats_text`/`format_*`); `summary_downloads`/`summary` ganham as seções por palavra-chave mantendo a assinatura posicional (`notes` vira compatibilidade na cor padrão); gravar letra no MP3 preserva o frame `UNSYNCEDLYRICS`; bônus: `Painel.detail` com rótulo/comando em accent sem cinza inteiro, painéis home/ajuda/doctor em `terminal - 1`, resumo explicado empilha no estreito; 11 testes novos (snapshots 40/80 do resumo) | `ultra_core/ui/apresentacao.py`, `ultra_core/ui/terminal.py`, `ultra_core/ui/paineis.py`, `ultra_core/ui/__init__.py`, `ultra_core/letras/engine.py`, `tests/test_ui_*.py`, `tests/test_lyrics_engine_unit.py`, `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-15 | **Qualidade real 0.8.0 (fatia "qualidade real em tudo", só o núcleo):** novo `ultra_core/qualidade.py` com `QualidadeReal` (forma canônica, `conhecida`, `rotulo_curto`/`rotulo_longo`/`rotulo_pasta`, ordenação sem perda por bits>taxa, depois Atmos, depois com perda por bitrate), `agregar_qualidades`/`AgregadoQualidade` (distintas/grupos com desconhecida por último, `uniforme` só sem desconhecida, `tag_pasta` `[FLAC 24/96 · 16/44.1]` até 3 distintas e `[FLAC misto]`/`[misto]` acima, `quality_tag` sem colchetes p/ template, resumo agrupado com codec/plural, bits/taxa uniformes só quando uniforme) e `sondar_qualidade` (probe mutagen FLAC bits/taxa, MP3 bitrate, MP4/M4A codec real AAC/ALAC/EAC3; ilegível `None` sem exceção; nunca deduz Atmos/AAC do contêiner/extensão -- limitação do mutagen documentada); `sufixo_qualidade` delega p/ `rotulo_pasta` mantendo o histórico + `taxa_hz=`/`bitrate_kbps=`; 44 testes novos com arquivos sintéticos; sem publicar e sem consumidores ainda -- adoção tidal/qobuz é as fatias seguintes | `ultra_core/qualidade.py`, `ultra_core/biblioteca/nomes.py`, `tests/test_qualidade_real.py`, `ultra_core/__init__.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-17 | **ReplayGain local opcional 0.8.2:** `ultra_core.replaygain` mede loudness/pico com FFmpeg/EBU R128, calcula ganho a -18 LUFS e pico linear sem alterar áudio; FFmpeg continua opcional, não adiciona dependência Python; arquivo ilegível, silêncio, timeout ou medida inválida retornam `None`; 10 testes offline; sem publicação nesta alteração | `ultra_core/replaygain.py`, `tests/test_replaygain.py`, `ultra_core/__init__.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **Pool com backpressure 0.9.0:** novo `ultra_core/pool.py` com `run_pool(items, worker, *, workers=8, queue_size=None)` -- consumidores fixos sobre `asyncio.Queue` limitada (`None` -> `workers*2`), produtor bloqueia com a fila cheia sem criar task/coroutine por item, sentinela de parada por worker, resultado na ordem original, exceção de item na posição dele sem cancelar o lote, `CancelledError` nunca vira resultado, cancelamento externo/erro do iterável cancelam (uma vez cada) e aguardam produtor/consumidores antes de propagar; sem `TaskGroup` (Python 3.10/a-Shell); `workers`/`queue_size` inválidos são `ValueError` em pt-BR; auditoria não achou `gather`/tarefa-por-item no núcleo para trocar (capa Apple é cascata com saída antecipada e prova de 2 imagens fixas, scan escreve no banco em ordem, MusicBrainz é 1 req/s, letras é cascata síncrona) -- adoção é nos programas; 21 testes novos; sem merge e sem publicação nesta alteração | `ultra_core/pool.py`, `tests/test_pool.py`, `ultra_core/__init__.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **Pool com TaskGroup (3.11+) e fallback manual (3.10):** `run_pool` orquestra produtor/consumidores com `asyncio.TaskGroup` onde ele existe (a-Shell 3.13 inclusive) e mantém a orquestração manual tasks + `wait`/`gather` só no Python 3.10, mesmo contrato nos dois; no caminho TaskGroup, erro do produtor volta desembrulhado do `ExceptionGroup`, `CancelledError` espontâneo do worker/iterável vira exceção interna para o grupo não engolir e volta como `CancelledError`, e o cancelamento interno do grupo na task pai é desfeito com `uncancel`; testes do contrato parametrizados forçando os dois caminhos (`pool._TaskGroup = None` simula o 3.10); sem merge e sem publicação nesta alteração | `ultra_core/pool.py`, `tests/test_pool.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **Fechamento da 0.9.0:** seção "Em desenvolvimento" do CHANGELOG fechada como 0.9.0 datada de 2026-12-20 (pool com backpressure/TaskGroup); itens que já tinham saído nas tags 0.8.4 (destinos de download) e 0.8.3 (letras bilíngues e ReplayGain) ganharam as seções datadas próprias de 2026-12-19, em vez de entrarem como novidade da 0.9.0; sem tag/release nesta alteração | `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **Pool: contrato fatal/cancelamento 0.9.1 (não publicada):** corrige nos dois caminhos (TaskGroup 3.11+/a-Shell e manual forçado 3.10) os defeitos reproduzidos da 0.9.0 -- travamento após cancelamento interno com fila cheia, item novo puxado/começado após fatal/cancelamento e espera de sentinela, limpeza assíncrona interrompida por segundo cancelamento, cancelamento externo perdido na limpeza pós-fatal, autocancelamento virando `KeyError` e Ctrl+C/`KeyboardInterrupt` genérico, derrubando a principal ou com gravação continuando; assinatura compatível ganha `is_fatal=None` (predicado de `Exception` fatal de item; `BaseException`/erro do iterável/`CancelledError` espontâneo/autocancelamento sempre fatais, primeiro fatal manda, fila não começa, em voo cancelados uma vez, limpeza completa, propagação como o erro original, externo na limpeza propaga `CancelledError`, repetidos não interrompem limpeza, iterador fechado uma vez); nenhum erro de filho vai ao orquestrador e a supervisão roda sob `shield`; 17 testes de regressão novos parametrizados nos dois caminhos (34 casos) e testes de erro do produtor ajustados para item da fila não começar; programas podem remover proteções locais usando `is_fatal`; sem merge e sem publicação nesta alteração | `ultra_core/pool.py`, `tests/test_pool.py`, `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **Pool: autocancelamento no fim da fila + fechamento da 0.9.1:** apontamento do devin-ai no PR #20 reproduzido nos dois caminhos -- worker que se autocancela, retorna e pega a sentinela sem suspender (ou iterador que se autocancela ao se esgotar com as sentinelas cabendo na fila) terminava sem registrar o cancelamento e o lote esperava os outros workers terminarem sozinhos; `filha()` agora confere autocancelamento pendente logo após o retorno normal da coroutine interna (com o lote ainda não encerrando) e levanta `CancelledError` para o tratamento existente registrar o fatal e cancelar os irmãos uma vez; 2 testes de regressão novos parametrizados nos dois caminhos (4 casos); CHANGELOG fechado como 0.9.1 datado de 2026-12-20; sem merge e sem publicação nesta alteração | `ultra_core/pool.py`, `tests/test_pool.py`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **Docs alinhadas ao estado real (auditoria):** a 0.9.1 foi mergeada no PR #20 e publicada no PyPI em 2026-12-20 (release `v0.9.1`), então §1 não diz mais "não publicada" (as linhas antigas do registro e do CHANGELOG que dizem "sem publicar nesta alteração" são o estado da época daquela fatia); badge do Codecov removido do README porque nenhum workflow gera/envia cobertura (sem `pytest-cov`/Codecov) -- solução simples e honesta, sem exigir workflow novo; §4 passa a listar o `changelog.yml` (0.8.1) e o JUnit XML do `tests.yml`; §1 registra 0.8.1/0.8.3/0.8.4 e que a 0.7.0 não teve tag/PyPI (saiu na 0.8.0); CHANGELOG ganha a seção retroativa 0.8.1 (2026-12-16) e "Em desenvolvimento" para esta fatia; comentário do `dependabot.yml` cita o `changelog.yml`; sem mudança de código, sem merge e sem publicação nesta alteração | `README.md`, `SKILL.md`, `CHANGELOG.md`, `.github/dependabot.yml` |
| 2026-12-20 | **Portões e qualidade bloqueantes (sem subir versão):** `qualidade.yml` sem `continue-on-error` em mypy/Vulture (baseline do mypy segue declarada no `pyproject.toml`: `engine`/`provedores_extra`/`http_resiliente` com `ignore_errors`; erro novo derruba o job -- e o não-bloqueio escondia um erro real, `import-not-found` do Pillow opcional, resolvido com `ignore_missing_imports` para PIL/rapidfuzz); cobertura medida em toda a suíte (`pytest-cov` no extra `dev`, `--cov` no `addopts`, piso 74% logo abaixo dos 75,63% medidos em Python 3.12 com 487 testes, sem Codecov/badge); Ruff de `E9,F` para `E,W,F,I,B,SIM,C4,RET,PIE,RUF,UP` com baseline corrigido (fora só RUF001-003 unicode pt-BR, SIM905 stopwords, E501 por arquivo em HTML/TTML; `Optional`->`X | None` e simplificações equivalentes, sem mudança de comportamento -- único ajuste de teste: fake do ReplayGain confere `capture_output`); teste novo de sincronia de versão (`__version__` x README x CHANGELOG x SKILL.md x fiação do `pyproject.toml`); `pypi.yml` falha antes do build se a tag não for `v<__version__>` (disparo manual sem tag idem, script testado local nos 4 cenários); `changelog.yml` fixa o reutilizável do qobuz por SHA `7e2a821` em vez de `@master` (o reutilizável ainda busca o gerador em `ref: master` no qobuz -- pin completo depende de lá); sem `dependabot-auto-merge.yml` neste repo, nada a desligar: PR do Dependabot segue os mesmos portões com merge manual; workflows alterados vão prontos para colar se a ferramenta não gravar `.github/workflows/`; sem merge e sem publicação nesta alteração | `pyproject.toml`, `ultra_core/`, `tests/test_sincronia_versao.py`, `tests/test_replaygain.py`, `.github/workflows/qualidade.yml`, `.github/workflows/pypi.yml`, `.github/workflows/changelog.yml`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **accent_color nomeado + inválido sem bloquear (sem subir versão):** causa no núcleo -- `configuracao._converter` levantava `ErroConfig` para qualquer `accent_color` fora de `R;G;B` (um `red` no amazon-music-ultra barrou o login) e `ui/cor.analisar_rgb` não conhecia nomes (UI caía no azul padrão); tabela única `CORES_NOMEADAS` (nomes básicos EN + pt-BR nos RGB usuais, normalização sem caixa/acento/hífen/espaço, `azul-aço`/`menta`/`lavanda` nos presets) consumida por `analisar_rgb`, então UI, preview, seletor do assistente (personalizada aceita nome) e config herdam a mesma regra; na config, nome normaliza para `R;G;B` canônico (`R;G;B` bem formado idêntico, vazio segue vazio) e inválido degrada para `95;168;211` com `logger.warning`, nunca `ErroConfig` -- demais chaves seguem com erro claro; `CORES_NOMEADAS` exportado em `ultra_core.ui`; 4 testes de regressão novos + ajuste do teste que esperava erro em `azul`; compatível com `>=0.9.1,<0.10`, sem merge e sem publicação nesta alteração | `ultra_core/ui/cor.py`, `ultra_core/ui/__init__.py`, `ultra_core/configuracao.py`, `tests/test_configuracao.py`, `tests/test_ui_cor_paineis_seletor.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **Orquestrador `udl`/`ultra-dl` no núcleo (entry point opcional, sem bump):** novo `ultra_core.orquestrador` -- roteamento por URL/prefixo, ISRC/ID só com escolha explícita, repasse fiel ao programa instalado (config/env/PATH/módulo), lote misto agrupado, busca/comparação nos dois, fila unificada, doctor, config/perfis, completion, `update --check`; exceção estreita documentada à regra de não conhecer Qobuz/Tidal; 25 testes novos com programas falsos; sem merge e sem publicação nesta alteração | `ultra_core/orquestrador/`, `tests/test_orquestrador.py`, `docs/ORQUESTRADOR.md`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **Orquestrador avisa programa ausente por dispositivo:** `programas.detectar_dispositivo` (iOS/a-Shell pelo container/plataforma, Android/Termux por `TERMUX_VERSION`/`PREFIX`/`android`, Windows/macOS/Linux pelo `sys.platform`) e `aviso_ausente` com comando literal de instalação por pip de cada aparelho (`pip` no a-Shell, `pkg install python` + `pip` no Termux, `py -m pip` no Windows, `python3 -m pip` no macOS, `--user`/`pipx` no Linux); aviso no download/busca (sem bloquear o outro programa), roteamento, doctor (dispositivo + painel de instalação), home, fila e simulação; executável configurado sumido é nomeado; testes com plataformas simuladas; sem merge e sem publicação nesta alteração | `ultra_core/orquestrador/programas.py`, `ultra_core/orquestrador/cli.py`, `tests/test_orquestrador.py`, `docs/ORQUESTRADOR.md`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **`python3 -m ultra_core` igual ao `udl`:** novo `ultra_core/__main__.py` delegando a `ultra_core.orquestrador.cli.main` com `SystemExit`, para o orquestrador funcionar sem entry point no PATH (a-Shell antes de reinstalar o editável); testes em subprocesso real (`rotear`, `--version`, erro de uso com código 2) e propagação do código de saída; sem merge e sem publicação nesta alteração | `ultra_core/__main__.py`, `tests/test_orquestrador.py`, `docs/ORQUESTRADOR.md`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **Compatibilidade Optional + orquestrador sem traceback:** `Optional` reexportado de `apple.capa`, `apple.links` e `auxiliares.report_viewer` (shims dos programas importam; auditoria de imports dos dois contra o núcleo, único nome ausente); orquestrador pré-verifica importação do irmão e avisa claro sem traceback nem bloquear o outro; doctor mostra quebrado; sem merge e sem publicação nesta alteração | `ultra_core/apple/capa.py`, `ultra_core/apple/links.py`, `ultra_core/auxiliares/report_viewer.py`, `ultra_core/orquestrador/`, `tests/test_orquestrador.py`, `docs/ORQUESTRADOR.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **Painel LINKS + OPÇÃO ALTERADA (paridade visual, sem bump):** primitiva compartilhada em `Apresentacao.painel_links`/`LinkPainel`/`hiperlink` -- rótulo legível em accent, cada URL como UMA linha lógica clicável via OSC 8, sem quebra nem espaço inserido na URL (nova `LinhaLogica` em `terminal.py`: a caixa não parte a linha; o terminal quebra só visualmente conforme a largura), `NO_COLOR`/sem TTY sem ANSI nenhum com a URL pura e íntegra na mesma linha lógica, escape/controle da plataforma removido da URL e espaço cru como `%20`; `painel_opcao_alterada` (`Opção`/`Antes`/`Agora`, vazio como `(vazio)`); testes em 40 e 80/72 colunas (snapshot, OSC 8, degradação, entradas, sanitização) | `ultra_core/ui/apresentacao.py`, `ultra_core/ui/terminal.py`, `ultra_core/ui/texto.py`, `ultra_core/ui/__init__.py`, `tests/test_ui_apresentacao.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-20 | **Desempenho assíncrono medido (sem bump):** pool troca `asyncio.Queue` por fila limitada interna (deque + futures, mesmos pontos de suspensão/cancelamento e contrato fatal da 0.9.1; lote `list`/`tuple`/`range` vazio sem task e consumidores limitados ao nº de itens; estado em variáveis de closure, autocancelamento sem `current_task()`/`getattr` por item) -- 10 mil triviais workers=8: 38,8→22,0 ms, álbum de 12 x200: 27,4→20,9 ms, fallback manual idem; `.report.json` oculto compacto (encoder C do `json`, mesmos dados, arquivo -39% em 500 faixas; legado indentado segue legível) + `update_track_status` inteiro numa thread sob o lock (um hop, mutação fora do loop, cancelamento durante o trabalho aguarda o fim e propaga sem liberar o lock com gravação em andamento) -- 500 faixas: 8,75→4,46 s; scan com sentinela+metadados num hop só e resolução de rapidfuzz/Pillow cacheada (sem o extra, import falho por chamada era o custo: `_ratio` x20000 1361→363 ms); scan paralelo medido e descartado (GIL do mutagen, sem ganho); benchmark reproduzível em `benchmarks/bench_assincrono.py`; classifiers Python 3.14/3.15 e matriz do CI 3.10--3.15 (workflow pronto para colar se a ferramenta não gravar); 6 testes novos; sem publicação nesta alteração | `ultra_core/pool.py`, `ultra_core/auxiliares/relatorio.py`, `ultra_core/auxiliares/arquivos.py`, `ultra_core/biblioteca/scan.py`, `ultra_core/apple/certeza.py`, `benchmarks/bench_assincrono.py`, `tests/test_perf_assincrono.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-21 | **Painel LINKS clicável no a-Shell + COMMENT destrinchado (sem bump):** foto do inspect no iPad (clique abria link cortado; COMMENT agarrado numa massa em OUTRAS TAGS) -- `painel_links` mantém a largura única e o retângulo fechado em toda linha, cada segmento visual da URL fecha/reabre OSC 8 (ST) com a URI inteira e o mesmo `id` derivado da URL, sem vazar do retângulo (sem clique/`NO_COLOR`/sem TTY/espelho: sem retângulo nem ANSI, URL íntegra copiável numa linha só fora da caixa; esquema não-web sem clique); novo `partes_comentario`/`Apresentacao.linhas_comentario` destrincha o COMMENT (linhas, lista e massa ` / `) com cada parte na própria linha e rótulo em accent no painel de pares, no `Painel.kv` e no diff, link do COMMENT segmentado igual ao painel LINKS; matriz 40/72/80; confirmação do clique no aparelho pendente do uso real; sem publicação nesta fatia | `ultra_core/ui/apresentacao.py`, `ultra_core/ui/terminal.py`, `ultra_core/ui/__init__.py`, `tests/test_ui_apresentacao.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-21 | **Home inicial do `udl` com logo (sem bump):** sem args/`--help`/`-h` (`udl`, `ultra-dl`, `python3 -m ultra_core`) a home deixa os painéis de grupos e usa a primitiva compartilhada `render_home` no desenho aprovado dos irmãos -- logo em bloco `ULTRA`/`CORE` em accent (glifos 5x5 dos logos qobuz/tidal, `#` sem Unicode, texto `ULTRA-CORE` abaixo da largura do bloco), versão `ultra-core vX.Y.Z` em cinza logo abaixo e centrada, `Uso: udl [FLAGS] COMANDO [ARGUMENTOS]...` (estreito: `Uso: udl <comando>`), início rápido (dl URL reconhece Qobuz/Tidal, doctor, rotear, search), comandos, flags globais e dicas com estado dos dois programas/perfil/`python3 -m ultra_core`; só comandos e rótulos antes de `:` em accent, explicações/bordas/títulos na cor padrão; matriz 40/72/80 dentro da largura, `NO_COLOR`/sem TTY sem ANSI; na primitiva, versão da home em cinza, novo `texto_versao` (linha pronta p/ logo com outro nome que o uso) e `descricao_ajuda`; nos comandos próprios `-h`/`--help` abre a home sem executar a ação (devin-ai: `fila limpar --help` apagava a fila; sobra em `fila listar|rodar|limpar` vira erro de uso sem gravar; no repasse a flag segue do irmão); roteamento e demais flags/códigos intactos; sem publicação nesta fatia | `ultra_core/orquestrador/home.py`, `ultra_core/orquestrador/cli.py`, `ultra_core/ui/paineis.py`, `tests/test_orquestrador.py`, `tests/test_ui_cor_paineis_seletor.py`, `docs/ORQUESTRADOR.md`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-21 | **Desempenho restante + erros do `udl` + busca com pergunta (sem bump):** executores dedicados disco/sqlite/cpu fora do executor padrão; capa Apple com dedup em voo, cache limitado por sessão e teto em streaming; relatório com cache validado por assinatura + coalescência concorrente preservando fsync por chamada; `upsert_albums` em lote, dedup sem init por faixa, scan scandir/sem abertura dupla, texto linear saída idêntica; reparo do `udl` mira Python do venv do irmão, sonda não barra lançador relativo dependente do cwd e cacheia por caminho/mtime/ambiente; `udl search` sem `--em` pergunta Qobuz/Tidal/Ambos em painel e não repassa termo posicional ao qobuz; sem publicação nesta fatia | `ultra_core/executores.py`, `ultra_core/http_streaming.py`, `ultra_core/apple/`, `ultra_core/auxiliares/relatorio.py`, `ultra_core/biblioteca/`, `ultra_core/ui/texto.py`, `ultra_core/orquestrador/`, `tests/`, `benchmarks/bench_assincrono.py`, `CHANGELOG.md`, `docs/ORQUESTRADOR.md`, `SKILL.md` |
| 2026-12-21 | **Fechamento da 0.9.2 (preparada para release):** bump `0.9.1` -> `0.9.2` em `ultra_core/__init__.py`, título do README e §1 deste SKILL.md (teste de sincronia de versão); seção "Em desenvolvimento" do CHANGELOG fechada como `0.9.2 - 2026-12-21` com todo o acumulado desde a 0.9.1 (orquestrador `udl` com home/busca, `accent_color` nomeado, LINKS segmentados/COMMENT destrinchado/OPÇÃO ALTERADA, shims, portões bloqueantes/CI 3.10--3.15 e desempenho executores/capa/relatório/SQLite/scan/texto), removidas as frases "sem bump nesta fatia" dos itens que agora saem na 0.9.2; sem tag, sem release e sem PyPI nesta fatia -- publicado segue a 0.9.1 até a release | `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-21 | **Cross-platform do núcleo (sem bump, sem publicar):** novo `ultra_core/plataforma.py` + `ultra_core/cache.py` -- shlex Windows (executável/flags/`PATHEXT`/`.bat` via `cmd /c`), caminho total 260 Windows/componente 255 bytes, colisão case-insensitive/NFC-NFD, config/cache/dados nativos por SO com migração legada sem perda, Termux destino/docs/simulação, PowerShell completion/UTF-8/VT/hooks, doctor `--json` expandido, OSC 8 completo (esquema seguro/file/BEL/parser), `atomic_writer` em todos os escritores (+`privada` 0600/ACL, `atomic_copy`, `anexar_texto`), backup config sem segredos, cache compartilhado TTL, fila retry com backoff, SIGTERM repassado, notificação opt-in; workflow Windows/macOS arm64 Py3.10+3.13 colável em `docs/ci-colavel/` (não roda até Eduardo colar, não fingir CI), docs `docs/CROSS-PLATFORM.md`, wiki preparada `docs/wiki/Cross-platform.md` sem tocar `wiki-publicacao-temp`; 28 testes novos de simulação | `ultra_core/plataforma.py`, `ultra_core/cache.py`, `ultra_core/orquestrador/`, `ultra_core/configuracao.py`, `ultra_core/ui/apresentacao.py`, `tests/test_plataforma.py`, `docs/` |
| 2026-12-21 | **Workflow cross-platform colado (correção de teste, sem bump):** Eduardo colou `.github/workflows/tests-crossplatform.yml` em 2026-12-21 e o teste que afirmava a ausência do arquivo quebrou no CI; `test_workflow_colavel_existe_e_nao_finge_ci` agora valida que o arquivo ativo, quando presente, é idêntico ao modelo de `docs/ci-colavel/`; README/CHANGELOG/`docs/CROSS-PLATFORM.md` atualizados para CI ativo (verde só pelos jobs); sem publicar | `tests/test_plataforma.py`, `README.md`, `CHANGELOG.md`, `docs/CROSS-PLATFORM.md`, `SKILL.md` |
| 2026-12-21 | **6 falhas Windows do PR #35:** destino com caminho puro no `reason`/erro (repr escapava barras e escondia o caminho), testes de nomes normalizando `os.sep`, `.bat` relativo absolutizado antes do `cmd.exe` (sonda de lançador dependente da pasta) e teste do batch aceitando `COMSPEC` absoluto; sem publicar | `ultra_core/auxiliares/destinos.py`, `ultra_core/orquestrador/programas.py`, `tests/` |
| 2026-12-22 | **Caça a bugs do orquestrador/plataforma (PR #36, mergeado sem publicar):** os quatro achados reproduzidos e corrigidos -- dica de reparo editável com o interpretador do dispositivo quando o Python do irmão é desconhecido (`py -m pip` Windows na forma do shell/PowerShell, `python3 -m pip` macOS/Linux, interpretador atual em venv; `pip` pelado só no a-Shell/Termux, conferido em holzschu/a-shell); no Windows, nome sem extensão só casa via `PATHEXT`, arquivo pelado não sombreia mais o `.exe` (caminho explícito configurado segue aceito); `find_spec` com guarda (`__spec__` None em `sys.modules` vira "não instalado"/HTTP/2 desligado em `resolver`/`falha_importacao`/fábrica HTTP, sem traceback); filho morto por sinal entrega `128 + sinal` (143/137) de `executar`/`executar_capturado`, nunca código negativo, e sinal só no filho não cancela lote nem fila; 663 testes locais no PR, CI 11/11 incluindo Windows 3.10/3.13, apontamentos devin-ai resolvidos; sem bump e sem publicar | `ultra_core/orquestrador/programas.py`, `ultra_core/orquestrador/cli.py`, `ultra_core/plataforma.py`, `ultra_core/http_cliente.py`, `tests/test_orquestrador.py`, `tests/test_plataforma.py`, `CHANGELOG.md` |
| 2026-12-22 | **Docs vencidos corrigidos (sem publicar):** §1 deste SKILL.md com a 0.9.2 publicada no PyPI em 2026-12-21, cross-platform da `main` e registro do PR #36; README com a ressalva `main` × 0.9.2 do PyPI (cross-platform e caça a bugs mergeados, ainda não publicados) e os quatro achados do PR #36; `docs/CROSS-PLATFORM.md`/`docs/ORQUESTRADOR.md` com sem-extensão via `PATHEXT`, guarda do `find_spec`, `128 + sinal` e dica com interpretador; `docs/ci-colavel/README.md` com o estado ativo desde 2026-12-21 e cabeçalho do modelo `tests-crossplatform.yml` corrigido igual ao tidal PR #122 -- o app não grava em `.github/workflows/`, então até Eduardo colar o modelo no ativo a divergência é só o comentário do cabeçalho, registrada no README do ci-colavel, e `test_workflow_colavel_existe_e_nao_finge_ci` passou a exigir nome + conteúdo que roda idênticos byte a byte aceitando só essa divergência; `docs/wiki/Cross-platform.md` conferida contra `wiki-temp/Cross-platform.md` da branch `wiki-publicacao-temp` e acrescida do parágrafo do PR #36 (branch temporária ainda sem ele; publicação da wiki segue manual a partir dela) | `SKILL.md`, `README.md`, `CHANGELOG.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/ci-colavel/`, `docs/wiki/Cross-platform.md`, `tests/test_plataforma.py` |
| 2026-12-22 | **Pacotes PyPI prioridade 1+2 + macOS semanal/manual (sem publicar):** `httpx[http2,socks]>=0.24` declarado (h2/socksio Python puro, proxy socks5 sem instalar nada a mais, degradação HTTP/1.1 sem h2); novo `ultra_core/utilidades.py` com os nomes que a ponte do qobuz PR #86 procura (`AsyncLimiter`/`LimitadorAssincrono`/`criar_limitador`, `FileLock`/`TravaArquivo`/`criar_trava`/`trava_de_arquivo`, `largura_celulas`/`largura_texto`/`wcswidth` + origens) -- aiolimiter com uso real no MusicBrainz (1 req/s no lugar do sleep(1.0) segurando o semaphore), filelock com uso real na trava do `.report.json` (timeout vira TimeoutError, .lock órfão não bloqueia nem é apagado ao liberar, degradação flock/msvcrt e depois thread com aviso), wcwidth com uso real em `ui/texto.py` (painéis/árvore/resumo, símbolos do desenho aprovado seguem valendo 2); pisos `aiolimiter>=1.1`/`filelock>=3.13`/`wcwidth>=0.2.5`, só API antiga, reserva só-stdlib de cada um testada; docs do a-Shell conferidas (holzschu/a-shell: pip só pacote puro); macOS fora do CI de PR/push (fila cancelava sem rodar) -- modelo `docs/ci-colavel/tests-crossplatform.yml` com Windows push/PR e macOS semanal segunda 06:00 UTC/manual, arquivo colável entregue e colado pelo Eduardo na main em 2026-12-22 (8b2f1a4; app não grava `.github/workflows/`), modelo alinhado byte a byte ao ativo; README/SKILL/CHANGELOG/`docs/CROSS-PLATFORM.md`/`docs/wiki/Cross-platform.md` e wiki-temp atualizados sem rodar Publicar wiki; sem bump/tag/release/PyPI | `pyproject.toml`, `ultra_core/utilidades.py`, `ultra_core/musicbrainz.py`, `ultra_core/auxiliares/relatorio.py`, `ultra_core/ui/texto.py`, `ultra_core/http_cliente.py`, `tests/test_utilidades.py`, `tests/test_plataforma.py`, `docs/`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-22 | **Fechamento da 0.9.3 (preparada para release):** bump `0.9.2` -> `0.9.3` em `ultra_core/__init__.py`, título/estado do README e §1 deste SKILL.md (teste de sincronia de versão); seção "Em desenvolvimento" do CHANGELOG fechada como `0.9.3 - 2026-12-22` com todo o acumulado desde a 0.9.2 (cross-platform do núcleo, caça a bugs do PR #36, docs vencidos corrigidos e pacotes PyPI prioridade 1+2/utilidades puras com macOS só semanal/manual), removidas as frases "sem publicar" dos itens que agora saem na 0.9.3 e corrigida a menção à colagem do workflow macOS (colada em 2026-12-22); `docs/wiki/Cross-platform.md` com o estado da 0.9.3, sem rodar Publicar wiki; documentação do a-Shell conferida antes da alteração (holzschu/a-shell: pip só pacote Python puro e escrita só em `~/Documents`, `~/Library` e `~/tmp` -- bump sem mudança de comportamento, nada a ajustar); sem tag, sem release e sem PyPI nesta fatia -- publicado segue a 0.9.2 até a release | `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/wiki/Cross-platform.md` |
| 2026-12-22 | **Workflows mínimos colados + modelo sincronizado (sem publicar):** Eduardo colou na `main` os 5 workflows mínimos entregues (só baixar o necessário, sem enfraquecer portão nem cortar matriz) -- `tests.yml` (`2a811a4`), `tests-crossplatform.yml` (`9f7f72a`), `qualidade.yml` (`683240a`), `pypi.yml` (`c72ae23`) e `publicar-wiki.yml` (`f60eb17`) --, conferidos byte a byte contra o entregue; modelo `docs/ci-colavel/tests-crossplatform.yml` sincronizado com o ativo e README do ci-colavel corrigido (JUnit só na falha, não mais `always()`; instalação só com dependências de teste); `pypi.yml`/`publicar-wiki.yml` não foram disparados manualmente para testar (prova no próximo uso real: próxima release/publicação da wiki que o Eduardo decidir); sem bump/tag/release/PyPI nesta fatia | `docs/ci-colavel/`, `SKILL.md` |
| 2026-12-22 | **Tradução automática opt-in das letras (sem bump, sem publicar):** desenho aprovado por Eduardo -- assistente pergunta "Tradução automática: [ Não ] Sim", padrão desligado, aviso explícito do Google Tradutor web não oficial com as linhas enviadas ao Google; chave comum `lyrics_auto_translation = false` + `OpcoesLetra.lyrics_auto_translation=False`; novo `ultra_core/letras/traducao_automatica.py` (reimplementação limpa, inspiração BitChord sem copiar código, sem dependência nova -- sessão httpx existente, a-Shell ok): endpoint `translate.googleapis.com/translate_a/single` `client=dict-chrome-ex` `sl=auto` `tl=<destino>` `dt=t`, lotes ~3000 caracteres com sentinelas próprias e validação dura (contagem/ordem, branco, vazamento de marcador descartam tudo), dedup de repetidas, vazias/`♪ ♪ ♪`/vocalizações fora, seção sem colchetes e reembrulhada, word-sync fora do envio, detectado == destino (base) não traduz, proporção inalterada alta descarta, fail-open total (erro/429/timeout -> original, tentativa única via `request_sync(max_attempts=1)` respeitando cooldown/orçamento), semáforo global 2, cache em memória limitado thread-safe (hash letra+idioma); engine aplica só no ponto de entrega/reserva (humana seguinte ainda vence, Google nem é chamado; vale para a melhor letra inclusive LrcRed; original+tradução mesmo timestamp via `_build_bilingual_lrc`, que passou a aceitar `[0:01]`/`[00:01]` sem apagar linha); `LyricsCandidate`/`LyricsResult.translation_kind` (`""`/`"humana"`/`"automatica"`, TTML automático nomeado e ficando de reserva à espera de humana), COMMENT `Letra: LrcRed (sincronizada, bilíngue EN+PT, tradução automática)` em FLAC/MP3 preservando o formato humano, rank automática sem impulso (Musixmatch 4, Unison 5, Qobuz 2) para retroativo trocar automática por humana e nunca o contrário; testes novos com HTTP mockado; `docs/wiki/` só tem a página Cross-platform (sem página de letras no repo, nada a atualizar lá); sem tag/release/PyPI -- versão segue 0.9.3 preparada, lançamento só quando Eduardo disser | `ultra_core/letras/traducao_automatica.py`, `ultra_core/letras/engine.py`, `ultra_core/letras/comentario.py`, `ultra_core/letras/provedores.py`, `ultra_core/letras/provedores_extra.py`, `ultra_core/configuracao.py`, `ultra_core/http_resiliente.py`, `tests/test_lyrics_traducao_automatica.py`, `tests/test_lyrics_comment.py`, `tests/test_configuracao.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-22 | **Pendências finais da 0.9.3 fechadas (sem lançar):** CHANGELOG sem seção "Em desenvolvimento" pendurada -- a tradução automática opt-in (PR #41) e os workflows mínimos/modelo `docs/ci-colavel/` sincronizado (PR #40) entraram na seção `0.9.3 - 2026-12-22`; caixa de estado do README e resumo da 0.9.3 na §1 deste SKILL.md citando a tradução; `docs/wiki/Cross-platform.md` e o staging `wiki-temp/` da branch `wiki-publicacao-temp` atualizados para 0.9.3/tradução sem rodar Publicar wiki (publicação segue manual, branch temporária mantida); documentação do a-Shell conferida antes (holzschu/a-shell: pip só pacote Python puro, escrita em `~/Documents`/`~/Library`/`~/tmp` -- só documentação, nada a ajustar); sem tag, sem release e sem PyPI -- publicado segue a 0.9.2 até Eduardo dizer que pode lançar | `CHANGELOG.md`, `README.md`, `SKILL.md`, `docs/wiki/Cross-platform.md`, `wiki-temp/` (branch `wiki-publicacao-temp`) |
| 2026-12-22 | **Raiz do caminho multibyte e do backup sem segredos (sem bump, sem publicar):** `ajustar_caminho_total` com progresso garantido em caracteres (componente multibyte com ponto não gira mais; extensão curta preservada, sufixo longo tratado como nome, componente curto ainda cede antes do erro claro) e `backup_sem_segredos`/`texto_sem_segredos` no contrato dos programas (`config.ini.backup.ini`, sufixo ` (2)` com criação exclusiva sem sobrescrever, `proxy`/`webhook_url`/`ntfy`, separador `:`, continuação multilinha legível com recuo da chave + 4, branco/comentário sem encerrar a continuação, recuo maior sempre redigido) -- os dois defeitos que o qobuz PR #93 contornava com reserva local; mesma classe: `definir_no_texto` sem apagar opção recuada seguinte nem deixar continuação órfã, `resolver_colisao` dentro dos 255 bytes com sufixo, `truncar_meio`/`truncar_nome_faixa` respeitando o limite, `truncar_componente_bytes` limite zero vazio; documentação do a-Shell conferida (holzschu/a-shell: pip só pacote Python puro, escrita em `~/Documents`/`~/Library`/`~/tmp` -- só stdlib, sem dependência nova); sem tag/release/PyPI, versão segue 0.9.3 publicada | `ultra_core/plataforma.py`, `ultra_core/configuracao.py`, `ultra_core/biblioteca/nomes.py`, `tests/test_plataforma.py`, `tests/test_configuracao.py`, `tests/test_biblioteca_sentinela_nomes.py`, `CHANGELOG.md`, `README.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/wiki/Cross-platform.md` |
| 2026-12-22 | **Fechamento da 0.9.4 (preparada para release):** bump `0.9.3` -> `0.9.4` em `ultra_core/__init__.py` (o `pyproject.toml` lê a versão de lá, dinâmica), título do README, primeira seção datada do CHANGELOG e §1 deste SKILL.md (teste de sincronia de versão); seção "Em desenvolvimento" do CHANGELOG fechada como `0.9.4 - 2026-12-22` só com a correção da raiz do caminho multibyte e do backup sem segredos (PR #43, único acumulado desde a 0.9.3 publicada), removida a frase "sem bump, sem publicar" do item; caixa de estado do README, §1 e `docs/wiki/Cross-platform.md` dizendo a verdade do estado -- 0.9.4 preparada na `main`, publicada no PyPI segue a 0.9.3 --, sem recriar staging parcial da wiki (branch `wiki-publicacao-temp` não existe, só `main`); bump puro, sem mudança de comportamento, nada do a-Shell a ajustar; sem tag, sem release e sem PyPI nesta fatia -- lançamento posterior, núcleo primeiro | `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/wiki/Cross-platform.md` |
| 2026-12-23 | **COMMENT com categorias e endereço fixo no núcleo (sem bump, sem publicar):** desenho aprovado por Eduardo (cabeçalho de categoria só no painel, slot vazio colapsa, notas em 08) -- novo `ultra_core/comentario.py` puro (reexport `ultra_core/tags/comentario.py` + `ultra_core.tags`): registro 01 ORIGEM/02 QUALIDADE/03 FAIXA/04 LINKS DO SERVIÇO/05 LINKS EXTERNOS/06 CAPA/07 LETRA/08 NOTAS com slots `fonte`/`qualidade`/`maximo_servico`/`hi_res`/`duracao`/`tipo`/`lancamento`/`trk_id`/`faixa_servico`/`album_servico`/`artista_servico`/`faixa_apple`/`album_apple`/`capa_embutida`/`capa`/`letra`/`notas`, `montar_comentario`/`montar_linhas_comentario`/`mesclar_comentario`/`linhas_mescladas_comentario`/`atualizar_comentario`/`ordenar_comentario`/`agrupar_comentario`/`analisar_comentario`/`comparar_comentarios`/`comentarios_equivalentes` (troca no slot, sem novo mantém antigo, vazio nunca apaga, duplicata do mesmo serviço sem novo primeira ocorrência, excedente de outro serviço no mesmo slot (biblioteca mista qobuz+tidal) preservado na 08 alimentando a tag de link derivada dele, fragmento preenche depois, legado Cover/Álbum na Apple Music/EN Track-Album-Artist/MP3 ` \| ` preservando texto até reescrever, só reordenar não é diff fora do `tags` retroativo -- nele reordenação pura regrava via `precisa_canonicalizar_comentario`/`forcar_ordem_canonica_comentario` com teste exato --, álbum Apple novo derruba faixa Apple antiga); painel/inspect/diff agrupados com coluna fixa no maior rótulo canônico e link segmentado dentro do retângulo; merge de letra FLAC/MP3 e Apple no slot, link tags derivadas por slot, `gravar_tags` ordena o COMMENT entregue, motor de letras grava M4A ©lyr/©cmt no mesmo contrato; 32 testes novos; qobuz/tidal consomem nas fatias deles; sem tag/release/PyPI | `ultra_core/comentario.py`, `ultra_core/tags/`, `ultra_core/letras/`, `ultra_core/apple/links.py`, `ultra_core/ui/`, `tests/test_comentario_categorias.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md` |
| 2026-12-23 | **Desempenho dos outros modos, fatia 1 (sem bump, sem publicar):** caches limitados em `limpar_nome`/`titulo_sem_versao` e nas normalizações puras Apple; `IndiceColisao` reutilizável (pasta lida uma vez, `resolver_e_registrar` em lote; `resolver_colisao` delega e aceita gerador); `anexar_letras` por índice do walk sem `exists` por faixa; tracklists Apple normalizando cada título uma vez com teto `quick_ratio`; diário de erros da capa com cache por assinatura do arquivo; sentinelas via `scandir` sem `resolve()` por pasta, recusas de symlink intactas; testes de complexidade por contagem de operações; sem tag/release/PyPI | `ultra_core/biblioteca/nomes.py`, `ultra_core/plataforma.py`, `ultra_core/auxiliares/tracklist.py`, `ultra_core/apple/`, `ultra_core/biblioteca/sentinela.py`, `tests/test_perf_outros_modos.py`, `CHANGELOG.md`, `docs/CROSS-PLATFORM.md` |
| 2026-12-23 | **Desempenho dos outros modos, fatia 2 (sem bump, sem publicar):** `SessaoArquivo`/`ler_arquivo`/`gravar_tags_e_letra` aditivos (um parse devolve tags+qualidade real+duração+capa, tags+letra+capa num save só, letra vazia não apaga; APIs antigas intactas p/ núcleo publicado); scan com inventário único + janela de 4 no executor de disco e aplicação ordenada, sentinela com contagem de áudios da descoberta; dedup/catálogo/cache em lote com uma conexão/transação e cache regenerável sem fsync; letras com dedup em voo/positivo por track_id/ISRC e MusicBrainz persistente opt-in (positivo 30d, negativo válido 7d, erro nunca); sem tag/release/PyPI | `ultra_core/tags/escrita.py`, `ultra_core/qualidade.py`, `ultra_core/biblioteca/`, `ultra_core/cache.py`, `ultra_core/letras/engine.py`, `ultra_core/musicbrainz.py`, `tests/test_perf_outros_modos.py`, `CHANGELOG.md` |
| 2026-12-23 | **Desempenho dos outros modos, fatia 3 (sem bump, sem publicar):** relatório com diário append `.report.json.journal` (linha com checksum por lote + fsync, compactação em init/finalize/teto, leitura mesclada via `ler_relatorio` novo, cauda parcial de queda ignorada/truncada, reaplicação idempotente; snapshot só atualiza na compactação, finalização sempre compacta); fila `udl` com `concluir` indexado O(N+M) e `registrar_falhas` em lote (rodar acumula falhas, uma leitura/gravação por lote, inclusive no cancelamento); sem tag/release/PyPI | `ultra_core/auxiliares/relatorio.py`, `ultra_core/auxiliares/report_viewer.py`, `ultra_core/orquestrador/fila.py`, `ultra_core/orquestrador/cli.py`, `tests/test_perf_outros_modos.py`, `tests/test_perf_assincrono.py`, `CHANGELOG.md` |
| 2026-12-23 | **Fila única compartilhada no núcleo (sem bump, sem publicar):** desenho aprovado por Eduardo (uma fila só udl/Qobuz/Tidal, consumidor esvazia tudo delegando o outro programa, perfil gravado no item, anel por link `Fila i/N`) -- novo `ultra_core/fila.py` leve (dono canônico: armazenamento `<config ultra-dl>/fila` com `ULTRA_DL_FILA_DIR`, 1 arquivo/item `.link`/`.andamento`/`.falhou` JSON link/programa/perfil/flags/tentativas/erro/criado_em, `ativo` 30 s compartilhado, `nomes.json` com chave `programa:tipo:id`, `python3 -m ultra_core.fila adicionar|listar|nome|repetir|limpar|baixar|remover` roteando pelo host, consumidor sync/async na ordem global com adição durante a rodada, falho+motivo+repetir, Ctrl+C devolve o atual, posse da marca `ativo` por token (aquisição atômica, só o dono renova/limpa), ID/ISRC legado sem `--em` migra sem dono e resolve no download pelo perfil da rodada (leitura não fixa catálogo; dedup da rodada por destino efetivo catálogo+referência+perfil+flags), dono ausente `.falhou` com instrução e segue; migração das três filas antigas sem importar os irmãos, ordem de chegada, dedup posição/estado mais antigos, órfão volta pendente, backup marcado, idempotente com importação posterior, só sem consumidor ativo); `orquestrador/consumo.py` delega em sessão externa do Atalho (contrato `ULTRA_DL_FILA_SESSAO=1`/`ULTRA_DL_FILA_POSICAO=i/N`/`--atalho-json`, prefixo `Fila i/N ·`, resumo do link suprimido, JSON agregado, resumo final único) e a CLI ganha `udl fila ...|baixar` (`rodar` apelido), `dl --atalho @fila` e `dl LINK @fila`; API antiga `orquestrador.fila` preservada (caminho `.json` explícito no formato antigo); `programas.executar/executar_capturado` ganham ambiente extra e batimento sem thread; 44 testes novos; sem tag/release/PyPI | `ultra_core/fila.py`, `ultra_core/orquestrador/consumo.py`, `ultra_core/orquestrador/cli.py`, `ultra_core/orquestrador/fila.py`, `ultra_core/orquestrador/programas.py`, `ultra_core/orquestrador/config.py`, `ultra_core/orquestrador/home.py`, `tests/test_fila_compartilhada.py`, `docs/ORQUESTRADOR.md`, `docs/wiki/Fila compartilhada.md`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-23 | **Testes do Atalho em texto puro (sem mudar produção, sem bump, sem publicar):** pedido do Eduardo (tudo que volta como resultado pro Atalho tem que vir em texto; testar antes de mudar) -- novo `tests/test_atalho_texto.py` com 44 testes (35 passando + 9 xfail strict de vazamento conhecido) caracterizando porta leve `python3 -m ultra_core.fila adicionar|listar|nome|repetir|limpar|baixar|remover`, `udl fila ...`, `udl dl --atalho @fila`, `udl dl LINK @fila`, sessão externa `ULTRA_DL_FILA_SESSAO`/`POSICAO`, `--atalho-json` interno só p/ o pai capturar (`--atalho` sozinho nem pede JSON ao dono; resumo final em texto), banner/andamento, erros (inválido/ausente/vazia/ocupada/falhou), stdout x stderr e códigos -- sem JSON cru, ANSI, traceback ou token/query no resultado; os 9 xfail nomeiam query/link cru e stderr do dono que ainda vazam, evidência p/ a correção que o Eduardo decidir; produção intacta; sem tag/release/PyPI | `tests/test_atalho_texto.py`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-23 | **Atalho em 32 caracteres no núcleo (desenho aprovado, sem bump, sem publicar):** resultado só texto puro; novo `ultra_core/atalho.py` puro (telas ≤32, rotação 2,5 s progresso-casa, sem `Fila 1/1`/`Álbum 1/1`, nome corte no meio, etapa mapa curto, sequencial faixa+% , paralelo agregado/em voo/última pronta rotulada/falhas, `motivo_curto`); consumidor da fila pede o JSON do dono sempre no Atalho como canal interno e lê mesmo com código 1 (parcial X/Y nome/faixa/motivo, `.falhou` p/ repetir só o que faltou, nome JSON > nomes.json > gravado no item > ID+motivo, nome aprendido gravado no item e no cache, andamento ≤32 sem prefixo inútil, listar/remover sem link cru -- 2 xfail viraram passando); testes de propriedade ≤32 Unicode/longos, seq/paralelo, parcial, ordem do nome, texto puro; sem tag/release/PyPI, irmãos adotam nas fatias deles | `ultra_core/atalho.py`, `ultra_core/fila.py`, `ultra_core/orquestrador/consumo.py`, `ultra_core/orquestrador/cli.py`, `tests/test_atalho_32.py`, `tests/test_atalho_texto.py`, `docs/ORQUESTRADOR.md`, `docs/wiki/Fila compartilhada.md`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-23 | **Modo retry da fila no núcleo (sem bump, sem publicar):** desenho aprovado por Eduardo (`udl retry` terminal, `udl retry --atalho` Long Command texto puro, `udl retry 2` só o 2º falho, `udl retry --simular` lista sem baixar; também `udl fila retry` e `python3 -m ultra_core.fila retry`) -- só `.falhou` (parcial e falha total) na ordem original, um por vez, delegando ao dono com perfil do item (`ULTRA_DL_FILA_MODO=retry` + posição entre os falhos, banner `Retry i/N · nome`/`Retry · falta 1 faixa` ≤ 32), pendentes intocados, prontas puladas pela verificação já-existe do dono; completou sai da fila, faltou de novo continua falho com falta/motivo real pt-BR e tentativas incrementadas (JSON parcial lido mesmo com código 1, nome aprendido+parcial gravados no item, vazio nunca apaga, nunca só ID nem "saiu com código 1"); uma passada por comando sem loop, sem falha = `Nenhuma falha para repetir.` código 0, login expirado/dono ausente fica falho com instrução e os outros seguem, outro consumidor ativo avisa e sai sem mexer, Ctrl+C devolve o atual a falho; resumo texto puro `✓ Retry · 13/13 faixas` + bloco por item (novas/já estavam), parcial indica rodar `udl retry` de novo depois e resumo de parcial/falha do baixar passa a indicar retry, não repetir (repetir continua existindo); home ganha linha retry; consumidor de falhos sync/async + títulos/detalhe em `ultra_core.fila` p/ os irmãos adotarem (`qobuz-dl retry`/`tidal-dl retry`); 40 testes novos; sem tag/release/PyPI | `ultra_core/fila.py`, `ultra_core/orquestrador/retry.py`, `ultra_core/orquestrador/consumo.py`, `ultra_core/orquestrador/cli.py`, `ultra_core/orquestrador/home.py`, `ultra_core/orquestrador/programas.py`, `tests/test_retry.py`, `docs/ORQUESTRADOR.md`, `docs/wiki/Fila compartilhada.md`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-23 | **Nome na fila por qualquer porta no núcleo (sem bump, sem publicar):** `python3 -m ultra_core.fila`/`udl fila` adicionar/listar/nome/remover sem cache e sem slug (`play.qobuz.com/album/<id>`, Tidal idem) perguntam `Artista — Título` ao módulo leve do dono (`buscar_nome` qobuz/tidal, contrato `python3 -m qobuz_dl.fila nome LINK`), prazo 4 s/consulta + orçamento 8 s/comando + dedup, nome real em `nomes.json` compartilhado (slug só exibição, aprendido alimenta cache, legado sem programa só Qobuz, numérico vale/id não); dono ausente/quebrado/rede/timeout degrada texto puro pt-BR tipo+id + `Sem o nome: motivo curto` sanitizado sem query/token/JSON/ANSI, sem travar/inventar; `link_curto` corta query (3 xfail viraram passando); `ULTRA_DL_FILA_REDE=0` desliga; sem tag/release/PyPI | `ultra_core/fila.py`, `ultra_core/orquestrador/cli.py`, `tests/test_nome_fila.py`, `tests/test_atalho_texto.py`, `CHANGELOG.md`, `README.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Fila compartilhada.md`, `SKILL.md` |
| 2026-12-24 | **Auditoria Python fatias 1–3 (sem bump, sem publicar):** encoding explícito em toda delegação (sonda/`versao`/`executar` herdado/capturado pedem `PYTHONIOENCODING=utf-8` ao dono e decodificam utf-8/replace; `icacls`/notificação e log FFmpeg idem; fila já fazia), Ruff `PLW1514` baseline zerado (regra preview: preview só no lint + demais regras preview ignoradas de propósito no `pyproject.toml`, sem churn), regressão filho UTF-8 acento/emoji sob pai cp1252 simulado e CI sem `PYTHONUTF8`/`PYTHONIOENCODING` forçados (não mascarar cp1252 real); modelo colável `docs/ci-colavel/python-futuro.yml` destino `.github/workflows/python-futuro.yml` **não ativo** até Eduardo colar (só semanal terça 06:00 UTC/manual, zero PR, 3.15t free-threaded conferindo GIL desligado + instalação mínima `--only-binary=:all:` sem extras pesados, 3.16-dev allow-failure, `filterwarnings=error::DeprecationWarning:^ultra_core(\.|$)`); busca APIs removidas/deprecadas (`set_event_loop_policy`/`Windows*EventLoopPolicy`/`iscoroutinefunction`/`is_reserved`/`__loader__`/`utcnow`/`get_event_loop()`) sem achado, com teste-guarda; docs do a-Shell conferidas (holzschu/a-shell, Shortcuts/Execute command texto puro -- nada a ajustar, só stdlib); sem tag/release/PyPI | `ultra_core/orquestrador/programas.py`, `ultra_core/plataforma.py`, `ultra_core/replaygain.py`, `pyproject.toml`, `tests/test_encoding_e_apis.py`, `docs/ci-colavel/`, `README.md`, `CHANGELOG.md`, `docs/CROSS-PLATFORM.md`, `docs/wiki/Cross-platform.md`, `SKILL.md` |
| 2026-12-24 | **Porta solta `adicionar` no núcleo (sem bump, sem publicar):** uso real do Eduardo `python3 -m ultra_core adicionar "LINK"` caía em comando desconhecido -- `adicionar`/`add` soltos viram alias exato de `fila adicionar` em `udl`/`ultra-dl`/`python3 -m ultra_core` (`queue` = `fila` já existia): mesma fila única, confirmação texto puro pt-BR com `Artista — Título` sem cache/slug (pergunta ao dono, prazo curto existente, `Sem o nome: motivo`, sem JSON/ANSI/query/token), `--perfil` global/`--em`/flags guardadas preservados, `--help` antes do link abre home e depois é flag guardada; porta leve ganha `python3 -m ultra_core.fila add`; home/completion anunciam; rede de nome desligada degrada com motivo explícito; erro de roteamento sem query/token (2 xfail viraram passando); sem tag/release/PyPI | `ultra_core/orquestrador/cli.py`, `ultra_core/orquestrador/home.py`, `ultra_core/orquestrador/referencia.py`, `ultra_core/fila.py`, `tests/test_nome_fila.py`, `tests/test_atalho_texto.py`, `README.md`, `CHANGELOG.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Fila compartilhada.md`, `SKILL.md` |
| 2026-12-24 | **Thread nova sem herdar contexto no free-threaded (sem bump, sem publicar):** canário 3.15t -- thread nova herda cópia do `contextvars` do criador (`thread_inherit_context`); orçamento HTTP/captura Apple/índice da faixa vazariam p/ fundo só nesse build. `executores.isolada`/`thread_isolada` com contexto vazio explícito (3.10+), `submit` direto nos executores dedicados isolado (sem herança do criador do pool nem `set` sem reset entre tarefas), consulta de nome da fila em thread isolada inclusive sem thread; `rodar`/`to_thread`/task propagam de propósito. Guarda de APIs ganha `get_event_loop_policy`/`commonprefix` via AST (citação em comentário/string não reprova); `threading.local` do Musixmatch com teste de isolamento entre threads. Sem mudança de uso/config; sem tag/release/PyPI | `ultra_core/executores.py`, `ultra_core/fila.py`, `ultra_core/http_resiliente.py`, `tests/test_thread_contexto.py`, `tests/test_encoding_e_apis.py`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-24 | **Artifact do changelog automático (sem bump, sem publicar):** pin do reutilizável do qobuz em `12f0d995`; artifact `changelog-<tag>` só com `changelog.md` integral aparece na execução daqui. Sem tag/release/PyPI; prova real na próxima tag | `.github/workflows/changelog.yml`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-24 | **Aviso de demora no núcleo + docs sempre atualizadas (sem bump, sem publicar):** novo `ultra_core/demora.py` (vigia sem thread nova, relógio injetável, 5 s viva/espera conhecida >= 4 s imediata/30 s permanente <= 1/min/fechamento/resumo, agregado paralelo, postfix sem dados, estreita, não-TTY, JSON só evento, quiet 60 s, NO_COLOR/ASCII, login/validade, Atalho <= 32, motivo fechado pt-BR sem token/URL query, rótulo accent); instrumentados HTTP resiliente retry/429/503/cooldown, capa Apple, MusicBrainz, trava de arquivo, lock do relatório, SQLite, sonda/update do udl, backoff/batimento da fila; API `configurar_demora`/`vigiar`/`vigiar_async` para os irmãos; 18 testes novos de relógio falso; README inteiro auditado (0.9.4 publicada no PyPI em 2026-12-22 x main não lançada, instalação, aviso de demora, python-futuro ativo, artifact do changelog), docs/ci-colavel sincronizado com os workflows ativos, fontes docs/wiki corrigidas; sem tag/release/PyPI | `ultra_core/demora.py`, `ultra_core/http_resiliente.py`, `tests/test_demora.py`, `README.md`, `CHANGELOG.md`, `docs/`, `SKILL.md` |
| 2026-12-24 | **Atalho só resumo total no núcleo (sem bump, sem publicar):** consumidor `udl`/porta leve e retry não repassam barra/aviso/erro/log intermediários do dono ao stdout/stderr finais do Atalho, qualquer tipo de conteúdo; banner ao vivo intacto, terminal normal mantém avisos, barra nunca vira motivo, motivo sem ANSI/traceback/query/token, dedup/simulação sem link cru/comando, instrução de instalação inteira no resumo, fatal sem resumo vira texto final legível; 2 xfail do contrato viraram regressão; sem tag/release/PyPI | `ultra_core/orquestrador/consumo.py`, `ultra_core/orquestrador/retry.py`, `ultra_core/fila.py`, `tests/test_atalho_texto.py`, `tests/test_retry.py`, `README.md`, `CHANGELOG.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Fila compartilhada.md`, `SKILL.md` |
| 2026-12-24 | **Branch padrão `master`, `main` apagada (sem bump, sem publicar):** Eduardo renomeou a padrão para `master`; conferido ao vivo: padrão `master`, `main` atrás sem commits únicos/PR/issues, badge já em `master`; referências atuais (README/SKILL/`codecov.yml`/modelos CI/fontes wiki) e triggers dos workflows só em `master`, histórico preservado; PR mirando `master`, `main` apagada só após merge e CI verde, restando só `master` | `README.md`, `SKILL.md`, `CHANGELOG.md`, `codecov.yml`, `docs/ci-colavel/`, `docs/wiki/`, `.github/workflows/` |
| 2026-12-24 | **Ruff unificado num workflow só (sem bump, sem publicar):** Eduardo pediu um arquivo só do Ruff (`ruff format .` + `ruff check --select I --fix`); desenho sem enfraquecer portão -- novo `.github/workflows/ruff.yml` (modelo idêntico `docs/ci-colavel/ruff.yml`, teste de contrato): job `conferir` só leitura em push/PR na `master`/semanal/manual sem `corrigir` com `ruff check .` + `ruff format --check .` (gate de formato novo, baseline 121 arquivos já formatados), job `corrigir` só manual `corrigir: true` com `ruff check --select I --fix` + `ruff check . --fix` + `ruff format .` e commit automático; Ruff saiu do `qualidade.yml` (mypy/Vulture seguem bloqueantes); README/docs/CHANGELOG atualizados; sem tag/release/PyPI | `.github/workflows/ruff.yml`, `.github/workflows/qualidade.yml`, `docs/ci-colavel/`, `tests/test_encoding_e_apis.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-24 | **Checkout v7 no Publicar wiki + labels Dependabot (sem bump, sem publicar):** `publicar-wiki.yml` era o último em `actions/checkout@v4`; subiu p/ `@v7` via conector de workflows (major revisado: sem `pull_request_target`/`workflow_run`, token explícito, sparse checkout intacto), modelo novo idêntico `docs/ci-colavel/publicar-wiki.yml`, teste de contrato modelo×ativo e nenhum `@v4` em workflows/modelos; labels `dependencies`/`github-actions`/`python` criadas nos três repos (cores/descrições consistentes; qobuz já tinha `dependencies`); README/docs/CHANGELOG atualizados, wiki publicada não republicada nesta fatia; sem tag/release/PyPI | `.github/workflows/publicar-wiki.yml`, `docs/ci-colavel/`, `tests/test_encoding_e_apis.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-24 | **Isolamento do vigia de demora nos testes (sem bump, sem publicar):** mesma classe provada no tidal -- o vigia padrão de `ultra_core.demora` é global e `configurar_demora`/`main()` do orquestrador (`--atalho`/`--quiet`/`--json`/`ULTRA_CORE_DEMORA`) vazavam quiet/Atalho/JSON/ativo/limiar/escrita p/ o teste seguinte, fazendo linha de espera e postfix da espera do padrão sumirem sob `pytest-randomly`; novo `tests/conftest.py` (não havia) com fixture autouse `demora_isolada()` reiniciando o vigia antes/depois de cada teste e tirando `ULTRA_CORE_DEMORA` do ambiente durante o teste (restaura no fim, mesmo com falha); `postfix_sem_dados` puro nunca dependeu do global (divergência registrada, sem mudar produção); teste determinístico novo exercita o contextmanager sem depender da ordem; README conferido sem mudança (comportamento do usuário intacto); sem tag/release/PyPI | `tests/conftest.py`, `tests/test_demora.py`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-24 | **Download direto do Atalho com resumo total único (sem bump, sem publicar):** `udl dl --atalho LINK` sem `@fila` (`--atalho` antes/entre/depois, misto Qobuz+Tidal, porta solta idem) deixa de repassar resumo por programa: mesmo consumidor com `somente_iniciais=True` sync/async em `ultra_core.fila`, um resumo total único em texto puro com `Artista — Título` em sucesso/parcial/falha/já existia (prontas/total, novas, já estavam, falhas, duração, todos os nomes), pendentes intocados, sucesso sem enfileirar, falha/parcial `.falhou` sem duplicar o mesmo pedido (identidade catálogo+referência/perfil/flags; pedido distinto não mescla nem associa a pendente incompatível) p/ `udl retry` (perfil/flags preservados; retry sem `--perfil` usa config do perfil gravado p/ delegar/validar/diagnosticar/simular), simulação sem baixar/consumir, ausente/quebrado como bloco de falha com instrução no resumo, banner `Download i/N ·` (`ULTRA_DL_FILA_MODO=direto`), código 0 com falta no JSON -- inclusive só contagens conhecidas prontas<total, regra única `detalhe_incompleto` baixar/direto/retry -- vira parcial/falha registrável, playlist/artista sem nome próprio preserva nome conhecido (item único não vira `nome_link`), login expirado com `udl login --em` antes do retry sem duplicar motivo/erro (perfil efetivo: `udl --perfil <nome> login --em`, executável/sessão do perfil, resumo e `.falhou`), item sem perfil em rodada `--perfil` delega com o perfil da rodada (dedup pelo destino efetivo, nenhum pedido some sem executar), contagem completa de prontas prova falta e falta comprovada dentro de um álbum da playlist também (mesmo com outro item sem contagem; soma parcial de playlist concluída não vira falha; prontas sem contagem completa são limite inferior, pelo menos X, sem fração falsa nem falha total); erro gravado separa diagnóstico sem comando embutido da instrução em linha própria com aspas do perfil com espaços, sem duplicar no retry, `detalhe_do_resultado` normalização única e `registrar_falho` sem duplicata do mesmo pedido; terminal sem `--atalho` preserva repasse agrupado; README/docs/wiki fonte/CHANGELOG atualizados distinguindo master × PyPI 0.9.4; sem push/PR/merge/tag/release/PyPI nesta fatia | `ultra_core/fila.py`, `ultra_core/atalho.py`, `ultra_core/orquestrador/consumo.py`, `ultra_core/orquestrador/retry.py`, `ultra_core/orquestrador/cli.py`, `tests/test_atalho_texto.py`, `tests/test_atalho_32.py`, `tests/test_fila_compartilhada.py`, `tests/test_retry.py`, `README.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Fila compartilhada.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-24 | **pre-commit do Ruff + piso sincronizado (sem bump, sem publicar):** auditoria de paridade achou este repositório sem `.pre-commit-config.yaml` e com piso velho `ruff>=0.6` no extra `dev` (CI já rodava o Ruff mais novo sem pin, provado v0.17.8); criado o config na raiz com hooks `ruff-check --fix` + `ruff-format` na rev `v0.17.8`, piso sobe para `ruff>=0.17.8` (mesma versão da rev, subir os dois juntos) e `pre-commit` entra no extra `dev`; teste de contrato leve em `tests/test_encoding_e_apis.py` cobra repo/rev/hooks/piso; README, `docs/ci-colavel/README.md`, wiki-fonte (`docs/wiki/Cross-platform.md`) e CHANGELOG atualizados; sem tag/release/PyPI, instalado segue 0.9.4 | `.pre-commit-config.yaml`, `pyproject.toml`, `tests/test_encoding_e_apis.py`, `README.md`, `docs/ci-colavel/README.md`, `docs/wiki/Cross-platform.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-24 | **Modelos coláveis de todos os workflows (sem bump, sem publicar):** inventário de paridade achou `docs/ci-colavel/` sem modelo de `tests.yml`, `qualidade.yml`, `pypi.yml` e `changelog.yml` (qobuz/tidal já tinham todos); modelos criados byte a byte idênticos aos ativos (blob SHA conferido), sem tocar em nenhum workflow ativo nem enfraquecer portão; agora os 8 workflows têm modelo, README de `docs/ci-colavel/` documenta cada um e o teste de contrato `test_todos_workflows_tem_modelo_colavel_identico` exige modelo presente e idêntico para todo workflow; CHANGELOG atualizado; sem tag/release/PyPI, instalado segue 0.9.4 | `docs/ci-colavel/tests.yml`, `docs/ci-colavel/qualidade.yml`, `docs/ci-colavel/pypi.yml`, `docs/ci-colavel/changelog.yml`, `docs/ci-colavel/README.md`, `tests/test_encoding_e_apis.py`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-24 | **Fechamento da 0.10.0 (preparada para release):** bump `0.9.4` -> `0.10.0` em `ultra_core/__init__.py` (o `pyproject.toml` lê a versão de lá, dinâmica), título do README, primeira seção datada do CHANGELOG e §1 deste SKILL.md (teste de sincronia de versão); seção "Em desenvolvimento" do CHANGELOG fechada como `0.10.0 - 2026-12-24` com todo o acumulado desde a 0.9.4, removidas as frases "sem bump, sem publicar"/"sem tag/release/PyPI"/"instalado segue 0.9.4" só dentro da seção nova (histórico intacto); caixa de estado do README, §1, `docs/ORQUESTRADOR.md` e fontes `docs/wiki/` dizendo a verdade do estado -- 0.10.0 preparada na `master`, PyPI ainda serve a 0.9.4 até a tag/release publicar; bump puro, sem mudança de comportamento, nada do a-Shell a ajustar; validação local completa: suíte 1147 testes, cobertura 84,66% (piso 74%), Ruff check + format, mypy (71 arquivos) e Vulture verdes, build sdist/wheel 0.10.0 e clean install em venv temporária com smoke de import/`udl --version`/`udl --help`; sem tag, sem release e sem PyPI nesta fatia -- lançamento posterior, núcleo primeiro, release com corpo vazio e notas do changelog automático | `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md` |
| 2026-12-24 | **API compartilhada de FFmpeg + ReplayGain com orçamento total (sem bump, sem publicar; PyPI segue 0.10.0 publicada, master não lançada p/ próximo patch):** auditoria achou ReplayGain só com `shutil.which`, sem `ffmpeg_location` explícito, sem `$APPDIR/bin`, sem sonda versão/recursos/cache, wasm do a-Shell invisível sem explicação, retry tolerante dobrando o timeout p/ ~600 s e log por frame sem teto; novo `ultra_core/ffmpeg.py` (explícito pasta/arquivo com expansão > `ULTRA_CORE_FFMPEG_LOCATION` > `$APPDIR/bin` > PATH seguro sem cwd implícito/entradas vazias/`.`, PATHEXT seguro + batch via `cmd /d /s /c`, ffprobe ao lado, aviso/motivo do `~/Documents/bin/ffmpeg.wasm`, sonda `-version`/`-encoders`/`-filters` com cache caminho+mtime+tamanho, log com teto, erro determinístico), chave comum `ffmpeg_location` (config do núcleo existe; vazia por padrão), `resolver_executavel` PATH vazio sem vazar p/ PATH real, ReplayGain na API com orçamento total, backoff, sem repetir determinístico/silêncio, `framelog=verbose` com fallback; docs do a-Shell conferidas (holzschu/a-shell + a-Shell-commands: wasm em `~/Documents/bin` com prioridade sobre o nativo no shell); README/CHANGELOG [Unreleased]/docs/wiki-fonte distinguindo PyPI 0.10.0 x master não lançada; validação real no a-Shell pendente de Eduardo; sem tag/release/PyPI | `ultra_core/ffmpeg.py`, `ultra_core/replaygain.py`, `ultra_core/configuracao.py`, `ultra_core/plataforma.py`, `tests/test_ffmpeg.py`, `tests/test_replaygain.py`, `README.md`, `CHANGELOG.md`, `docs/`, `SKILL.md` |
| 2026-12-24 | **Pós-release 0.10.0 publicada + repin do changelog (sem nova tag/release/PyPI):** 0.10.0 confirmada publicada no PyPI e release `v0.10.0` com corpo vazio; o Changelog automático da tag falhou no checkout do gerador com o pin `12f0d995`, então ativo e modelo `docs/ci-colavel/changelog.yml` sobem juntos para `e83b2578` (master do qobuz, checkout por `job.workflow_sha` + provedor muse primeiro); README/CHANGELOG/SKILL/docs/wiki-fonte conferidos no estado publicado (0.10.0 publicada, não preparada) com a API de FFmpeg do PR #68 já mergeada na `master` e ainda não lançada p/ próximo patch; depois do merge, disparar o Changelog automático manual com tag `v0.10.0` e pôr o `changelog.md` do artifact integral como corpo da release; sem bump, sem nova tag/release e sem republicar | `.github/workflows/changelog.yml`, `docs/ci-colavel/changelog.yml`, `docs/ci-colavel/README.md`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-24 | **Fechamento da 0.10.1 (preparada para release):** bump `0.10.0` -> `0.10.1` em `ultra_core/__init__.py` (o `pyproject.toml` lê a versão de lá, dinâmica), título do README, primeira seção datada do CHANGELOG e §1 deste SKILL.md (teste de sincronia de versão); seção `[Unreleased]` fechada como `0.10.1 - 2026-12-24` com a API compartilhada de FFmpeg do PR #68 e o repin do changelog automático para `e83b2578` (PR #69), removidas as frases de não lançado/próximo patch só dentro da seção nova e dos estados atuais (histórico intacto); caixa de estado do README, §1 e demais estados do SKILL, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md` e fontes `docs/wiki/` dizendo a verdade do estado -- 0.10.1 preparada na `master`, PyPI ainda serve a 0.10.0 até a tag/release publicar; modelos `docs/ci-colavel/` conferidos byte a byte idênticos aos 8 workflows ativos (changelog ativo e modelo no pin `e83b2578`); bump puro sobre a `master` atual, sem mudança de comportamento além do já mergeado, nada do a-Shell a ajustar; validação local completa: suíte 1188 testes, cobertura 84,77% (piso 74%), Ruff check + format (124 arquivos), mypy (72 arquivos) e Vulture verdes, build sdist/wheel 0.10.1 e clean install da wheel em venv temporária com smoke de import/`ultra_core.ffmpeg`/`udl --version`/`udl --help`; sem tag, sem release e sem PyPI nesta fatia -- lançamento posterior, núcleo primeiro, release com corpo vazio e notas do changelog automático | `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md` |
| 2026-12-24 | **Mix do Tidal + restauração de signal (sem bump, sem publicar; PyPI segue 0.10.1 publicada, master não lançada):** `chave_do_link` reconhece `tidal.com/mix/<id>` e `tidal.com/browse/mix/<id>` (listen/`tidal://` idem) como tipo próprio `mix`, id não numérico como playlist, coleção em `eh_tipo_colecao`, etiqueta `[ TIDAL · MIX ]`, nome do dono gravado `tidal:mix:<id>` sem mesclar com playlist de mesmo id e grafias deduplicando; roteamento terminal/direto/fila/retry/Atalho delegando ao tidal-dl-ultra com paridade de playlist (todos os nomes, nome conhecido preservado sem nome na raiz); `sinais_encerramento` restaura anterior callable/`SIG_DFL`/`SIG_IGN` só se o handler do bloco ainda estiver instalado (troca interna respeitada), duplicata sem vazar handler, aninhado em cascata, anterior `None` cai p/ `SIG_DFL`; README/CHANGELOG Em desenvolvimento/docs/wiki-fonte distinguindo PyPI 0.10.1 x master não lançado; sem tag/release/PyPI nesta fatia | `ultra_core/fila.py`, `ultra_core/plataforma.py`, `ultra_core/orquestrador/consumo.py`, `ultra_core/orquestrador/retry.py`, `tests/test_fila_compartilhada.py`, `tests/test_nome_fila.py`, `tests/test_orquestrador.py`, `tests/test_atalho_texto.py`, `tests/test_retry.py`, `tests/test_plataforma.py`, `README.md`, `CHANGELOG.md`, `docs/`, `SKILL.md` |
| 2026-12-24 | **Fechamento da 0.10.2 (preparada para release):** bump `0.10.1` -> `0.10.2` em `ultra_core/__init__.py`, título do README, primeira seção datada do CHANGELOG e §1 deste SKILL.md (teste de sincronia de versão); seção Em desenvolvimento fechada como `0.10.2 - 2026-12-24` com o mix do Tidal e a restauração de signal do PR #71, frases de não lançado removidas só da seção nova e dos estados atuais (histórico intacto); README/SKILL/docs/wiki-fonte dizendo 0.10.2 preparada na `master`, PyPI ainda serve a 0.10.1 até a tag/release publicar; timeout deixado de fora por decisão de Eduardo (nada dele nesta versão); lançamento posterior autorizado, núcleo primeiro, release com corpo vazio e notas integrais do artifact do changelog automático | `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md` |
| 2026-12-24 | **Lançamento da 0.10.2 + pós-release:** release `v0.10.2` criada com corpo totalmente vazio sobre a `master` (PRs #71 mix/signal e #72 bump mergeados com CI/devin verdes), workflows Publish to PyPI e Changelog automático verdes, corpo editado só depois com o `changelog.md` integral do artifact `changelog-v0.10.2` (sha256 conferindo byte a byte), PyPI servindo 0.10.2 e clean install do PyPI conferido (`udl --version`, mix); estados atuais de README/SKILL/docs/wiki-fonte atualizados de preparada para publicada, sem bump novo; timeout fora da versão; qobuz 2.8.1 e tidal 0.6.1 seguem depois do núcleo publicado | `README.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md` |
| 2026-12-24 | **Timeout do Atalho: anel cumulativo (sem bump, sem publicar; PyPI segue 0.10.2 publicada, master não lançada):** Eduardo retomou a fatia deixada para depois; `AnelCumulativo` no consumidor (fila/direto/retry) nunca zera entre links -- base ao delegado em `ULTRA_DL_FILA_ANEL=feito/total`, reserva de denominador 20 faixas/link não descoberto (estável, fração sem recuar, álbum maior reescala no dono), total final do anel do delegado (JSON `anel.feito/total`) adotado como piso, defesa piso/fração, delegado antigo avança pelo total/reserva, link único sem base; heartbeat/processando só no Atalho, nunca no terminal (teste); marca `ativo` com token e dedup do `registrar_falho` já eram do núcleo; testes com guard do a-Shell 20→17/retry/delegado zero rejeições (`tests/test_anel_cumulativo.py`); README/CHANGELOG Em desenvolvimento/docs/wiki-fonte distinguindo PyPI 0.10.2 x master não lançado; validação no aparelho/a-Shell pendente com Eduardo | `ultra_core/fila.py`, `ultra_core/orquestrador/consumo.py`, `ultra_core/orquestrador/retry.py`, `tests/test_anel_cumulativo.py`, `README.md`, `CHANGELOG.md`, `docs/`, `SKILL.md` |
| 2026-12-25 | **Fechamento da 0.10.3 (preparada para release):** Eduardo autorizou retomar o timeout e lançar a 0.10.3 depois; PR #74 do anel cumulativo mergeado na `master` com CI/devin/codecov verdes (apontamentos do devin corrigidos: piso na nova tentativa, fração sem recuar e sem consumir a reserva dos pendentes, caso já-100% explícito) e branch apagada com 0 únicos (`main` antiga mantida); bump `0.10.2` -> `0.10.3` em `ultra_core/__init__.py` (o `pyproject.toml` lê a versão de lá, dinâmica), título do README, primeira seção datada do CHANGELOG e §1 deste SKILL.md (teste de sincronia de versão); seção Em desenvolvimento fechada como `0.10.3 - 2026-12-25` com o anel cumulativo do PR #74, frases de não lançado removidas só da seção nova e dos estados atuais (histórico intacto); README/SKILL/`docs/CROSS-PLATFORM.md`/`docs/ORQUESTRADOR.md`/fontes `docs/wiki/` dizendo 0.10.3 preparada na `master`, PyPI ainda serve a 0.10.2 até a tag/release publicar; modelos `docs/ci-colavel/` conferidos byte a byte idênticos aos 8 workflows ativos, sem versão neles; validação local completa: suíte 1217 testes, cobertura 84,83% (piso 74%), Ruff check + format (125 arquivos), mypy (72 arquivos) e Vulture verdes, build sdist/wheel 0.10.3 e clean install da wheel em venv temporária com smoke de import/`udl --version`/`udl --help`; sem tag, sem release e sem PyPI nesta fatia -- lançamento posterior autorizado, núcleo primeiro, release com corpo vazio e notas integrais do artifact do changelog automático; validação no iPhone/a-Shell/Atalho real pendente com Eduardo | `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md` |
| 2026-12-25 | **Progresso escalonado do Atalho + fechamento da 0.10.4 (preparada para release):** Eduardo aprovou progresso escalonado no Atalho igual ao terminal (`[01/10] Nome - Download/Capa/Letra/LRCRED - sincronizada/Tags/Pronta ✓` (provedor + sincronia numa tela só), nome cortado com `…`, etapa inteira, ≤ 32, paralelo um evento real por vez na ordem real intercalando faixas, coalescência só da intermediária velha, Pronta/Falha nunca descartadas, `%` só no anel) e lançar ultra-core 0.10.4 primeiro, depois qobuz 2.8.1 e tidal 0.6.1; qobuz PR #126 e tidal PR #171 já emitem o banner escalonado como donos (inclusive delegados), então o núcleo ganhou as primitivas compartilhadas em `ultra_core.atalho` (`tela_etapa_escalonada`/`FilaTelasEtapa`/`titulo_andamento`), o andamento compartilhado passou a preservar a etapa ao caber em 32 (corte no meio genérico mutilava o fim) e o orquestrador provou por teste não sobrescrever o andamento durante a delegação, não coalescer/reordenar telas, não zerar o anel cumulativo da 0.10.3, não vazar heartbeat/progresso no terminal e fechar fila/direto misto/retry com resumo final único `Artista — Título` contando uma vez; bump `0.10.3` -> `0.10.4` em `ultra_core/__init__.py` (pyproject dinâmico), título do README, primeira seção datada do CHANGELOG e §1 deste SKILL.md, estados atuais de README/SKILL/docs/wiki-fonte distinguindo PyPI 0.10.3 publicada x `master` 0.10.4 preparada, modelos `docs/ci-colavel/` byte a byte iguais aos 8 workflows; validação local completa: suíte 1231 testes, cobertura 84,91% (piso 74%), Ruff check + format (126 arquivos), mypy (72 arquivos) e Vulture verdes, build sdist/wheel 0.10.4 e clean install da wheel com `udl --version`; lançamento nesta fatia: PR único implementação+bump, merge só com CI/devin/codecov verdes, release `v0.10.4` com corpo totalmente vazio e notas integrais do artifact do changelog automático, núcleo primeiro; validação no iPhone/a-Shell/Atalho real pendente com Eduardo | `ultra_core/atalho.py`, `ultra_core/fila.py`, `ultra_core/orquestrador/consumo.py`, `ultra_core/orquestrador/retry.py`, `tests/test_atalho_escalonado.py`, `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md` |
| 2026-12-25 | **Lançamento da 0.10.4 + pós-release completo (sem nova versão):** PR #76 mergeado na `master` (7028963), release `v0.10.4` publicada com corpo integral do artifact do changelog automático (4542 bytes) e 0.10.4 confirmada no PyPI; estados atuais de README/CHANGELOG (seção Em desenvolvimento só de documentação)/SKILL/`docs/CROSS-PLATFORM.md`/`docs/ORQUESTRADOR.md`/fontes `docs/wiki/` atualizados de "preparada/PyPI serve a 0.10.3" para 0.10.4 publicada, distinguindo PyPI da `master` (mesmo código, só documentação pós-release depois da tag, sem bump); modelos `docs/ci-colavel/` conferidos byte a byte iguais aos 8 workflows ativos, pin do changelog segue `e83b2578`; wiki completa republicada (staging `wiki-publicacao-temp` recriado com as 10 páginas atualizadas da 0.9.4 vencida para a 0.10.4 publicada, workflow Publicar wiki verde e branch temporária apagada por ele após o sucesso, páginas live conferidas iguais ao staging; links de âncora da sidebar/páginas corrigidos de `[[Página#âncora|rótulo]]` (vermelho no GitHub wiki) para `[rótulo](/kaduvercosa/ultra-core/wiki/Página#âncora)`, 27 links de âncora + 64 wikilinks validados contra páginas/títulos e republicados); branches: só `master` (padrão) e `main` antiga (0 únicos/76 atrás, sem PR) mantida sem prova específica de referências/default para apagar; validação no iPhone/a-Shell/Atalho real segue pendente com Eduardo | `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md`, wiki (10 páginas) |
| 2026-12-25 | **Buffer ordenado do Atalho + fechamento da 0.10.5 (preparada para release):** Eduardo autorizou entregar ultra-core 0.10.5 primeiro (depois qobuz 2.8.2 e tidal 0.6.1) com exibição do Atalho ordenada por item na ordem total -- etapas completas antes do próximo item, numeração geral no misto, 1 s por tela, sem intercalar/descartar/coalescer, letra provedor+sincronia, Pronta/Falha na ordem do item, heartbeat só no Atalho, anel cumulativo sem reset; `FilaTelasEtapa` virou buffer ordenado (ordem lançamento/posição geral/disco.faixa/aparição + `ordem` explícita, `registrar_item(s)` antes do pool, barreira do incompleto, `limpar_link`/`liberar_itens` sem descarte, duplicata consecutiva enriquece e repetida volta), andamento/orquestrador sem intercalar por cima do buffer do dono; auditoria de warnings executando a suíte: baseline 1231 testes/1 `ResourceWarning` (pipe do subprocesso da trava não fechado no teste) corrigido na causa sem filtro; bump `0.10.4` -> `0.10.5` sincronizado (código/README/CHANGELOG/SKILL/docs/wiki-fonte distinguindo PyPI 0.10.4 publicada x `master` 0.10.5 preparada, modelos `docs/ci-colavel/` byte a byte iguais aos 8 workflows); validação local completa: suíte 1244 testes, 0 warnings, cobertura 85,02% (piso 74%), Ruff check + format (126 arquivos), mypy (72 arquivos) e Vulture verdes, build sdist/wheel 0.10.5 e clean install da wheel com `udl --version` = 0.10.5; lançamento nesta fatia: PR único implementação+bump, merge só com CI/devin/codecov verdes, release `v0.10.5` com corpo totalmente vazio e notas integrais do artifact do changelog automático, núcleo primeiro; validação no iPhone/a-Shell/Atalho real pendente com Eduardo | `ultra_core/atalho.py`, `ultra_core/fila.py`, `ultra_core/orquestrador/consumo.py`, `tests/test_atalho_escalonado.py`, `tests/test_utilidades.py`, `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md` |
| 2026-12-25 | **Lançamento da 0.10.5 + pós-release (sem nova versão):** PR #78 mergeado na `master` (32d9994, CI/devin/codecov verdes no head final 3d6b20e, 7 threads do devin-ai corrigidas/resolvidas), branch da fatia apagada após prova de 0 únicos, CI pós-merge verde; release `v0.10.5` criada com corpo totalmente vazio sobre a `master`, workflows Publish to PyPI e Changelog automático verdes, corpo preenchido com o artifact integral `changelog.md` (4281 bytes, sha256 `052f0d98...`), 0.10.5 confirmada no PyPI e clean install do PyPI com `udl --version` = 0.10.5; estados atuais de README/CHANGELOG (seção Em desenvolvimento só de documentação)/SKILL/`docs/CROSS-PLATFORM.md`/`docs/ORQUESTRADOR.md`/fontes `docs/wiki/` atualizados de "preparada/PyPI serve a 0.10.4" para 0.10.5 publicada, distinguindo PyPI da `master` (mesmo código, só documentação pós-release depois da tag, sem bump); modelos `docs/ci-colavel/` byte a byte iguais aos 8 workflows; wiki completa republicada após o PyPI (staging `wiki-publicacao-temp`, workflow Publicar wiki verde e branch temporária apagada por ele após o sucesso, páginas live conferidas); branches: só `master` (padrão) e `main` antiga (0 únicos/84 atrás, sem PR) mantida sem prova específica para apagar; validação no iPhone/a-Shell/Atalho real segue pendente com Eduardo; dependentes liberados: qobuz 2.8.2 e tidal 0.6.1 | `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md`, wiki |
| 2026-12-25 | **TTML opcional das letras + fechamento da 0.10.6 (preparada para release):** Eduardo aprovou TTML opcional `lyrics_ttml=false` padrão sidecar, principal LRC intercalada duplicada/Neutron intocável, campo `LYRICS-<LANG>` só da tradução padrão e retroativo/organize sem apagar; depois mandou lançar todos atualizados núcleo primeiro (ultra 0.10.6, qobuz 2.8.3, tidal 0.6.1 com TTML antes da tag; ultra 0.10.5/qobuz 2.8.2 já lançados); novo `ultra_core/letras/ttml.py` (modelo estruturado original/tradução/tempos/palavras, render `xml:lang` original + `ttm:translation type="subtitle"` no head com `automaticallyCreated` humana/automática, `xml:id`/`for`, `end` só conhecido/próxima, escape/roundtrip pelo parser da fonte, derivação inequívoca sem rede/Google e `aplicar_derivados_letra` só-acrescenta idempotente, relacionados `.lrc`/`.ttml` p/ organize); candidata carrega `estruturada` (Qobuz com fim conhecido, TTML/Bini/LrcRed/BetterLyrics/Unison com spans/agente/seção, Musixmatch/Google pareados, LyricsPlus/QRC spans, LRC puro original), motor grava sidecar opt-in antes do embed e resultado ganha `saved_ttml`/`translation_field`; campo padrão FLAC Vorbis/MP3 TXXX (principal único USLT, vários USLT leem sem colapsar pela descrição/idioma, remoção sem tocar principal, vazio nunca apaga)/M4A freeform, COMMENT 07 sufixo `campo LYRICS-PT, TTML` só do gravado; bump `0.10.5` -> `0.10.6` sincronizado distinguindo PyPI 0.10.5 publicada x `master` 0.10.6 preparada; lançamento nesta fatia: PR único implementação+bump, merge só CI/devin/codecov verdes, release `v0.10.6` corpo vazio + artifact integral, PyPI/clean e pós docs/wiki; validação Neutron/iPhone/a-Shell pendente com Eduardo | `ultra_core/letras/ttml.py`, `ultra_core/letras/engine.py`, `ultra_core/letras/provedores_extra.py`, `ultra_core/letras/comentario.py`, `ultra_core/letras/provedores.py`, `ultra_core/letras/idiomas.py`, `ultra_core/letras/__init__.py`, `ultra_core/configuracao.py`, `ultra_core/tags/escrita.py`, `tests/test_lyrics_ttml.py`, `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md` |
| 2026-12-25 | **Lançamento da 0.10.6 + pós-release (sem nova versão):** Eduardo aprovou formato/local independentes (`lyrics_format=lrc\|ttml\|ambos`, `lyrics_location=embutida\|arquivo\|ambos`, padrão `lrc`+`embutida`, `lyrics_word_sync` independente, `lyrics_ttml=true` legado migra para ambos/ambos, TTML embutido em `LYRICS_TTML`, arquivo sidecar, destino fora da matriz nunca apaga); PR #80 mergeado na `master` (f16c010, CI/devin/codecov verdes no head final 3c7650e, 24 threads do devin-ai corrigidas/resolvidas, suíte 1333 testes, cobertura 85,63%), branch da fatia apagada após prova de 0 únicos, CI pós-merge verde; release `v0.10.6` criada com corpo totalmente vazio sobre a `master`, workflows Publish to PyPI e Changelog automático verdes, corpo preenchido com o artifact integral `changelog.md` (7773 bytes, sha256 `cf925d81...`), 0.10.6 confirmada no PyPI e clean install do PyPI com `udl --version` = 0.10.6; estados atuais de README/CHANGELOG/SKILL/`docs/CROSS-PLATFORM.md`/`docs/ORQUESTRADOR.md`/fontes `docs/wiki/` atualizados para 0.10.6 publicada, distinguindo PyPI da `master` (mesmo código, só documentação pós-release depois da tag, sem bump); wiki completa republicada após o PyPI; branches: só `master` (padrão) e `main` antiga (0 únicos/95 atrás, sem PR) mantida sem prova específica para apagar; validação Neutron/iPhone/a-Shell segue pendente com Eduardo; dependentes liberados: qobuz 2.8.3 e tidal 0.6.1 com formato/local antes da tag | `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md`, wiki |
| 2026-12-25 | **Integração Deezer no orquestrador/fila (master, sem publicar):** exceção aprovada por Eduardo ao congelamento do núcleo só p/ o necessário ao Deezer; reconhecimento direto já estava na `master` pós-0.10.6 (host/`deezer.page.link`/`dzr.page.link`/`deezer:<id>`/`--em deezer`/aliases/config `executavel_deezer`/`flags_deezer`/home/doctor) e esta fatia liga fila/Atalho/nome no contrato do deezer PR #3 (`deezer_dl.fila.buscar_nome`, reserva `dzdl fila nome`, `--atalho-json` por faixa `baixadas`/`existentes`/`falhas`/`itens` estado/`anel`): `chave_do_link` Deezer (idioma opcional, `deezer://`, link curto tipo `link` incl. `link.deezer.com`), `_MODULOS_DONO`/`_COMANDOS_DONO`/`_ENV_CMD_DONO` com `ULTRA_DL_DEEZER_CMD`, destrava `udl dl --atalho/@fila` e `udl adicionar`, detalhe do JSON por faixa (faltaram do `estado: falha`, prontas por estado), migração do `fila.json` antigo do Deezer (config própria/iOS `Documents/.deezer-dl-ultra`, perfis, falho preservado, baixado não volta; corrige `fontes_migracao` que quebrava com `KeyError: 'deezer'`), busca `--type`->`--tipo`/`-l`->`--limit`, mensagens/home/docs de dois p/ três programas; merge só depois do deezer PR #3, sem bump/tag/release/PyPI (instalado segue 0.10.6 só Qobuz/Tidal) | `ultra_core/fila.py`, `ultra_core/orquestrador/`, `ultra_core/atalho.py`, `tests/test_deezer_integracao.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Fila compartilhada.md`, `pyproject.toml` |
| 2026-12-25 | **Deezer editável/clone reconhecido em toda porta (master, sem publicar):** Eduardo autorizou processar os clones ciente do risco e mandou reconhecer Deezer editável e instalado igual qobuz/tidal em fila/Atalho/nome/doctor/direto/retry/delegado; diagnóstico: `programas.resolver()` só tentava explícito/PATH/módulo instalado e o clone `~/deezer-dl-ultra` ao lado do `~/ultra-core` (sem PyPI/PATH/instalado) caía ausente com `pip install` impossível no `.falhou` e nome tipo+id; correção mínima no núcleo congelado (necessária ao Deezer): `orquestrador/clone.py` leve (só stdlib) descobre clone validado irmão do clone do ultra-core ou `~/deezer-dl-ultra` (nome `[project]` do pyproject + marcadores `deezer_dl/__init__`/`__main__`/`fila`, nunca cwd) como último recurso (explícito/PATH/módulo instalado-editável vencem, explícito quebrado não cai p/ clone), `Resolucao` com origem/clone e `PYTHONPATH` clone+ultra na sonda e no filho em direto/busca/compartilhado, consumo delegado, retry, doctor completo e nome da fila (`python -m deezer_dl.fila nome`); doctor JSON ganha `origem`/`clone`, painel/home/rotear mostram `clone em ~/deezer-dl-ultra`, avisos/motivo/quebrado do Deezer sem pip/PyPI e `update --check` sem consultar PyPI por ele; testes por modo/porta em `tests/test_deezer_clone.py` (validação/prioridade/cwd/textos + direto/Atalho/fila nome-listar-baixar/retry/busca/login/simulação/doctor/home/rotear/update/quebrado); sem bump/tag/release/PyPI, validação iPhone/a-Shell com clone real pendente com Eduardo | `ultra_core/orquestrador/clone.py`, `ultra_core/orquestrador/programas.py`, `ultra_core/orquestrador/cli.py`, `ultra_core/orquestrador/consumo.py`, `ultra_core/orquestrador/retry.py`, `ultra_core/fila.py`, `tests/test_deezer_clone.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/ORQUESTRADOR.md` |
| 2026-12-26 | **Pasta `skills/` do projeto (sem publicar):** skill curta `skills/ultra-core/` + `skills/ultra-compartilhado/` como fonte única das regras comuns (paridade/design/Atalho/fila/tags/COMMENT/letras/capa Apple/qualidade real/a-Shell/CI/Ruff/Codecov/devin/gates/release changelog integral/wiki pós-lançamento/segredos/DRM), que qobuz/tidal/deezer apontam em vez de copiar; README/CHANGELOG/SKILL apontando para ela, links relativos e âncoras validados por script local; sem mudança de comportamento/versão, sem tag/release/wiki, congelamento do núcleo respeitado (só documentação) | `skills/`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-26 | **Letras só sincronizadas como padrão (master, sem publicar):** Eduardo autorizou `only_synced_lyrics=true` padrão em qobuz/tidal/deezer/ultra-core (exceção nomeada ao congelamento do núcleo); chave comum na tabela + `OpcoesLetra.only_synced_lyrics=True`, motor lê `getattr(settings, "only_synced_lyrics", True)`; `completar` só acrescenta faltante com `true`, `false` explícito preservado e liberando só a plana nativa do programa (cascata do núcleo segue sincronizada); fechados TTML sem tempos na entrega/`LYRICS_TTML`/sidecar/retroativo (`gravar_sidecar_ttml`/`aplicar_derivados_letra` com `only_synced_lyrics=True` padrão), existente nunca apagada sem sincronizada; testes em `tests/test_letras_so_sincronizadas.py`; sem bump/tag/release/PyPI/wiki (PyPI segue 0.10.6), validação aparelho/conta real pendente com Eduardo | `ultra_core/configuracao.py`, `ultra_core/letras/provedores.py`, `ultra_core/letras/engine.py`, `ultra_core/letras/ttml.py`, `tests/test_letras_so_sincronizadas.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/` |
| 2026-12-26 | **Prazo total opcional da cascata de letras (master, sem publicar):** exceção necessária ao deezer (teto externo de 45 s descartava a reserva sincronizada junto com o resultado tardio; qobuz/tidal sem teto); `fetch_and_inject(total_budget=segundos, on_provider=callback)` opt-in -- um prazo só compartilhado por provedores e tradução automática (Google), `http_budget(..., limitar_timeout=True)` limita o timeout de cada requisição (sync/async, retries e fases do `httpx.Timeout`) ao restante sem o orçamento interno por fonte encurtar além do total, fonte nova não é consultada com prazo vencido, dedup entre threads espera só até o prazo, reserva sincronizada entregue como está ao vencer (Google nem chama), sem reserva `deadline_exceeded=True` + erro `letra: tempo esgotado (Xs)`, gravação local fora do corte; `on_provider` recebe o rótulo da fonte antes de cada consulta e exceção dele é ignorada; sem `total_budget` padrão intocado (sem teto, timeout da requisição como veio); testes em `tests/test_letras_deadline_total.py`; sem bump/tag/release/PyPI/wiki (PyPI segue 0.10.6), adoção no deezer e validação aparelho/conta real pendentes | `ultra_core/http_resiliente.py`, `ultra_core/letras/engine.py`, `tests/test_letras_deadline_total.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2026-12-26 | **Limpeza automática da lixeira do a-Shell/iOS (master, sem publicar):** necessária aos três programas (`.Trash` do iPad com 13 GB); novo `ultra_core/lixeira.py` (`limpar_lixeira_automatica`/`inspecionar_lixeira`/`ResultadoLimpezaLixeira`) só no iOS detectado, candidatos `~/Documents/.Trash`+`~/.Trash` validados (symlink recusado, pai resolvido), só primeiro nível, symlink interno só o link, retenção/teto com graça de 1h, throttle 24h por marcador `Documents/.ultra-dl/.trash-auto-clean` (espaço < 2 GiB/força destravam), env `ULTRA_TRASH_AUTO_CLEAN`, chaves comuns `trash_auto_clean`/`trash_retention_days`/`trash_max_size_mb`; `udl` varre antes de delegar download/fila/retry e no doctor (item Lixeira, `trash` no JSON, `--fix`/`--dry-run`/`--quiet`); testes em `tests/test_lixeira.py`; sem bump/tag/release/PyPI/wiki (PyPI segue 0.10.6 sem a API -- irmãos usam fallback local), validação no aparelho pendente | `ultra_core/lixeira.py`, `ultra_core/configuracao.py`, `ultra_core/orquestrador/cli.py`, `tests/test_lixeira.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/`, `docs/` |
| 2026-12-27 | **Teto total da tradução automática do Google (master, sem publicar):** brecha fechada -- o orçamento de 15 s do `_com_traducao_automatica` só limitava esperas/cooldown porque o `http_budget` abria sem `limitar_timeout=True`, então semáforo (2 simultâneas) + lotes sequenciais de 8 s podiam passar do teto, sobretudo sem `total_budget`; agora teto total de 15 s (ou `network_budget` menor) compartilhado entre fila do semáforo e todos os lotes, lote seguinte só com o timeout restante, resposta tardia descartada e, aninhado no `total_budget` (45 s do deezer), vale o menor entre 15 s e o restante; prazo vencido entrega a original sem tradução (cache não fura); `on_provider` anuncia `"Google Tradutor"` só na consulta real (sem cache, linhas enviáveis, prazo vivo), antes do semáforo, exceção do callback ignorada, API aditiva sem quebra; testes de segundo lote com timeout reduzido, semáforo consumindo o orçamento, teto sem `total_budget`/com total maior/menor, vencido com cache e anúncio em `tests/test_letras_deadline_total.py` + `tests/test_lyrics_traducao_automatica.py`; sem bump/tag/release/PyPI/wiki (PyPI segue 0.10.6), validação no aparelho/conta real pendente | `ultra_core/letras/engine.py`, `ultra_core/letras/traducao_automatica.py`, `tests/test_letras_deadline_total.py`, `tests/test_lyrics_traducao_automatica.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/ultra-compartilhado/references/design-e-superficies.md` |
| 2026-12-27 | **Linhas de demora concisas (master, sem publicar):** foto do Eduardo no a-Shell/iPad (deezer) com `[*] Aguardando: 2 esperas · mais antiga: consultando MusicBrainz · MusicBrainz · hate that i made you love me · aguardando vaga · há 17s` -- título já na largada e etapa/provedor/motivo repetidos; correção necessária no núcleo (fonte compartilhada do aviso, exceção ao congelamento): `ultra_core/demora.py` monta só `Rótulo: provedor · tempo` (`Capa: Apple · 5s`, `Aguardando: MusicBrainz · 17s`, `Letra: Musixmatch · 6s`, agregado `2 esperas: MusicBrainz · 17s`), item nunca volta, motivo curto só quando informa (`limite (429)`, redundante some), tentativa `2/4`, conhecida só regressiva `tenta em 20s`, validade `válido 3min`, permanente/fechamento (`Encerrada:`)/resumo/postfix (`sem dados · Xs`) no mesmo tamanho, rótulo antes de `:` em accent também na permanente, `formatar_espera` sem fatiar por caractere; truncamento por células contando prefixo e sem última coluna em 79/60/48/40/37 (motivo/tentativa caem, etapa/provedor/tempo ficam, CJK conta 2), flush/some ao terminar, evento JSON completo e Atalho intocados; testes da foto/larguras/permanente-resumo-accent/flush em `tests/test_demora.py`; sem bump/tag/release/PyPI/wiki (PyPI segue 0.10.6 com formato anterior), validação no aparelho pendente | `ultra_core/demora.py`, `tests/test_demora.py`, `tests/conftest.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/ultra-compartilhado/references/design-e-superficies.md` |
| 2026-12-27 | **Ajuda completa do udl (master, sem publicar, mesmo PR das linhas concisas):** home/`--help` auditada contra o parser -- faltavam modos compartilhados além de tags/lucky, perfil/hooks/home/version, subcomandos e aliases (list/ls, rodar/run, remove/rm, clear, mostrar, pwsh) e flags por contexto (@fila/@lista, --atalho/--atalho-json, --tentativas/--espera, busca -t/--type/--tipo/-l/--limit/--filter-label/-sd/-sq, doctor --completo/--json/--fix/--dry-run/--quiet/-q, config --perfil, update --check, portas leves --dir/-o/--saida/--abrir); agora painéis Comandos/Modos compartilhados/Subcomandos/Flags por contexto, cada item uma vez com descrição concisa <=44 células, uso curto, exemplo só onde ajuda, comando/flag em accent e explicação padrão, separação entre itens, larguras 110/80/48/40/37 sem última coluna; `render_home` com painéis extras opcionais (irmãos intactos), completion com aliases/flags, portas leves (`ultra_core.fila` alias rodar, report_viewer) com --help pt-BR completo; teste de inventário parser x ajuda em `tests/test_ajuda_completa.py`; sem bump/tag/release/PyPI/wiki (PyPI segue 0.10.6), validação no aparelho pendente | `ultra_core/orquestrador/home.py`, `ultra_core/orquestrador/cli.py`, `ultra_core/ui/paineis.py`, `ultra_core/fila.py`, `ultra_core/auxiliares/report_viewer.py`, `tests/test_ajuda_completa.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/ORQUESTRADOR.md`, `skills/ultra-compartilhado/references/design-e-superficies.md` |
| 2026-12-27 | **Letra no `--force` sem rebaixar (master, sem publicar, mesmo PR das linhas concisas/ajuda):** regra compartilhada necessária aos irmãos -- `decidir_substituicao_letra`/`letra_sincronizada_valida` exportados de `ultra_core.letras` e `fetch_and_inject(forcar=True)`: existente sem sincronia sobrescrita por sincronizada válida (timestamp+verso+duração cabível), sem sincronizada que sirva a existente fica (`kept_existing=True`, sem erro/aviso de sem letra), vazia/plana nunca apaga nem rebaixa sincronizada boa (rank/tipo piores fora, humana não vira automática/sem tradução, empate renova só no force, rank desconhecido conta como boa); sem `better_than` o teto é derivado da letra já gravada (embutida FLAC/MP3/M4A ou sidecar `.lrc`), destino só TTML completa o formato faltante sem teto; testes de contrato/matriz/integração em `tests/test_letra_force_contrato.py`; sem bump/tag/release/PyPI/wiki (PyPI segue 0.10.6), adoção dos irmãos passando `forcar` e validação no aparelho pendentes | `ultra_core/letras/engine.py`, `ultra_core/letras/__init__.py`, `tests/test_letra_force_contrato.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/ultra-compartilhado/references/design-e-superficies.md` |
| 2026-12-27 | **Letra certa, humana primeiro/Google por último (master, sem publicar, mesmo PR):** humana de provedor vence sem chamar Google e Google Tradutor só após a cascata sincronizada humana completa (teto total 15 s e `on_provider` só na consulta real já valiam, agora provados por teste de ordem); ISRC/UPC como prova -- `select_candidate` rejeita ISRC/UPC conhecido divergente (antes caía no fallback por nome e podia trazer outra gravação/edição), ISRC exato aceita mesmo com UPC de outra edição, UPC exato + título aceita; `LyricsCandidate` ganhou identidade declarada (isrc/upc/duration/track/artist/album) preenchida onde a resposta declara (BiniLyrics, LrcRed, LRCLIB, Musixmatch `matcher.track`, LyricsPlus/Unison/SimpMusic/KuGou se vier) e barreira local `_identidade_compativel` na cascata (ISRC/UPC, duração ±4 s, título-base/versão, artista, álbum prefixo de edição); parâmetro só onde a API aceita (Musixmatch `track_isrc`, LrcRed por ISRC, LyricsPlus `isrc`, Bini seleção), sem inventar campo nos demais; testes em `tests/test_letras_identidade_humana.py`; sem bump/tag/release/PyPI/wiki (PyPI segue 0.10.6), validação aparelho/conta real pendente | `ultra_core/letras/engine.py`, `ultra_core/letras/binilyrics.py`, `ultra_core/letras/provedores_extra.py`, `tests/test_letras_identidade_humana.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/ultra-compartilhado/references/design-e-superficies.md` |
| 2026-12-27 | **Capa uma vez por grupo e `--force` por destino (master, sem publicar):** fecha o furo de contrato do pipeline e as 2 threads devin abertas do PR #91 -- `ItemPlano.grupo_capa` aditivo + agrupador deduplicando a pré-busca (álbum 1 busca reaproveitada, playlist agrupa por álbum intercalada/parcial, avulsa própria, pulado não dispara, aviso único, falha/cancelamento de item não cancela busca com uso futuro e sem órfã no encerramento); teto/entrega da letra por destino gravado (vazio preenche sem teto do outro, ambos preserva a melhor de cada destino, `better_than` explícito não afrouxa destino bom) e fonte do TTML no próprio XML (arquivo e embutido), provando `.ttml` externo monolíngue renovando no force só-arquivo e sem marca seguindo conservador; testes contando buscas em `tests/test_pipeline.py` e por-destino/TTML em `tests/test_letra_force_contrato.py`; sem bump/tag/release/PyPI/wiki (PyPI segue 0.10.6), adoção de `grupo_capa` pelos irmãos e validação no aparelho pendentes | `ultra_core/pipeline.py`, `ultra_core/letras/engine.py`, `tests/test_pipeline.py`, `tests/test_letra_force_contrato.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/ultra-core/SKILL.md` |

- Capa primeiro (2026-12-27, sem publicar): capa do álbum (uma vez; playlist agrupa por álbum, avulsa só a dela) resolve e a informação dela sai antes do primeiro byte de áudio, com prazo nomeado de 30 s -- vencido, aviso único conciso e o áudio começa sem esperar (busca segue, entrega nas tags); letra em paralelo sem serializar, existente completo não paga a espera, sem ramo Capa na árvore (origem no COMMENT), painel/resumo idênticos ao qobuz.

- Capa Apple vídeos/Deluxe (2026-12-28, sem publicar): título canoniza sufixo de edição ("(Deluxe Edition)"/"- Deluxe Edition"/"[Deluxe]" = "(Deluxe)"); `album_video_count` separa vídeos do total (Apple contando ou não clipes no `trackCount` confere; lookup ignora `music-video` na lista de áudio); divergência só de edição/tipo/contagem vira reserva no fim da busca, aceita só com imagem provada a mesma arte da referência (sem prova recusa; homônimo de outro artista nunca entra); diário de erros regra 2; testes em `tests/test_apple_deluxe_videos.py`; PyPI segue 0.10.6, validação no aparelho pendente.

- Painel um espaço antes/depois (2026-12-28, sem publicar): `emit_box` sai com um `\n` antes (`lead`) e um só depois, sem linha em branco extra no fim da caixa -- o respiro do bloco seguinte soma exatamente uma linha entre o retângulo e o próximo bloco (antes o `\n` final da caixa somava com o respiro e viravam duas); snapshot `ÁLBUM` de `tests/test_ui_terminal.py` atualizado e regressão `test_caixa_um_espaco_antes_e_depois` provando os dois lados, com e sem `lead`; PyPI segue 0.10.6.

- Capa Apple 30 s + diário que aprende (2026-12-29, sem publicar): teto único `PRAZO_BUSCA_CAPA_APPLE_S=30` (`ultra_core.pipeline`, reexportado em `ultra_core.apple.capa`/`ultra_core.apple`), aplicado na busca em si com motivo nomeado ao vencer; programas adotam a constante nos prazos locais (tidal/deezer tinham 15 s) e mostram o teto na linha viva com fallback avisado. Novo `ultra_core.diario_erros` (`DiarioErros`/`DecisaoDiario`/`chave_segura`/`sanitizar_motivo`/`diario_compartilhado`): registro operação/fonte/chave-hash, motivo sanitizado sem URL/token/cookie/ARL/JWT, prazo/duração/fallback, backoff 60 s→6 h, validade 7 dias, teto 2000, atômico, corrompido `.corrompido`, env `ULTRA_DIARIO_ERROS` (ou `VocabularioApple.env_diario`/`OpcoesLetra.diario_erros*`) off/caminho, arquivo irmão `diario_erros.json` sem tocar `apple_cover_erros.json`; decisão tentar/reduzir_prazo/pular (pular só repetida 2+, chave global da fonte 3+), sucesso limpa, ausência não penaliza. Integrado no motor de letras (chave faixa + fonte global, fallback vencedor, `--force`/`--provedor` não pulam) e na capa Apple (pedido + fonte, `fallback_capa`, trace não pula); downloads adotam via `decisao`/`registrar_*`/`ordenar_fontes`. Testes em `tests/test_diario_erros.py`; PyPI segue 0.10.6, validação no aparelho pendente.
| 2026-12-29 | **Fechamento da 0.10.7 (preparada para release):** bump `0.10.6` -> `0.10.7` em `ultra_core/__init__.py` (o `pyproject.toml` lê a versão dinamicamente), título do README, primeira seção datada do CHANGELOG e §1 deste SKILL.md; seção Em desenvolvimento fechada com o acumulado desde 0.10.6; README/SKILL/docs de plataforma, orquestrador e wiki distinguem a versão preparada do PyPI 0.10.6; PR #100 já está mergeado e os checks do master passaram (10 sucesso, 3 ignorados); sem tag, release ou publicação nesta preparação; validação no aparelho permanece pendente | `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md` |
| 2026-12-29 | **Preparação da 0.10.8:** PR #102 foi mergeado e a CI pós-merge concluiu (10 checks verdes, 3 ignorados); bump `0.10.7` -> `0.10.8`, changelog registra a guarda de existência para tags embutidas e a leitura preservada de sidecars; README/SKILL/docs/wiki distinguem a 0.10.8 preparada da 0.10.7 publicada; sem tag, release ou publicação até a verificação dos gates deste PR | `ultra_core/__init__.py`, `CHANGELOG.md`, `README.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md` || 2026-12-29 | **Auditoria semanal compartilhada (sem publicar):** Eduardo aprovou o protótipo e confirmou prosseguir; novo reutilizável `auditoria-reutilizavel.yml` + `tools/auditoria_semanal.py` (só biblioteca padrão, Python 3.10+) e chamador `auditoria-semanal.yml` aqui (chamada local) e nos três programas (pin por SHA do ultra-core, ferramentas no mesmo commit via `job.workflow_sha`): segunda 09:00 America/Recife + manual, fora de PR/push, auditoria determinística (docs x versão, marcadores arquivo:linha, workflows sem `permissions:`/branch móvel, pin sem faixa) com motivo/melhoria/evidência, única alteração automática é Ruff seguro, havendo diff um PR `auditoria/semanal` via `gh` puro com validação redisparada na branch, sem diff nenhum PR, nunca merge automático; modelos coláveis dos dois workflows byte a byte, 8 testes novos, estado pós-release sincronizado (0.10.8 publicada); sem tag/release/PyPI | `.github/workflows/auditoria-reutilizavel.yml`, `.github/workflows/auditoria-semanal.yml`, `tools/auditoria_semanal.py`, `tests/test_auditoria_semanal.py`, `docs/ci-colavel/`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/` |
| 2026-12-30 | **Preparação da 0.10.9 (sem publicar):** bump `0.10.8` -> `0.10.9` fechando o acumulado pós-tag (#104-#109: auditoria semanal compartilhada + exceções async documentadas/validadas, cache persistente do MusicBrainz e `Path.is_dir` do scan fora do laço, prazo da busca de nome da fila limitado ao orçamento); CHANGELOG fecha a seção Em desenvolvimento como `0.10.9 - 2026-12-30` e README/SKILL/docs/wiki-fonte/skills distinguem a 0.10.9 preparada na `master` do PyPI 0.10.8, corrigindo também estados velhos (pipeline/lixeira/diário/capa/`--force` já na 0.10.7 publicada); auditoria semanal determinística no HEAD: 0 achados; validação local: suíte 1698 testes + 1 skip (cryptography ausente), cobertura 86,99% (piso 74%), Ruff check + format (154 arquivos), mypy (78 arquivos) e Vulture verdes, build sdist/wheel 0.10.9 (`py3-none-any`) e clean install da wheel com `udl --version` = 0.10.9, dependências obrigatórias sem mudança e com wheel pura (wcwidth novo tem extensão C opcional com fallback Python e wheel `py3-none-any`); sem tag, release, PyPI ou wiki publicada -- lançamento só com decisão do Eduardo, núcleo primeiro | `ultra_core/__init__.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/CROSS-PLATFORM.md`, `docs/ORQUESTRADOR.md`, `docs/wiki/Cross-platform.md`, `docs/wiki/Fila compartilhada.md`, `skills/` |
| 2026-12-30 | **Letras LRC/Neutron no núcleo (0.10.9 preparada, sem publicar):** padrão `lyrics_format=lrc`/`lyrics_location=embutida`/`lyrics_word_sync=false` fechado: `save_lrc` legado sai do completar e o valor lido deriva de `lyrics_location` (embutida=false, sem vazar arquivo em tidal/deezer; explícito antigo sem local migra, ttml/ambos preservado); monolíngue+campo sincronizado sobe para intercalada de timestamps iguais sem rebaixar/apagar campo e candidata monolíngue não rebaixa principal+campo; sem candidata que sirva, motor converte/completa local de TTML embutido/arquivo, campo e sidecar `.lrc` (fonte sempre, completado/subido só conforme destino), `--force` pareia timestamps diferentes pela ordem; só sincronizada por padrão, vazio nunca apaga; docs/CHANGELOG/skills/wiki-fonte sincronizados distinguindo 0.10.9 preparada do PyPI 0.10.8, sem tag/release/PyPI/wiki publicada | `ultra_core/configuracao.py`, `ultra_core/letras/ttml.py`, `ultra_core/letras/engine.py`, `tests/test_letras_lrc_neutron.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/`, `skills/` |
| 2026-12-31 | **Clone irmão igual para qobuz/tidal/deezer (sem publicar):** Eduardo apontou que no ultra-core editável a fila compartilhada não rodava porque a descoberta de clone irmão validado só existia para o deezer; generalizado `orquestrador/clone.py` por programa (pacote/módulo/módulo leve de fila, irmão do ultra-core vence casa, nunca cwd, pyproject `[project]` + marcadores), resolvedor e nome da fila usando clone como último recurso igual nos três com `PYTHONPATH` clone+ultra, explícito/PATH/módulo vencendo e explícito quebrado sem cair para clone; doctor/home/rotear já mostravam origem `clone` e passam a valer para qobuz/tidal; testes parametrizados em `tests/test_clone_irmao.py` + regressão deezer; sem tag/release/PyPI/wiki, validação no a-Shell após Pull pendente | `ultra_core/orquestrador/clone.py`, `ultra_core/orquestrador/programas.py`, `ultra_core/fila.py`, `tests/test_clone_irmao.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `docs/ORQUESTRADOR.md` |
| 2026-12-31 | **Auditoria semanal: novidades deduplicadas (sem publicar):** reutilizável + `tools/auditoria_semanal.py --novidades` relatam PyPI/OSV (faixa x versão nova, vulnerabilidade da versão nova, requires-python, wheel pura p/ a-Shell), Python (série nova/EOL 3.10–3.15, API depreciada no código), Actions (major nova, branch móvel, write-all, pin próprio atrasado) e a-Shell (release/commit recente Python/subprocesso/Atalho/pip) numa issue única por programa, criada/editada só quando o fingerprint muda, sem auto-update, item com mudança/impacto/risco/teste/recomendação; streaming sem fonte oficial automatizável = limitação registrada; manual `somente-relatorio` é dry-run; Ruff seguro/PR preservados, nunca merge automático; sem tag/release/PyPI/wiki | `.github/workflows/auditoria-*.yml`, `tools/auditoria_semanal.py`, `tests/test_auditoria_semanal.py`, `docs/ci-colavel/`, `README.md`, `CHANGELOG.md`, `skills/` |
| 2027-01-01 | **Linha viva única etapa × demora (sem publicar):** etapa (`step_inline`, stdout) e demora (stderr) se terminavam mutuamente no a-Shell/iPad -- demora abria linha abaixo da etapa, etapa apagava avançando e repetia, branco a mais/salto a cada alternância (deezer MusicBrainz 5 s/7 s); slot físico único no núcleo (`assumir_linha_viva`/`limpar_slot_vivo`/`registrar_saida_permanente`/`estado_linha_viva`/`reiniciar_linha_viva` em `ultra_core.demora`, estado da tela desconhecido/conteúdo/branco/parcial/viva/slot limpo/permanente da demora), atualização no mesmo lugar, um branco antes, limpar sem avançar, permanente/separador/lead de caixa ocupando o slot sem duplicar respiro, fim da espera sem apagar etapa que assumiu, permanente da demora com respiro exato e redesenho um branco abaixo; largura viva do TTY vencendo `COLUMNS`/teto do boot maiores que a janela atual na demora e na etapa (linha quebrada duplicava a cada redesenho), etapa truncada à largura viva menos uma coluna; testes de tela simulada MusicBrainz 5 s/7 s, separador/caixa, permanente/redesenho, branco já impresso, etapa assumindo e largura viva; sem tag/release/PyPI/wiki, validação no aparelho pendente | `ultra_core/demora.py`, `ultra_core/ui/terminal.py`, `tests/test_demora.py`, `tests/test_ui_terminal.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/ultra-compartilhado/references/design-e-superficies.md` |
| 2027-01-01 | **Tags compartilhado: ajuda/perfil/Atalho (sem publicar):** Eduardo mandou corrigir as divergências do `tags` no `udl` -- `udl tags --help` sem destino abre a home (antes erro 2; com destino a ajuda do dono vai fiel), `--perfil` global (`--perfil NOME`/`--perfil=NOME`, partida sincronizada) repassado ao dono em todo modo compartilhado e não só no `login` (explícito digitado/`flags_<programa>` vence sem duplicar; Deezer antes do modo, outros antes do `--` preservado), modo que não baixa com `--atalho`/`--atalho-json` é recusa limpa pedindo o terminal (sem pergunta pendurada, canal sem banner nem progress falso; compartilhado que baixa continua no Atalho) e no repasse direto o canal do pai só abre em subcomando que baixa (`_partida.repasse_baixa` público, mesmo critério da partida), `--em` sem valor/vazio/inválido, `programa_padrao` inválido à mão e link no lugar da pasta do `tags` viram erro nomeado sem delegar; sem tag/release/PyPI/wiki, validação no aparelho pendente | `ultra_core/orquestrador/cli.py`, `ultra_core/orquestrador/home.py`, `ultra_core/_partida.py`, `tests/test_orquestrador.py`, `README.md`, `docs/ORQUESTRADOR.md`, `CHANGELOG.md`, `SKILL.md` |
| 2027-01-01 | **Letras somente sincronizadas, sem exceção (master, sem publicar):** Eduardo mandou só aceitar sincronizada em qualquer hipótese (download/fila/retry/Atalho/delegado via núcleo, `lyrics`/`tags`/`--force`/existente/sidecar/`UNSYNCEDLYRICS`; LRCLIB plain, TTML sem tempos, nativa sem sincronia e Google sobre plana recusados), `only_synced_lyrics=false` antigo normalizado p/ `true` sem reabrir, sem sincronizada nada novo grava, existente plana não completa e só sobe com upgrade seguro (principal sincronizada aposenta `UNSYNCEDLYRICS`); matching LrcRed com identidade forte título/artista/álbum/ISRC vencendo duração divergente (PRISCILLA HIGH 2:12 x 2:28), sem ela tolerância recusa homônimo; word-by-word desativado por padrão em todos (`lyrics_word_sync=false` na ausência, config exemplo/completar e docs; explícito `true` preservado), desligado converte LRC estendido/TTML palavra->linha preservando timestamp da linha e tradução no mesmo timestamp; sem tag/release/PyPI/wiki, validação no aparelho/a-Shell pendente | `ultra_core/configuracao.py`, `ultra_core/letras/`, `ultra_core/tags/`, `tests/test_letras_somente_sincronizadas_absoluto.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/` |
| 2027-01-01 | **Campo separado de tradução opt-in (sobre a master pós-#121, sem publicar):** Eduardo mandou `lyrics_separate_translation=false` padrão -- principal LYRICS bilíngue intercalada intacta p/ Neutron, campo `LYRICS-PT`/`EN` só com `true` e LRC embutida na matriz `lyrics_format` x `lyrics_location`; `--force` com `false` remove campo antigo só se exatamente igual à tradução já na principal, preservando alternativa diferente/multivalor/outro idioma (download/lyrics/tags/existente/sidecar/TTML, FLAC/MP3/M4A, COMMENT coerente); config/completar/ajuda/docs/skills sincronizados, sem tag/release/PyPI/wiki, validação no aparelho pendente | `ultra_core/configuracao.py`, `ultra_core/letras/`, `ultra_core/tags/`, `tests/test_lyrics_separate_translation.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/` |
| 2027-01-01 | **Marcador de explícito único 🅴 (master, sem publicar):** defeitos auditados -- template `{explicit}` duplicava com título já marcado (`01. X 🅴 🅴`), `explicit="false"`/`"0"` em texto virava 🅴 e `ITUNESADVISORY="0"` gravava `rtng=1` no M4A; novo `ultra_core/explicito.py` (parsing robusto true/1/yes/sim/on x false/0/no/não/off/vazio/None, iTunes 1 explícito/2 clean, dedup final `🅴`/`[E]` repetidos com exatamente um se explícito e nenhum se limpo, helper p/ quem monta TITLE), template de faixa/playlist sem duplicar (com/sem placeholder, sem `explicit` o marcador do título manda, base derivada sem marcador), Tracklist `[E]` único com o mesmo parsing, advisory canônico igual em FLAC/MP3/M4A no trio `EXPLICIT`/`ITUNESADVISORY`/`RATING` (leitura e gravação/sessão; valor fora do vocabulário conhecido preservado, ex. `RATING` de nota) e `TITLE`/`TITLESORT` só dedup na gravação; remover advisory (`no_explicit_tag`) apaga só o trio, sem tirar 🅴 do TITLE nem outra tag; pasta só ganhou parsing robusto do `{explicit}`, terminal/COMMENT/Atalho fora; testes em `tests/test_explicito_marcador.py`; sem bump/tag/release/PyPI/wiki (master não lançado), validação no aparelho pendente | `ultra_core/explicito.py`, `ultra_core/biblioteca/nomes.py`, `ultra_core/tags/escrita.py`, `ultra_core/auxiliares/tracklist.py`, `tests/test_explicito_marcador.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/ultra-core/SKILL.md` |
| 2027-01-01 | **Prioridade PT da tradução de letras (sem publicar):** alvo padrão `pt-BR` ausente preservando explícito; hierarquia classe de idioma antes do rank (PT humana > PT automática opt-in > EN/outra humana > monolíngue) na cascata/retroativo/`--force`; bilíngue fora do alvo reserva sem encerrar (TTML EN rotulado PT reconciliado), Qobuz só alvo, existente es+en upgrade p/ PT em qualquer rank, PT gravada sem rebaixar, idioma da existente lido de LYRICS_LANG/COMMENT/campo/sidecar/TTML (desconhecido conservador), `translation_pending` no resultado + `pendencia_traducao_letra()` p/ tags sinalizar sem rede, `current_language`/`classe_traducao` aditivos; review: sidecar PT humana local vence principal EN sem rede/`--force` nos destinos, `en+unknown` classe não comprovada protegida de automática opt-in/humana fora, automática TTML sem opt-in não promove sobre humana (gravada protegida), LRCLIB sem tradução não é pulado (original PT vence reserva), adaptadores TTML devolvem humana fora do alvo como reserva sem PT (exceto Qobuz/alvo vazio); testes em `tests/test_letras_pt_prioridade.py`; sem tag/release/PyPI/wiki, validação no aparelho pendente; retomada do mesmo álbum: pasta `[INCOMPLETE]` reconhecida como o mesmo álbum incompleto (`estado_marcador_pasta`/`pasta_existente_estado`/`renomear_pasta_sem_marcador` em `biblioteca/nomes.py`, scan na mesma regra), pipeline completa sem rebaixar áudio (capa uma busca, letra/tags/organizar), renomeia sem marcador uma vez só sem mesclar destino com conteúdo, retry só falha/parcial, force sobrescreve no mesmo lugar sem duplicar (`tests/test_retomada_incompleto.py`) | `ultra_core/letras/engine.py`, `ultra_core/biblioteca/nomes.py`, `ultra_core/biblioteca/scan.py`, `tests/test_retomada_incompleto.py`, `ultra_core/letras/comentario.py`, `ultra_core/letras/provedores.py`, `ultra_core/configuracao.py`, `tests/test_letras_pt_prioridade.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/` |
| 2027-01-01 | **🅴 sempre no final (master, sem publicar):** Eduardo mandou o símbolo explícito sempre como último token, independente do que estiver ativado; auditoria achou `{explicit}` no meio do template, sufixo de versão/ISRC/qualidade/ano depois do título e marcador existente antes da versão deixando o 🅴 fora do fim (e faixa limpa mantendo marcador no meio); `explicito.py` remove/move marcador de qualquer posição, template de faixa/playlist renderiza `{explicit}` vazio e recoloca um 🅴 só no fim do nome (antes da extensão, truncamento preserva), `TITLE`/`TITLESORT` seguem o advisory entregue (explícito põe no fim mesmo sem marcador no título, limpo/nenhum tira de qualquer posição; sem advisory o marcador do título move para o fim; `no_explicit_tag` continua apagando só o trio), Tracklist `🅴` idem no conteúdo e no nome do arquivo (saída nunca `[E]`, só entrada legada), pasta de álbum/playlist com 🅴 no fim do último componente, `ALBUM`/`ALBUMSORT` movendo marcador do texto, marcador colado entre palavras sem colar o título (devin #129) e `nome_com_marcador_explicito` p/ organize retroativo sobre o nome montado; busca/terminal/inspect dos programas pelos mesmos helpers; sem bump/tag/release/PyPI/wiki, validação no aparelho pendente | `ultra_core/explicito.py`, `ultra_core/biblioteca/nomes.py`, `ultra_core/tags/escrita.py`, `ultra_core/auxiliares/tracklist.py`, `tests/test_explicito_marcador.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/ultra-core/SKILL.md` |
| 2027-01-01 | **Contrato de letras com clone antigo + respiro exato do painel (sem publicar):** erro real do Eduardo no qobuz -- núcleo chamando `_provedor_pode_melhorar(provider, teto, tipo, forcar, classe)` (6 com o `self`) contra override do clone editável com 4-5 argumentos, TypeError na busca; auditoria achou o mesmo furo em `_candidata_melhor`/`_candidata_final_melhor` (classe PT do #128, qobuz atual ainda legado) e no `_deliver` do tidal (sem `lyrics_separate_translation`/`forcar`, deezer sem override); `LyricsEngine.__init_subclass__` adapta override legado na definição da subclasse (assinatura nova exposta, classe PT antes do legado: fonte vale p/ subir p/ o alvo, PT humana sobre es+en sobe em qualquer rank, es+en nunca rebaixa PT gravada, plana nunca vence pela classe, mesma classe quem decide é o legado; legado só recebe o que declara, pelo lugar no contrato com nome renomeado incluso, `*args`/`**kwargs`/só-palavra-chave tratados), override novo que declara `classe_atual` recebe a classe e decide sozinho e as chamadas internas vão por palavra-chave; testes de regressão legado qobuz/legado pré-`forcar`/novo/novo só-palavra-chave/cascata completa em `tests/test_letras_contrato_legado.py`, qobuz/tidal conferidos contra este núcleo (falhas pré-existentes da master sem esta fatia nomeadas no PR). Painel/caixa (`emit_box`/`header`/`Painel.emit`) e resumo com exatamente um branco antes e um depois (antes a capa logo após o painel do álbum saía agarrada na borda de baixo; separator/blank/lead/`emit("")` seguinte não soma o segundo branco, dentro do bloco da faixa sem branco interno), prompt da busca e aviso após painel da fila do `udl` idem; sem bump/tag/release/PyPI/wiki, validação no aparelho pendente | `ultra_core/letras/engine.py`, `ultra_core/ui/terminal.py`, `ultra_core/orquestrador/cli.py`, `tests/test_letras_contrato_legado.py`, `tests/test_ui_terminal.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/` |
| 2027-01-01 | **Retomada incompleta: contratos compartilhados (sem publicar):** auditoria pelo caso qobuz -- `pasta_existente_estado` reconhece variante caixa/espaço do marcador e prefere incompleta/em curso à limpa coexistente; fila/Atalho/retry preservam `incompleto`/`parcial` explícito mesmo com prontas == total e entendem estados do pipeline por faixa (`pronta`/`ja_existia`/`parcial`/`falha`), parcial em lista própria `parciais` sem inflar total/virar falha, resumo mostra `incompleta:`; resumo de download com os mesmos status, parcial nunca resumida como ok; `EmissorOrdenado` com identidade repetida sem travar ordem/painel; `capa_candidata_substitui` p/ nunca rebaixar embed ao completar; `CompletudeAlbum`/`finalizar_pasta_album`/`marcar_pasta_incompleta`: marcador só sai com letras/tags/capa/booklet provados, senão mantém/restaura `[INCOMPLETE]` e parcial honesto; sem tag/release/PyPI/wiki, validação no aparelho pendente | `ultra_core/biblioteca/nomes.py`, `ultra_core/fila.py`, `ultra_core/orquestrador/{consumo,retry}.py`, `ultra_core/ui/{apresentacao,emissor}.py`, `ultra_core/tags/capa.py`, `tests/`, `CHANGELOG.md`, `SKILL.md` |
| 2027-01-01 | **`_deliver` legado + erro incompleto (sem publicar):** tidal `_deliver` unexpected `lyrics_separate_translation` via mixin/dinâmico não derruba mais (adaptação no MRO, mapeamento por nome, filtro na chamada); layout separadas/`--force` não aceitos = `layout_pendente`+incompleto/parcial, erro de letras = success False+incompleto/parcial, pipeline gancho com erro devolvido = parcial/retry; hierarquia PT humana > PT auto opt-in > EN e existente es+en -> PT conferidas com entrega legada; sem tag/release/PyPI/wiki, aparelho pendente | `ultra_core/letras/engine.py`, `ultra_core/pipeline.py`, `tests/test_letras_contrato_legado.py`, `tests/test_pipeline.py`, `CHANGELOG.md`, `SKILL.md` |
| 2027-01-01 | **Terminal sem branco interno/entre blocos (sem publicar):** foto deezer branco Baixando/Concluído no paralelo; respiro só painel (um antes/depois), separator/blank/emit vazio na vista da faixa suprimidos, branco interno multilinha colapsa, blocos colados na ordem; resumo Atalho agrega motivo repetido uma vez; sem tag/release/PyPI/wiki, aparelho pendente | `ultra_core/ui/terminal.py`, `ultra_core/orquestrador/consumo.py`, `tests/test_ui_terminal.py`, `tests/test_demora.py`, `tests/test_atalho_32.py`, `CHANGELOG.md`, `SKILL.md` |
| 2027-01-01 | **Renderer único no núcleo (sem publicar):** `ultra_core.ui.Renderer`/`Bloco`/`TipoBloco`/`juntar_blocos` (`ui/renderer.py`) é a API que qobuz/tidal/deezer consomem p/ blocos/painel/faixa/linha viva/espaçamento -- painel um branco antes/depois, faixa sem branco interno/entre blocos, seção um respiro mesmo em chamadas separadas, linha viva slot único; duplicações removidas (`juntar_blocos` da Apresentação, respiro emit_box/summary, separator/blank, _juntar dos painéis, estado vestigial), portas antigas compatíveis p/ clone desencontrado, contrato snapshot estreito/largo/paralelo em `tests/test_ui_renderer.py`; sem tag/release/PyPI/wiki, aparelho pendente | `ultra_core/ui/{renderer,terminal,apresentacao,paineis,__init__}.py`, `tests/test_ui_renderer.py`, `README.md`, `CHANGELOG.md`, `SKILL.md` |
| 2027-01-02 | **Renderer: respiro seção->faixa, coerência e viva de espera (sem publicar):** fotos qobuz -- branco faltando entre `Concluído: Digital Booklet` e o primeiro `Baixando`, `Baixando` depois do `Concluído` da mesma faixa no paralelo, terminal parecendo travado se travar; regra nova do Eduardo: download paralelo à medida que acontece, nada segurando/ordenando entre faixas (sem gate de ordenação de download no núcleo; `EmissorOrdenado` só do `tags`). Núcleo: respiro de seção pendente no caminho único de escrita (seção->primeiro Baixando um branco exato, entre faixas nenhum, painel um antes/depois, portas antigas idem), coerência da mesma faixa (largada sintetizada, tardio suprimido), flush imediato, vigia de faixa aberta (5 s sem permanente -> linha viva única nomeando espera/motivo, cede à demora via `dono_linha_viva()`, `titulo=` opcional compatível), vigias sobrevivem a exceção/timeout sem congelar; sem tag/release/PyPI/wiki, aparelho pendente | `ultra_core/ui/{terminal,renderer,emissor}.py`, `ultra_core/demora.py`, `tests/test_ui_renderer.py`, `tests/test_emissor_ordenado.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/ultra-compartilhado/references/design-e-superficies.md` |
| 2027-01-02 | **Pasta padrão formato+qualidade centralizada (sem publicar):** pastas igual qobuz `[FLAC 24/48]` uniforme/mista nos três, cálculo só no núcleo (`qualidade_de_registro`/`taxa_para_hz`/`valores_template_faixa`/`valores_template_agregado`, `formato_comum`, `linhas_arvore`); `nome_pasta_album` deriva taxa/bitrate (antes `[FLAC 24]`/`[AAC]`) e agregado real por faixa vence tag velha/teto, misto sem prometer maior; organize/retroativo sonda arquivos (`agregar_qualidades_de_arquivos`/`nome_pasta_album_de_arquivos`) sem dividir álbum; irmãos consomem, clone antigo compatível; sem tag/release/PyPI/wiki | `ultra_core/qualidade.py`, `ultra_core/biblioteca/{nomes,__init__}.py`, `tests/test_qualidade_real.py`, `README.md`, `CHANGELOG.md`, `SKILL.md`, `skills/ultra-compartilhado/references/design-e-superficies.md` |
