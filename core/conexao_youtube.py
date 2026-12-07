"""AT-INT-04C: conexão de leitura. Nunca autoriza execução/publicação."""
import json
import re
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from time import perf_counter

from core.armazenamento_oauth import CofreOAuth, ErroConexao, _id

READ_SCOPE = 'https://www.googleapis.com/auth/youtube.readonly'
UPLOAD_SCOPE = 'https://www.googleapis.com/auth/youtube.upload'
MESSAGES = {
    'disconnected': 'Conta não conectada.', 'verified': 'Canal verificado.',
    'connected': 'Conta conectada. Verifique a identidade ao preparar.',
    'identity_confirmation_required': 'Conta conectada. Confirme o canal apresentado.',
    'channel_mismatch': 'Canal divergente. Reconecte escolhendo o canal correto no Google.',
    'channel_selection_required': 'Não foi possível determinar um único canal. Reconecte escolhendo o perfil ou Brand Account correto.',
    'channel_missing': 'Nenhum canal foi retornado para esta autorização.',
    'reconnect_required': 'Reconexão necessária.',
    'refresh_required': 'Conta conectada. A autorização será renovada ao preparar.',
    'permission_insufficient': 'Permissão insuficiente. Reconecte autorizando a consulta do YouTube.',
    'quota_unavailable': 'Consulta indisponível por cota da API. Confira a cota do projeto Google; reconectar não resolve esse bloqueio.',
    'connection_unavailable': 'Não foi possível confirmar a conexão. Tente verificar novamente.',
    'client_configuration_required': 'Configure o cliente Google Desktop no ambiente isolado antes de conectar.',
    'connecting': 'Conexão não concluída. Verifique ou reconecte explicitamente.',
}


def _now():
    return datetime.now(timezone.utc)


def _date(value):
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
    except (TypeError, ValueError, AttributeError):
        return datetime.min.replace(tzinfo=timezone.utc)


def _resources(items, *, channels=False):
    if not isinstance(items, list):
        raise ErroConexao('connection_unavailable')
    output = []
    for item in items:
        if (not isinstance(item, dict) or not isinstance(item.get('id'), str)
                or not isinstance(item.get('name'), str) or not item['name'] or len(item['name']) > 2000
                or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}' if channels else r'[A-Za-z0-9_-]{1,200}', item['id'])):
            raise ErroConexao('connection_unavailable')
        output.append({'id': item['id'], 'name': item['name']})
    return output


class ConexaoYouTube:
    def __init__(self, cofre=None, backend=None):
        self.cofre = cofre if cofre is not None else CofreOAuth()
        self.backend = backend

    def _backend(self):
        if self.backend is None:
            from core.auth import OAuthYouTubeInstalado
            self.backend = OAuthYouTubeInstalado()
        return self.backend

    def configurar_cliente(self, project, client):
        _id(project)
        data = client.get('installed') if isinstance(client, dict) else None
        if (not isinstance(data, dict) or not isinstance(data.get('client_id'), str)
                or not data['client_id'].endswith('.apps.googleusercontent.com')
                or not isinstance(data.get('client_secret'), str) or not data['client_secret']
                or data.get('auth_uri') not in {'https://accounts.google.com/o/oauth2/auth', 'https://accounts.google.com/o/oauth2/v2/auth'}
                or data.get('token_uri') != 'https://oauth2.googleapis.com/token'):
            raise ErroConexao('desktop_client_required')
        with self.cofre.exclusivo(project):
            previous = self.cofre.ler(project, 'client')
            if previous is not None and previous != client:
                document = self._document(project)
                for item in document['accounts'].values():
                    item.clear()
                    item['state'] = 'reconnect_required'
                self.cofre.salvar(project, 'state', document)
            self.cofre.salvar(project, 'client', client)

    def _document(self, project):
        value = self.cofre.ler(project, 'state')
        if value is None:
            return {'version': 1, 'project_id': project, 'expected_channel_id': None, 'accounts': {}}
        if value.get('version') != 1 or value.get('project_id') != project or not isinstance(value.get('accounts'), dict):
            raise ErroConexao('secure_storage_unavailable')
        return value

    @staticmethod
    def _credential(credentials, previous=None):
        expiry = credentials.expiry
        if expiry is None:
            raise ErroConexao('reconnect_required')
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        granted = credentials.granted_scopes
        scopes = granted if granted is not None else ((previous or {}).get('granted') or credentials.scopes or [])
        return {'authorized_user': json.loads(credentials.to_json()), 'expiry': expiry.isoformat(), 'granted': list(scopes)}

    @staticmethod
    def _allows_read(credential):
        scopes = set(credential.get('granted') or [])
        return bool(scopes & {READ_SCOPE, 'https://www.googleapis.com/auth/youtube', 'https://www.googleapis.com/auth/youtube.force-ssl'})

    def _view(self, document, account):
        data = document['accounts'].get(account) or {}
        credential = data.get('credential')
        state = data.get('state', 'disconnected')
        if credential and state not in {'reconnect_required', 'permission_insufficient', 'connecting', 'channel_mismatch', 'quota_unavailable'}:
            if _date(credential['expiry']) <= _now() + timedelta(seconds=120):
                state = 'refresh_required'
            elif state == 'verified' and _date(data.get('verified_at')) < _now() - timedelta(minutes=15):
                state = 'connected'
        observed = data.get('observed')
        verified = bool(credential and state == 'verified' and observed and observed['id'] == document['expected_channel_id'])
        if state == 'verified' and not verified:
            state = 'channel_mismatch'
        return {'schema_version': 1, 'state': state, 'message': MESSAGES.get(state, MESSAGES['connection_unavailable']),
            'identity_verified': verified, 'channel': observed, 'expected_channel_id': document['expected_channel_id'],
            'verification_id': data.get('verification_id') if state == 'identity_confirmation_required' else None,
            'account': account, 'region': data.get('region'),
            'catalogs': {key: (dict(value) if verified else dict(value, available=False,
                source='cached' if value.get('items') else 'unavailable')) for key, value in data.get('catalogs', {}).items()},
            'client_configured': self.cofre.caminho(document['project_id'], 'client').is_file(),
            'permissions': {'read': bool(credential and self._allows_read(credential)),
                'upload': bool(credential and set(credential['granted']) & {'https://www.googleapis.com/auth/youtube.upload', 'https://www.googleapis.com/auth/youtube', 'https://www.googleapis.com/auth/youtube.force-ssl'}),
                'playlist_write': bool(credential and set(credential['granted']) & {'https://www.googleapis.com/auth/youtube', 'https://www.googleapis.com/auth/youtube.force-ssl'}),
                'thumbnail_write': bool(credential and set(credential['granted']) & {'https://www.googleapis.com/auth/youtube.upload', 'https://www.googleapis.com/auth/youtube', 'https://www.googleapis.com/auth/youtube.force-ssl'})},
            'capabilities': {'read_verified': verified, 'long_uploads': data.get('long_uploads', 'unknown'),
                'custom_thumbnails': 'unknown', 'google_project_audit': 'unknown', 'upload': 'not_enabled'},
            'verified_at': data.get('verified_at'), 'telemetry': data.get('telemetry', {}),
            'authorization_allowed': False, 'execution_allowed': False, 'publication_created': False, 'queue_created': False}

    def _verify(self, document, data, credentials):
        raw = self._backend().channels(credentials)
        resources = _resources(raw, channels=True)
        capability = raw[0].get('long_uploads') if len(resources) == 1 else None
        data['long_uploads'] = capability if capability in {'allowed', 'disallowed', 'eligible'} else 'unknown'
        data.pop('verification_id', None)
        if len(resources) != 1:
            data['observed'] = None
            data['state'] = 'channel_selection_required' if resources else 'channel_missing'
            return
        observed = resources[0]
        data['observed'] = observed
        expected = document['expected_channel_id']
        if expected and observed['id'] != expected:
            data['state'] = 'channel_mismatch'
        elif not expected:
            data['state'] = 'identity_confirmation_required'
            data['verification_id'] = secrets.token_urlsafe(32)
        else:
            data['state'] = 'verified'; data['verified_at'] = _now().isoformat()

    def _catalogs(self, data, credentials):
        catalogs = data.setdefault('catalogs', {})
        for key in ('categories', 'playlists'):
            previous = catalogs.get(key, {})
            if key == 'categories' and not data.get('region'):
                catalogs[key] = {'available': False, 'items': [], 'source': 'offline_required', 'code': 'region_required'}
                continue
            try:
                items = (self._backend().categories(credentials, data['region']) if key == 'categories'
                         else self._backend().playlists(credentials))
                catalogs[key] = {'available': True, 'items': _resources(items), 'source': 'youtube', 'updated_at': _now().isoformat()}
            except Exception:
                catalogs[key] = dict(previous, available=False, source='cached' if previous.get('items') else 'unavailable',
                                     code='catalog_unavailable')

    @contextmanager
    def cliente_publicacao(self, project, expected_channel):
        """Sem OAuth implícito. Lock do cofre e identidade remota até terminar."""
        from core.youtube import criar_cliente_youtube
        _id(project)
        with self.cofre.exclusivo(project):
            document = self._document(project)
            data = document['accounts'].get(document.get('active_account', 'main')) or {}
            credential = data.get('credential')
            if document['expected_channel_id'] != expected_channel or not credential:
                raise ErroConexao('channel_mismatch' if document['expected_channel_id'] else 'reconnect_required')
            upload_scopes = {UPLOAD_SCOPE, 'https://www.googleapis.com/auth/youtube', 'https://www.googleapis.com/auth/youtube.force-ssl'}
            if (data.get('state') in {'channel_mismatch', 'identity_confirmation_required', 'connecting', 'reconnect_required'}
                    or not self._allows_read(credential) or not set(credential.get('granted') or []) & upload_scopes):
                raise ErroConexao('permission_insufficient')
            backend = self._backend()
            credentials = backend.restore(credential['authorized_user'])
            if _date(credential['expiry']) <= _now() + timedelta(seconds=120):
                backend.refresh(credentials)
            data['credential'] = self._credential(credentials, credential)
            self._verify(document, data, credentials)
            self.cofre.salvar(project, 'state', document)
            if data['state'] != 'verified' or data['observed']['id'] != expected_channel:
                raise ErroConexao('channel_mismatch')
            if not self._allows_read(data['credential']) or not set(data['credential']['granted']) & upload_scopes:
                raise ErroConexao('permission_insufficient')
            client = criar_cliente_youtube(credentials)
            try:
                yield client
            finally:
                client.close()

    def operar(self, action, project, account=None, *, confirmed=False, verification_id=None, region=None):
        _id(project)
        if account is not None:
            _id(account)
        if action not in {'status', 'connect', 'reconnect', 'grant_upload', 'verify', 'refresh', 'confirm_identity', 'disconnect', 'catalogs'}:
            raise ErroConexao('invalid_connection_request')
        if action == 'status':
            document = self._document(project)
            return self._view(document, account or document.get('active_account', 'main'))
        if action in {'connect', 'reconnect', 'grant_upload', 'disconnect', 'confirm_identity'} and confirmed is not True:
            raise ErroConexao('confirmation_required')
        if region is not None and (not isinstance(region, str) or not re.fullmatch('[A-Z]{2}', region)):
            raise ErroConexao('region_invalid')
        with self.cofre.exclusivo(project):
            started = perf_counter()
            document = self._document(project)
            account = account or document.get('active_account', 'main')
            data = document['accounts'].setdefault(account, {})
            before = dict(data)
            client = None
            if action == 'disconnect':
                # Mantém destino do projeto; desassociar não é revogar no Google.
                document['accounts'].pop(account, None)
                self.cofre.salvar(project, 'state', document)
                return self._view(document, account)
            document['active_account'] = account
            if action in {'connect', 'reconnect', 'grant_upload'}:
                client = self.cofre.ler(project, 'client')
                if not client:
                    return dict(self._view(document, account), state='client_configuration_required',
                                message=MESSAGES['client_configuration_required'], identity_verified=False)
                data['state'] = 'connecting'; data.pop('verified_at', None)
                self.cofre.salvar(project, 'state', document)
            elif not data.get('credential') or data.get('state') in {'reconnect_required', 'connecting'}:
                return self._view(document, account)
            credentials = None
            try:
                backend = self._backend()
                if action in {'connect', 'reconnect', 'grant_upload'}:
                    upload_requested = action == 'grant_upload' or UPLOAD_SCOPE in (data.get('credential') or {}).get('granted', [])
                    credentials = backend.connect(client, [READ_SCOPE, UPLOAD_SCOPE] if upload_requested else [READ_SCOPE])
                else:
                    credentials = backend.restore(data['credential']['authorized_user'])
                    if action == 'refresh' or _date(data['credential']['expiry']) <= _now() + timedelta(seconds=120):
                        backend.refresh(credentials)
                data['credential'] = self._credential(credentials, data.get('credential'))
                if not self._allows_read(data['credential']):
                    raise ErroConexao('permission_insufficient')
                if action == 'grant_upload' and not set(data['credential']['granted']) & {UPLOAD_SCOPE, 'https://www.googleapis.com/auth/youtube', 'https://www.googleapis.com/auth/youtube.force-ssl'}:
                    raise ErroConexao('permission_insufficient')
                if action == 'confirm_identity':
                    if (before.get('state') != 'identity_confirmation_required' or not verification_id
                            or verification_id != before.get('verification_id') or document['expected_channel_id']):
                        raise ErroConexao('identity_confirmation_stale')
                    live = _resources(backend.channels(credentials), channels=True)
                    if len(live) != 1 or live[0] != before.get('observed'):
                        raise ErroConexao('identity_confirmation_stale')
                    document['expected_channel_id'] = live[0]['id']
                self._verify(document, data, credentials)
                if region is not None:
                    if data.get('region') != region:
                        data.setdefault('catalogs', {}).pop('categories', None)
                    data['region'] = region
                required_catalogs = ('playlists', 'categories') if data.get('region') else ('playlists',)
                stale_catalogs = any(not data.get('catalogs', {}).get(key, {}).get('available')
                    or _date(data['catalogs'][key].get('updated_at')) < _now() - timedelta(minutes=15)
                    for key in required_catalogs)
                if data['state'] == 'verified' and (stale_catalogs or action in {'catalogs', 'confirm_identity', 'connect', 'reconnect'}):
                    self._catalogs(data, credentials)
                # Inclui eventual refresh interno do cliente, sempre dentro do lock.
                data['credential'] = self._credential(credentials, data.get('credential'))
            except ErroConexao as error:
                if error.codigo in {'identity_confirmation_stale', 'invalid_connection_request'}:
                    raise
                data['state'] = error.codigo if error.codigo in MESSAGES else 'connection_unavailable'
                data.pop('verified_at', None)
                if action == 'catalogs':
                    for item in data.get('catalogs', {}).values():
                        item.update(available=False, source='cached' if item.get('items') else 'unavailable')
            except Exception:
                data['state'] = 'connection_unavailable'; data.pop('verified_at', None)
            telemetry = data.setdefault('telemetry', {})
            telemetry.update(operations=telemetry.get('operations', 0) + 1,
                             duration_ms=round((perf_counter() - started) * 1000), updated_at=_now().isoformat())
            self.cofre.salvar(project, 'state', document)
            return self._view(document, account)
