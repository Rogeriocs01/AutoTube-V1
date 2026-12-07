# AT-INT-04D — Motor supervisionado para mídia local/NAS

Data: 2026-12-05. Base conferida: `feature/creator-os-integration` / `4e3ea3d`.
Creator OS: `master` / `81235c0`.
Estado: implementação local validada com fakes; **sem upload ou OAuth reais**, sem commit/push. MEDIUM solicitado; nível efetivo não exposto.

## Arquitetura reaproveitada

`InterfaceAutoTube.publicacao_local_supervisionada` → ingestão/revisão existente → `preparar_referencia` → metadados efetivos → prévia/snapshot → `EmissorAutorizacaoSupervisionada` → criação idempotente e autorização consumida atomicamente → aquisição exclusiva → `processar_publicacao` → `publicar_video` existente → callback/histórico/finalização existentes.

`PublicacaoLocalSupervisionada` é orquestrador do piloto, não segundo uploader. A fronteira do cliente continua `_criar_requisicao_video`; nenhum fluxo OAuth, cliente Google ou armazenamento paralelo foi criado.

## Contratos e invariantes

- Novo contrato público: `prepare`, `publish`, `status`, `reconcile`, por DTO explícito, sem segredos. Preparação/consulta não fazem OAuth ou upload.
- Somente mídia `CREATOR_OS_LOCAL_V1`, conteúdo `creatoros_`, plataforma YouTube, `private`, sem agendamento; classificação infantil booleana explícita. Metadados inválidos, thumbnail ou playlist preenchidas falham fechados.
- Capacidade privada curta em memória vinculada a conteúdo, canal, revisão/fingerprint, snapshot e metadados. Caminhos genéricos, workers de fila e retry continuam bloqueados para essa origem.
- Revalidação de tamanho, SHA256, identidade/estabilidade do arquivo e raiz autorizada sob lease de leitura até o término. Conexão SQLite de leitura é liberada antes das transações de escrita, sem liberar o lease.
- Autorização de até 60 segundos, relógio UTC, decisão humana explícita e operador identificado. Snapshot/revisão e autorização revalidados dentro das duas transações críticas; autorização consumida uma vez antes de qualquer upload.
- Namespace `creatoros-private:` e intenção existente reutilizada exatamente; duplicidade também bloqueada por vídeo ou SHA256 no mesmo canal, incluindo resultado incerto e qualquer ID já conhecido.
- Mídia é lida via stream sob proteção, sem cópia, rename, exclusão ou alteração. Não usa Drive para obter/mover a mídia. Preparação é `CONCLUIDO`; playlist/thumbnail/Drive são `IGNORADO`, não sucesso simulado.
- Upload resumível em chunks de 8 MiB, `num_retries=0`. Chamadas de progresso não contam como novas tentativas. DTO de estado inclui percentual e recibo preservado.
- Intenção/job/consumo da autorização precedem chamada externa. Concorrente consulta o job existente ou é bloqueado; nunca inicia novo upload da mesma mídia/intenção.
- Resultado incerto vira `RECONCILIACAO`; ID retornado é registrado imediatamente no callback do upload. Falha posterior conserva ID e bloqueia reenvio; ID conhecido permite `PARCIAL` em falha de finalização.
- Reconciliação requer confirmação e ID do operador; consulta o YouTube, verifica mesmo canal e privacidade privada, não troca ID existente divergente e finaliza sem novo upload. Conferência do conteúdo no Studio continua responsabilidade humana.

## OAuth e armazenamento

- Ação explícita `grant_upload`: novo consentimento completo com `youtube.readonly` e `youtube.upload`; não solicita escopos amplos de escrita nem assume autorização incremental suportada por Desktop.
- Revalida identidade remota após consentimento e antes do envio, mantendo lock do cofre durante a execução. Permissão concedida é distinta de capacidade real de upload/duração/thumbnail/playlist/auditoria.
- Mantém DPAPI, ACL exclusiva, PKCE/loopback, raiz isolada e tratamento seguro de erros existentes. Não abre navegador como recuperação implícita.
- Substituição do cliente OAuth invalida primeiro credenciais anteriores e exige reconexão; preserva o canal esperado, sem substituição silenciosa.
- O worker Creator só permite a consulta exata de SID por `whoami /user /fo csv /nh`, necessária à ACL existente, em ações explícitas de execução/reconciliação. Outros subprocessos/navegador são proibidos nesse worker; preparação/estado não permitem rede/escrita.

## Arquivos desta entrega

- Novos: `core/publicacao_local_supervisionada.py`, `tests/test_publicacao_local_supervisionada.py`, `tests/test_permissao_upload.py`, este checkpoint.
- Alterados: `core/interface_autotube.py`, `core/autorizacao_publicacao.py`, `core/repositorio_publicacao.py`, `core/pipeline.py`, `core/youtube.py`, `core/origem_midia.py`, `core/conexao_youtube.py`.
- Sem alteração do esquema operacional AutoTube; reutiliza tabelas de autorização, idempotência, fila, etapas e histórico existentes. A outbox nova pertence ao SQLite próprio do Creator, não ao banco AutoTube.

## Testes essenciais — resultado final

**15 testes em 4,348 segundos, OK**, executados no Python próprio deste repositório:

- Oito `PublicacaoLocalTests`: sucesso privado com decisão infantil e tags; lease bloqueando escrita/rename sem modificar original; persistência e duplicidade; identidade/permissão; mídia alterada e autorização inválida/vencida; resultado incerto; falha depois do upload com ID preservado; progresso e tentativas; concorrência; reconciliação canal/privacidade/ID. Alguns testes agrupam mais de um cenário.
- Três `PermissaoUploadTests`: ampliação mínima explícita e identidade; bloqueio por permissão/canal; rotação com preservação do destino.
- Quatro regressões selecionadas: bloqueio da aquisição genérica local; legado Drive usando fakes; expiração revalidada dentro da transação; solicitação supervisionada excluída de workers genéricos.

Bancos SQLite e mídias exclusivamente em diretórios temporários no scratch Hermes. Cofre de testes contém somente clientes/tokens sintéticos, com `LOCALAPPDATA` redirecionado. Nenhuma suíte completa anterior foi repetida. Contraparte Creator: **9 testes em 43,905 s, OK**, incluindo JS/HTTP real em loopback com porta efêmera e execução do worker real/motor/cofre com clientes falsos.

## Limites e riscos

- Não habilita público, não listado, agendamento, playlist ou thumbnail personalizada. Shorts depende do processamento do YouTube; não promete aplicação de capa.
- NAS/SMB real e Google real não homologados nesta sessão. Proteção de mídia deve falhar fechada caso o compartilhamento não ofereça as garantias exigidas.
- Falha total/persistente de armazenamento pode impedir persistência do recibo externo; ausência de ID não autoriza retry. Processo interrompido pode deixar job/lock bloqueante; não remover locks ou reduzir tentativas automaticamente.
- Reconciliação não prova hash remoto do vídeo. Exige conferência humana do conteúdo e autorização separada; sem ID comprovado, continuar bloqueado.
- Timeout do worker, encerramento do Creator ou erro externo incerto exigem consulta/reconciliação, nunca nova intenção para contornar bloqueio. A outbox não possui reset/retry de conveniência.
- UX-FINAL-01 e primeira publicação real não foram executados.

## Rotação e homologação posterior

O procedimento completo está em `docs/AT-INT-04D-checkpoint.md` do **Creator OS**: substituição/revogação do material OAuth compartilhado, importação local pelo CLI homologado, reconexão, ampliação explícita e revalidação do canal, depois autorização exata de um vídeo privado. Deve ser seguido antes do piloto.

Resumo obrigatório: identificar dependências do cliente antigo; criar cliente Desktop exclusivo novo ou rotacionar secret quando suportado; retirar o material exposto e revogar concessão anterior sem impacto não autorizado em outras aplicações; importar JSON local pelo Python AutoTube, sem Git/NAS/chat; reconectar/autorizar envio e conferir canal novamente. Não copiar cofre/tokens nem desativar proteção. Rotacionar cliente não equivale a revogar tokens da conta.

Após deploy conjunto e reinício manual autorizado, operador escolhe um vídeo, salva/prepara pela UI, confere canal/título/vídeo/privado e confirma uma única vez. Verifica progresso/recibo, conteúdo privado e metadados no Studio, persistência após reabrir e tamanho/SHA256 do original inalterados. Resultado incerto exige conferir ID e reconciliar, sem upload adicional.

Referências oficiais consultadas: YouTube `videos.insert`; Google OAuth para Desktop; boas práticas OAuth; Google Auth Platform — gerenciar/rotacionar clientes; resposta a credenciais comprometidas. URLs e procedimento detalhado no checkpoint Creator.

## Escopo preservado e estado Git

HEAD/branch preservados; alterações somente locais e não commitadas. Sem acesso a AutoTube Stable, banco operacional, credenciais/tokens reais, NAS ou plataformas operacionais. Sem upload, OAuth real, instalação de dependências, alteração de launcher/configuração global, reinício oficial, servidor temporário em 8768, commit ou push. Somente documentação pública oficial foi consultada externamente. Pendência: rotação e homologação real pelo operador, com autorização separada.
