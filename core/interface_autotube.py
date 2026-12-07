"""
Interface oficial de integração do AutoTube com o ecossistema.

Camada fina: não contém regras de negócio, não acessa SQLite
nem executa o pipeline diretamente. As operações são delegadas
ao serviço interno correspondente, de publicação ou ingestão local.
"""

class InterfaceAutoTube:
    """Porta pública de integração do AutoTube."""

    def __init__(self, servico=None):
        self._servico_injetado = servico

    @property
    def _servico(self):
        # Ingestão local não importa pipeline, integrações ou logger.
        if self._servico_injetado is None:
            from core.servico_publicacao_db import servico_publicacao_db
            return servico_publicacao_db
        return self._servico_injetado

    def ingerir_conteudo_local(self, entrada):
        """Contrato v1 integrado: registra referência e metadados, nunca publica."""
        from core.ingestao_local import ingerir_conteudo_local
        return ingerir_conteudo_local(entrada)

    def registrar_projeto_local(self, projeto_id, nome):
        """Registro explícito local; não autentica nem verifica canal."""
        from core.ingestao_local import registrar_projeto_local
        return registrar_projeto_local(projeto_id, nome)

    def conexao_youtube(self, action, project_id, account=None, **parameters):
        """OAuth/identidade separados: status é passivo; demais ações explícitas, sem publicação."""
        from core.conexao_youtube import ConexaoYouTube
        return ConexaoYouTube().operar(action, project_id, account, **parameters)

    def consultar_ingestao_local(self, intent_id):
        """Consulta isolada somente leitura; não migra schema nem cria conteúdo."""
        from core.ingestao_local import consultar_ingestao_local
        return consultar_ingestao_local(intent_id)

    def monitorar_publicacoes(self, entrada):
        """Fila/histórico operacionais, somente leitura e sem carregar o motor."""
        from core.painel_publicacoes import consultar_publicacoes
        return consultar_publicacoes(entrada)

    def publicacao_local_supervisionada(self, action, entrada):
        """Piloto privado explícito; consulta nunca executa ou repete upload."""
        from core.publicacao_local_supervisionada import PublicacaoLocalSupervisionada
        service = PublicacaoLocalSupervisionada()
        if action == 'prepare':
            return service.preparar(entrada)
        if action == 'publish':
            return service.publicar(entrada)
        if action == 'status':
            return service.consultar(entrada['intent_id'])
        if action == 'reconcile':
            return service.reconciliar(entrada)
        raise ValueError('invalid_publication_action')

    def atualizar_ingestao_local(self, entrada):
        """Revisão explícita v1 de metadados, sem trocar mídia ou identidades."""
        from core.revisao_ingestao_local import atualizar_ingestao_local
        return atualizar_ingestao_local(entrada)

    def consultar_revisao_ingestao_local(self, intent_id, update_id=None):
        """Consulta somente leitura da versão corrente e de uma operação."""
        from core.revisao_ingestao_local import consultar_revisao_ingestao_local
        return consultar_revisao_ingestao_local(intent_id, update_id)

    def preparar_midia_local(self, entrada):
        """Valida a mídia da revisão corrente sem copiar, autorizar ou publicar."""
        from core.origem_midia import preparar_midia_local
        return preparar_midia_local(entrada)

    def solicitar_publicacao(
        self,
        conteudo_id,
        privacidade="private",
        canal_id=None,
        prioridade=100,
        plataforma="YOUTUBE",
        agendado_para=None,
        chave_idempotencia=None,
        snapshot_esperado=None,
    ):
        """Cria uma solicitação e a adiciona à fila. Não executa upload."""
        parametros = {
            "conteudo_id": conteudo_id,
            "privacidade": privacidade,
            "canal_id": canal_id,
            "prioridade": prioridade,
            "plataforma": plataforma,
            "agendado_para": agendado_para,
        }
        if chave_idempotencia is not None:
            parametros["chave_idempotencia"] = chave_idempotencia
        if snapshot_esperado is not None:
            parametros["snapshot_esperado"] = snapshot_esperado
        return self._servico.criar_solicitacao(**parametros)

    def previsualizar_publicacao(
        self,
        conteudo_id,
        privacidade="private",
        canal_id=None,
        prioridade=100,
        plataforma="YOUTUBE",
        agendado_para=None,
    ):
        """Avalia elegibilidade local sem criar ou executar publicação."""
        return self._servico.previsualizar_publicacao(
            conteudo_id=conteudo_id,
            privacidade=privacidade,
            canal_id=canal_id,
            prioridade=prioridade,
            plataforma=plataforma,
            agendado_para=agendado_para,
        )

    def solicitar_publicacao_supervisionada(
        self,
        autorizacao,
        conteudo_id,
        privacidade="private",
        canal_id=None,
        prioridade=100,
        plataforma="YOUTUBE",
        agendado_para=None,
        chave_idempotencia=None,
        snapshot_esperado=None,
    ):
        """Cria solicitação auditada; não autoriza execução ou upload."""

        return self._servico.criar_solicitacao_supervisionada(
            autorizacao=autorizacao,
            conteudo_id=conteudo_id,
            privacidade=privacidade,
            canal_id=canal_id,
            prioridade=prioridade,
            plataforma=plataforma,
            agendado_para=agendado_para,
            chave_idempotencia=chave_idempotencia,
            snapshot_esperado=snapshot_esperado,
        )

    def consultar_proximo_job(self):
        """Consulta o próximo job aguardando. Somente leitura."""
        return self._servico.consultar_proximo_job()

    def consultar_solicitacao_supervisionada(self, chave_idempotencia):
        """Recupera por idempotência sem criar ou executar publicação."""
        return self._servico.consultar_solicitacao_supervisionada(
            chave_idempotencia
        )

    def obter_job(self, job_id):
        """Consulta um job específico. Somente leitura."""
        return self._servico.obter_job(job_id)

    def executar_job(self, job_id):
        """
        Executa um job existente.

        ATENÇÃO: esta operação pode realizar uma publicação real.
        """
        return self._servico.executar_job(job_id)

    def obter_resultado(self, publicacao_id):
        """Consulta o estado e o resultado atual de uma publicação."""
        return self._servico.obter_resultado(publicacao_id)

    def listar_eventos(self, publicacao_id):
        """Consulta os eventos registrados para uma publicação."""
        return self._servico.listar_eventos(publicacao_id)


interface_autotube = InterfaceAutoTube()
