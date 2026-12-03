# Revisão de metadados de ingestão local — contrato v1

AT-INT-03B.4. Operação explícita, exclusivamente local, anterior à publicação.
Complementa `ingestao-local-v1.md`; não altera o significado da ingestão imutável.

## Porta pública

- `InterfaceAutoTube.atualizar_ingestao_local(entrada)`.
- `InterfaceAutoTube.consultar_revisao_ingestao_local(intent_id, update_id=None)`.
- Erros públicos: `ErroIngestaoLocal.codigo`, sem caminhos físicos ou exceções internas.
- Mesmo isolamento Windows, Python próprio do AutoTube, diretório operacional fixo e raízes autorizadas da ingestão v1. Não inicializa banco, busca credenciais nem chama plataformas.

## Entrada estrita de atualização

Exatamente estes campos, sem extras:

| Campo | Contrato |
| --- | --- |
| `schema_version` | Inteiro `1`; booleanos recusados |
| `content_id` | Identidade exata retornada pela ingestão anterior |
| `expected_revision` | `intent_revision` da versão corrente confirmada no AutoTube |
| `expected_fingerprint` | Fingerprint canônico do payload corrente de ingestão, não fingerprint de snapshot |
| `content` | Payload completo e estrito de ingestão v1, com os metadados e a revisão atual preparados/validados pelo consumidor |
| `update_id` | `upd_` seguido do SHA-256 hexadecimal do envelope acima **sem** `update_id` |

Para ambos os hashes, JSON canônico UTF-8: `ensure_ascii=False`, `sort_keys=True`,
`separators=(',', ':')`, `allow_nan=False`. Fingerprints públicos têm prefixo
`sha256:`; o sufixo de `update_id` não tem esse prefixo.

O novo `content.intent_revision` deve ser estritamente maior que a revisão
esperada. Lacunas legítimas de revisões editoriais são aceitas; não existe
contador artificial de revisão paralelo ao rascunho.

Podem mudar somente `metadata` e `intent_revision`. Permanecem idênticos:
`schema_version`, `intent_id`, `video_id`, `video_revision`, `project_id`, toda
`media` e o `content_id` já associado. Troca de mídia, mesmo por outro caminho
com bytes iguais, é recusada. O destino Creator OS é verificado no consumidor
contra o histórico do mesmo rascunho e o canal operacional da prova anterior;
o AutoTube não inventa nem recebe uma associação de destino externa ao v1.

Metadados permitidos: título, descrição, tags nativas, hashtags, categoria,
playlist, thumbnail, formato e visibilidade, com as mesmas validações v1.
Mídia e thumbnail são revalidadas e mantidas por handles durante a transação.
Não há cópia, movimentação, staging ou upload.

## Resultado persistido

`schema_version: 1`, `status: UPDATED_LOCAL`, `update_id`, `request_fingerprint`,
`previous_revision`, `previous_fingerprint`, `current`,
`snapshots_invalidated: true`, `publication_created: false`, `queue_created: false`.

- `request_fingerprint` é o hash do envelope completo de atualização.
- `current` tem o formato do resultado de ingestão v1, com revisão, metadados e
  fingerprint efetivos novos; preserva IDs, mídia, limitações e todas as flags
  de publicação/execução falsas.
- `current.fingerprint` é o hash de `content`, diferente do hash da operação.
- Nenhum desses hashes é uma autorização de publicação.

## Transação e concorrência

1. Validar contrato, configuração e referências sem escrever mídia.
2. Adquirir `BEGIN IMMEDIATE`; ler o registro inicial e verificar toda a cadeia
   de revisões, seus hashes/encadeamento e a projeção operacional atual.
3. Replay exato de operação já confirmada retorna seu resultado persistido,
   sem reverter uma revisão posterior. Não constitui uma nova alteração.
4. Para operação nova, exigir revisão/fingerprint esperados atuais, identidades
   inalteradas e projeto ativo. Verificar os bloqueios abaixo na mesma transação.
5. Atualizar somente a projeção existente de tipo/metadados e acrescentar uma
   linha em `revisoes_ingestao_local`, com entrada, resultado, hash da projeção
   e data. Commit ou rollback integral, inclusive da migração aditiva.

A tabela nova é opt-in, criada durante a primeira atualização efetiva. O ledger
`ingestoes_locais` não é alterado nem apagado: ele é a revisão inicial completa;
as novas linhas são o histórico das revisões seguintes. O worker não permite
UPDATE/DELETE do histórico nem escrita no ledger inicial pela operação de revisão.

Qualquer publicação para o conteúdo, inclusive cancelada ou em estado
incerto, bloqueia revisão nova. Autorizações consumidas relevantes também
bloqueiam. Fila, etapas, histórico, idempotência, solicitações supervisionadas
ou autorizações órfãs impedem garantir a identidade e bloqueiam de forma
conservadora, inclusive quando não é possível atribuí-las a este conteúdo.
Schema de segurança incompleto/indisponível nunca significa ausência.

Se uma publicação aparecer entre a consulta preliminar e a atualização,
a verificação transacional recusa a revisão. Não há reserva de elegibilidade
na consulta nem transação distribuída com o Creator OS.

## Prévia, snapshots e autorizações

Conteúdos revisados recebem no cálculo do snapshot o fingerprint do payload
corrente, que inclui a revisão monotônica e todos os metadados. A seleção da
prévia e a revalidação dentro da transação de solicitação usam esse mesmo head.
Tags, thumbnail ou visibilidade isoladas invalidam snapshots anteriores; voltar
aos mesmos valores editoriais em revisão posterior não revalida um snapshot antigo
(proteção contra ABA). Conteúdos legados sem revisões conservam seu cálculo.

Autorizações duráveis conhecidas bloqueiam a atualização. O emissor já existente
não mantém registro persistido de autorizações assinadas ainda não consumidas:
esses objetos não podem ser enumerados nesta operação. Seus snapshots antigos
ficam inválidos e não podem ser consumidos após uma revisão. Não há emissão,
revogação simulada ou nova autorização por este contrato.

No Creator OS, a prévia anterior é removida do ponteiro corrente ao iniciar a
atualização e permanece no evento com a versão anterior. Editar o rascunho já a
marca como não atual. Resultado desconhecido impede novas atualizações e prévias.

## Consulta e reconciliação

A consulta é somente leitura: não migra schema, não cria tabela nem concede
permissão. Usa banco protegido contra troca de caminho/escrita concorrente e
recusa sidecars ativos/não vazios. Valida a cadeia e a projeção antes de responder.

Retorno: `schema_version: 1`, `status: INGESTED_LOCAL`, `intent_id`, `current`,
`operation`, `update_allowed`, `blocker_code`, `publication_created: false`,
`queue_created: false`. `operation` é o recibo da operação solicitada ou `null`.
Opcionais: `update_id=None`; quando informado, deve ter forma `upd_<64 hex>`.
Intenção não encontrada retorna erro, não uma ingestão inventada.

- Resposta perdida: consultar o mesmo `intent_id/update_id`, conferir recibo,
  fingerprint da requisição, identidades, revisão e resultado completo.
- O consumidor reconcilia somente quando o recibo corresponde à entrada
  congelada e seu resultado ainda é o head corrente.
- Recibo ausente, inválido ou consulta indisponível mantém o resultado incerto;
  o consumidor não reenvia nem libera uma nova revisão automaticamente.
- Operação confirmada mas superada por outro escritor mantém bloqueio de
  conflito; não regride o head para o resultado histórico.
- A repetição direta exata da atualização é idempotente, revalidando suas
  referências como o contrato v1. Para recuperar recibo sem exigir que uma
  thumbnail histórica ainda exista, utilizar a consulta somente leitura.

## Compatibilidade com ingestão v1

`ingerir_conteudo_local` continua recusando payload diferente para a mesma
intenção, inclusive o payload de uma atualização já aceita pelo novo método.
Replay da entrada original devolve o resultado original. `consultar_ingestao_local`
continua consultando o registro/resultado inicial; não representa o head revisado.
Ambos reconhecem a cadeia autorizada ao verificar a projeção, sem acusar falso
drift apenas porque os metadados foram revisados legitimamente.
Para gerir versões posteriores, usar os dois novos métodos explícitos.

## Erros adicionais

- `identity_change_forbidden`: substituição de identidade, projeto ou mídia.
- `revision_conflict`: CAS desatualizado ou revisão alvo não crescente.
- `publication_operation_exists`: publicação/autorização relevante conhecida.
- `publication_state_unknown`: operação órfã impede garantir segurança.
- `ingestion_required`: não há ingestão inicial confirmada para essa intenção.
- Continuam válidos `contract_invalid`, `project_unavailable`, `record_drift`,
  `media_invalid`, `integrity_mismatch`, `configuration_invalid`, `storage_unavailable`.

Falha de armazenamento ou resposta desconhecida após despacho pode representar
commit com recibo perdido. O consumidor trata isso como incerto, nunca como
prova de que nada foi atualizado. O histórico local é auditável, não um registro
assinado resistente a um invasor com controle irrestrito do arquivo SQLite.
