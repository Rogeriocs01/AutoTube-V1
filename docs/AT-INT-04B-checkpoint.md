# AT-INT-04B — Metadados efetivos e incorporação LAB-INT-01

## FLOW-SIMPLE-01 — conclusão técnica local e revisão 13 (2026-12-04)

Categoria corrigida pelo operador para `28`; revisão integrada 13/vídeo revisão 1
confirmada por leitura da prévia persistida. DTO v1, metadados efetivos, mídia,
snapshot e fingerprint válidos; `ready_for_simulation=true`, `errors=[]`.
Único impedimento `local_execution_blocked`, previsto nesta fase, não falha de
consulta. Não se alterou a revisão 13 nem se repetiu qualquer POST operacional.

Creator OS passa a compor os serviços existentes por **Salvar e preparar
publicação**, com resultado consolidado e retomada persistente. Neste repositório
o FLOW modifica somente documentos, preservando as pendências de implementação
04B. Compilador, motor, catálogo, contratos, schema AutoTube e gates não mudaram.
Testes focados: AutoTube 13/2,609 s; Creator 36/94,379 s, todos aprovados com
SQLite/mídia temporários, sem plataformas externas ou banco real em testes.

04B tecnicamente concluída offline; autenticação/autorização/execução continuam
indisponíveis. Ativação do novo código Python e homologação do comando único
dependem do operador; sem reinício do servidor, commit/push ou avanço 04C/04D.
Checkpoint: `docs/FLOW-SIMPLE-01-checkpoint.md`. A seguir, histórico do FIX-01.

## FIX-01 — diagnóstico da prévia bloqueada (2026-12-04)

- Diagnóstico operacional autorizado, exclusivamente por GET no servidor oficial
  `127.0.0.1:8768`. Foi lida a resposta persistida da última prévia; não se
  repetiu o POST de prévia, que escreve no ledger do Creator OS.
- Projeto `yt-rogeriosouzatech`: revisão integrada/local 11, vídeo revisão 1.
  Prévia `available=true`, `current=true`, `eligible=false`; mídia
  `MEDIA_VALIDATED`. Fingerprint e snapshot coincidem com os vínculos do DTO.
- Causa comprovada: categoria literal integrada `28-tecnologia`, ausente do
  catálogo fechado `youtube-metadata-v1`. O erro é `field_incompatible`, campo
  `category`; `videos_insert=null`. Não houve falha de comunicação ou rejeição
  do DTO. Antes de 04B esse campo não passava pelo novo compilador efetivo.
- Não foi inferido `28` pelo prefixo, criado alias especulativo ou alterada a
  revisão 11. A incompatibilidade continua bloqueando o payload, corretamente.
- O processo oficial iniciou após os arquivos Python de 04B; o DTO v1 estava
  presente. O JavaScript servido foi comparado ao arquivo local atualizado.
  Não foi necessário nem realizado reinício do servidor.
- Correção somente no Creator OS: distinguir consulta disponível de publicação
  bloqueada, destacar categoria não reconhecida e preservar a revisão na
  orientação. Nenhuma mudança de compilador, contrato, snapshot, schema,
  autenticação, autorização, execução, idempotência ou reconciliação.
- Testes focados: Creator OS 3/3 (11,225 s), incluindo reprodução do erro por
  worker oficial + HTTP + JavaScript e rejeição de DTO adulterado; AutoTube 2/2
  (0,952 s), categoria desconhecida e categoria explícita/privacidade.
  SQLite e mídia sintéticos temporários no scratch do Hermes; servidor de
  teste com porta dinâmica diferente de 8768. RED reproduziu o rótulo genérico
  antes da correção; GREEN confirmou o motivo sem liberar o payload.
- Homologação mínima: Ctrl+F5 e reabrir o mesmo conteúdo, sem salvar ou reingerir.
  A prévia armazenada deve mostrar “Prévia consultada — categoria não reconhecida”
  e identificar `28-tecnologia`; publicação/autorização continuam bloqueadas.
- Limitação: gerar payload válido mantendo a revisão 11 exige uma decisão
  explícita e fundamentada sobre o mapeamento desse rótulo. Isso não foi
  inventado nem implementado. A prévia não é lease nem autorização futura.
- AutoTube Stable, credenciais e APIs externas não foram acessados. Não houve
  cópia de banco/mídia, escrita operacional, ingestão operacional, upload,
  commit/push, alteração de launcher/configuração global ou avanço a 04C.
  Alterações pendentes de 04B preservadas. Os itens abaixo descrevem a entrega
  offline original; a leitura operacional acima é a exceção autorizada do FIX.

## Estado e bases

Entrega offline em 2026-12-04. Bases verificadas e inicialmente limpas:
- AutoTube-Integration: `feature/creator-os-integration`, `09da9f1`.
- Creator OS: `master`, `17c5473`.

AT-INT-04A foi informada como homologada/publicada pelo operador. Esta missão
não repetiu homologação com mídia real. Sem commit/push; HEADs preservados.
Contrato público: `docs/metadados-efetivos-v1.md`. Entrega integrada no
checkpoint AT-INT-04B do Creator OS.

## Arquitetura implementada

- `core/metadados_efetivos.py` compila o payload íntegro do ledger corrente em
  contrato v1 (`youtube-metadata-v1`), sem cliente, rede, credencial ou escrita.
- A prévia existente consome `pipeline.preparar_publicacao_local`, mantendo o
  lease de vídeo e revalidando a thumbnail pelo verificador já existente.
- `MidiaPreparada` carrega o payload/registro corrente para não reconstruir tags,
  thumbnail ou visibilidade pela projeção legada incompleta.
- O DTO vincula conteúdo, projeto/destino, vídeo, mídia, revisões, fingerprints e
  snapshot; inclui payload exato, operações posteriores, estados e erros.
- Construtores privados em `core/youtube.py` são a fronteira única do cliente
  usada também pelo uploader legado. Testes entregam o body efetivo exato ao
  fake dessa fronteira, sem executar requisição real nem criar outro motor.
- Playlist e thumbnail usam o ID do mesmo vídeo e requisições próprias; não
  fazem outro upload. Referência de playlist nunca é promovida a ID verificado.
- `publicar_video(..., metadados_efetivos=...)` permanece bloqueado antes de
  configuração/credenciais. Motor, autorização, solicitação e aquisição locais
  mantêm `local_execution_blocked`. Nenhuma permissão foi criada.
- Snapshot local inclui o fingerprint integral desde a ingestão inicial; Drive
  legado mantém o cálculo e os comportamentos antigos. Sem migração SQL.

## Campos e limitações explícitas

A matriz completa preparado → integrado → efetivo está no contrato público.
Título/descrição/tags/privacidade vêm exclusivamente da revisão integrada.
Hashtags faltantes são acrescentadas por token completo/casefold, sem reescrever
texto original nem converter hashtags em tags. Categoria usa catálogo parcial
explícito (10, 22, 27, 28 e aliases documentados), sem fallback de projeto.
Valores fora dele são incompatíveis, não IDs adivinhados.

Categoria/visibilidade/canal exigem verificação remota futura; playlist mantém
`remote_id=null`. Thumbnail preserva referência/tamanho/SHA e verifica JPEG/PNG
até o limite conservador da ingestão (2 MiB). Formato é intenção, sem parâmetro
que force Shorts. Política não infantil atual do uploader é explicitada, não
inferida; exige revisão antes de futura publicação real.

Evidência não mantém lease após o contexto. Futura execução exige nova validação
e proteção durante todo o consumo. Não há staging, troca de mídia ou destino.

## LAB incorporado

- LAB-001: separação compilador/contrato, cliente YouTube e resultado estruturado.
- LAB-002: códigos estáveis, categoria, campo, orientação e retry automático
  sempre falso; credencial, permissão, limite e desconhecido somente simulados.
- LAB-005: leitura seletiva dos arquivos e contratos necessários, sem instalar
  skills, servidores MCP, Remotion ou dependências externas.

## Arquivos alterados/criados

- `core/metadados_efetivos.py` (novo).
- `core/origem_midia.py`.
- `core/pipeline.py`.
- `core/servico_publicacao_db.py`.
- `core/snapshot_publicacao.py`.
- `core/youtube.py`.
- `tests/test_metadados_efetivos.py` (novo).
- `docs/metadados-efetivos-v1.md` (novo).
- `docs/AT-INT-04B-checkpoint.md` (este arquivo).

## Verificação real, somente fixtures

Bateria final: **93 testes, OK, 15.800 s**:

```text
.venv/Scripts/python.exe -B -m unittest tests.test_metadados_efetivos tests.test_origem_midia tests.test_ingestao_local tests.test_revisao_ingestao_local tests.test_autorizacao_supervisionada tests.test_seguranca_operacional.PrevisualizacaoOficialTests tests.test_seguranca_operacional.SnapshotPublicacaoTests -q
```

Inclui 13 testes novos de metadados: binding/body exato, bytes SQLite preservados,
hashtags/limites/categoria/privacidade, playlist/thumbnail, revisão nova, DTO
adulterado e tipos booleanos, fronteira do cliente, mídia real da classe de
upload sob lease (arquivo sintético), legado com cliente falso e erros simulados.
A mensagem de upload concluído emitida por um teste é do uploader legado com
cliente falso e ID `fixture-video`, não operação remota.

Creator: **55 testes, OK, 92.468 s**; após endurecimento final, rechecagem de
**9 testes, OK, 25.783 s**, sem somar execuções repetidas. Ver seu checkpoint.
AST dos **10 arquivos Python** modificados/novos entre os projetos e checks JS/CJS
aprovados. `git diff --check` aprovado nos dois repositórios.

Bancos temporários em `TMPDIR/<fixture>/AutoTube-Integration/autotube.db`, sob
scratch local canônico; `LOCALAPPDATA`/`AUTOTUBE_DATA_ROOT` substituídos antes dos
imports. Vídeos/imagens sintéticos, NAS simulado, rede negada nas fixtures e
clientes falsos. Prévia preserva bytes do banco temporário e do original.

## Segurança, concorrência e pendências

Sem transação distribuída entre os projetos e os arquivos. Mudanças do head,
snapshot, mídia ou prova invalidam evidência; resultado incerto continua exigindo
reconciliação, sem retry cego, nova intenção, exclusão de histórico ou redução de
tentativas. Construtores privados não são fronteira de autorização.

AutoTube Stable, banco operacional, credenciais, mídia real do NAS e plataformas
externas não foram acessados. Nenhum job/solicitação/autorização real, API de
autenticação/publicação, launcher, configuração global, branch estável ou porta
8768 foi utilizado/alterado. Sem efeitos externos, instalações, subagentes,
commit/push ou início de AT-INT-04C/04D/outras plataformas.

Telemetria: contagens/durações acima, binding/digests, estados e erros da prévia.
Tokens/custo indisponíveis; nenhuma chamada extra ao modelo para calculá-los.
Worktree final contém somente os arquivos desta missão; HEAD preservado. A
homologação mínima pela interface está no contrato e no checkpoint Creator.
