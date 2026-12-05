"""Contrato YouTube v1: compilação local, sem cliente, credencial, retry ou escrita.

O fingerprint é evidência de consistência, nunca autorização. Catálogo offline
parcial e versionado; disponibilidade por país/canal exige validação futura.
"""
import hashlib
import json
import re
from contextlib import ExitStack, contextmanager

from core.ingestao_local import ErroIngestaoLocal, _configuracao, _contrato, _fingerprint, _verificar

POLICY_VERSION = 'youtube-metadata-v1'
# Tabela explícita, não heurística nem consulta à configuração do projeto.
CATEGORIAS = {
    '10': ('Music', 'Música'),
    '22': ('People & Blogs', 'Pessoas e blogs'),
    '27': ('Education', 'Educação'),
    '28': ('Science & Technology', 'Ciência e tecnologia'),
}
ALIAS_CATEGORIAS = {name.casefold(): key for key, names in CATEGORIAS.items() for name in (key, *names)}
ORIENTACOES = {
    'metadata_invalid': ('METADATA', 'Corrija o campo no rascunho, prepare e integre uma nova revisão.'),
    'field_incompatible': ('UNSUPPORTED', 'Use um valor suportado pelo contrato; não substitua por um padrão.'),
    'identity_mismatch': ('IDENTITY', 'Reconcilie conteúdo, destino e revisão; não altere a identidade para contornar o bloqueio.'),
    'thumbnail_invalid': ('METADATA', 'Restaure a thumbnail da referência integrada ou prepare uma nova revisão explícita.'),
    'credential_insufficient': ('CREDENTIAL', 'Autenticação indisponível; aguarde a etapa própria de conexão supervisionada.'),
    'permission_insufficient': ('PERMISSION', 'Verifique permissões na etapa própria; não repita a publicação.'),
    'platform_limit': ('LIMIT', 'Verifique o limite e o estado remoto antes de qualquer nova ação.'),
    'result_unknown': ('UNKNOWN', 'Preserve a mesma intenção e o identificador externo; reconciliação obrigatória, sem retry automático.'),
}


def erro_estruturado(code, field=None):
    category, guidance = ORIENTACOES[code]
    return {'code': code, 'category': category, 'field': field,
            'guidance': guidance, 'automatic_retry': False}


class ErroMetadadosEfetivos(ValueError):
    def __init__(self, code):
        self.codigo = code
        self.resultado = erro_estruturado(code)
        super().__init__(code)


def classificar_erro_plataforma(status, reason='', *, external_id=None):
    """Somente códigos conhecidos; nunca reproduz mensagem, corpo HTTP ou segredo."""
    if not isinstance(reason, str):
        reason = ''
    if external_id or type(status) is not int or status >= 500:
        code = 'result_unknown'
    elif status == 429 or reason in {'quotaExceeded', 'dailyLimitExceeded', 'uploadLimitExceeded', 'rateLimitExceeded'}:
        code = 'platform_limit'
    elif status == 401:
        code = 'credential_insufficient'
    elif status == 403:
        code = 'permission_insufficient'
    elif status == 400 and reason in {'invalidTitle', 'invalidDescription', 'invalidTags', 'invalidCategoryId', 'invalidVideoMetadata'}:
        code = 'metadata_invalid'
    else:
        code = 'result_unknown'
    return erro_estruturado(code)


def incorporar_hashtags(description, hashtags):
    """Preserva cada byte textual da descrição; acrescenta só tokens ausentes.

    Comparação Unicode casefold e por token completo. Não remove duplicatas que
    já estejam no texto original. Hashtags não são copiadas para tags nativas.
    """
    seen = {token.casefold() for token in re.findall(r'(?<![\w#])#\w+', description)}
    missing = []
    for token in hashtags:
        if token.casefold() not in seen:
            missing.append(token)
            seen.add(token.casefold())
    return description + (('\n\n' if description else '') + ' '.join(missing) if missing else '')


def construir_metadados_efetivos(payload, current, parametros, snapshot, *, thumbnail_validated=False):
    """Compila a revisão íntegra, nunca campos projetados/perdidos no schema legado."""
    payload = _contrato(payload)
    metadata = payload['metadata']
    errors = []
    if (current['fingerprint'] != _fingerprint(payload)
            or any(current[k] != payload[k] for k in ('intent_id', 'intent_revision', 'video_id', 'video_revision', 'project_id', 'media'))
            or current['metadata'] != metadata
            or current['content_id'] != 'creatoros_' + hashlib.sha256(payload['intent_id'].encode()).hexdigest()
            or not isinstance(snapshot, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', snapshot)):
        raise ErroMetadadosEfetivos('identity_mismatch')
    if (parametros.get('conteudo_id') != current['content_id'] or parametros.get('plataforma') != 'YOUTUBE'
            or parametros.get('privacidade') != metadata['visibility'] or parametros.get('agendado_para') is not None):
        errors.append(erro_estruturado('identity_mismatch', 'destination'))
    description = incorporar_hashtags(metadata['description'], metadata['hashtags'])
    for field, invalid in (
        ('title', len(metadata['title']) > 100 or any(c in metadata['title'] for c in '<>')),
        ('description', len(description.encode('utf-8')) > 5000 or any(c in description for c in '<>')),
        ('tags', sum(len(tag) + (2 if ' ' in tag else 0) for tag in metadata['tags']) + max(0, len(metadata['tags']) - 1) > 500),
        ('hashtags', any(not re.fullmatch(r'#\w+', token) for token in metadata['hashtags'])),
    ):
        if invalid:
            errors.append(erro_estruturado('metadata_invalid', field))
    category = ALIAS_CATEGORIAS.get(metadata['category'].casefold())
    if category is None:
        errors.append(erro_estruturado('field_incompatible', 'category'))
    ref = metadata['thumbnail']
    if ref is not None and not thumbnail_validated:
        errors.append(erro_estruturado('thumbnail_invalid', 'thumbnail'))
    body = {'snippet': {'title': metadata['title'], 'description': description,
                        'tags': metadata['tags'], 'categoryId': category},
            'status': {'privacyStatus': metadata['visibility'],
                       **({'selfDeclaredMadeForKids': metadata['made_for_kids']} if type(metadata.get('made_for_kids')) is bool else {})}}
    binding = {key: current[key] for key in ('content_id', 'intent_id', 'intent_revision', 'video_id',
                'video_revision', 'project_id', 'fingerprint', 'media')}
    binding['snapshot_fingerprint'] = snapshot
    result = {'schema_version': 1, 'policy_version': POLICY_VERSION, 'binding': binding,
        'destination': {'platform': 'YOUTUBE', 'project_id': payload['project_id'],
                        'channel_id': parametros.get('canal_id'), 'channel_verified': False},
        'integrated_metadata': metadata,
        'youtube': {
            'videos_insert': None if any(e['field'] in {'title', 'description', 'tags', 'hashtags', 'category'} for e in errors)
                else {'part': 'snippet,status', 'body': body},
            'playlist': {'operation': 'playlistItems.insert', 'reference': metadata['playlist'], 'remote_id': None,
                         'status': 'REMOTE_VALIDATION_REQUIRED' if metadata['playlist'] else 'NOT_REQUESTED'},
            'thumbnail': {'operation': 'thumbnails.set', 'reference': ref,
                          'status': 'NOT_REQUESTED' if ref is None else 'LOCAL_VALIDATED' if thumbnail_validated else 'INVALID'}},
        'field_status': {'title': 'LOCAL_VALIDATED', 'description': 'LOCAL_VALIDATED', 'tags': 'LOCAL_VALIDATED',
            'hashtags': 'APPEND_MISSING_TOKENS', 'category': 'REMOTE_VALIDATION_REQUIRED' if category else 'INCOMPATIBLE',
            'playlist': 'REMOTE_VALIDATION_REQUIRED' if metadata['playlist'] else 'NOT_REQUESTED',
            'thumbnail': 'NOT_REQUESTED' if ref is None else 'LOCAL_VALIDATED' if thumbnail_validated else 'INVALID',
            'visibility': 'REMOTE_VALIDATION_REQUIRED', 'format': 'PLATFORM_CLASSIFIED'},
        'errors': errors, 'ready_for_simulation': not errors,
        'remote_validation_required': ['category', 'visibility', 'channel'] + (['playlist'] if metadata['playlist'] else []),
        'format': metadata['format'], 'made_for_kids_policy': 'EXPLICIT_OPERATOR_DECISION' if type(metadata.get('made_for_kids')) is bool else 'OPERATOR_DECISION_REQUIRED',
        'authentication_verified': False, 'authorization_created': False, 'execution_allowed': False,
        'publication_allowed': False, 'publication_created': False, 'queue_created': False}
    for error in errors:
        if error['field'] in result['field_status']:
            result['field_status'][error['field']] = 'INVALID'
    result = json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False))
    result['contract_fingerprint'] = _fingerprint(result)
    return result


@contextmanager
def preparar_metadados_efetivos(prepared, parametros, snapshot):
    """Thumbnail revalidada sob a mesma política/lease da ingestão, sem staging.

    Lease de vídeo é mantido pelo chamador. Validação da imagem não concede
    autorização; futura execução deverá readquirir ambos durante o consumo.
    """
    ref = prepared.payload['metadata']['thumbnail']
    if ref is None:
        yield construir_metadados_efetivos(prepared.payload, prepared.registro, parametros, snapshot)
        return
    with ExitStack() as stack:
        validated = False
        try:
            _, roots = _configuracao(verificar_disponibilidade_raizes=False)
            stack.enter_context(_verificar(ref, roots, imagem=True))
            validated = True
        except ErroIngestaoLocal:
            pass
        yield construir_metadados_efetivos(prepared.payload, prepared.registro, parametros, snapshot,
                                           thumbnail_validated=validated)


def validar_contrato_efetivo(contract):
    """Detecta alterações de payload/identidade/política antes de entregar ao cliente.

    Não autentica o emissor nem revalida mídia/DB. Só utilizável em conjunto com
    os controles existentes; publicação local continua incondicionalmente negada.
    """
    try:
        binding = contract['binding']
        payload = {key: binding[key] for key in ('intent_id', 'intent_revision', 'video_id', 'video_revision', 'project_id', 'media')}
        payload.update(schema_version=1, metadata=contract['integrated_metadata'])
        current = dict(binding, metadata=payload['metadata'])
        params = dict(conteudo_id=binding['content_id'], privacidade=payload['metadata']['visibility'],
                      canal_id=contract['destination']['channel_id'], plataforma='YOUTUBE', agendado_para=None)
        expected = construir_metadados_efetivos(payload, current, params, binding['snapshot_fingerprint'],
            thumbnail_validated=contract['youtube']['thumbnail']['status'] == 'LOCAL_VALIDATED')
        if _fingerprint(contract) != _fingerprint(expected) or not expected['ready_for_simulation']:
            raise ValueError()
        return expected['youtube']['videos_insert']
    except (KeyError, TypeError, ValueError, ErroIngestaoLocal):
        raise ErroMetadadosEfetivos('metadata_invalid') from None
