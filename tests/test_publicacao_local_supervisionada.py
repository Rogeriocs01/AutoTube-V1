"""04D: motor real, SQLite/mídia temporários e cliente YouTube falso; rede proibida."""
import copy
import logging
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from tests.test_ingestao_local import IngestaoLocalTests

CHANNEL = 'UC' + 'A' * 22
VIDEO = 'Abcdef12345'


class FakeYouTube:
    def __init__(self, fixture):
        self.fixture = fixture
        self.calls = 0
        self.fail = False
        self.body = {}
        self.on_chunk = lambda: None
        self.remote_channel = CHANNEL
        self.remote_visibility = 'private'

    def videos(self):
        return self

    def insert(self, **parameters):
        self.calls += 1
        self.body = parameters['body']
        self.fixture.assertEqual(self.fixture.rows('publicacoes')[0]['status'], 'PROCESSANDO')
        self.fixture.assertEqual(len(self.fixture.rows('autorizacoes_publicacao_consumidas')), 1)
        self.fixture.assertEqual(parameters['media_body'].getbytes(0, 100), self.fixture.file.read_bytes())
        for action in (lambda: self.fixture.file.write_bytes(b'changed'),
                       lambda: self.fixture.file.rename(self.fixture.file.with_name('other.mp4'))):
            with self.fixture.assertRaises(OSError):
                action()
        return self

    def next_chunk(self, num_retries=0):
        self.fixture.assertEqual(num_retries, 0)
        self.on_chunk()
        if self.fail:
            raise TimeoutError('FAKE-SENSITIVE-NEVER-RETURN')
        return None, {'id': VIDEO}

    def list(self, **parameters):
        return self

    def execute(self, num_retries=0):
        self.fixture.assertEqual(num_retries, 0)
        return {'items': [{'id': VIDEO, 'snippet': {'channelId': self.remote_channel},
                           'status': {'privacyStatus': self.remote_visibility}}]}


class FakeConnection:
    def __init__(self, client):
        self.client = client
        self.code: str | None = None

    @contextmanager
    def cliente_publicacao(self, project, channel):
        from core.armazenamento_oauth import ErroConexao
        if self.code:
            raise ErroConexao(self.code)
        yield self.client


class PublicacaoLocalTests(IngestaoLocalTests):
    # Reuse only fixture helpers, not the inherited ingestion suite.
    def tearDown(self):
        pass

    def setUp(self):
        super().setUp()
        self.payload['metadata'].update(playlist='', made_for_kids=False)
        logger = patch('core.logger.obter_logger', return_value=logging.getLogger('fixture.offline'))
        logger.start(); self.addCleanup(logger.stop)
        from core.publicacao_local_supervisionada import PublicacaoLocalSupervisionada
        self.client = FakeYouTube(self)
        self.connection = FakeConnection(self.client)
        self.service = PublicacaoLocalSupervisionada(conexao=self.connection)
        self.ingested = self.ingest()
        preview = self.service.servico.previsualizar_publicacao(self.ingested['content_id'], canal_id=CHANNEL)
        now = datetime.now(timezone.utc)
        self.request = {'schema_version': 1, 'intent_id': 'private_fixture',
            'media_request': {'schema_version': 1, 'content_id': self.ingested['content_id'],
                'expected_revision': self.ingested['intent_revision'], 'expected_fingerprint': self.ingested['fingerprint']},
            'project_id': 'projeto', 'channel_id': CHANNEL, 'snapshot_fingerprint': preview['snapshot_fingerprint'],
            'confirmed': True, 'operator_id': 'fixture-windows-session',
            'confirmed_at': now.isoformat(), 'expires_at': (now + timedelta(seconds=60)).isoformat()}

    def test_privado_lease_persistencia_e_duplicidade(self):
        before = self.file.read_bytes(), self.file.stat().st_mtime_ns
        result = self.service.publicar(self.request)
        self.assertEqual(result['status'], 'CONCLUIDO')
        self.assertEqual(result['external_id'], VIDEO)
        self.assertEqual(self.client.body['status'], {'privacyStatus': 'private', 'selfDeclaredMadeForKids': False})
        self.assertEqual(self.client.body['snippet']['tags'], self.payload['metadata']['tags'])
        self.assertEqual(before, (self.file.read_bytes(), self.file.stat().st_mtime_ns))
        self.assertEqual(self.service.consultar('private_fixture')['external_id'], VIDEO)
        self.service.publicar(self.request)
        self.assertEqual(self.client.calls, 1)
        second = dict(self.request, intent_id='private_other')
        with self.assertRaises(Exception): self.service.publicar(second)
        self.assertEqual(self.client.calls, 1)
        self.assertEqual(len(self.rows('publicacoes')), 1)

    def test_identidade_e_permissao_insuficientes(self):
        for code in ('channel_mismatch', 'permission_insufficient'):
            self.connection.code = code
            with self.subTest(code=code), self.assertRaises(Exception):
                self.service.publicar(self.request)
        self.assertEqual(self.client.calls, 0)
        self.assertEqual(self.rows('publicacoes'), [])

    def test_midia_alterada_autorizacao_invalida_e_vencida(self):
        for change in ({'confirmed': False}, {'expires_at': '2000-01-01T00:00:00+00:00'},
                       {'snapshot_fingerprint': 'sha256:' + '0' * 64}):
            with self.subTest(change=change), self.assertRaises(Exception):
                self.service.publicar(dict(self.request, **change))
        self.file.write_bytes(b'changed media')
        with self.assertRaises(Exception): self.service.publicar(self.request)
        self.assertEqual(self.client.calls, 0)
        self.assertEqual(self.rows('publicacoes'), [])

    def test_resultado_incerto_nao_repete_nem_vira_nova_intencao(self):
        self.client.fail = True
        result = self.service.publicar(self.request)
        self.assertEqual(result['status'], 'RECONCILIACAO')
        self.assertIsNone(result['external_id'])
        self.assertNotIn('SENSITIVE', str(result))
        self.service.publicar(self.request)
        with self.assertRaises(Exception): self.service.publicar(dict(self.request, intent_id='private_other'))
        self.assertEqual(self.client.calls, 1)
        self.assertEqual(self.rows('fila_publicacao')[0]['tentativas'], 1)

    def test_falha_apos_upload_preserva_id_e_nao_repete(self):
        with patch.object(self.service.servico, 'finalizar_sucesso', side_effect=OSError('FAKE')):
            result = self.service.publicar(self.request)
        self.assertIn(result['status'], {'PARCIAL', 'RECONCILIACAO'})
        self.assertEqual(self.service.consultar('private_fixture')['external_id'], VIDEO)
        self.service.publicar(self.request)
        self.assertEqual(self.client.calls, 1)


    def test_progresso_persistido_sem_contar_chunks_como_tentativas(self):
        class Progress:
            def progress(self): return 0.5
        def chunks(num_retries=0):
            self.assertEqual(num_retries, 0)
            if not getattr(self.client, 'progress_sent', False):
                self.client.progress_sent = True
                return Progress(), None
            observed = self.service.consultar(self.request['intent_id'])
            self.assertEqual(observed['progress_percent'], 50)
            self.assertEqual(self.rows('fila_publicacao')[0]['tentativas'], 1)
            return None, {'id': VIDEO}
        with patch.object(self.client, 'next_chunk', side_effect=chunks):
            result = self.service.publicar(self.request)
        self.assertEqual(result['progress_percent'], 100)
        stages = {row['etapa']: row for row in self.rows('etapas_publicacao')}
        self.assertEqual(stages['UPLOAD']['tentativas'], 1)
        for name in ('PLAYLIST', 'THUMBNAIL', 'DRIVE'):
            self.assertEqual(stages[name]['status'], 'IGNORADO')

    def test_execucao_concorrente_nao_dispara_segundo_upload(self):
        import threading
        started, release = threading.Event(), threading.Event()
        results, errors = [], []
        def hold():
            started.set()
            if not release.wait(5): raise RuntimeError('fixture timeout')
        self.client.on_chunk = hold
        def execute():
            try: results.append(self.service.publicar(self.request))
            except Exception as error: errors.append(type(error).__name__)
        thread = threading.Thread(target=execute)
        thread.start()
        try:
            self.assertTrue(started.wait(3))
            observed = self.service.publicar(self.request)
            self.assertEqual(observed['status'], 'PROCESSANDO')
            with self.assertRaises(Exception): self.service.publicar(dict(self.request, intent_id='other_concurrent'))
            self.assertEqual(self.client.calls, 1)
        finally:
            release.set(); thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results[0]['external_id'], VIDEO)

    def test_reconciliacao_confere_canal_privado_e_preserva_id(self):
        self.client.fail = True
        self.service.publicar(self.request)
        reconciliation = {'intent_id': self.request['intent_id'], 'external_id': VIDEO, 'confirmed': True}
        for channel, visibility in (('UC'+'B'*22, 'private'), (CHANNEL, 'public')):
            self.client.remote_channel, self.client.remote_visibility = channel, visibility
            with self.assertRaises(Exception): self.service.reconciliar(reconciliation)
            self.assertIsNone(self.service.consultar(self.request['intent_id'])['external_id'])
        self.client.remote_channel, self.client.remote_visibility = CHANNEL, 'private'
        result = self.service.reconciliar(reconciliation)
        self.assertEqual(result['external_id'], VIDEO)
        self.assertEqual(result['status'], 'CONCLUIDO')
        with self.assertRaises(Exception): self.service.reconciliar(dict(reconciliation, external_id='Zbcdef12345'))
        self.assertEqual(self.client.calls, 1)


# unittest otherwise discovers the inherited ingestion tests too.
for _name in list(IngestaoLocalTests.__dict__):
    if _name.startswith('test_'):
        setattr(PublicacaoLocalTests, _name, None)
