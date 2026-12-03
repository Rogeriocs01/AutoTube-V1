"""Revisão explícita de metadados v1. Ledger inicial imutável; histórico aditivo."""
import hashlib
import json
import re
import sqlite3
from contextlib import ExitStack, contextmanager
from pathlib import Path

from core import database
from core.ingestao_local import (
    ErroIngestaoLocal, _configuracao, _contrato, _erro, _fingerprint,
    _fixar_caminho, _id, _json, _objeto, _registro_fingerprint, _transacao, _verificar,
)


IDENTIDADES = ('schema_version', 'intent_id', 'video_id', 'video_revision', 'project_id', 'media')


def _contrato_atualizacao(entrada):
    _objeto(entrada, 'schema_version update_id content_id expected_revision expected_fingerprint content')
    if type(entrada['schema_version']) is not int or entrada['schema_version'] != 1:
        _erro('contract_invalid')
    _id(entrada['content_id'])
    if type(entrada['expected_revision']) is not int or not 0 < entrada['expected_revision'] < 2**63:
        _erro('contract_invalid')
    if not isinstance(entrada['expected_fingerprint'], str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', entrada['expected_fingerprint']):
        _erro('contract_invalid')
    payload = _contrato(entrada['content'])
    body = {k: v for k, v in entrada.items() if k != 'update_id'}
    if entrada['update_id'] != 'upd_' + _fingerprint(body).split(':')[1]:
        _erro('contract_invalid')
    return json.loads(_json(dict(entrada, content=payload)))


def _existe(conn, tabela):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabela,)).fetchone() is not None


def _original(conn, intent_id):
    row = conn.execute('SELECT * FROM ingestoes_locais WHERE intent_id=?', (intent_id,)).fetchone() if _existe(conn, 'ingestoes_locais') else None
    if row is None:
        _erro('ingestion_required')
    return row


def _corrente(conn, original):
    """Valida a cadeia inteira e sua projeção; nunca aceita drift como ausência."""
    try:
        payload = _contrato(json.loads(original['payload_json']))
        result = json.loads(original['resultado_json'])
        content_id = 'creatoros_' + hashlib.sha256(payload['intent_id'].encode('utf-8')).hexdigest()
        if (original['conteudo_id'] != content_id or result['content_id'] != content_id
                or original['intent_id'] != payload['intent_id']
                or type(result.get('schema_version')) is not int or result['schema_version'] != 1
                or result.get('status') != 'INGESTED_LOCAL'
                or type(result.get('intent_revision')) is not int or type(result.get('video_revision')) is not int
                or original['intent_revision'] != payload['intent_revision']
                or original['video_id'] != payload['video_id'] or original['video_revision'] != payload['video_revision']
                or original['projeto_id'] != payload['project_id']
                or original['media_sha256'] != payload['media']['sha256']
                or original['media_root_id'] != payload['media']['root_id']
                or original['media_relative_path'] != payload['media']['relative_path']
                or original['fingerprint'] != _fingerprint(payload)
                or any(result.get(k) != payload[k] for k in (*IDENTIDADES[1:], 'intent_revision', 'metadata'))
                or result['fingerprint'] != original['fingerprint']
                or any(result.get(k) is not False for k in ('publication_allowed', 'execution_allowed', 'publication_created', 'queue_created', 'channel_verified'))):
            _erro('record_drift')
        record_fp = original['registro_fingerprint']
        revisions = conn.execute('SELECT * FROM revisoes_ingestao_local WHERE intent_id=? ORDER BY intent_revision', (original['intent_id'],)).fetchall() if _existe(conn, 'revisoes_ingestao_local') else []
        for revision in revisions:
            request = _contrato_atualizacao(json.loads(revision['request_json']))
            updated = request['content']
            operation = json.loads(revision['resultado_json'])
            if (request['content_id'] != content_id or request['update_id'] != revision['update_id']
                    or request['expected_revision'] != payload['intent_revision']
                    or request['expected_fingerprint'] != _fingerprint(payload)
                    or revision['request_fingerprint'] != _fingerprint(request)
                    or revision['intent_revision'] != updated['intent_revision']
                    or updated['intent_revision'] <= payload['intent_revision']
                    or any(updated[k] != payload[k] for k in IDENTIDADES)
                    or operation != _resultado(request, result)):
                _erro('record_drift')
            payload, result, record_fp = updated, operation['current'], revision['registro_fingerprint']
        if record_fp != _registro_fingerprint(conn, content_id):
            _erro('record_drift')
        return payload, result
    except (ValueError, KeyError, TypeError):
        raise ErroIngestaoLocal('record_drift') from None


def _resultado(request, anterior):
    payload = request['content']
    current = dict(anterior, intent_revision=payload['intent_revision'], metadata=payload['metadata'], fingerprint=_fingerprint(payload))
    return {'schema_version': 1, 'status': 'UPDATED_LOCAL', 'update_id': request['update_id'],
            'request_fingerprint': _fingerprint(request), 'previous_revision': request['expected_revision'],
            'previous_fingerprint': request['expected_fingerprint'], 'current': current,
            'snapshots_invalidated': True, 'publication_created': False, 'queue_created': False}


def _bloqueio(conn, content_id, project_id):
    project = conn.execute('SELECT ativo FROM projetos WHERE id=?', (project_id,)).fetchone()
    if project is None or project['ativo'] != 1:
        return 'project_unavailable'
    if conn.execute('SELECT 1 FROM publicacoes WHERE conteudo_id=?', (content_id,)).fetchone():
        return 'publication_operation_exists'
    if conn.execute('SELECT 1 FROM autorizacoes_publicacao_consumidas WHERE conteudo_id=?', (content_id,)).fetchone():
        return 'publication_operation_exists'
    # Operação órfã não permite concluir com segurança a que conteúdo pertence.
    for table in ('fila_publicacao', 'etapas_publicacao', 'historico_publicacao',
                  'idempotencia_solicitacao_publicacao', 'solicitacoes_publicacao_supervisionadas',
                  'autorizacoes_publicacao_consumidas'):
        if conn.execute(f'''SELECT 1 FROM {table} AS o LEFT JOIN publicacoes AS p
                            ON p.id=o.publicacao_id WHERE p.id IS NULL LIMIT 1''').fetchone():
            return 'publication_state_unknown'
    return None


def atualizar_ingestao_local(entrada):
    request = _contrato_atualizacao(entrada)
    payload = request['content']
    data, roots = _configuracao()
    with ExitStack() as stack:
        stack.enter_context(_verificar(payload['media'], roots))
        if payload['metadata']['thumbnail'] is not None:
            stack.enter_context(_verificar(payload['metadata']['thumbnail'], roots, imagem=True))
        conn = stack.enter_context(_transacao(data))
        original = _original(conn, payload['intent_id'])
        previous, result = _corrente(conn, original)
        database.migrar_revisoes_ingestao_local(conn)
        replay = conn.execute('SELECT * FROM revisoes_ingestao_local WHERE update_id=?', (request['update_id'],)).fetchone()
        if replay:
            if replay['request_json'] != _json(request):
                _erro('identity_conflict')
            return json.loads(replay['resultado_json'])
        if (request['content_id'] != result['content_id'] or any(payload[k] != previous[k] for k in IDENTIDADES)):
            _erro('identity_change_forbidden')
        if (request['expected_revision'] != previous['intent_revision'] or request['expected_fingerprint'] != result['fingerprint']
                or payload['intent_revision'] <= previous['intent_revision']):
            _erro('revision_conflict')
        blocked = _bloqueio(conn, result['content_id'], previous['project_id'])
        if blocked:
            _erro(blocked)
        metadata = payload['metadata']
        # Atualização restrita: não redefine status, vínculos, IDs ou campos legados.
        conn.execute('UPDATE conteudos SET tipo=?, data_atualizacao=CURRENT_TIMESTAMP WHERE id=?',
                     ('SHORTS' if metadata['format'] == 'shorts' else 'LONGO', result['content_id']))
        conn.execute('''UPDATE metadados SET titulo=?, descricao=?, hashtags=?, categoria=?, playlist_nome=?,
                     data_atualizacao=CURRENT_TIMESTAMP WHERE conteudo_id=?''',
                     (metadata['title'], metadata['description'], ' '.join(metadata['hashtags']), metadata['category'],
                      metadata['playlist'] or None, result['content_id']))
        operation = _resultado(request, result)
        conn.execute('''INSERT INTO revisoes_ingestao_local
            (update_id, intent_id, intent_revision, request_fingerprint, request_json, resultado_json, registro_fingerprint)
            VALUES (?, ?, ?, ?, ?, ?, ?)''',
            (request['update_id'], payload['intent_id'], payload['intent_revision'], _fingerprint(request),
             _json(request), _json(operation), _registro_fingerprint(conn, result['content_id'])))
        return operation


@contextmanager
def _leitura(data):
    path = data / 'autotube.db'
    try:
        # Handle sem share-write: snapshot immutable protegido de escritor concorrente.
        with _fixar_caminho(path, sem_escrita=True):
            if any(Path(str(path) + suffix).exists() and Path(str(path) + suffix).stat().st_size
                   for suffix in ('-wal', '-shm', '-journal')):
                _erro('storage_unavailable')
            conn = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute('PRAGMA query_only=ON')
                conn.execute('BEGIN')
                yield conn
            finally:
                conn.close()
    except (sqlite3.Error, OSError):
        raise ErroIngestaoLocal('storage_unavailable') from None


def consultar_revisao_ingestao_local(intent_id, update_id=None):
    _id(intent_id)
    if update_id is not None:
        _id(update_id)
        if not re.fullmatch(r'upd_[0-9a-f]{64}', update_id):
            _erro('contract_invalid')
    data, _ = _configuracao()
    with _leitura(data) as conn:
        _, current = _corrente(conn, _original(conn, intent_id))
        blocked = _bloqueio(conn, current['content_id'], current['project_id'])
        row = conn.execute('SELECT resultado_json FROM revisoes_ingestao_local WHERE intent_id=? AND update_id=?',
                           (intent_id, update_id)).fetchone() if update_id is not None and _existe(conn, 'revisoes_ingestao_local') else None
        return {'schema_version': 1, 'status': 'INGESTED_LOCAL', 'intent_id': intent_id,
                'current': current, 'operation': json.loads(row['resultado_json']) if row else None,
                'update_allowed': blocked is None, 'blocker_code': blocked,
                'publication_created': False, 'queue_created': False}
