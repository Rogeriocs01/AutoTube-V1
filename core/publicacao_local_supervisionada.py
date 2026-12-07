"""Piloto 04D: orquestra o motor/fila existentes; não é outro uploader.

Capacidade curta em memória, lease até o término, CAS nas duas transações.
Jobs locais continuam bloqueados para executor genérico, fila automática e retry.
"""
import hashlib
import hmac
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, NoReturn

from core.autorizacao_publicacao import EmissorAutorizacaoSupervisionada
from core.armazenamento_oauth import ErroConexao
from core.ingestao_local import _configuracao
from core.revisao_ingestao_local import _leitura
from core.snapshot_publicacao import calcular_fingerprint_snapshot, incluir_revisao_ingestao


def _erro(code) -> NoReturn:
    raise ErroConexao(code)


def _chave(intent):
    if not isinstance(intent, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', intent):
        _erro('invalid_publication_request')
    return 'creatoros-private:' + intent


def _binding(request):
    return {key: value for key, value in request.items() if key not in {'confirmed_at', 'expires_at'}}


def _validar_confirmacao(request):
    if (type(request) is not dict or set(request) != {'schema_version', 'intent_id', 'media_request',
            'project_id', 'channel_id', 'snapshot_fingerprint', 'confirmed', 'operator_id', 'confirmed_at', 'expires_at'}
            or type(request['schema_version']) is not int or request['schema_version'] != 1
            or request['confirmed'] is not True or not isinstance(request['operator_id'], str)
            or not re.fullmatch(r'[^\x00-\x1f]{1,128}', request['operator_id'])
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', str(request['channel_id']))):
        _erro('authorization_invalid')
    _chave(request['intent_id'])
    try:
        now = datetime.now(timezone.utc)
        start = datetime.fromisoformat(request['confirmed_at'])
        end = datetime.fromisoformat(request['expires_at'])
        if start.tzinfo is None or end.tzinfo is None or not start <= now < end or not 0 < (end - start).total_seconds() <= 60:
            _erro('authorization_expired')
        return max(1, int((end - now).total_seconds()))
    except (TypeError, ValueError):
        _erro('authorization_invalid')


class UploadLocalIncerto(RuntimeError):
    def __init__(self, youtube_id=None):
        self.youtube_id = youtube_id
        super().__init__('result_unknown')


@dataclass
class _PermissaoLocal:
    prepared: Any = field(repr=False)
    effective: dict = field(repr=False)
    parametros: dict
    emissor: Any = field(repr=False)
    autorizacao: Any = field(repr=False)
    request: dict = field(repr=False)
    client: Any = field(default=None, repr=False)
    active: bool = True
    acquired: bool = False


def validar_permissao_local(permit, conexao=None, conteudo_id=None, publicacao_id=None):
    if (type(permit) is not _PermissaoLocal or not permit.active
            or conteudo_id != permit.parametros['conteudo_id']):
        _erro('authorization_invalid')
    p = permit.parametros
    if p['privacidade'] != 'private' or p['plataforma'] != 'YOUTUBE' or p['agendado_para'] is not None:
        _erro('private_only')
    permit.emissor.validar_confirmacao(permit.autorizacao, p, permit.request['snapshot_fingerprint'])
    _validar_confirmacao(permit.request)
    if conexao is not None:
        row = conexao.execute('SELECT * FROM conteudos WHERE id=?', (conteudo_id,)).fetchone()
        metadata = conexao.execute('SELECT * FROM metadados WHERE conteudo_id=?', (conteudo_id,)).fetchone()
        if row is None or metadata is None or row['origem'] != 'CREATOR_OS_LOCAL_V1':
            _erro('snapshot_stale')
        snapshot = calcular_fingerprint_snapshot(incluir_revisao_ingestao(conexao, dict(row)), dict(metadata), p)
        if not hmac.compare_digest(snapshot, permit.request['snapshot_fingerprint']):
            _erro('snapshot_stale')
        duplicate = conexao.execute('''SELECT p.id FROM publicacoes p
            JOIN ingestoes_locais i ON i.conteudo_id=p.conteudo_id
            WHERE p.plataforma='YOUTUBE' AND p.canal_id=? AND p.id<>?
            AND (i.video_id=? OR i.media_sha256=?)
            AND (p.status IN ('AGUARDANDO','PROCESSANDO','PARCIAL','CONCLUIDO','RECONCILIACAO')
                 OR COALESCE(p.external_id,'')<>'') LIMIT 1''',
            (p['canal_id'], publicacao_id or '', permit.prepared.payload['video_id'],
             permit.prepared.payload['media']['sha256'])).fetchone()
        if duplicate:
            _erro('duplicate_publication')
        if publicacao_id is not None:
            record = conexao.execute('SELECT autorizacao_id FROM autorizacoes_publicacao_consumidas WHERE publicacao_id=?',
                                    (publicacao_id,)).fetchone()
            job = conexao.execute('SELECT * FROM publicacoes WHERE id=?', (publicacao_id,)).fetchone()
            if (not record or record['autorizacao_id'] != permit.autorizacao.autorizacao_id or not job
                    or job['conteudo_id'] != conteudo_id or job['canal_id'] != p['canal_id']
                    or job['privacidade'] != 'private' or job['plataforma'] != 'YOUTUBE'):
                _erro('authorization_mismatch')
    elif not permit.acquired:
        _erro('authorization_invalid')


class PublicacaoLocalSupervisionada:
    def __init__(self, servico=None, conexao=None):
        from core.servico_publicacao_db import ServicoPublicacaoDB
        self.servico = servico if servico is not None else ServicoPublicacaoDB()
        self.conexao = conexao

    def _connection(self):
        if self.conexao is None:
            from core.conexao_youtube import ConexaoYouTube
            self.conexao = ConexaoYouTube()
        return self.conexao

    def _record(self, intent):
        data, _ = _configuracao(verificar_disponibilidade_raizes=False)
        with _leitura(data) as conn:
            return conn.execute('SELECT * FROM idempotencia_solicitacao_publicacao WHERE chave=?', (_chave(intent),)).fetchone()

    def consultar(self, intent):
        from core.repositorio_publicacao import obter_publicacao, listar_etapas
        record = self._record(intent)
        if record is None:
            return {'schema_version': 1, 'found': False, 'intent_id': intent, 'status': 'NAO_ENCONTRADA',
                    'external_id': None, 'automatic_retry': False}
        job = obter_publicacao(record['publicacao_id'])
        if job is None:
            _erro('publication_not_found')
        steps = listar_etapas(record['publicacao_id'])
        progress = 100 if job.get('external_id') else 0
        if not progress:
            data, _ = _configuracao(verificar_disponibilidade_raizes=False)
            with _leitura(data) as conn:
                latest = conn.execute('''SELECT detalhes FROM historico_publicacao
                    WHERE publicacao_id=? AND etapa='UPLOAD' AND mensagem='Progresso do envio privado.'
                    ORDER BY id DESC LIMIT 1''', (job['id'],)).fetchone()
            if latest:
                try:
                    value = json.loads(latest['detalhes']).get('progress_percent')
                    if type(value) is int and 0 <= value <= 100:
                        progress = value
                except (ValueError, TypeError, AttributeError):
                    pass
        status = job['status']
        messages = {'CONCLUIDO': 'Vídeo enviado como privado. Confira o processamento no YouTube Studio.',
            'PROCESSANDO': 'Envio em andamento. Não repita a operação.',
            'RECONCILIACAO': 'Resultado incerto. Verifique o YouTube Studio e reconcilie; não envie novamente.',
            'PARCIAL': 'Vídeo recebido; uma etapa local ficou pendente. Não repita o envio.',
            'AGUARDANDO': 'Intenção persistida; execução não confirmada. Exige reconciliação, não novo envio.'}
        return {'schema_version': 1, 'found': True, 'intent_id': intent, 'job_id': job['id'], 'status': status,
            'external_id': job.get('external_id') or None, 'message': messages.get(status, 'Operação bloqueada; confira o histórico.'),
            'steps': [{'name': step['etapa'], 'status': step['status']} for step in steps],
            'progress_percent': progress, 'automatic_retry': False}

    def publicar(self, request):
        from core.pipeline import preparar_publicacao_local, processar_publicacao
        from core.repositorio_publicacao import criar_solicitacao_atomica, adquirir_execucao, finalizar_execucao_atomica
        _validar_confirmacao(request)
        previous = self._record(request['intent_id'])
        if previous:
            identity = json.loads(previous['identidade_solicitacao'])
            if identity.get('pilot_binding') != _binding(request):
                _erro('idempotency_conflict')
            return self.consultar(request['intent_id'])
        params: dict[str, Any] = dict(conteudo_id=request['media_request']['content_id'], canal_id=request['channel_id'],
                      privacidade='private', plataforma='YOUTUBE', prioridade=100, agendado_para=None)
        with preparar_publicacao_local(request['media_request'], params, execucao=True) as (prepared, effective):
            if prepared.payload['project_id'] != request['project_id'] or effective['binding']['snapshot_fingerprint'] != request['snapshot_fingerprint']:
                _erro('snapshot_stale')
            meta = prepared.payload['metadata']
            if meta['visibility'] != 'private':
                _erro('private_only')
            if type(meta.get('made_for_kids')) is not bool or not effective['ready_for_simulation']:
                _erro('metadata_invalid')
            if meta['playlist'] or meta['thumbnail']:
                _erro('optional_steps_unsupported')
            # Revalidate live identity/permissions before creating a request. No implicit OAuth.
            with self._connection().cliente_publicacao(request['project_id'], request['channel_id']) as client:
                ttl = _validar_confirmacao(request)
                emitter = EmissorAutorizacaoSupervisionada('creator-os-private-pilot')
                context = emitter.criar_contexto_operador(request['operator_id'])
                authorization = emitter.emitir(context, **params, snapshot_fingerprint=request['snapshot_fingerprint'],
                                              validade_segundos=ttl, _piloto_local=True)
                permit = _PermissaoLocal(prepared, effective, params, emitter, authorization, request, client)
                try:
                    identity = dict(params, max_tentativas=1, snapshot_esperado=request['snapshot_fingerprint'],
                                    autorizacao_id=authorization.autorizacao_id, pilot_binding=_binding(request))
                    created, recovered = criar_solicitacao_atomica(**params, max_tentativas=1,
                        chave_idempotencia=_chave(request['intent_id']), identidade_solicitacao=identity,
                        resultado_criacao={'sucesso': True, 'publicacao_id': None},
                        snapshot_esperado=request['snapshot_fingerprint'], autorizacao_auditoria=authorization.dados_auditoria(),
                        validar_autorizacao_transacional=lambda: emitter.validar_confirmacao(authorization, params, request['snapshot_fingerprint']),
                        permissao_local=permit)
                    if recovered:
                        return self.consultar(request['intent_id'])
                    job_id = created['publicacao_id']
                    adquirir_execucao(job_id, permissao_local=permit)
                    permit.acquired = True
                    stage_callback = self.servico.criar_callback_etapas(job_id)
                    def callback(etapa, status, mensagem=None, dados=None):
                        if etapa == 'UPLOAD' and status == 'PROCESSANDO' and dados and 'progress_percent' in dados:
                            from core.repositorio_publicacao import registrar_historico
                            registrar_historico(job_id, etapa=etapa, status=status,
                                mensagem='Progresso do envio privado.', detalhes=json.dumps(dados))
                        else:
                            stage_callback(etapa, status, mensagem, dados)
                    callback('PREPARACAO', 'CONCLUIDO', 'Mídia e snapshot validados sob proteção de leitura.')
                    for step in ('PLAYLIST', 'THUMBNAIL', 'DRIVE'):
                        callback(step, 'IGNORADO', 'Etapa não executada no piloto privado local.')
                    result = processar_publicacao(prepared.conteudo['id_legado'],
                        {'conteudo_id': params['conteudo_id']}, 'private', pedir_confirmacao=False,
                        callback_etapa=callback,
                        canal_id_solicitado=params['canal_id'], execucao_local=permit)
                    try:
                        if result.sucesso:
                            self.servico.finalizar_sucesso(job_id, result)
                        elif result.youtube_id:
                            self.servico.finalizar_parcial(job_id, result, 'Upload recebido; confirmação local incompleta.')
                        else:
                            self.servico.finalizar_reconciliacao(job_id, 'Resultado incerto; não repetir upload.')
                    except Exception:
                        # Preserve the receipt even when later local finalization failed.
                        finalizar_execucao_atomica(job_id, 'PARCIAL' if result.youtube_id else 'RECONCILIACAO',
                            'RECONCILIACAO', 'Confirmação local incompleta; não repetir upload.', external_id=result.youtube_id)
                    return self.consultar(request['intent_id'])
                finally:
                    permit.active = False

    def preparar(self, request):
        """Confirmação fresca para o canal remoto; sem OAuth, fila ou escrita."""
        from core.pipeline import preparar_publicacao_local
        if type(request) is not dict or set(request) != {'media_request', 'project_id', 'channel_id'}:
            _erro('invalid_publication_request')
        params = dict(conteudo_id=request['media_request']['content_id'], canal_id=request['channel_id'],
                      privacidade='private', plataforma='YOUTUBE', prioridade=100, agendado_para=None)
        with preparar_publicacao_local(request['media_request'], params) as (prepared, effective):
            metadata = prepared.payload['metadata']
            if prepared.payload['project_id'] != request['project_id']:
                _erro('identity_mismatch')
            if metadata['visibility'] != 'private':
                _erro('private_only')
            if type(metadata.get('made_for_kids')) is not bool or not effective['ready_for_simulation']:
                _erro('metadata_invalid')
            if metadata['playlist'] or metadata['thumbnail']:
                _erro('optional_steps_unsupported')
            return {'schema_version': 1, 'status': 'READY_PRIVATE',
                'snapshot_fingerprint': effective['binding']['snapshot_fingerprint'],
                'confirmation': {'channel_id': request['channel_id'], 'title': metadata['title'],
                    'video': prepared.conteudo['nome_arquivo'], 'visibility': 'private',
                    'made_for_kids': metadata['made_for_kids']}}

    def reconciliar(self, request):
        """Vínculo manual afirmativo de ID conhecido; nunca busca/infere ausência ou reenvia."""
        from core.repositorio_publicacao import finalizar_execucao_atomica
        if (type(request) is not dict or set(request) != {'intent_id', 'external_id', 'confirmed'}
                or request['confirmed'] is not True or not re.fullmatch(r'[A-Za-z0-9_-]{11}', str(request['external_id']))):
            _erro('confirmation_required')
        record = self._record(request['intent_id'])
        if record is None:
            _erro('publication_not_found')
        current = self.consultar(request['intent_id'])
        if current['status'] == 'CONCLUIDO':
            if current['external_id'] != request['external_id']:
                _erro('external_id_conflict')
            return current
        if current['status'] not in {'RECONCILIACAO', 'PARCIAL', 'PROCESSANDO', 'AGUARDANDO'}:
            _erro('reconciliation_required')
        if current['external_id'] and current['external_id'] != request['external_id']:
            _erro('external_id_conflict')
        binding = json.loads(record['identidade_solicitacao'])['pilot_binding']
        with self._connection().cliente_publicacao(binding['project_id'], binding['channel_id']) as client:
            response = client.videos().list(part='id,snippet,status', id=request['external_id']).execute(num_retries=0)
            items = response.get('items', [])
            if (len(items) != 1 or items[0].get('id') != request['external_id']
                    or items[0].get('snippet', {}).get('channelId') != binding['channel_id']
                    or items[0].get('status', {}).get('privacyStatus') != 'private'):
                _erro('reconciliation_mismatch')
        finalizar_execucao_atomica(current['job_id'], 'CONCLUIDO', 'RECONCILIACAO',
            'ID verificado e vinculado por confirmação manual; nenhum upload repetido.', external_id=request['external_id'])
        return self.consultar(request['intent_id'])
