# AT-INT-04C — autenticação e identidade do canal YouTube

Data: 2026-12-04. Implementação offline concluída; conexão real reservada à homologação explícita do operador.
Base: `feature/creator-os-integration`, HEAD `2aba379`, inicialmente limpa. Sem commit/push.
MEDIUM solicitado; nível efetivo não exposto/não confirmado. Nenhuma configuração global do Hermes alterada.

## Reaproveitamento

`core/auth.py` reaproveita `InstalledAppFlow`, `Credentials` e `Request` já instalados. O adaptador `OAuthYouTubeInstalado` separa as primitivas de conectar/restaurar/renovar/ler, sem criar outro protocolo OAuth. `core/youtube.py:criar_cliente_youtube` compartilha o cliente Google existente, recebendo credenciais explicitamente.

Não se reutiliza a persistência plaintext/implícita do caminho legado: não há leitura automática de tokens existentes, projeto ativo, histórico ou credenciais do Stable. O caminho legado Drive/uploader mantém compatibilidade; as alterações de identidade e classificação desta missão atendem ao ambiente isolado e à ingestão local/Creator OS.

`InterfaceAutoTube.conexao_youtube(action, project_id, account=None, **parameters)` é a porta pública nova. O Creator a executa exclusivamente no worker OAuth dedicado, com Python/cwd deste repositório e raiz isolada antes dos imports. O processo pai não recebe segredos nem lê SQLite AutoTube. A porta não chama publicação, fila ou criação de conteúdo remoto.

## Contrato e identidade

Ações distintas: `status`, `connect`, `reconnect`, `verify`, `refresh`, `confirm_identity`, `disconnect`, `catalogs`.

- `status` lê estado local, não instancia o backend OAuth, não abre navegador, consulta Google, renova ou persiste tokens. Identidade expirada não aparece como verificada.
- `connect`/`reconnect` exigem `confirmed is True`. Cliente Desktop, PKCE, loopback `127.0.0.1` com porta dinâmica, consentimento e seleção de conta explícitos, acesso offline; sem mensagens contendo URL/código. O callback tem timeout de 120 s; o worker pai reserva 180 s, sem herdar o timeout curto da prévia.
- O estado `connecting` é persistido antes da abertura OAuth. Interrupção não vira sucesso nem dispara outra autenticação. A recuperação pede reconexão explícita.
- `verify` consulta `channels.list(mine=true)` e exige uma identidade remota válida/única. Resultado múltiplo/ausente bloqueia; o operador deve selecionar a conta/canal correto no Google, incluindo Brand Accounts.
- Primeiro vínculo exige confirmação da identidade apresentada, com nonce por conta e nova leitura antes de fixar o ID remoto esperado. ID local, nome e histórico não bastam. Alteração da apresentação invalida a confirmação antiga.
- O ID remoto esperado é fixado no documento do projeto. Divergência bloqueia; não há substituição silenciosa nem comando nesta missão para apagar esse vínculo. Renomear um canal não troca sua identidade remota.
- Tokens ficam separados por alias de conta dentro do projeto. A conta ativa é escolhida por operação explícita; desassociar não troca silenciosamente para outra conta. `disconnect` confirmado remove a associação/token local daquela conta, preserva o destino esperado e não revoga consentimento no Google.
- Renovação explícita ou necessária para uma verificação ativa ocorre sob lock. Estado passivo nunca renova. Revogação/401 exige reconexão; falta de permissão e indisponibilidade/cota são distintas. Não há retry OAuth automático.

DTO `schema_version=1`: estado/mensagem, canal remoto e vínculo, flags de identidade, origem/disponibilidade dos catálogos, permissões/capacidades e telemetria segura. Sem tokens, refresh tokens, client secrets, códigos OAuth, corpo HTTP ou exceção SDK. `verification_id` é nonce de confirmação, não segredo OAuth. `authorization_allowed`, `execution_allowed`, `publication_created`, `queue_created` ficam **false**.

A identidade em cache vale por até 15 minutos e não é prova atemporal. `Salvar e preparar publicação` verifica remotamente conexões existentes sem iniciar OAuth. Confirmação autenticada é separada do compilador offline, cujos flags permanecem falsos. `completed` do FLOW refere-se à preparação local; `authenticated_preparation_completed` e `authentication_blockers` descrevem a etapa de identidade. Autenticação nunca cria autorização de publicação.

## Proteção das credenciais

- Raiz única: `%LOCALAPPDATA%/AutoTube-Integration/oauth-youtube`, em disco local fixo; rejeita raiz divergente, UNC, unidade remota e links/reparse points. Não há fallback para arquivo legado.
- DPAPI no contexto do usuário Windows, entropia vinculada a projeto/tipo, DACL protegida para o usuário atual, nomes de arquivo derivados do projeto, temp criptografado + flush/fsync + replace atômico.
- Lock Windows por projeto cobre leitura/alteração/renovação, inclusive refresh interno do cliente. Escritores concorrentes recebem bloqueio, sem repetição automática. O estado anterior sobrevive à falha de replace.
- Worker captura/descarta stdout/stderr/logs das bibliotecas e nega SQLite. Pai valida contrato e campos aninhados antes de retornar ao HTTP. Arquivos do cofre, credenciais e tokens ficam fora do Git; não são copiados ao NAS.
- DPAPI não é defesa contra malware no mesmo usuário ou administrador com controle da máquina. Backup/portabilidade de credenciais não foi implementado. Configuração é separada em cada computador; não copiar o cofre entre usuários.

## Permissões mínimas e capacidades

Nesta missão solicita-se somente `https://www.googleapis.com/auth/youtube.readonly`.

| Operação | Escopo/condição |
|---|---|
| Identidade e playlists próprias | `youtube.readonly` |
| Categorias por região | Nenhum escopo adicional; usa o cliente já autenticado |
| Futuro `videos.insert` | `youtube.upload` ou escopo mais amplo aceito pelo método |
| Futuro `thumbnails.set` | `youtube.upload` também é aceito; depende da conta/recurso |
| Futuro `playlistItems.insert` | `youtube.force-ssl` ou `youtube`; **não** presumir cobertura por `youtube.upload` |

Nenhum escopo de escrita é solicitado antecipadamente. Concessões reportadas pelo SDK são separadas de capacidades efetivamente verificadas. Upload fica `not_enabled`; thumbnails e auditoria Cloud ficam `unknown`. `longUploadsStatus`, quando retornado, é apenas um sinal da conta, não autorização de envio.

### Políticas atuais verificadas em documentação oficial

- A revisão de **2 de novembro de 2026** removeu a antiga restrição automática de visualização privada para uploads de projetos API não verificados. Não depender dessa regra antiga: o padrão privado continua explícito na aplicação, e toda execução segue bloqueada. Situação de auditoria, quotas e consentimento OAuth deste projeto específico não foi consultada.
- Desde **3 de novembro de 2026**, a API documenta thumbnails de Shorts após conclusão do processamento, com atualização do recurso de thumbnails. Não afirmar que a API nunca suporta Shorts. Capacidade da conta e aplicação real não foram homologadas; não há gravação nesta missão. O limite local conservador de ingestão de imagem permanece 2 MiB, não uma alegação de limite geral da API.
- Verificação da tela de consentimento OAuth, modo de teste/usuários de teste e eventuais restrições de acesso/quotas são assuntos distintos do vínculo do canal; precisam ser conferidos pelo operador no projeto Cloud correto.

## Categorias, playlists e metadados

Consultas são somente leitura, paginadas e sem retry indiscriminado. Categorias usam `regionCode` explícito e apenas itens declarados atribuíveis; resposta incompleta não vira lista vazia. Playlists mantêm IDs reais e nomes apresentados. Falha guarda cache com `available=false`/origem identificada; ausência de resposta não prova ausência de recursos. Catálogos vencidos são renovados em operação ativa, nunca no status passivo. Região ausente mantém categorias offline claramente identificadas.

A UI conserva o catálogo offline parcial homologado e desabilita categorias remotas fora desse contrato. Não há ampliação silenciosa do compilador. Nome de playlist não é promovido a ID; a prévia offline continua pedindo validação remota independente antes de qualquer uso futuro.

`metadata.made_for_kids` é extensão opcional: booleano ou `null`. Booleanos propagam literalmente para `status.selfDeclaredMadeForKids`; ausência/`null` omite a propriedade e mantém decisão pendente. Não há conversão de strings/inteiros nem migração de rascunhos. O envelope v1 mantém política etária por campo explícita; fingerprints incluem a decisão e a revisão usa CAS existente. Prévias antigas são refeitas pelo comando único, não por sequência manual de ingestão. Contratos atualizados em `docs/ingestao-local-v1.md` e `docs/metadados-efetivos-v1.md`.

## Procedimento mínimo — somente para homologação futura autorizada

1. No projeto Google Cloud controlado pelo operador, habilitar YouTube Data API v3, configurar consentimento/audiência e testador quando aplicável, criar cliente OAuth **Desktop**. Baixar o JSON em diretório local seguro, fora dos repositórios/NAS. Não usar arquivos do Stable nem enviar segredos ao chat.
2. No diretório deste checkout, importar esse arquivo uma vez para o projeto operacional já associado. PowerShell; substituir apenas os dois placeholders por valores conferidos localmente:

```powershell
$env:AUTOTUBE_DATA_ROOT = Join-Path $env:LOCALAPPDATA 'AutoTube-Integration'
& '.\.venv\Scripts\python.exe' -B -m core.configurar_oauth_youtube '<projeto operacional já associado>' '<arquivo Desktop local fora do Git>'
```

A CLI apenas protege a configuração; não autentica, consulta plataforma, abre banco ou publica. Proteger/remover o download original segundo o procedimento local, sem copiar para Git/NAS.

3. Após aprovar a ativação do backend atualizado pelo procedimento existente, abrir a preparação no Creator OS, usar **Conectar YouTube**, selecionar a conta/canal e conferir a identidade remota em Avançado antes da confirmação explícita. Sem marcador de capacidade no backend, a interface recusa a nova operação, sem reiniciar o servidor por conta própria.
4. Escolher o público de cada vídeo e usar **Salvar e preparar publicação**. Conferir identidade, região, categorias/playlists, visibilidade privada e resultado consolidado. Verificar que publicar/agendar/autorização continuam indisponíveis. Não testar upload nesta homologação de conexão.

## Testes e verificações

Última rodada AutoTube: **35 testes aprovados em 6,996 s**:

```text
.venv/Scripts/python.exe -B -X utf8 -m unittest tests.test_conexao_youtube tests.test_metadados_efetivos -q
```

SQLite, arquivos, cliente Desktop e tokens exclusivamente sintéticos em diretórios temporários sob scratch Hermes; `LOCALAPPDATA`/`AUTOTUBE_DATA_ROOT` definidos antes dos imports. Nenhum banco operacional real. DPAPI/ACL/locking exercitados no Windows com sentinelas falsas. SDK instalado inspecionado/construído apenas com cliente falso e sem abrir OAuth; consultas/uploader usam mocks/fakes. A mensagem `fixture-video` é resultado do cliente falso, não upload real.

Cobertura: desconectado/passivo sem gravação, proteção/atomicidade/lock, raiz/unidade remota simulada, conexão/primeira confirmação/divergência, expiração/renovação/revogação, escopos insuficientes, múltiplos canais, isolamento/conta ativa/desassociação, cache/catálogos, categorias atribuíveis, paginação e erros SDK, público true/false/ausente/inválido, propagação/contrato/snapshot e bloqueios existentes. Creator tem 14 testes focados aprovados, detalhados em seu checkpoint. Não se repetiram baterias completas das missões homologadas.

AST Python, sintaxe JS/CJS, estrutura HTML e `git diff --check` verificados. Telemetria disponível: resultados/duração dos testes; contadores/duração/horário seguros de conexão e tentativas/duração do FLOW. Tokens/custo do modelo e nível efetivo indisponíveis; sem chamadas extras ao modelo para medição.

## Arquivos desta missão

- `.gitignore`
- `core/armazenamento_oauth.py`
- `core/auth.py`
- `core/conexao_youtube.py`
- `core/configurar_oauth_youtube.py`
- `core/ingestao_local.py`
- `core/interface_autotube.py`
- `core/metadados_efetivos.py`
- `core/youtube.py`
- `tests/test_conexao_youtube.py`
- `tests/test_configurar_oauth_youtube.py`
- `tests/test_metadados_efetivos.py`
- `docs/ingestao-local-v1.md`
- `docs/metadados-efetivos-v1.md`
- `docs/AT-INT-04C-checkpoint.md`

## Fontes primárias consultadas

- OAuth instalado/loopback/PKCE: `https://developers.google.com/identity/protocols/oauth2/native-app`
- Identidade: `https://developers.google.com/youtube/v3/docs/channels/list`
- Categorias: `https://developers.google.com/youtube/v3/docs/videoCategories/list`
- Playlists: `https://developers.google.com/youtube/v3/docs/playlists/list`
- Escopos futuros: `https://developers.google.com/youtube/v3/docs/videos/insert`, `https://developers.google.com/youtube/v3/docs/playlistItems/insert`, `https://developers.google.com/youtube/v3/docs/thumbnails/set`
- Atualizações de política/API: `https://developers.google.com/youtube/data/revision_history`
- Interface Studio/Shorts (não confundir com a capacidade atual da API): `https://support.google.com/youtube/answer/72431`
- DPAPI: `https://learn.microsoft.com/en-us/windows/win32/api/wincrypt/nf-wincrypt-cryptprotectdata`

## Segurança e estado final

Stable, banco real, mídia real do NAS e APIs autenticadas Google/YouTube/Drive/OpenAI não acessados. Só documentação pública consultada. Nenhum OAuth real, upload, conteúdo remoto novo, job real, instalação, conector/MCP, subagente, mudança de launcher/configuração global ou uso da porta 8768 nos testes. Servidor oficial não interrompido/reiniciado. AT-INT-04D e UX-FINAL-01 não iniciadas.

Persistem bloqueios de execução, idempotência, snapshot, ledger/CAS e reconciliação. Resultado incerto não é reenviado automaticamente. Não se verificou aceitação real pelo Google nem capacidade da conta para escrita; isso permanece para homologação supervisionada. Git com alterações locais desta missão, HEAD/base preservados, sem commit/push. Encerramento após entrega; nenhuma operação real fica agendada.

## FIX-01 / BUG-006 — diagnóstico seguro da importação

LOW solicitado; nível efetivo indisponível. Nenhuma configuração global alterada.

### Causa e investigação

A falha real de importação relatada pelo operador **não foi reproduzida** com dados sintéticos. `yt-rogeriosouzatech` é aceito por `_id` sem qualquer alteração de regex. A CLI original retornou 0 em subprocesso com esse identificador e cliente Desktop fictício, usando DPAPI, ACL e lock reais do Windows em diretório temporário. Isso não comprova as condições do arquivo, perfil ou cofre operacional, que não foram acessados.

Defeito confirmado: o importador ocultava todas as causas com uma mensagem única; o cofre também descartava a origem de falhas DPAPI/ACL/armazenamento. Não se atribui a falha real a uma dessas causas sem o novo diagnóstico. `ConexaoYouTube.configurar_cliente` e sua validação Desktop foram inspecionados e mantidos: somente configuração `installed`, client ID compatível, segredo não vazio e endpoints oficiais aceitos.

### Correção e invariantes

- CLI valida identificador e ambiente antes de ler o arquivo; mantém limite de 65536 bytes, UTF-8/BOM, recusa de symlink, validação Desktop e ausência de OAuth/banco.
- Diagnósticos estáticos com código, etapa e orientação: `invalid_project_id`, `isolated_environment_required`, `unsafe_storage_path`, `file_not_found`, `invalid_file`, `file_permission_denied`, `desktop_client_required`, `dpapi_failed`, `acl_failed`, `storage_permission_denied`, `storage_failed`, `unexpected_error`; concorrência permanece `connection_busy`.
- Não imprime valores dos argumentos, caminhos do arquivo, JSON, segredos, códigos OAuth, stdout de `whoami` ou exceções brutas. Código desconhecido vira `unexpected_error`.
- Cofre preserva o código público `secure_storage_unavailable` e acrescenta somente diagnóstico interno seguro. Falhas específicas não são apagadas pelo tratamento genérico de `salvar`. Formato criptografado, entropia, escopo DPAPI, DACL restrita, exclusão por lock, replace atômico e recusas de ambiente/reparse points permanecem iguais. Nenhum fallback inseguro ou retry automático.
- Arquivos deste FIX: `core/configurar_oauth_youtube.py`, `core/armazenamento_oauth.py`, novo `tests/test_configurar_oauth_youtube.py` e este checkpoint. Demais alterações locais da AT-INT-04C preservadas.

### Testes estritamente relacionados

RED observado para ausência de diagnósticos na CLI e perda da origem de falhas no cofre; depois GREEN. Rodada final: **17 testes aprovados em 1,437 s** (13 do importador e 4 regressões do cofre):

```text
.venv/Scripts/python.exe -B -X utf8 -m unittest tests.test_configurar_oauth_youtube tests.test_conexao_youtube.CofreTests -v
```

Fixtures inteiramente sintéticas sob scratch Hermes, com `LOCALAPPDATA` e `AUTOTUBE_DATA_ROOT` temporários. Nenhum SQLite utilizado ou criado. Casos: CLI real em subprocesso (sucesso/falha), ID válido/inválido, ambiente, arquivo ausente/inválido, formato web versus Desktop/endpoints, permissões de leitura, falhas nativas DPAPI/ACL, SID inválido, lock ocupado, reparse point simulado, erros inesperados e preservação byte a byte do cliente anterior após falha. Sentinelas de segredo/exceção não aparecem na saída. Proteção/round-trip DPAPI, atomicidade, isolamento e exclusão do cofre novamente aprovados.

### Repetição manual pelo operador

No PowerShell, dentro deste checkout:

```powershell
$env:AUTOTUBE_DATA_ROOT = Join-Path $env:LOCALAPPDATA 'AutoTube-Integration'
& '.\.venv\Scripts\python.exe' -B -m core.configurar_oauth_youtube 'yt-rogeriosouzatech' "$env:USERPROFILE\Downloads\creator-os-oauth.json"
$LASTEXITCODE
```

Se persistir a falha, informar somente código entre colchetes, etapa e retorno; não enviar arquivo, conteúdo ou exceções. A repetição real não foi executada nesta correção. Importação não inicia OAuth.

Restrições preservadas: JSON real não aberto/importado, cofre e banco operacionais não acessados, Stable/NAS/plataformas externas não acessados; nenhum OAuth, upload, instalação, reinício do Creator OS ou alteração de launcher. Branch `feature/creator-os-integration`, HEAD `2aba379`, alterações locais não publicadas; sem commit/push. A homologação real continua pendente.
