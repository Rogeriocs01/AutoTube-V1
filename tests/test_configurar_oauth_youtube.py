"""BUG-006: importador offline, cliente fictício e cofre Windows temporário."""
import io
import json
import os
import stat
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.armazenamento_oauth import CofreOAuth, ErroConexao, _id
from core.configurar_oauth_youtube import main


CLIENT = {'installed': {
    'client_id': 'fixture.apps.googleusercontent.com',
    'client_secret': 'BUG006-SYNTHETIC-SECRET',
    'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
    'token_uri': 'https://oauth2.googleapis.com/token',
}}
PROJECT = 'yt-rogeriosouzatech'


class ImportadorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.local = Path(temporary.name).resolve()
        self.root = self.local / 'AutoTube-Integration'
        self.file = self.local / 'fixture.json'
        self.file.write_text(json.dumps(CLIENT), encoding='utf-8-sig')
        env = patch.dict(os.environ, {
            'LOCALAPPDATA': str(self.local), 'AUTOTUBE_DATA_ROOT': str(self.root),
        })
        env.start(); self.addCleanup(env.stop)
        for target in ('socket.socket.connect', 'sqlite3.connect',
                       'core.conexao_youtube.ConexaoYouTube._backend'):
            guard = patch(target, side_effect=AssertionError('External operation forbidden'))
            guard.start(); self.addCleanup(guard.stop)

    def invoke(self, project=PROJECT, path=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch('sys.argv', ['importador', project, str(path or self.file)]):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = main()
        output = stdout.getvalue()
        self.assertEqual(stderr.getvalue(), '')
        for secret in ('BUG006-SYNTHETIC-SECRET', 'RAW-ERROR-SENTINEL', str(self.file), 'client_secret'):
            self.assertNotIn(secret, output)
        self.assertFalse((self.root / 'autotube.db').exists())
        return code, output

    def assert_error(self, expected, project=PROJECT, path=None):
        code, output = self.invoke(project, path)
        self.assertEqual(code, 1)
        self.assertIn('[' + expected + ']', output)

    def test_projeto_operacional_com_cliente_sintetico_e_cofre_real(self):
        self.assertEqual(_id(PROJECT), PROJECT)
        code, output = self.invoke()
        self.assertEqual(code, 0, output)
        vault = CofreOAuth()
        self.assertEqual(vault.ler(PROJECT, 'client'), CLIENT)
        self.assertNotIn(b'BUG006-SYNTHETIC-SECRET', vault.caminho(PROJECT, 'client').read_bytes())
        self.assertFalse(vault.caminho(PROJECT, 'state').exists())

    def test_cli_real_em_subprocesso_com_fixture_sintetica(self):
        command = [sys.executable, '-B', '-X', 'utf8', '-m',
                   'core.configurar_oauth_youtube', PROJECT, str(self.file)]
        for valid in (True, False):
            if not valid:
                self.file.write_text('{', encoding='utf-8')
            result = subprocess.run(command, cwd=Path(__file__).resolve().parents[1],
                                    env=dict(os.environ), capture_output=True, text=True,
                                    encoding='utf-8', timeout=15)
            self.assertEqual(result.returncode, 0 if valid else 1)
            self.assertEqual(result.stderr, '')
            self.assertNotIn('BUG006-SYNTHETIC-SECRET', result.stdout)
            if not valid:
                self.assertIn('[invalid_file]', result.stdout)
        self.assertFalse((self.root / 'autotube.db').exists())

    def test_argumentos_ausentes_exibem_somente_uso_seguro(self):
        output = io.StringIO()
        with patch('sys.argv', ['importador']), redirect_stdout(output):
            self.assertEqual(main(), 1)
        self.assertIn('[usage]', output.getvalue())
        self.assertFalse(self.root.exists())

    def test_identificador_invalido_recusado_antes_de_ler_arquivo(self):
        with patch('pathlib.Path.read_text', side_effect=AssertionError('Must not read')) as read:
            for project in ('../project', '', 'a' * 121):
                with self.subTest(project_length=len(project)):
                    self.assert_error('invalid_project_id', project)
            read.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_ambiente_incorreto_nao_le_arquivo(self):
        with patch.dict(os.environ, {'AUTOTUBE_DATA_ROOT': str(self.local / 'wrong')}):
            with patch('pathlib.Path.read_text', side_effect=AssertionError('Must not read')) as read:
                self.assert_error('isolated_environment_required')
                read.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_arquivo_ausente_invalido_e_formato_incompativel(self):
        self.assert_error('file_not_found', path=self.local / 'absent.json')
        for content in ('{', '\ufeff', 'x' * 65537):
            with self.subTest(size=len(content)):
                self.file.write_text(content, encoding='utf-8')
                self.assert_error('invalid_file')
        self.file.write_bytes(b'\xff')
        self.assert_error('invalid_file')
        for client in ({'web': CLIENT['installed']}, {}, [],
                       {'installed': dict(CLIENT['installed'], token_uri='https://invalid.example/token')}):
            with self.subTest(kind=type(client).__name__):
                self.file.write_text(json.dumps(client), encoding='utf-8')
                self.assert_error('desktop_client_required')
        self.assertFalse(self.root.exists())

    def test_leitura_sem_permissao_nao_expoe_excecao(self):
        with patch('pathlib.Path.read_text', side_effect=PermissionError('RAW-ERROR-SENTINEL')):
            self.assert_error('file_permission_denied')

    def test_erros_inesperados_nao_expoem_conteudo(self):
        with patch('core.conexao_youtube.ConexaoYouTube.configurar_cliente',
                   side_effect=RuntimeError('RAW-ERROR-SENTINEL BUG006-SYNTHETIC-SECRET')):
            self.assert_error('unexpected_error')
        with patch('core.conexao_youtube.ConexaoYouTube.configurar_cliente',
                   side_effect=ErroConexao('RAW-ERROR-SENTINEL')):
            self.assert_error('unexpected_error')

    def test_concorrencia_recusada_sem_sobrescrever_cliente(self):
        vault = CofreOAuth()
        with vault.exclusivo(PROJECT):
            self.assert_error('connection_busy')
        self.assertFalse(vault.caminho(PROJECT, 'client').exists())

    def test_dpapi_nativo_falha_sem_substituir_cliente_existente(self):
        vault = CofreOAuth()
        vault.salvar(PROJECT, 'client', CLIENT)
        before = vault.caminho(PROJECT, 'client').read_bytes()
        with patch('core.armazenamento_oauth.ctypes.windll.crypt32.CryptProtectData', return_value=0):
            self.assert_error('dpapi_failed')
        self.assertEqual(vault.caminho(PROJECT, 'client').read_bytes(), before)
        with patch('core.armazenamento_oauth.ctypes.windll.crypt32.CryptUnprotectData', return_value=0):
            with self.assertRaises(ErroConexao) as failure:
                vault.ler(PROJECT, 'client')
        self.assertEqual(failure.exception.codigo, 'secure_storage_unavailable')
        self.assertEqual(failure.exception.diagnostico, 'dpapi_failed')

    def test_falhas_de_acl_e_sid_sao_distintas(self):
        with patch('core.armazenamento_oauth.subprocess.run', side_effect=subprocess.CalledProcessError(
                1, 'RAW-ERROR-SENTINEL', output=b'BUG006-SYNTHETIC-SECRET')):
            self.assert_error('acl_failed')
        with patch('core.armazenamento_oauth.subprocess.run', return_value=SimpleNamespace(stdout=b'INVALID-SID')):
            self.assert_error('acl_failed')
        for api in ('ConvertStringSecurityDescriptorToSecurityDescriptorW', 'SetFileSecurityW'):
            with self.subTest(api=api):
                with patch('core.armazenamento_oauth.ctypes.windll.advapi32.' + api, return_value=0):
                    self.assert_error('acl_failed')

    def test_falha_de_armazenamento_preserva_cliente_e_distingue_permissoes(self):
        vault = CofreOAuth()
        vault.salvar(PROJECT, 'client', CLIENT)
        before = vault.caminho(PROJECT, 'client').read_bytes()
        for error, expected in ((PermissionError('RAW-ERROR-SENTINEL'), 'storage_permission_denied'),
                                (OSError('RAW-ERROR-SENTINEL'), 'storage_failed'),
                                (RuntimeError('RAW-ERROR-SENTINEL'), 'unexpected_error')):
            with self.subTest(expected=expected):
                with patch('core.armazenamento_oauth.os.replace', side_effect=error):
                    self.assert_error(expected)
                self.assertEqual(vault.caminho(PROJECT, 'client').read_bytes(), before)
                self.assertEqual(list(vault.root.glob('.oauth-*')), [])

    def test_reparse_point_simulado_recusado_antes_de_ler_arquivo(self):
        info = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
        with patch('pathlib.Path.lstat', return_value=info):
            with patch('pathlib.Path.read_text', side_effect=AssertionError('Must not read')) as read:
                self.assert_error('unsafe_storage_path')
                read.assert_not_called()
        self.assertFalse(self.root.exists())


if __name__ == '__main__':
    unittest.main()
