# AT-INT-03B.4 — Revisões de metadados após ingestão

## Entrega local

Base preservada: `feature/creator-os-integration`, HEAD `6c688ef`.
Consumidor Creator OS: `master`, HEAD `369e154`.
Implementação e testes focados concluídos; alterações não commitadas.
Checkpoint integrado e procedimento mínimo de homologação:
`docs/AT-INT-03B.4-checkpoint.md` no repositório Creator OS.

## Contrato e invariantes

Contrato completo: `docs/revisao-ingestao-local-v1.md`.

- Novos métodos lazy `InterfaceAutoTube.atualizar_ingestao_local(entrada)` e
  `consultar_revisao_ingestao_local(intent_id, update_id=None)`.
- Envelope estrito v1, identidade determinística da operação, CAS por revisão
  e fingerprint esperados, `BEGIN IMMEDIATE`, histórico aditivo auditável.
- Mesmo intent/conteúdo/vídeo/revisão do vídeo/projeto/mídia. Só metadados e
  revisão editorial podem mudar; conteúdo não é duplicado nem mídia copiada.
- Ledger inicial imutável. Replay/consulta de ingestão v1 continuam representando
  a versão inicial; não se tornam sobrescrita nem consulta do head revisado.
- Publicação de qualquer estado, autorização consumida relevante e operações
  órfãs bloqueiam nova revisão; inconsistência falha fechado.
- Resposta `UPDATED_LOCAL` persiste recibo e `current`; nenhuma publicação/fila
  é criada. Replay histórico não reverte head mais novo.
- Consulta somente leitura valida cadeia/projeção e informa recibo/head/bloqueio;
  não migra, não reserva e não libera retry diante de resultado desconhecido.
- Snapshot de revisado inclui hash/revisão corrente, inclusive metadados fora
  da projeção legada. Mesma regra na prévia e na transação de solicitação;
  invalida snapshots/autorizações antigos e evita ABA.
- Autorizações assinadas não consumidas não são enumeráveis no emissor atual:
  invalidação é pelo snapshot, não por uma falsa revogação persistida.

## Arquivos desta missão

- `core/revisao_ingestao_local.py` (novo).
- `core/database.py`.
- `core/interface_autotube.py`.
- `core/ingestao_local.py`.
- `core/snapshot_publicacao.py`.
- `core/repositorio.py`.
- `core/repositorio_publicacao.py`.
- `tests/test_revisao_ingestao_local.py` (novo).
- `docs/revisao-ingestao-local-v1.md` (novo).
- `docs/ingestao-local-v1.md`.
- `docs/AT-INT-03B.4-checkpoint.md` (este arquivo, novo).

## Verificação

Bateria focada final: **57 testes, OK, 9.426 s**.

```text
.venv/Scripts/python.exe -B -m unittest tests.test_revisao_ingestao_local tests.test_ingestao_local tests.test_autorizacao_supervisionada -v
```

Creator OS: **76 testes focados, OK, 97.096 s**, incluindo worker real isolado,
resposta perdida, reconciliação e JS/HTTP em porta efêmera diferente de 8768.
AST Python, checks JS e `git diff --check` aprovados. Avisos Git de LF/CRLF
não motivaram mudanças de configuração ou reformatos gerais.

Somente bancos SQLite em diretórios temporários locais, mídia sintética e
credenciais falsas; nenhum banco operacional real. As fixtures de bloqueio
preservam publicações/operações sintéticas preexistentes. As regressões de
solicitação/autorização usam exclusivamente suas próprias fixtures temporárias.
Nenhuma publicação ou job real foi criado.

## Homologação e limites

Não realizada com dados reais. O operador deve abrir o mesmo rascunho integrado,
editar apenas metadados, salvar/preparar/validar a revisão atual e usar o botão
existente de atualizar. Confirmar identidade preservada e prévia antiga inválida.
Em resposta incerta, consultar/verificar a mesma operação; não criar outra
intenção, repetir ingestão comum ou alterar banco para desbloquear.

Sem transação distribuída: CAS detecta concorrência; recibo superado não é
adotado automaticamente. Sem recibo confiável, bloqueio e reconciliação manual.
Permanecem limitações v1 de staging, vínculos legados/Drive e validação remota;
não se iniciou AT-INT-04. Sem reorganização UX-FINAL-01.

AutoTube Stable, bancos reais, NAS, credenciais e APIs externas não acessados.
Sem launcher/configurações globais alterados, sem porta 8768, sem commits/pushes
ou alterações de branches estáveis. Nenhum efeito externo real autorizado ou
executado. Worktree permanece com as alterações desta missão.

Telemetria limitada aos resultados/durações observados e eventos locais de
revisão; sem chamadas adicionais para obter métricas, tokens ou custo.
