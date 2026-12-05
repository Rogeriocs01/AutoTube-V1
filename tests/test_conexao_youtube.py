"""04C: somente arquivos temporários, DPAPI local e clientes falsos."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from datetime import datetime, timedelta, timezone

from core.armazenamento_oauth import CofreOAuth, ErroConexao


class VaultFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.local = Path(self.temp.name).resolve()
        self.root = self.local / 'AutoTube-Integration'
        self.env = patch.dict(os.environ, {'LOCALAPPDATA': str(self.local), 'AUTOTUBE_DATA_ROOT': str(self.root)})
        self.env.start(); self.addCleanup(self.env.stop)
        self.vault = CofreOAuth()

class CofreTests(VaultFixture):
    def test_unidade_remota_simulada_e_recusada_sem_acessar_nas(self):
        with patch('core.armazenamento_oauth.ctypes.windll.kernel32.GetDriveTypeW', return_value=4):
            with self.assertRaises(ErroConexao):
                CofreOAuth()

    def test_leitura_ausente_nao_cria_pasta(self):
        self.assertIsNone(self.vault.ler('project', 'state'))
        self.assertFalse(self.root.exists())

    def test_persistencia_protegida_atomica_e_isolada(self):
        value = {'secret': 'FAKE-OAUTH-SENTINEL'}
        with self.vault.exclusivo('project'):
            self.vault.salvar('project', 'state', value)
        data = self.vault.caminho('project', 'state').read_bytes()
        self.assertNotIn(b'FAKE-OAUTH-SENTINEL', data)
        self.assertEqual(self.vault.ler('project', 'state'), value)
        self.assertIsNone(self.vault.ler('other', 'state'))
        with patch('core.armazenamento_oauth.os.replace', side_effect=OSError('FAKE')):
            with self.assertRaises(ErroConexao):
                self.vault.salvar('project', 'state', {'secret': 'NEW-FAKE'})
        self.assertEqual(self.vault.ler('project', 'state'), value)

    def test_exclusao_entre_instancias_e_recusa_fora_do_ambiente(self):
        with self.vault.exclusivo('project'):
            with self.assertRaises(ErroConexao):
                with CofreOAuth().exclusivo('project'):
                    self.fail('lock não excluiu outro escritor')
        with patch.dict(os.environ, {'AUTOTUBE_DATA_ROOT': str(self.local / 'other')}):
            with self.assertRaises(ErroConexao):
                CofreOAuth()


CHANNEL = 'UC' + 'A' * 22
CLIENT = {'installed': {'client_id': 'fixture.apps.googleusercontent.com', 'client_secret': 'FAKE-CLIENT',
    'auth_uri': 'https://accounts.google.com/o/oauth2/auth', 'token_uri': 'https://oauth2.googleapis.com/token'}}


class FakeCredentials:
    def __init__(self, scopes=None, expiry=None):
        self.scopes = scopes or ['https://www.googleapis.com/auth/youtube.readonly']
        self.granted_scopes = self.scopes
        self.expiry = expiry or datetime.now(timezone.utc) + timedelta(hours=1)
        self.refresh_token = 'FAKE-REFRESH'

    def to_json(self):
        return json.dumps({'token': 'FAKE-ACCESS', 'refresh_token': self.refresh_token,
                           'scopes': self.scopes, 'expiry': self.expiry.isoformat()})


class FakeBackend:
    def __init__(self):
        self.calls = []; self.scopes: list[str] | None = None; self.remote_id = CHANNEL; self.fail: str | None = None; self.multiple = False

    def connect(self, client, scopes):
        self.calls.append('connect'); return FakeCredentials(self.scopes)

    def restore(self, value):
        self.calls.append('restore')
        return FakeCredentials(value['scopes'], datetime.fromisoformat(value['expiry']))

    def refresh(self, credentials):
        self.calls.append('refresh')
        if self.fail: raise ErroConexao(self.fail)
        credentials.expiry = datetime.now(timezone.utc) + timedelta(hours=1)

    def channels(self, credentials):
        self.calls.append('channels')
        if self.fail: raise ErroConexao(self.fail)
        items = [{'id': self.remote_id, 'name': 'Canal de teste', 'long_uploads': 'unknown'}]
        return items * 2 if self.multiple else items

    def categories(self, credentials, region):
        self.calls.append('categories')
        if self.fail: raise ErroConexao(self.fail)
        return [{'id': '28', 'name': 'Ciência e tecnologia'}]

    def playlists(self, credentials):
        self.calls.append('playlists')
        if self.fail: raise ErroConexao(self.fail)
        return [{'id': 'PLfixture', 'name': 'Série de teste'}]


class ConnectionTests(VaultFixture):
    def setUp(self):
        super().setUp()
        from core.conexao_youtube import ConexaoYouTube
        self.backend = FakeBackend()
        self.service = ConexaoYouTube(self.vault, self.backend)

    def call(self, action='status', project='project', account='main', **kw):
        return self.service.operar(action, project, account, **kw)

    def connected(self):
        self.service.configurar_cliente('project', CLIENT)
        result = self.call('connect', confirmed=True)
        self.assertEqual(result['state'], 'identity_confirmation_required', result)
        return self.call('confirm_identity', confirmed=True, verification_id=result['verification_id'])

    def test_estado_passivo_nao_le_credencial_nem_abre_browser(self):
        self.assertEqual(self.call()['state'], 'disconnected')
        self.assertEqual(self.backend.calls, [])
        self.assertFalse(self.root.exists())

    def test_conexao_identidade_confirmacao_e_segredos(self):
        result = self.connected()
        self.assertTrue(result['identity_verified']); self.assertFalse(result['execution_allowed'])
        before = self.vault.caminho('project', 'state').read_bytes()
        self.backend.calls.clear()
        self.assertEqual(self.call()['state'], 'verified')
        self.assertEqual(self.backend.calls, [])
        self.assertEqual(before, self.vault.caminho('project', 'state').read_bytes())
        text = json.dumps(result)
        for secret in ('FAKE-ACCESS', 'FAKE-REFRESH', 'FAKE-CLIENT', 'client_secret'):
            self.assertNotIn(secret, text)

    def test_divergencia_nunca_substitui_vinculo(self):
        self.connected(); self.backend.remote_id = 'UC' + 'B' * 22
        result = self.call('verify')
        self.assertEqual(result['state'], 'channel_mismatch'); self.assertFalse(result['identity_verified'])
        self.assertEqual(result['expected_channel_id'], CHANNEL)
        with self.assertRaises(ErroConexao):
            self.call('confirm_identity', confirmed=True, verification_id=result.get('verification_id'))
        self.assertEqual(self.call()['expected_channel_id'], CHANNEL)

    def test_expiracao_nao_oculta_divergencia(self):
        self.connected(); self.backend.remote_id = 'UC' + 'B' * 22
        self.call('verify')
        document = self.vault.ler('project', 'state')
        assert isinstance(document, dict)
        document['accounts']['main']['credential']['expiry'] = '2000-01-01T00:00:00+00:00'
        self.vault.salvar('project', 'state', document)
        self.assertEqual(self.call()['state'], 'channel_mismatch')

    def test_conta_ativa_explicita_sem_fallback_apos_desassociar(self):
        self.connected()
        result = self.call('connect', account='secondary', confirmed=True)
        self.assertTrue(result['identity_verified'])
        self.assertEqual(self.service.operar('status', 'project')['account'], 'secondary')
        self.call('disconnect', account='secondary', confirmed=True)
        self.assertEqual(self.service.operar('status', 'project')['state'], 'disconnected')
        self.call('verify', account='main')
        self.assertTrue(self.service.operar('status', 'project')['identity_verified'])

    def test_expirado_renova_sem_oauth_e_revogado_exige_reconexao(self):
        self.connected()
        document = self.vault.ler('project', 'state')
        assert isinstance(document, dict)
        document['accounts']['main']['credential']['expiry'] = '2000-01-01T00:00:00+00:00'
        document['accounts']['main']['credential']['authorized_user']['expiry'] = '2000-01-01T00:00:00+00:00'
        self.vault.salvar('project', 'state', document)
        self.backend.calls.clear()
        self.assertEqual(self.call()['state'], 'refresh_required')
        self.assertEqual(self.backend.calls, [])
        self.assertEqual(self.call('verify')['state'], 'verified')
        self.assertIn('refresh', self.backend.calls); self.assertNotIn('connect', self.backend.calls)
        self.backend.fail = 'reconnect_required'
        self.assertEqual(self.call('verify')['state'], 'reconnect_required')
        self.backend.calls.clear(); self.call('verify')
        self.assertEqual(self.backend.calls, [])

    def test_permissao_insuficiente_e_multiplos_canais_bloqueiam(self):
        self.service.configurar_cliente('project', CLIENT)
        self.backend.scopes = ['https://www.googleapis.com/auth/youtube.upload']
        self.assertEqual(self.call('connect', confirmed=True)['state'], 'permission_insufficient')
        self.backend.scopes = None; self.backend.multiple = True
        self.assertEqual(self.call('reconnect', confirmed=True)['state'], 'channel_selection_required')

    def test_isolamento_contas_e_desassociacao_preserva_destino(self):
        self.connected()
        self.assertEqual(self.call(account='other')['state'], 'disconnected')
        self.assertEqual(self.call(project='other')['state'], 'disconnected')
        with self.assertRaises(ErroConexao): self.call('disconnect')
        result = self.call('disconnect', confirmed=True)
        self.assertEqual(result['state'], 'disconnected'); self.assertEqual(result['expected_channel_id'], CHANNEL)
        self.backend.remote_id = 'UC' + 'B' * 22
        result = self.call('connect', account='other', confirmed=True)
        self.assertEqual(result['state'], 'channel_mismatch')

    def test_catalogos_reais_ids_fallback_sem_inventar_ausencia(self):
        self.connected()
        result = self.call('catalogs', region='BR')
        self.assertEqual(result['catalogs']['categories']['items'][0]['id'], '28')
        self.assertEqual(result['catalogs']['playlists']['items'][0]['id'], 'PLfixture')
        self.assertTrue(result['catalogs']['playlists']['available'])
        self.backend.fail = 'connection_unavailable'
        result = self.call('catalogs', region='BR')
        self.assertFalse(result['catalogs']['playlists']['available'])
        self.assertEqual(result['catalogs']['playlists']['items'][0]['id'], 'PLfixture')
        self.assertEqual(result['catalogs']['playlists']['source'], 'cached')


class SDKTests(VaultFixture):
    def test_sdk_instalado_suporta_parametros_sem_executar_oauth(self):
        import inspect
        from google_auth_oauthlib.flow import InstalledAppFlow
        fields = inspect.signature(InstalledAppFlow.run_local_server).parameters
        self.assertTrue({'host','bind_addr','port','timeout_seconds','authorization_prompt_message'} <= set(fields))
        flow = InstalledAppFlow.from_client_config(CLIENT, ['https://www.googleapis.com/auth/youtube.readonly'], autogenerate_code_verifier=True)
        self.assertIs(flow.autogenerate_code_verifier, True)

    def test_fluxo_instalado_pkce_loopback_e_selecao_explicita(self):
        from core.auth import OAuthYouTubeInstalado
        with patch('core.auth.InstalledAppFlow.from_client_config') as factory:
            OAuthYouTubeInstalado().connect(CLIENT, ['https://www.googleapis.com/auth/youtube.readonly'])
            self.assertTrue(factory.call_args.kwargs['autogenerate_code_verifier'])
            args = factory.return_value.run_local_server.call_args.kwargs
            self.assertEqual(args['host'], '127.0.0.1'); self.assertEqual(args['port'], 0)
            self.assertTrue({'consent', 'select_account'} <= set(args['prompt'].split()))
            self.assertEqual(args['authorization_prompt_message'], '')

    def test_paginacao_sdk_e_fechamento_sem_retries_ou_mutacoes(self):
        from core.auth import OAuthYouTubeInstalado
        client = MagicMock()
        request = client.playlists.return_value.list.return_value.execute
        request.side_effect = [
            {'items':[{'id':'PLone','snippet':{'title':'Uma'}}], 'nextPageToken':'page-two'},
            {'items':[{'id':'PLtwo','snippet':{'title':'Duas'}}]}]
        with patch('core.youtube.criar_cliente_youtube', return_value=client):
            result = OAuthYouTubeInstalado().playlists(FakeCredentials())
        self.assertEqual([item['id'] for item in result], ['PLone','PLtwo'])
        self.assertEqual(client.playlists.return_value.list.call_args.kwargs['pageToken'], 'page-two')
        self.assertTrue(all(call.kwargs == {'num_retries':0} for call in request.call_args_list))
        client.close.assert_called_once(); client.videos.assert_not_called()

    def test_categorias_so_apresentam_atribuiveis_na_regiao(self):
        from core.auth import OAuthYouTubeInstalado
        client = MagicMock()
        execute = client.videoCategories.return_value.list.return_value.execute
        execute.return_value = {'items':[{'id':'28','snippet':{'title':'Ciência','assignable':True}},
                                         {'id':'99','snippet':{'title':'Não atribuível','assignable':False}}]}
        with patch('core.youtube.criar_cliente_youtube', return_value=client):
            result = OAuthYouTubeInstalado().categories(FakeCredentials(), 'BR')
            self.assertEqual([item['id'] for item in result], ['28'])
            self.assertEqual(client.videoCategories.return_value.list.call_args.kwargs['regionCode'], 'BR')
            execute.return_value = {'items':[{'id':'28','snippet':{'title':'Sem evidência'}}]}
            with self.assertRaises(ErroConexao):
                OAuthYouTubeInstalado().categories(FakeCredentials(), 'BR')

    def test_erros_sdk_separam_quota_permissao_e_revogacao_sem_segredos(self):
        from core.auth import OAuthYouTubeInstalado
        from googleapiclient.errors import HttpError
        from httplib2 import Response
        for status, reason, code in [(403,'quotaExceeded','quota_unavailable'),
                                     (403,'insufficientPermissions','permission_insufficient'),
                                     (401,'authError','reconnect_required')]:
            client = MagicMock()
            client.channels.return_value.list.return_value.execute.side_effect = HttpError(
                Response({'status':str(status)}), json.dumps({'error':{'message':'FAKE-SECRET',
                    'errors':[{'reason':reason}]}}).encode())
            with patch('core.youtube.criar_cliente_youtube', return_value=client):
                with self.assertRaises(ErroConexao) as caught:
                    OAuthYouTubeInstalado().channels(FakeCredentials())
            self.assertEqual(caught.exception.codigo, code)
            self.assertNotIn('FAKE-SECRET', str(caught.exception))
            client.close.assert_called_once()
