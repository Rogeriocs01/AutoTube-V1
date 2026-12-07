"""AT-INT-05: projeção passiva da fila/histórico existentes, sem importar motor/OAuth."""
import json
import re

from core.ingestao_local import _configuracao
from core.revisao_ingestao_local import _leitura

STATES = ('waiting', 'running', 'completed', 'error', 'uncertain')
CATEGORY_SQL = """CASE p.status WHEN 'AGUARDANDO' THEN 'waiting' WHEN 'PROCESSANDO' THEN 'running'
    WHEN 'CONCLUIDO' THEN 'completed' WHEN 'ERRO' THEN 'error' WHEN 'CANCELADO' THEN 'error' ELSE 'uncertain' END"""
MESSAGES = {
    'waiting': 'Aguardando. Nenhum envio automático será iniciado.',
    'running': 'Envio em andamento. Não repita a operação.',
    'completed': 'Publicação concluída; confira o processamento na plataforma.',
    'error': 'Falha registrada. Revise o histórico; não há repetição automática.',
    'uncertain': 'Resultado incerto ou parcial. Confira a plataforma e reconcilie sem reenviar.',
}
STAGES = {'PREPARACAO': 'Preparação', 'UPLOAD': 'Envio', 'PLAYLIST': 'Playlist',
          'THUMBNAIL': 'Thumbnail', 'DRIVE': 'Drive', 'FINALIZACAO': 'Finalização', 'RECONCILIACAO': 'Reconciliação'}
STATUSES = {'AGUARDANDO', 'PROCESSANDO', 'CONCLUIDO', 'ERRO', 'PARCIAL', 'RECONCILIACAO', 'CANCELADO', 'IGNORADO'}


def progresso_persistido(conn, job_id, external_id):
    """Ausência de medição é None, nunca percentual estimado pelo relógio ou pelo ID."""
    if external_id and conn.execute("SELECT 1 FROM etapas_publicacao WHERE publicacao_id=? AND etapa='UPLOAD' AND status='CONCLUIDO'", (job_id,)).fetchone():
        return 100
    row = conn.execute('''SELECT detalhes FROM historico_publicacao WHERE publicacao_id=?
        AND etapa='UPLOAD' AND mensagem='Progresso do envio privado.' ORDER BY id DESC LIMIT 1''', (job_id,)).fetchone()
    if row:
        try:
            value = json.loads(row['detalhes']).get('progress_percent')
            if type(value) is int and 0 <= value <= 100:
                return value
        except (ValueError, TypeError, AttributeError):
            pass
    return None


def consultar_publicacoes(request):
    if type(request) is not dict or set(request) - {'state', 'limit', 'offset', 'job_id', 'event_offset', 'intent_ids'}:
        raise ValueError('invalid_monitor_request')
    state, limit, offset = request.get('state', ''), request.get('limit', 25), request.get('offset', 0)
    event_offset, job_id, intents = request.get('event_offset', 0), request.get('job_id'), request.get('intent_ids', [])
    if (state not in ('', *STATES) or type(limit) is not int or not 1 <= limit <= 100
            or type(offset) is not int or not 0 <= offset <= 1000000
            or type(event_offset) is not int or not 0 <= event_offset <= 1000000
            or job_id is not None and not re.fullmatch(r'pub_[0-9a-f]{32}', str(job_id))
            or type(intents) is not list or len(intents) > 100
            or any(not isinstance(i, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', i) for i in intents)):
        raise ValueError('invalid_monitor_request')
    data, _ = _configuracao(verificar_disponibilidade_raizes=False)
    with _leitura(data) as conn:
        counts = dict.fromkeys(STATES, 0)
        for row in conn.execute(f'SELECT {CATEGORY_SQL} category,COUNT(*) n FROM publicacoes p GROUP BY category'):
            counts[row['category']] = row['n']
        where, args = ('p.id=?', [job_id]) if job_id else (f"(?='' OR {CATEGORY_SQL}=?)", [state, state])
        total = conn.execute(f'SELECT COUNT(*) FROM publicacoes p WHERE {where}', args).fetchone()[0]
        rows = conn.execute(f'''SELECT p.*,m.titulo,l.video_id,
                (SELECT chave FROM idempotencia_solicitacao_publicacao i WHERE i.publicacao_id=p.id
                 AND i.chave LIKE 'creatoros-private:%' ORDER BY chave LIMIT 1) intent_key,
                f.status queue_status,f.tentativas,f.max_tentativas,{CATEGORY_SQL} category
            FROM publicacoes p LEFT JOIN metadados m ON m.conteudo_id=p.conteudo_id
            LEFT JOIN ingestoes_locais l ON l.conteudo_id=p.conteudo_id
            LEFT JOIN fila_publicacao f ON f.publicacao_id=p.id
            WHERE {where} ORDER BY p.data_criacao DESC,p.id DESC LIMIT ? OFFSET ?''', (*args, limit, offset)).fetchall()
        items = []
        for row in rows:
            external = row['external_id'] if re.fullmatch(r'[A-Za-z0-9_-]{11}', str(row['external_id'])) and row['plataforma'] == 'YOUTUBE' else None
            intent = row['intent_key'].removeprefix('creatoros-private:') if row['intent_key'] else None
            if intent and not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', intent): intent = None
            items.append({'job_id': row['id'], 'intent_id': intent, 'video_id': row['video_id'],
                'title': row['titulo'] or 'Vídeo sem título registrado', 'platform': row['plataforma'] if row['plataforma'] in {'YOUTUBE','INSTAGRAM','FACEBOOK','TIKTOK'} else 'UNKNOWN',
                'channel_id': row['canal_id'], 'visibility': row['privacidade'] if row['privacidade'] in {'private','unlisted','public'} else None,
                'created_at': row['data_criacao'], 'updated_at': row['data_atualizacao'], 'completed_at': row['data_conclusao'],
                'state': row['category'], 'status': row['status'] if row['status'] in STATUSES else 'DESCONHECIDO',
                'progress_percent': progresso_persistido(conn, row['id'], external),
                'external_id': external, 'video_url': 'https://www.youtube.com/watch?v='+external if external else None,
                'message': MESSAGES[row['category']]})
        known = []
        if intents:
            placeholders = ','.join('?' for _ in intents)
            known = [row[0].removeprefix('creatoros-private:') for row in conn.execute(
                f'SELECT chave FROM idempotencia_solicitacao_publicacao WHERE chave IN ({placeholders}) ORDER BY chave',
                ['creatoros-private:'+i for i in intents])]
        events, event_total = [], 0
        if job_id:
            event_total = conn.execute('SELECT COUNT(*) FROM historico_publicacao WHERE publicacao_id=?', (job_id,)).fetchone()[0]
            for row in conn.execute('''SELECT etapa,status,data_evento FROM historico_publicacao
                    WHERE publicacao_id=? ORDER BY id DESC LIMIT 50 OFFSET ?''', (job_id, event_offset)):
                stage = STAGES.get(row['etapa'], 'Operação')
                status = row['status'] if row['status'] in STATUSES else 'DESCONHECIDO'
                events.append({'stage': stage, 'status': status, 'at': row['data_evento'],
                    'message': stage+' — '+{'ERRO':'falha registrada; não repetir automaticamente',
                        'RECONCILIACAO':'resultado a conferir, sem reenvio','IGNORADO':'não executada',
                        'CONCLUIDO':'concluída','PROCESSANDO':'em andamento','AGUARDANDO':'aguardando'}.get(status,'consulte a situação da publicação')})
        return {'schema_version': 1, 'source': 'autotube-operational', 'read_only': True,
            'automatic_execution': False, 'items': items, 'total': total, 'offset': offset, 'limit': limit,
            'has_more': offset+len(items) < total, 'counts': counts, 'known_intents': known,
            'events': events, 'event_total': event_total, 'event_offset': event_offset,
            'events_has_more': event_offset+len(events) < event_total}
