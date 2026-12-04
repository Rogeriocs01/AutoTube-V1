# Preparação de mídia local/NAS v1 — AT-INT-04A

## Escopo

Adaptação do motor AutoTube existente; não é outro publicador. Somente leitura,
validação e prévia. Nenhum upload, solicitação, autorização, job, movimentação
Drive ou limpeza de original é permitido para conteúdos da ingestão local.
Os contratos `ingestao-local-v1.md` e `revisao-ingestao-local-v1.md` continuam
válidos: a ingestão inicial permanece imutável e a revisão corrente vem do
ledger oficial de revisões. Não se aceita substituir mídia, projeto ou destino.

## Contrato público

Método lazy: `InterfaceAutoTube.preparar_midia_local(entrada)`.
Entrada estrita, sem campos extras:

```json
{
  "schema_version": 1,
  "content_id": "creatoros_<sha256-do-intent-id>",
  "expected_revision": 11,
  "expected_fingerprint": "sha256:<64-hex>"
}
```

Os identificadores acima são exemplos de formato, não valores de operação.
A revisão deve ser inteiro positivo, não booleano; schema é inteiro 1;
fingerprint exige SHA-256 hexadecimal minúsculo. O caminho não é recebido
nesta chamada. A referência `root_id`, `relative_path`, `size_bytes`, `sha256`
é obtida exclusivamente do ledger/projeção atual, verificados pelo contrato
de revisão, e resolvida nas raízes explicitamente configuradas.

A resposta bem-sucedida contém:

- `schema_version: 1`, `status: MEDIA_VALIDATED`;
- `origin: LOCAL_FILE` ou `NAS_FILE`;
- `content_id`, `intent_id`, `intent_revision`, `video_id`, `video_revision`,
  `project_id`, `fingerprint` e `media`, correspondentes ao registro corrente;
- `media_fingerprint`: SHA-256 do JSON canônico desses oito campos de identidade;
- `validated_at`: observação UTC com timezone; `staging: NOT_REQUIRED`;
- `publication_allowed`, `execution_allowed`, `authorization_created`,
  `publication_created`, `queue_created`: todos explicitamente `false`.

JSON canônico usa UTF-8, `ensure_ascii=False`, `sort_keys=True`,
`separators=(',', ':')`, `allow_nan=False`, com prefixo `sha256:` no hash.
Não há caminho físico ou handle serializado. A resposta não persiste evidência
no AutoTube, não migra schema e não reserva arquivo ou operação.

Erros usam `ErroIngestaoLocal.codigo`, sem exceção interna ou caminho físico:
`contract_invalid`, `configuration_invalid`, `ingestion_required`,
`project_unavailable`, `revision_conflict`, `record_drift`, `media_invalid`,
`media_unavailable`, `integrity_mismatch`, `storage_unavailable`.
Arquivo ausente, acesso negado e componentes inválidos podem compartilhar
`media_invalid`; não há promessa de diagnóstico físico detalhado.

## Resolução e estabilidade

`core/origem_midia.py` reutiliza `_corrente`, `_leitura`, `_caminho`,
`_verificar` e `_fixar_caminho` dos contratos anteriores. Verifica a projeção,
projeto ativo, revisão/fingerprint esperados, existência e arquivo regular,
tamanho e SHA-256 completos, identidade/estatísticas estáveis durante a leitura.
Ancestrais e folha são abertos com `CreateFileW`, sem seguir reparse points;
atributos dos próprios handles são verificados. A folha admite leitura
compartilhada, não escrita ou exclusão/rename enquanto o lease estiver ativo.
A configuração distingue raízes declaradas de disponibilidade atual, sem
retirar as verificações de autorização/caminho nem as dos handles.

`GetDriveTypeW` diferencia disco fixo (3) e remoto (4). Unidade mapeada ou UNC
remota é `NAS_FILE`; tipo não suportado/indisponível falha fechado. O pipeline
legado continua usando seus identificadores Drive e fluxo original; não é
convertido em ingestão local. O namespace `creatoros_` e origens locais são
tratados defensivamente nas barreiras de execução.

## Leitura direta e staging

**Não se implementou staging nesta missão.** O uploader existente é baseado
em arquivo e não exige um arquivo previamente baixado do Drive. Existe uma
referência interna `preparar_midia_pipeline`, no pipeline existente, ao mesmo
context manager `preparar_referencia`; ela fornece caminho e evidência sob
lease, mas não conecta upload local nem concede execução.

A estratégia evita cópia pesada, duplicata permanente e resíduos; portanto
não há staging temporário a configurar, espaço de cópia a reservar, arquivos
de staging a recuperar ou apagar. A rotina legada de temporários permanece
inalterada e nunca recebe a mídia original local por esse caminho bloqueado.
Se um ambiente SMB não preservar as garantias dos handles, ficar instável ou
exigir staging, a preparação não autoriza fallback/cópia automática. Isso
precisa de projeto e autorização separados; não foi validado em NAS real.

A evidência serializada é uma observação. Os handles são fechados ao retornar;
ela **não comprova disponibilidade futura**. Uma execução futura terá que
reabrir/revalidar o registro e a mídia e manter proteção durante todo o consumo,
além dos controles de autorização e concorrência do motor. Nunca reutilizar
esta observação como autorização ou substituir o original por outro arquivo.

## Prévia oficial e consumidor Creator OS

`ServicoPublicacaoDB.previsualizar_publicacao` mantém a validação existente,
dispensa ID legado/Drive apenas para a origem local, prepara a referência e
calcula o snapshot com o registro/metadados revisionados sob leitura protegida.
O DTO existente recebe `preparacao_midia`. Mesmo com mídia validada,
`elegivel` é `false`, com motivo `local_execution_blocked`.

Falhas de integridade/revisão/projeção retornam `MEDIA_CHANGED`; demais falhas
controladas retornam `MEDIA_UNAVAILABLE`. Nessas falhas não há snapshot de mídia
reutilizável. Estados visíveis: Vídeo disponível; Vídeo indisponível; Arquivo
alterado; Mídia validada. Disponibilidade de mídia não é elegibilidade de publicação.

O emissor bloqueia autorização no namespace ingerido. Serviço, repositório
transacional, aquisição de execução, pipeline, preparação legada e reparo Drive
mantêm barreiras locais antes de efeitos. Conflitos idempotentes e snapshots
desatualizados preservam sua precedência no repositório. Não há retry de upload.

O Creator usa o mesmo worker isolado e o Python do AutoTube, com
`AUTOTUBE_DATA_ROOT` configurado antes de importar a interface. Operação
`prepare_media` é somente leitura; a prévia existente continua sendo a ação
visível. A guarda só admite descritores de leitura registrados pelos handles
verificados; escrita, demais descritores, credenciais e rede seguem proibidos.

O consumidor rejeita prévia permissiva, evidência divergente das identidades,
revisões/fingerprint/mídia atuais, hash de mídia incoerente ou flags de efeitos
permissivas. O cache também verifica a evidência antes de considerá-la atual.
Mudança de revisão/prova/contexto invalida a prévia anterior. GET/status não
chama preparação oficial nem cria staging. O editor reutiliza os controles,
sem painel, confirmação ou menu adicional.

Recibos imutáveis antigos podem continuar listando `drive_binding_missing` como
limitação histórica da ingestão inicial; isso não é um requisito da prévia local
04A. A UI explica a origem por referência, sem reescrever o recibo v1.

## Limites da validação

Windows e mecanismos de handle já utilizados na ingestão são pré-requisitos;
não se afirma portabilidade POSIX. Testes NAS são classificação simulada com
arquivos sintéticos locais: não provam disponibilidade, durabilidade, ACLs ou
semântica de compartilhamento de um NAS real. A leitura local da classe real
`MediaFileUpload` foi exercitada sob lease com fixture sintética, sem construir
cliente, requisição de publicação ou conexão externa. Não houve upload ou
chamada a API real. Falha de serviço/resultado incerto continua bloqueante e exige
reconciliação oficial; não se altera ledger nem se cria nova intenção para contornar.
