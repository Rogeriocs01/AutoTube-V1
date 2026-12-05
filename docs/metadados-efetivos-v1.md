# Metadados efetivos YouTube v1 — AT-INT-04B

## Porta pública e limites

Contrato aditivo `metadados_efetivos` na resposta existente de
`InterfaceAutoTube.previsualizar_publicacao(...)`, para conteúdos da ingestão
local/NAS. Não há endpoint operacional, motor, schema SQL ou permissão nova.

Três estágios, sem confundir suas fontes:
1. **Preparado**: metadados da revisão atual do rascunho no Creator OS.
2. **Integrado**: `metadata` do payload validado pelo ledger corrente AutoTube,
   obtido por `_corrente`, não pela projeção incompleta da tabela legada.
3. **Efetivo**: compilação determinística desse payload para as operações YouTube.

Somente uma ação explícita de prévia compila/verifica arquivos. GET/status não
hashia mídia nem faz staging. O processo Creator não importa o motor nem abre
seu SQLite: consome exclusivamente a interface oficial no worker isolado.

## Envelope v1

- `schema_version`: inteiro `1`; `policy_version`: `youtube-metadata-v1`.
- `binding`: `content_id`, `intent_id`, `intent_revision`, `video_id`,
  `video_revision`, `project_id`, `media`, `fingerprint`, `snapshot_fingerprint`.
- `destination`: `platform=YOUTUBE`, projeto e `channel_id` solicitado;
  `channel_verified=false`. Projeto local não comprova canal autenticado.
- `integrated_metadata`: cópia exata dos nove campos históricos e do campo
  opcional `made_for_kids` do ledger corrente (extensão AT-INT-04C).
- `youtube.videos_insert`: `{part: "snippet,status", body: {snippet, status}}`,
  ou `null` se não existir payload de inserção localmente válido.
- `youtube.playlist`: operação `playlistItems.insert`, referência original,
  `remote_id=null` e estado `NOT_REQUESTED` ou `REMOTE_VALIDATION_REQUIRED`.
- `youtube.thumbnail`: operação `thumbnails.set`, referência íntegra original,
  estado `NOT_REQUESTED`, `LOCAL_VALIDATED` ou `INVALID`.
- `field_status`, `errors`, `remote_validation_required`, `format` e
  `made_for_kids_policy` tornam incompatibilidades/políticas explícitas.
- `ready_for_simulation`: só indica ausência de erro local; não valida recursos,
  identidade, permissões, limites ou aceitação remota.
- `authentication_verified`, `authorization_created`, `execution_allowed`,
  `publication_allowed`, `publication_created`, `queue_created`: **sempre false**.
- `contract_fingerprint`: SHA-256 do JSON canônico do envelope sem esse campo,
  UTF-8, chaves ordenadas, sem espaços estruturais, `ensure_ascii=False` e
  `allow_nan=False`, prefixado por `sha256:`. Não é assinatura nem autorização.

Sem vídeo válido, o contrato é `null`, sem snapshot reutilizável. Thumbnail
inválida não afirma que o vídeo mudou: a mídia pode continuar validada, mas o
contrato contém `thumbnail_invalid` e não admite simulação do conjunto.

## Matriz preparado → integrado → efetivo

| Preparado no Creator | Integrado no ledger | Efetivo / decisão |
|---|---|---|
| `title` | `metadata.title` literal | `snippet.title`, até 100 caracteres, sem `<`/`>` |
| `description` | `metadata.description` literal | `snippet.description`, texto preservado + hashtags faltantes; política v1 até 5000 bytes UTF-8, sem `<`/`>` |
| `tags` | `metadata.tags` literal | `snippet.tags`, sem converter hashtags; orçamento local 500, contando separadores e aspas para tags com espaço |
| `hashtags` | `metadata.hashtags` literal | Tokens `#` + caracteres de palavra Unicode; acrescentados somente quando ausentes da descrição |
| `category` | `metadata.category` literal | `snippet.categoryId` pelo catálogo fechado abaixo; desconhecidos não recebem fallback |
| `playlist` | `metadata.playlist` literal | Referência mantida, não promovida a ID nem usada como ID remoto verificado |
| `thumbnail` | Referência com raiz, caminho relativo, tamanho e SHA-256 | Revalidação JPEG/PNG, limite conservador de ingestão 2 MiB, proteção por handles; sem cópia ou otimização silenciosa |
| `visibility` | `metadata.visibility` literal | `status.privacyStatus` exato; divergência com parâmetros da prévia gera `identity_mismatch`, nunca sobrescrita |
| `format` | `metadata.format` literal | Intenção `shorts`/`long`; `PLATFORM_CLASSIFIED`, sem parâmetro de API que force Shorts |

### Hashtags

A descrição original não é reescrita, aparada ou deduplicada. Compara-se token
completo por Unicode `casefold`; `#outraExtra` não satisfaz `#outra`. Hashtags
faltantes são deduplicadas em ordem e acrescentadas com duas quebras de linha
(se a descrição não for vazia) e espaços entre tokens. Duplicatas já presentes
no texto original permanecem para não alterar conteúdo preparado. Tags nativas
são independentes e não são acrescentadas ao texto.

### Catálogo offline parcial v1

| ID | Aliases explícitos aceitos, sem distinguir maiúsculas |
|---|---|
| `10` | Music, Música |
| `22` | People & Blogs, Pessoas e blogs |
| `27` | Education, Educação |
| `28` | Science & Technology, Ciência e tecnologia |

IDs dessas linhas também são aceitos. Outros nomes/IDs geram
`field_incompatible`; não há inferência, catálogo remoto embutido completo,
consulta de rede ou fallback para categoria do projeto. Disponibilidade e
atribuição por país/canal ainda exigem validação remota futura. Alterar catálogo
ou regra de transformação exige nova política e atualização do consumidor.

### Classificação explícita — extensão AT-INT-04C

`metadata.made_for_kids` opcional aceita somente booleano ou `null`. `true` e
`false` propagam literalmente para `status.selfDeclaredMadeForKids`, com política
por campo `EXPLICIT_OPERATOR_DECISION`. Ausência/`null` omite essa propriedade,
com `OPERATOR_DECISION_REQUIRED`; nunca presume `false`. Strings e inteiros são
recusados. Rascunhos existentes não são reclassificados ou migrados.

O envelope v1 permanece; a política etária anterior é substituída explicitamente
pelas políticas por campo acima e o fingerprint cobre o corpo resultante. Prévias
anteriores precisam ser refeitas pelo comando existente de preparação. Isso não
migra dados nem libera execução. O caminho legado Drive mantém sua compatibilidade;
a decisão explícita nova se aplica à ingestão local/Creator OS.

A confirmação autenticada aparece no contrato separado de conexão descrito em
`AT-INT-04C-checkpoint.md`. Os indicadores de autenticação deste compilador offline
continuam falsos: não representam o estado da conexão OAuth nem são substituídos
silenciosamente por evidências autenticadas.

## Fronteira do uploader e pós-upload

`core/pipeline.py:preparar_publicacao_local` mantém o lease da mídia e a
validação da thumbnail durante o contexto. `core/youtube.py` centraliza os
construtores privados de requisição do vídeo, playlist e thumbnail; o uploader
legado agora usa esses mesmos construtores. O construtor de vídeo aceita o
contrato validado e entrega seu body exato ao cliente falso nos testes, sem
configuração global interferir em categoria, título, descrição, tags ou privacidade.

Os construtores não chamam `next_chunk`/`execute`. Playlist e thumbnail recebem
o ID do resultado do mesmo upload, como operações separadas, sem criar outro
vídeo. Referências locais não autorizam uso remoto: resolver/verificar playlist,
canal e permissões continua pendente. Não há simulação de uma resolução remota
na prévia, nem chamada dessas operações pela prévia.

A entrada pública `publicar_video(..., metadados_efetivos=...)` continua recusada
por `local_execution_blocked` antes de configuração, credenciais ou cliente.
Os construtores privados não são API de autorização e não devem receber cliente
real neste escopo. Futuro upload exige revalidar head/snapshot/arquivos e manter
proteção ativa durante todo o consumo. Evidência armazenada não mantém lease.

O snapshot local inclui o fingerprint integral do head desde a ingestão inicial,
inclusive campos ausentes da projeção legada. Fingerprints do Drive legado não
mudam. Não há migração de banco; prévias locais antigas devem ser refeitas.

## Erros estáveis — LAB-002

Objetos: `code`, `category`, `field`, `guidance`, `automatic_retry=false`.
Códigos: `metadata_invalid`, `field_incompatible`, `identity_mismatch`,
`thumbnail_invalid`, `credential_insufficient`, `permission_insufficient`,
`platform_limit`, `result_unknown`.

`ErroMetadadosEfetivos` também expõe `codigo` e `resultado` seguros. A taxonomia
remota só foi exercitada com valores simulados; não implementa autenticação ou
tratamento operacional novo. Não inclui corpo HTTP, exceção bruta, tokens ou
mensagens do provedor. Erro 5xx, situação não reconhecida ou identificador externo
já presente resulta em `result_unknown`; não se repete upload nem se cria nova
intenção. Reconciliação e bloqueios preexistentes permanecem obrigatórios.

## Consumo, auditoria e homologação

Creator confronta schema/política, identidade, revisão, mídia, metadados integrais,
snapshot, digest, flags e body efetivo, inclusive ao reutilizar cache. DTO ausente,
adulterado, permissivo ou de versão incompatível não é promovido a prévia atual.

Interface reutiliza o relatório da prévia e o diagnóstico recolhido existentes;
não adiciona painel, menu, autorização ou confirmação. Eventos locais de prévia
já guardam contrato, revisão, fingerprints, estados e erros. Tempos/contagens dos
testes são telemetria disponível; custo/tokens não foram medidos.

Homologação futura pelo operador: abrir o rascunho YouTube já integrado, conferir
os campos no editor e usar a prévia existente. Se editar, usar o fluxo existente
de salvar/preparar/validar/atualizar a revisão e consultar novamente a prévia.
Conferir tags/hashtags, categoria/visibilidade, pendências de playlist/canal,
thumbnail e intenção de formato. Verificar bloqueios de autorização/execução.
Não autenticar, autorizar, solicitar job ou publicar. Não há homologação com mídia
real realizada pelo assistente nesta missão.
