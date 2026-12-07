# AT-INT-05 — Fila, acompanhamento e histórico

Data: 2026-12-06. Base: `feature/creator-os-integration`, `b400670`.
Creator OS: `master`, `c22847f`. Alterações locais, sem commit/push.

## Diagnóstico e comprovante

A .4D foi homologada pelo operador e publicada previamente; não foi repetida.
Diagnóstico autorizado executado no Python isolado do AutoTube, SQLite
`mode=ro&immutable=1`, `query_only`, sem rede/escrita, após confirmar ausência de
journal/WAL/SHM ativos. O comprovante `Digg-wXdk-8` permanece `CONCLUIDO`,
YouTube privado, com 14 eventos, criado em `2026-12-05T19:45:36` e concluído
em `2026-12-05T19:45:58` (valores persistidos, sem inferir fuso).
Fingerprint canônico e SHA256 da referência de ingestão são consistentes.
**O original não foi re-hasheado:** falta o mapeamento físico autorizado da raiz
nesta sessão. Não houve descoberta/acesso ao NAS nem modificação da mídia.

## Contrato público

`InterfaceAutoTube.monitorar_publicacoes(entrada)` retorna DTO versão 1,
`source=autotube-operational`, `read_only=true`, `automatic_execution=false`.
SQL permanece exclusivamente no processo AutoTube, sobre as tabelas existentes:
`publicacoes`, `fila_publicacao`, `metadados`, `ingestoes_locais`,
`idempotencia_solicitacao_publicacao`, `historico_publicacao`, `etapas_publicacao`.
Não há migração, segunda fila, uploader, execução ou reconciliação implícita.

Entrada: `state`, `limit` (1–100; padrão 25), `offset` (0–1000000), `job_id`,
`event_offset` (0–1000000), `intent_ids` (até 100). Jobs e intenções são validados;
valores de consulta usam parâmetros SQLite. Eventos: páginas de 50, mais recentes
primeiro. Contagens: estados persistidos de todas as publicações, não da plataforma
em tempo real. Intenções conhecidas permitem evitar duplicação visual no Creator.

Projeções: `AGUARDANDO` → aguardando; `PROCESSANDO` → em andamento;
`CONCLUIDO` → concluída; `ERRO/CANCELADO` → erro; demais → incerto.
Estes estados não são novas transições do motor nem prova de processo ativo.
Título vem dos metadados operacionais; identidade de canal não é inferida de nome.
Mensagens/eventos são normalizados, nunca exceções ou detalhes brutos.

Progresso: último evento real `Progresso do envio privado.`; ausência ou medição
inválida resulta em `None`. 100% somente com ID externo e etapa de upload concluída.
O status supervisionado .4D reutiliza essa mesma projeção; ID isolado não estima
percentual. Identificador externo e histórico não são modificados.

## Arquivos

- `core/interface_autotube.py`: porta pública passiva.
- `core/painel_publicacoes.py`: projeção paginada, eventos e progresso persistido.
- `core/publicacao_local_supervisionada.py`: reutiliza progresso verificável.
- `tests/test_painel_publicacoes.py`: fixtures temporárias e contratos.
- `docs/AT-INT-05-checkpoint.md`: este checkpoint.

## Verificação focada

Executados 6 testes, todos aprovados em 2,394 s: 2 do painel e 4 regressões .4D
(progresso, resultado incerto sem retry, falha parcial preservando ID e reconciliação).
Comando: `.venv/Scripts/python.exe -B -X utf8 -m unittest` seguido de
`tests.test_painel_publicacoes.PainelPublicacoesTests` e dos métodos
`tests.test_publicacao_local_supervisionada.PublicacaoLocalTests`:
`test_progresso_persistido_sem_contar_chunks_como_tentativas`,
`test_resultado_incerto_nao_repete_nem_vira_nova_intencao`,
`test_falha_apos_upload_preserva_id_e_nao_repete`,
`test_reconciliacao_confere_canal_privado_e_preserva_id`.
Somente SQLite/mídia temporários e clientes falsos; banco operacional real não foi
usado nos testes. AST dos 4 Python alterados e `git diff --check` aprovados.

## Segurança, limites e homologação

Revogação OAuth anterior **permanece pendente**, pelo possível impacto no Stable.
Não houve OAuth real, ampliação/revogação de permissões, acesso a credenciais reais,
upload, agendamento, retry automático ou alteração de launcher/configuração Hermes.
Stable e banco histórico recuperado não foram acessados; banco operacional real
foi consultado somente no diagnóstico autorizado de leitura, nunca escrito.

Leitura immutable exige ausência de journals ativos e pode ficar indisponível
conservadoramente durante escrita; indisponibilidade não significa fila vazia nem
permissão para reenviar. Status persistido não confirma processamento no YouTube.
Reconciliação continua individual, explícita e sem repetir o upload.

Homologação manual e integração HTTP/UI: consultar o checkpoint homônimo no Creator
OS. Abrir a fila, conferir a publicação já existente e seus eventos sem reenviar.
Verificar ausência de percentual quando não há medição. Testar preparação múltipla
somente com mídia/rascunhos de homologação autorizados; não confirmar publicação.
