# AT-INT-03B.2 — Integração de mídia e metadados

Data: 2026-12-03. Implementação local concluída, **sem commit ou push**.

## Bases verificadas

- Repositório: AutoTube-Integration.
- Branch: `feature/creator-os-integration`; HEAD inicial/final `ae96009`.
- Estado inicial limpo, preservado como base das alterações desta missão.
- Python executado: `.venv/Scripts/python.exe`, versão 3.12.2.
- Creator OS: HEAD `a110923`, exclusivamente leitura dos checkpoints MEDIA-01,
  PUB-PREP-01/02, AT-INT-03 e trechos necessários de `finished_videos.py`,
  `publication_drafts.py`, `youtube_publication_validation.py`.

## Implementação e arquivos

| Arquivo | Alteração |
|---|---|
| `core/interface_autotube.py` | Dois novos métodos públicos; import lazy do serviço de publicação para manter ingestão sem carregar integrações |
| `core/ingestao_local.py` | Serviço local v1, validação estrita, referências autorizadas, segurança Windows, hash, conflitos, idempotência e transação |
| `core/database.py` | Migração aditiva e opt-in `migrar_ingestao_local`, tabela/índices do ledger |
| `core/repositorio.py` | `conexao=` opcional keyword-only em três gravações existentes para compartilhar transação |
| `tests/test_ingestao_local.py` | 25 testes focados com SQLite/mídias temporários locais |
| `docs/ingestao-local-v1.md` | Contrato completo, configuração, exemplos, saída, erros e mapeamento futuro Creator OS |
| `docs/AT-INT-03B.2-checkpoint.md` | Este checkpoint |

## Contrato público

- `InterfaceAutoTube.ingerir_conteudo_local(entrada)`.
- `InterfaceAutoTube.registrar_projeto_local(projeto_id, nome)` opcional, explícito.
- Entrada e saída versionadas por `schema_version: 1`.
- Identidade estável de vídeo, revisão de vídeo, intenção, revisão de intenção,
  projeto e fingerprint SHA-256 de todo o payload.
- Erros `ErroIngestaoLocal.codigo`, documentados no contrato.
- Saída `INGESTED_LOCAL` com `content_id`, referências e metadados completos;
  flags de publicação, fila, autorização de publicação e execução falsas.
- Nove métodos anteriores mantidos, total de onze métodos públicos na interface.

## Configuração necessária

1. Definir `AUTOTUBE_DATA_ROOT` antes dos imports para
   `%LOCALAPPDATA%/AutoTube-Integration`.
2. Utilizar SQLite local já inicializado na missão anterior. Não inicializar,
   importar ou apontar para o banco histórico NAS.
3. Definir `AUTOTUBE_INGESTION_ROOTS` como objeto JSON de aliases e diretórios
   absolutos explicitamente autorizados. Exemplos em `ingestao-local-v1.md`.
4. Projetos devem existir e estar ativos; registro local explícito está disponível
   sem afirmar identidade de canal ou autenticação.

Não foram alteradas variáveis persistentes, launcher, serviços, compartilhamentos,
credenciais ou configuração operacional real. A migração do novo ledger **não foi
aplicada ao banco operacional** nesta missão; será acionada pela primeira ingestão
real posteriormente autorizada.

## Estados e invariantes

- Reutiliza `projetos`, `conteudos`, `metadados` e as gravações do repositório atual.
  Não existe segundo motor de publicação.
- Conteúdo fica `PENDENTE`, origem `CREATOR_OS_LOCAL_V1`, sem Drive ID nem ID legado
  inventado. O estado público de ingestão não é elegibilidade de publicação.
- `ingestoes_locais` registra entrada/resultado completos, hash da projeção
  operacional e identidades, com FKs e índices. Schema original permanece intacto.
- Mesma intenção/payload retorna o registro existente; alterações retornam conflito
  e não sobrescrevem. Revisões de mídia não são migradas automaticamente.
- Nova intenção explícita pode ter conteúdo lógico próprio para a mesma mídia,
  mas hash/local não são associados silenciosamente a outro vídeo.
- Tags nativas permanecem separadas das hashtags. Descrição não ganha hashtags
  automaticamente; playlist não é presumida como ID verificado.
- Campos ainda não consumidos pelo uploader ficam no ledger e na resposta, com
  limitações explícitas. Nada é descartado silenciosamente.
- `BEGIN IMMEDIATE` serializa escritores. Conteúdo, metadados, ledger e resultado
  são atômicos; falhas intermediárias/finais revertem a transação.
- Sem copiar, mover, renomear, excluir ou fazer staging de mídia no serviço.
- Links/junctions/reparse points recusados por handles Windows em todos os
  componentes; ancestrais ficam sem share-delete e mídia sem share-write durante
  leitura/commit. Verificação de tamanho e SHA também em replay.
- Isolamento integrado obrigatório, disco fixo local, checagem do destino efetivo
  carregado e recusa de links/hardlinks do banco; legado sem essa nova restrição.
- Nenhuma alteração nos controles de snapshot, autorização, consumo único,
  idempotência de publicação, bloqueio supervisionado ou reconciliação.

## Validação executada

Resultado final: **60 testes aprovados em 9,462 s**, incluindo os 25 novos testes.
Nenhuma suíte global foi executada.

Seleção:

```powershell
.venv/Scripts/python.exe -B -m unittest `
  tests.test_ingestao_local `
  tests.test_seguranca_operacional.PrevisualizacaoOficialTests `
  tests.test_seguranca_operacional.SnapshotPublicacaoTests `
  tests.test_seguranca_operacional.IdempotenciaSolicitacaoTests `
  tests.test_autorizacao_supervisionada -v
```

A execução efetiva adicionou audit hook bloqueando `socket.connect` e
`socket.getaddrinfo` antes de carregar os testes. Temporários foram direcionados
para o scratch local do Hermes por `TMPDIR`, `TMP` e `TEMP`; bytecode desativado.

- SQLite sintético por teste; no novo módulo, `LOCALAPPDATA` e o destino carregado
  pelo banco são substituídos por diretórios temporários. Nenhum banco real usado.
- Vídeos são bytes sintéticos locais; thumbnails sintéticas. Junctions e hardlinks
  de teste apontam somente a fixtures temporárias, removidas na limpeza.
- Cobertura: persistência, metadados, repetição/reabertura, conflitos e revisões,
  concorrência, caminhos/raízes/ADS/traversal, junctions, locks reais Windows,
  disco de rede simulado, tamanho/hash, thumbnail, rollback, drift, preservação
  do schema/dados legados e registro explícito de projeto.
- Todo teste novo confirma ausência de linhas em publicação, fila, etapas,
  histórico, idempotência de solicitação e tabelas de autorização/supervisão.
- Regressões existentes usam somente registros sintéticos temporários para
  verificar snapshot, prévia, idempotência, autorização e bloqueio dos workers.
  Não houve solicitação real, upload ou acesso a APIs.
- `PRAGMA integrity_check = ok`; `foreign_key_check` sem violações no banco de teste.
- Sintaxe dos cinco arquivos Python envolvidos validada; `git diff --check` aprovado.

## Decisões, limitações e riscos

- A API é local Python; não foi implementado adaptador chamador no Creator OS,
  pois esse repositório é referência somente leitura nesta missão.
- `intent_id` estável por rascunho é recomendado; IDs derivados de todo o payload
  mudam com edição e não devem ser gerados para contornar conflitos.
- Imutabilidade conservadora em v1. Edição após ingestão ou nova revisão de vídeo
  exige política futura explícita; não existe sobrescrita automática.
- SHA completo faz leitura linear, inclusive em repetição; não há cópia de mídia.
- Segurança de handles implementada para Windows/Python 3.12+. Outros sistemas
  falham fechados apenas nesse novo ponto de entrada.
- NAS real não foi acessado nem certificado; compartilhamento deve respeitar
  locks/reparse semantics Windows. A mídia pode mudar depois de fechar handles,
  exigindo revalidação futura. Não há proteção contra administrador hostil ou
  edição offline do SQLite/configuração do processo.
- Thumbnail recebe validação de extensão, limite, hash e assinatura inicial;
  não há decodificação completa. Vídeo não passa por inspeção de codec/duração.
- O motor atual exige Drive e ID legado. Essa incompatibilidade de transporte
  foi mantida como bloqueio, não resolvida inventando ID, credencial ou motor.
- Tags nativas/thumbnail ainda não são encaminhadas ao uploader; categoria,
  playlist, privacidade e formato permanecem intenção local não validada remotamente.
- Reconciliação é manual para conflitos/drift; não há retry automático, liberação
  de execução ou intervenção em estado supervisionado.

## Pendências

**AT-INT-03B.3:** implementar consumidor e vínculo explícito de `content_id` no
Creator OS, prévia oficial integrada e apresentação dos bloqueios/limitações,
sem transformar ingestão ou fingerprint em autorização. Resolver tratamento dos
metadados apenas preservados, mantendo tags e hashtags separadas.

**AT-INT-04:** decisões autorizadas sobre transporte/staging, revalidação de mídia,
contas/credenciais por configuração segura, encaminhamento de metadados e execução
real supervisionada. Exigir autorização separada, snapshot atualizado, preservação
integral dos bloqueios e reconciliação para resultados externos incertos.

## Segurança e Git final

AutoTube Stable, AutoTube-V1 original, banco operacional, banco histórico NAS,
credenciais/tokens e plataformas externas **não foram acessados**. Creator OS
permaneceu somente leitura. Nenhum efeito externo autorizado ou realizado.

Branch `feature/creator-os-integration`, HEAD `ae96009`, sem commit/push.
Três arquivos rastreados modificados (`database`, `interface_autotube`,
`repositorio`) e quatro arquivos novos (serviço, testes, contrato e checkpoint),
sem alterações em outros projetos ou branches.
