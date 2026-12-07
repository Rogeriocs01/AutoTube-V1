"""Ampliação explícita e rotação com DPAPI temporária e OAuth falso."""
import copy
from unittest.mock import patch, MagicMock
from tests.test_conexao_youtube import VaultFixture, FakeBackend, CLIENT, CHANNEL, FakeCredentials
from core.armazenamento_oauth import ErroConexao
from core.conexao_youtube import ConexaoYouTube, READ_SCOPE

UPLOAD = 'https://www.googleapis.com/auth/youtube.upload'


class PermissaoUploadTests(VaultFixture):
    def setUp(self):
        super().setUp()
        self.backend = FakeBackend()
        self.service = ConexaoYouTube(self.vault, self.backend)
        self.service.configurar_cliente('project', CLIENT)
        result = self.service.operar('connect', 'project', confirmed=True)
        self.service.operar('confirm_identity', 'project', confirmed=True, verification_id=result['verification_id'])

    def test_ampliacao_explicita_minima_e_identidade_revalidada(self):
        with self.assertRaises(ErroConexao): self.service.operar('grant_upload', 'project')
        self.backend.scopes = [READ_SCOPE, UPLOAD]
        with patch.object(self.backend, 'connect', wraps=self.backend.connect) as connect:
            result = self.service.operar('grant_upload', 'project', confirmed=True)
        self.assertEqual(connect.call_args.args[1], [READ_SCOPE, UPLOAD])
        self.assertTrue(result['identity_verified'])
        self.assertTrue(result['permissions']['upload'])
        fake = MagicMock()
        with patch('core.youtube.criar_cliente_youtube', return_value=fake):
            with self.service.cliente_publicacao('project', CHANNEL) as client:
                self.assertIs(client, fake)
        fake.close.assert_called_once()
        self.assertFalse(result['execution_allowed'])

    def test_upload_sem_permissao_ou_canal_divergente_bloqueia(self):
        with self.assertRaises(ErroConexao):
            with self.service.cliente_publicacao('project', CHANNEL): self.fail('não pode publicar')
        self.backend.scopes = [READ_SCOPE, UPLOAD]
        self.backend.remote_id = 'UC' + 'B' * 22
        result = self.service.operar('grant_upload', 'project', confirmed=True)
        self.assertEqual(result['state'], 'channel_mismatch')
        with self.assertRaises(ErroConexao):
            with self.service.cliente_publicacao('project', CHANNEL): self.fail('canal divergente')
        self.assertEqual(self.service.operar('status', 'project')['expected_channel_id'], CHANNEL)

    def test_substituir_cliente_invalida_tokens_sem_apagar_destino(self):
        replacement = copy.deepcopy(CLIENT)
        replacement['installed']['client_id'] = 'replacement.apps.googleusercontent.com'
        self.service.configurar_cliente('project', replacement)
        state = self.vault.ler('project', 'state')
        assert state is not None
        self.assertEqual(state['expected_channel_id'], CHANNEL)
        self.assertTrue(all(not item.get('credential') for item in state['accounts'].values()))
        self.assertFalse(self.service.operar('status', 'project')['identity_verified'])
