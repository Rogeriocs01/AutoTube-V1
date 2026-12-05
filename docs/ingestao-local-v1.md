# Contrato público de ingestão local — v1

Preparação de mídia e prévia local/NAS após a ingestão têm contrato separado:
[preparacao-midia-local-v1.md](preparacao-midia-local-v1.md), AT-INT-04A.
As limitações históricas da ingestão inicial não impõem IDs Drive à nova prévia.
O contrato original abaixo permanece imutável; preparação não autoriza execução.

## Escopo e entrada pública

```python
from core.interface_autotube import InterfaceAutoTube
from core.ingestao_local import ErroIngestaoLocal

api = InterfaceAutoTube()
resultado = api.ingerir_conteudo_local(entrada)
# Opcional e explícito; não é necessário para projetos já existentes:
projeto = api.registrar_projeto_local("projeto-editorial", "Projeto editorial")
```

Contrato Python local, dicionários serializáveis como JSON. Não há endpoint HTTP,
CLI de execução, serviço novo, staging, prévia integrada ou chamada de publicação.
O import da interface não carrega o pipeline nem integrações externas. Os nove
métodos anteriores continuam disponíveis; ingestão e registro são métodos adicionais.
O serviço de ingestão **não** recebe nem delega operações ao serviço de publicação
injetado na interface.

## Configuração obrigatória

Configurar no processo consumidor **antes de importar** `config`/AutoTube:

```powershell
$env:AUTOTUBE_DATA_ROOT = Join-Path $env:LOCALAPPDATA 'AutoTube-Integration'
# Exemplo exclusivamente ilustrativo: substituir pelo compartilhamento e
# diretório de finalizados que o operador realmente autorizou.
$env:AUTOTUBE_INGESTION_ROOTS = '{"finalizados":"\\\\servidor\\midias\\finalizados"}'
```

- Windows com Python 3.12+; utiliza `CreateFileW` e `GetFileInformationByHandleEx`.
  Outros sistemas falham fechados nesta versão; legado não ganha essa restrição.
- SQLite deve estar previamente inicializado pelo procedimento AT-INT-03B.1 em
  `%LOCALAPPDATA%/AutoTube-Integration/autotube.db`. A ingestão não inicializa um
  banco alternativo nem importa dados históricos.
- `AUTOTUBE_DATA_ROOT` deve ser absoluto e exatamente o diretório acima, em disco
  local fixo. O destino efetivamente carregado em `core.database` deve coincidir.
  Alterar a variável depois dos imports sem reiniciar não redireciona o banco:
  divergência é erro. Não existe argumento público para injetar outro banco.
- `AUTOTUBE_INGESTION_ROOTS`: JSON objeto de 1 a 40 aliases, valores como caminhos
  absolutos existentes. Alias: `[a-zA-Z0-9_-]{1,100}`. UNC NAS e unidades mapeadas
  são aceitos para **mídia**, além de pastas locais para testes. Não há autodiscovery,
  montagem de share ou leitura de credenciais.
- Raízes não podem conter links/reparse points em seus ancestrais, ser duplicadas,
  sobrepostas, pai/filho do diretório de dados, relativas ou conter traversal.
  Chaves JSON repetidas também são recusadas. Autorizar somente diretórios de
  finalizados; não incluir originais, publicados, histórico ou credenciais.
- Variáveis de ambiente e configuração do processo são fronteira de confiança do
  operador local, não uma autenticação do chamador. Não expor esta API diretamente
  a clientes não confiáveis.

## Entrada v1

Todos os campos mostrados são obrigatórios; `thumbnail` pode ser `null` e
`playlist` pode ser string vazia. Campos desconhecidos são rejeitados, não descartados.
Extensão AT-INT-04C: somente `metadata.made_for_kids` é opcional adicional,
booleano ou `null`. Ausência/`null` preserva decisão pendente, sem conversão para
`false`; a decisão explícita participa dos fingerprints e da revisão CAS existente.
Exemplo esquemático — o SHA deve ser substituído pelo digest real do arquivo:

```json
{
  "schema_version": 1,
  "video_id": "finished_identidade-estavel",
  "video_revision": 1,
  "intent_id": "draft_identidade-estavel",
  "intent_revision": 3,
  "project_id": "projeto-editorial",
  "media": {
    "root_id": "finalizados",
    "relative_path": "episodio/final.mp4",
    "size_bytes": 123456,
    "sha256": "<64 caracteres hexadecimais minusculos do SHA-256 real>"
  },
  "metadata": {
    "title": "Título preparado",
    "description": "Descrição preservada literalmente.",
    "tags": ["tag nativa", "assunto"],
    "hashtags": ["#assunto"],
    "category": "22",
    "playlist": "Referência manual ou ID ainda não verificado",
    "visibility": "private",
    "format": "shorts",
    "thumbnail": null
  }
}
```

Thumbnail opcional usa **o mesmo objeto de referência** de `media`, com raiz,
caminho relativo, tamanho positivo e SHA-256. JPEG/PNG, até 2 MiB, assinatura
inicial de imagem conferida. Não é decodificação completa nem prova de imagem
publicável. A extensão do vídeo usa `config.EXTENSOES_VIDEO`: MP4, MOV, MKV,
AVI e WEBM. Não há validação de codec, duração, orientação ou elegibilidade Shorts.

Regras:

- Identificadores são strings não vazias até 200 caracteres, sem controles ou
  espaços nas extremidades; preservados literalmente, sem normalização ou reparo.
- Revisões: inteiros positivos menores que `2**63`; booleanos não são inteiros
  válidos. `schema_version` deve ser o inteiro `1`.
- Título até 200, descrição até 10000, categoria até 200 e playlist até 500
  caracteres. Título/categoria obrigatórios não vazios. Esses são limites de
  **armazenamento local**, não validação das regras da plataforma.
- `tags` e `hashtags`: listas separadas, até 100 strings cada, até 200 caracteres
  por item, não vazias. Hashtags no formato `#[^\s#]+`. Ordem e duplicatas são
  preservadas. Nada é adicionado à descrição automaticamente.
- `visibility`: `private`, `unlisted` ou `public`. `format`: `shorts` ou `long`.
- `relative_path`: POSIX relativo usando `/`; não aceita `..`, `.`, componentes
  vazios, barras invertidas, caminhos absolutos, ADS `:`, nomes reservados Windows,
  caracteres de controle, curingas ou componentes terminando em ponto/espaço.
- Arquivos devem existir, ser regulares, ter tamanho positivo declarado e SHA-256
  exato (64 hex minúsculos, sem prefixo). São abertos somente para leitura.
- Cada ancestral e arquivo é aberto sem seguir reparse points e sem compartilhar
  exclusão; mídia também sem compartilhar escrita. Os handles ficam abertos até
  o término da transação. Escritor já ativo, links/junctions ou compartilhamento
  incompatível causam falha fechada. Hash é recalculado também em repetições.
- O isolamento do banco recusa reparse points e hardlinks do SQLite e verifica
  sidecars existentes. O diretório/banco ficam presos por handles na transação.

## Identidade, revisões e idempotência

`intent_id` é global no banco integrado e representa uma intenção lógica explícita.
Um conteúdo operacional é criado por intenção, com ID determinístico
`creatoros_` + SHA-256 UTF-8 do `intent_id`. Não se reutiliza ID histórico `YT_*`.

- Mesma intenção + entrada idêntica: devolve o mesmo resultado persistido e mesmo
  `content_id`, inclusive após reabrir a interface; não cria outro registro.
- Fingerprint: `sha256:` + digest SHA-256 do JSON UTF-8 de **toda a entrada** com
  `sort_keys=True`, `ensure_ascii=False`, separadores `(',', ':')`, `allow_nan=False`.
  Ordem de chaves não importa; ordem de listas e conteúdo textual importam.
- Mesma intenção com qualquer revisão, projeto, mídia ou metadado diferente:
  `identity_conflict`. Não sobrescreve, não atualiza revisão e não cria outro conteúdo.
- Outro `intent_id` é uma **nova intenção explícita** e pode criar outro conteúdo
  lógico para o mesmo vídeo/revisão/referência, inclusive em outro projeto. Não há
  cópia física. O consumidor não deve gerar IDs aleatórios em retries nem trocar
  o ID para contornar conflito de revisão de um mesmo rascunho.
- O mesmo `video_id` permanece vinculado à revisão e referência originais.
  Nova revisão, mudança de referência ou tentativa de associar o mesmo hash/local
  a outro vídeo retorna `video_conflict`. A v1 não migra revisões de mídia e prefere
  conflito conservador a deduplicação/associação presumida. Requer decisão futura.
- Alteração externa dos conteúdos/metadados já ingeridos retorna `record_drift`
  no replay; desativação do projeto também bloqueia. Não corrige ou sobrescreve
  automaticamente. Resolver divergências manualmente, sem apagar ledger.
- `BEGIN IMMEDIATE`, PK de intenção e ID único do conteúdo serializam concorrência;
  duas chamadas idênticas retornam o mesmo registro. Falha de escrita/commit reverte
  conteúdo, metadados e ledger. Mídia é verificada antes de adquirir lock SQLite.

## Preservação e projeção no motor existente

| Entrada | Persistência |
|---|---|
| Identidades, revisões, referência, SHA, todos os metadados | `ingestoes_locais.payload_json` e resultado JSON |
| Projeto | Reutiliza `projetos`; deve existir e estar ativo |
| Vídeo lógico | `conteudos`, status legado `PENDENTE`, origem `CREATOR_OS_LOCAL_V1` |
| Formato | `conteudos.tipo`: `SHORTS` / `LONGO`, além do original no ledger |
| Título/descrição/categoria | `metadados.titulo/descricao/categoria`, literais |
| Hashtags | Lista original no ledger; projeção com espaço em `metadados.hashtags` |
| Tags nativas | Lista própria no ledger, **não convertida em hashtags** |
| Playlist | String literal no ledger e `playlist_nome`; `playlist_id` fica nulo |
| Privacidade | Preservada no ledger; não gera parâmetro/job de publicação |
| Thumbnail | Referência íntegra no ledger; nenhum Drive ID ou staging inventado |

A extensão do schema é aditiva e opt-in: tabela `ingestoes_locais` com FKs e
índices, criada dentro da transação do novo caminho. Não altera tabelas/linhas
legadas, snapshots ou tabelas de publicação. Repositórios existentes aceitam agora
`conexao=` keyword-only para participar da transação sem commit/close interno;
chamadas antigas continuam com conexão própria.

## Saída e erros

Sucesso é um dicionário com:

- `schema_version: 1`, `status: "INGESTED_LOCAL"`, `content_id`, `fingerprint`;
- `video_id`, `video_revision`, `intent_id`, `intent_revision`, `project_id`;
- `media` e `metadata` completos, exatamente como recebidos;
- `channel_verified`, `publication_allowed`, `execution_allowed`,
  `publication_created`, `queue_created`: todos `false`;
- `limitations`: `no_staging`, `drive_binding_missing`,
  `official_preview_not_integrated`, `native_tags_stored_only`,
  `thumbnail_stored_only`, `category_playlist_format_visibility_not_validated_remotely`.

`registrar_projeto_local` retorna `schema_version`, `project_id`, `name`,
`channel_verified: false`, `authentication_verified: false`. Cadastro repetido
idêntico reutiliza o projeto; nome diferente ou projeto inativo gera conflito.
Não muda projeto ativo global, arquivos JSON, conta autenticada ou configuração
Drive/YouTube. Não cria projeto automaticamente na ingestão.

Erros são `ErroIngestaoLocal` (subclasse de `ValueError`) com atributo `codigo` e
mensagem igual ao código. Não devolvem caminho físico, stack interno ou segredos:

| Código | Significado / ação |
|---|---|
| `contract_invalid` | Versão, campos, tipos ou valores inválidos; corrigir entrada |
| `configuration_invalid` | Isolamento/raízes indisponíveis, ambíguos ou inseguros; corrigir configuração |
| `media_invalid` | Referência não autorizada, extensão/caminho/link/arquivo ilegível ou imagem inválida |
| `integrity_mismatch` | Tamanho/hash divergente ou thumbnail acima de 2 MiB; revisar fonte |
| `project_unavailable` | Projeto ausente/inativo; cadastro/decisão explícita |
| `identity_conflict` | Intenção ou projeto já registrado com dados diferentes; não sobrescrever |
| `video_conflict` | Identidade/revisão/local/hash incompatível com vídeo já registrado |
| `record_drift` | Conteúdo/metadados divergem do registro original; reconciliação manual |
| `storage_unavailable` | SQLite/lock/abertura de armazenamento falhou; nenhuma execução externa |

Sem retries automáticos. Após perda de resposta, repetir a **mesma entrada**
revalida a mídia e recupera o resultado se o commit ocorreu. O fingerprint de
**ingestão não é** `snapshot_fingerprint` de publicação nem autorização.

## Consumo posterior pelo Creator OS

Referência lida em `a110923`: `finished_videos.py`, `publication_drafts.py`,
`youtube_publication_validation.py` e checkpoints MEDIA-01, PUB-PREP-01/02, AT-INT-03.
Nenhum arquivo do Creator OS foi alterado.

Mapeamento futuro explícito:

1. Consumir somente rascunho YouTube preparado e mídia revalidada no Creator OS.
2. `video_id/revision` vêm do catálogo; SHA vem de `video_hash`/`signature` já
   validado; raiz/caminho/tamanho vêm do snapshot da mídia.
3. Preferir `intent_id = draft.id`, `intent_revision = draft.revision` para manter
   identidade estável e detectar alterações. O `ytintent_*` de AT-INT-03 é derivado
   de todo o payload e muda com edição: não tratá-lo como ID estável de rascunho.
   Decisões de novas intenções devem ser explícitas, não um retry automático.
4. `project_id` é vínculo explícito ao projeto operacional; não inferir canal
   autenticado, conta Google ou identidade histórica a partir dele.
5. Copiar metadados literalmente. Thumbnail do Creator OS usa `signature`; montar
   o objeto restrito de ingestão com `sha256 = signature`, raiz/caminho/tamanho.
   `modified_time_ns` e `file_identity` continuam no Creator OS; não encaminhar
   o objeto bruto, que seria rejeitado por campos extras.
6. Armazenar `content_id` e fingerprint retornados no futuro adaptador; não chamar
   publicação automaticamente. A prévia integrada é AT-INT-03B.3.

O uploader atual exige Drive/ID legado e não consome diretamente mídia NAS.
Essas ausências são mantidas: não simulamos IDs nem autenticação. Tags nativas,
thumbnail, privacidade e validação de categoria/playlist exigem trabalho posterior
antes de qualquer execução. A API de ingestão não torna o conteúdo publicável.

## Limites operacionais

A mídia pode mudar **depois** de os handles serem fechados. Qualquer etapa futura
precisa revalidar hash e snapshot antes de preparar/executar; não confiar apenas no
status local. O servidor SMB e o sistema de arquivos precisam respeitar locks e
semântica Windows; a missão não realizou teste em NAS real. Não há garantia contra
administrador hostil, alteração offline do SQLite, reconfiguração maliciosa do
processo, alias de compartilhamento/8.3 ou manipulação direta por outro programa.
Não há reconciliação automática ou mudança de estados supervisionados.

## Consulta somente leitura — BUG-004 / AT-INT-03B.3-FIX-01

`InterfaceAutoTube.consultar_ingestao_local(intent_id)` consulta a intenção literal
sem migrar schema, registrar conteúdo ou chamar publicação. Exige o mesmo isolamento
e configuração de raízes do contrato. Retorna `schema_version: 1`, `intent_id`,
`status` (`ABSENT` ou `INGESTED_LOCAL`), `content_id`, `fingerprint`, `result`,
`publication_created: false` e `queue_created: false`. Em ausência, os três campos
de conteúdo são nulos; em presença, `result` contém o retorno v1 preservado.

A consulta usa SQLite somente leitura e recusa sidecars ativos/não vazios. Também
recusa conteúdo órfão ou registro alterado (`record_drift`); erro/indisponibilidade
nunca equivale a ausência. Não exige projeto ativo para consultar registro existente.

`ingestoes_locais` é criada sob demanda **na transação de ingestão**, não no cadastro
do projeto. Uma tentativa `project_unavailable` pode reverter a criação da tabela.
Por outro lado, o mesmo erro em um replay de conteúdo já ingerido pode significar
projeto posteriormente desativado: o código do erro, sozinho, não prova ausência.

`ABSENT` é evidência de consulta, não reserva nem permissão para sobrescrever. Uma
eventual ingestão posterior continua submetida à transação e aos conflitos imutáveis
originais. O consumidor deve manter a mesma intenção, revalidar sua revisão, guardar
tentativas anteriores e obter confirmação explícita antes da recuperação. Resultado
desconhecido não pode ser substituído por uma revisão diferente sem reconciliação.

## Revisões explícitas anteriores à publicação — AT-INT-03B.4

O contrato separado `docs/revisao-ingestao-local-v1.md` acrescenta
`atualizar_ingestao_local` e `consultar_revisao_ingestao_local`. A ingestão comum
continua imutável: não vira upsert e não aceita nova revisão para uma intenção
existente. Entrada/resultado iniciais permanecem no ledger original; replay e
consulta v1 continuam devolvendo essa versão inicial, reconhecendo a cadeia de
revisões autorizadas na verificação da projeção. Para consultar o head revisado,
usar o novo método, não interpretar o resultado inicial como versão corrente.
