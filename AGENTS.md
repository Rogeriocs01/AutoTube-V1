# AGENTS.md

## Objetivo

O AutoTube Development desenvolve e testa o pipeline de organização, preparação e publicação supervisionada de vídeos. Este repositório é a versão de desenvolvimento; qualquer operação real exige autorização explícita e separada.

## Estrutura principal

- `app.py` e `menu.py`: entradas da aplicação.
- `config.py`: caminhos e configurações locais não sensíveis.
- `core/database.py`: banco SQLite e esquema.
- `core/projetos.py`, `repositorio.py`, `metadados.py` e `pipeline.py`: domínio e preparação de conteúdo.
- `core/auth.py`, `drive.py` e `youtube.py`: integrações Google.
- `core/ia.py`: integração de IA.
- `core/interface_autotube.py`: interface pública.
- `core/*publicacao*`, `snapshot_publicacao.py` e `autorizacao_publicacao.py`: fila, autorização, idempotência, execução e segurança transacional.
- `ferramentas/`: utilitários operacionais; não são testes seguros por padrão.
- `tests/`: testes automatizados de segurança e autorização.
- `requirements.txt`: ambiente Python.
- `build_exe.ps1`: build opcional do executável.

## Limites absolutos

- Trabalhar exclusivamente no AutoTube Development.
- Nunca localizar, acessar, executar ou modificar o AutoTube Stable.
- Nunca acessar ou modificar o banco real em testes.
- Não publicar, agendar, enviar, baixar, renomear ou excluir vídeos sem autorização explícita para a operação exata.
- Não usar credenciais ou tokens reais em testes.
- Não copiar banco, credenciais, tokens OAuth ou sessões para Git ou NAS.
- Não modificar outros projetos, o NAS ou o GitHub sem aprovação.
- Não usar subagentes sem autorização.

## Segurança operacional

- Preservar alterações locais, dados e histórico Git. Verificar o estado Git antes de editar e não descartar trabalho preexistente.
- Tratar solicitação, aquisição de job, execução, retry e reconciliação como operações distintas.
- Nunca repetir automaticamente uma operação cujo resultado externo seja incerto.
- Não apagar `external_id`, reduzir tentativas ou contornar estados bloqueantes.
- Manter idempotência, snapshot verificável, autorização vinculada, auditoria, exclusão de concorrência e reconciliação.
- Em falha após possível upload, preferir bloqueio e reconciliação manual.
- Não executar scripts em `ferramentas/` sem inspecionar seus efeitos e obter autorização quando puderem tocar dados persistentes.
- Nunca exibir ou registrar segredos, tokens, conteúdo de credenciais ou respostas sensíveis.

## Execução e testes

- Testes locais, rápidos, offline e diretamente relacionados à tarefa são permitidos.
- Testes completos, pesados, com serviços externos ou dados reais exigem autorização explícita.
- Usar bancos SQLite temporários, diretórios temporários e credenciais falsas.
- Substituir chamadas ao Google, YouTube, Drive e OpenAI por mocks ou fakes nos testes.
- Não usar banco real para confirmar correções.
- Não iniciar build PyInstaller ou instalar ferramentas sem autorização.
- Python 3.14.5 é apenas o ambiente atualmente observado, não um requisito oficial definitivo. Se uma alteração depender de versão específica, registrar a dependência e propor sua formalização no manifesto.
- Para a suíte local, quando autorizada, usar PowerShell:

  ```powershell
  python -m unittest discover -s tests -v
  ```

## Portabilidade

- Não inserir caminhos pessoais ou letras de unidade no código.
- Preservar o comportamento relativo existente da pasta de dados e propor mudanças de configuração separadamente.
- Manter código e ambiente virtual em disco local.
- Não executar a aplicação nem o banco SQLite diretamente de compartilhamento do NAS.
- Não presumir acesso ao NAS ou ao PC de casa.
- Credenciais devem ser configuradas separadamente em cada computador por meio seguro e fora do controle de versão.

## Limites do Hermes

- Não ampliar o escopo para execução real, publicação ou migração de dados.
- Não usar subagentes, serviços externos ou dados reais sem autorização.
- Não executar `commit`, `push`, merge, rebase, reset destrutivo ou alteração de histórico sem pedido explícito.
- Se um teste ou comando puder tocar fila, banco, credenciais ou plataforma externa, interromper antes da execução e solicitar aprovação.

## Relatório de entrega

Produzir relatórios em português brasileiro por padrão e informar:

- arquivos alterados;
- contratos, estados e invariantes afetados;
- testes executados, banco temporário utilizado e resultados;
- confirmação de que AutoTube Stable, banco real e plataformas externas não foram acessados;
- efeitos externos autorizados, se existirem;
- limitações, riscos de concorrência e reconciliação;
- pendências e estado Git final.
