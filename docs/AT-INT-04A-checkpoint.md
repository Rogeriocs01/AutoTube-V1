# AT-INT-04A — Origem local/NAS e preparação segura da mídia

## Estado e bases preservadas

Entrega local em 2026-12-03. AutoTube: `feature/creator-os-integration`,
HEAD `c9c41e1`. Creator OS: `master`, HEAD `49277ea`.
Sem commit/push; alterações desta missão permanecem nos worktrees.
AT-INT-03B.4 é uma entrega anterior, informada como homologada/publicada.
Foram consultados os checkpoints .2/.3/.4 e contratos públicos existentes.

Contrato novo completo: `docs/preparacao-midia-local-v1.md`.
Checkpoint integrado e homologação: `docs/AT-INT-04A-checkpoint.md` no Creator OS.

## Arquitetura e invariantes

- Reutiliza ingestão/revisões, resolução de raízes, verificação de handles,
  serviço de publicação, snapshots, repositório transacional e pipeline existentes.
  Não há segundo motor nem adaptação de upload local liberada.
- `InterfaceAutoTube.preparar_midia_local(entrada)` recebe schema 1,
  `content_id`, `expected_revision`, `expected_fingerprint`, sem caminho arbitrário.
- Resolve a mídia do ledger corrente, valida projeção, projeto ativo, revisão,
  fingerprint, caminho autorizado, arquivo regular, tamanho, SHA-256 e estabilidade.
- `LOCAL_FILE` e `NAS_FILE` são diferenciados pelo tipo da unidade Windows;
  UNC/mapeamento remoto são tratados sem descobrir ou autorizar novas raízes.
- Reparse points são recusados por handles; lease protege a folha contra escrita,
  rename e exclusão. A leitura da classe real `MediaFileUpload` sob lease foi
  exercitada apenas em memória/arquivo sintético, sem cliente ou requisição remota.
- **Sem staging**: o uploader admite leitura do arquivo protegido; não se cria
  cópia permanente/temporária, resíduo, limpeza ou fallback automático. Caminho
  original não entra no mecanismo legado de limpeza. Não se provou SMB real.
- Evidência `MEDIA_VALIDATED` vincula identidades, revisão/fingerprint correntes,
  referência de mídia e hash da evidência. É observação, não lease persistente.
- Prévia existente dispensa ID legado/Drive apenas para mídia local, inclui
  `preparacao_midia` e snapshot coerente. Falhas retornam `MEDIA_CHANGED` ou
  `MEDIA_UNAVAILABLE`, sem snapshot reutilizável. Local permanece inelegível.
- Emissão de autorização do namespace ingerido, solicitação direta/supervisionada,
  aquisição de execução, pipeline e reparo/movimentação Drive continuam bloqueados
  por `local_execution_blocked`. Conflitos idempotentes/snapshots preservam
  precedência; não se apagam históricos nem se reduzem tentativas.
- Drive legado preserva IDs, validação, download, snapshots e autorização antigos.
  Nenhuma identidade, mídia, projeto ou destino ingerido é substituído.

## Arquivos alterados/criados

- `core/origem_midia.py` (novo).
- `core/ingestao_local.py`.
- `core/interface_autotube.py`.
- `core/servico_publicacao_db.py`.
- `core/pipeline.py`.
- `core/repositorio_publicacao.py`.
- `core/autorizacao_publicacao.py`.
- `tests/test_origem_midia.py` (novo).
- `docs/ingestao-local-v1.md` (referência ao contrato separado).
- `docs/preparacao-midia-local-v1.md` (novo).
- `docs/AT-INT-04A-checkpoint.md` (este arquivo, novo).

## Testes e evidências

Bateria focada: **80 testes, OK, 12.914 s**.

```text
.venv/Scripts/python.exe -B -m unittest tests.test_origem_midia tests.test_ingestao_local tests.test_revisao_ingestao_local tests.test_autorizacao_supervisionada tests.test_seguranca_operacional.PrevisualizacaoOficialTests tests.test_seguranca_operacional.SnapshotPublicacaoTests -q
```

Inclui resolução local/NAS simulada, ausência/alteração/indisponibilidade,
raiz não autorizada/junction, integridade e identidade, leitura do uploader sob
lease, escrita/rename impedidos, invalidação por revisão, prévia sem Drive,
reparo/pipeline bloqueados, solicitação direta e aquisição recusadas,
compatibilidade legada, idempotência e autorização/snapshots anteriores.

Creator: **81 testes, OK, 80.930 s**, com worker real isolado e JS/HTTP em porta
efêmera. AST dos 13 arquivos Python novos/alterados, checks JS e
`git diff --check` aprovados. A última modificação do teste de leitura do uploader
também passou na bateria AutoTube acima e na checagem de sintaxe do editor.

Bancos exclusivamente temporários sob scratch local canônico; mídia sintética,
NAS simulado, credenciais falsas e integrações mockadas. Testes de bloqueio
preservam publicações/filas sintéticas preexistentes; regressões legadas podem
criar solicitações somente nas próprias fixtures. Nenhum job, autorização,
publicação ou operação real foi criado. Preparação direta preservou bytes do
SQLite e do original; prévia declara efeitos zero.

## Limites, concorrência e reconciliação

Sem NAS real ou homologação do vídeo real nesta missão. Garantias de handle,
ACLs e disponibilidade precisam ser confirmadas pelo operador no ambiente alvo.
Não se afirma suporte POSIX nem continuidade de disponibilidade após fechar
handles. Execução futura exige nova validação e lease durante todo o consumo;
a evidência sozinha não autoriza execução. Se o ambiente exigir staging, não há
fallback automático: interromper e obter escopo/autorização próprios.

Não existe transação distribuída Creator/AutoTube/arquivo. Mudanças de head,
prova, configuração ou mídia invalidam a evidência/cache; resultado incerto ou
conflitante continua exigindo consulta/reconciliação oficial. Não repetir upload
ou criar outra intenção para contornar bloqueios.

AutoTube Stable, bancos operacionais, NAS real, credenciais e APIs externas não
foram acessados. Nenhum launcher/configuração global, branch estável, GitHub ou
porta 8768 foi alterado/utilizado. Sem instalações ou subagentes; não iniciadas
AT-INT-04B/04C/04D ou outras plataformas. Nenhum efeito externo real autorizado.

Telemetria restrita aos resultados/durações de testes e evidências locais;
tokens, custo e métricas de runtime real não foram disponibilizados. Nenhuma
chamada adicional ao modelo para calcular métricas. Pendência: homologação
supervisionada, somente leitura/prévia, com o conteúdo já integrado na revisão 11.
