"""Contrato de ingestão: somente SQLite temporário e mídia sintética."""
import copy
import hashlib
import json
import os
import socket
import sqlite3
import sys
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from core import database, repositorio
from core.interface_autotube import InterfaceAutoTube


class IngestaoLocalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=os.environ['TMPDIR'])
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.data = self.base / 'AutoTube-Integration'
        self.media = self.base / 'media'
        self.media.mkdir()
        self.file = self.media / 'video.mp4'
        self.file.write_bytes(b'video sintetico para teste local')
        self.env = {'LOCALAPPDATA': str(self.base), 'AUTOTUBE_DATA_ROOT': str(self.data),
                    'AUTOTUBE_INGESTION_ROOTS': json.dumps({'canal': str(self.media)})}
        for context in (patch.dict(os.environ, self.env),
                        patch.object(database, 'PASTA_AUTOTUBE_DATA', self.data),
                        patch.object(database, 'ARQUIVO_BANCO', self.data / 'autotube.db')):
            context.start()
            self.addCleanup(context.stop)
        database.criar_schema()
        repositorio.salvar_projeto('projeto', 'Projeto existente')
        self.api = InterfaceAutoTube()
        network = patch.object(socket.socket, 'connect', side_effect=AssertionError('rede proibida'))
        network.start()
        self.addCleanup(network.stop)
        self.payload = {
            'schema_version': 1, 'video_id': 'finished_teste', 'video_revision': 1,
            'intent_id': 'draft_teste', 'intent_revision': 1, 'project_id': 'projeto',
            'media': self.reference(self.file),
            'metadata': {'title': 'Título íntegro', 'description': 'Descrição\n#original',
                         'tags': ['tag nativa', 'outra'], 'hashtags': ['#original', '#outra'],
                         'category': '22', 'playlist': 'Nome manual, não ID',
                         'visibility': 'private', 'format': 'shorts', 'thumbnail': None}}

    def reference(self, path):
        return {'root_id': 'canal', 'relative_path': path.name,
                'size_bytes': path.stat().st_size,
                'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}

    def ingest(self, payload=None):
        return self.api.ingerir_conteudo_local(self.payload if payload is None else payload)

    def rows(self, table):
        with closing(sqlite3.connect(self.data / 'autotube.db')) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(f'SELECT * FROM {table}')]

    def error(self, code, payload=None):
        from core.ingestao_local import ErroIngestaoLocal
        with self.assertRaises(ErroIngestaoLocal) as caught:
            self.ingest(payload)
        self.assertEqual(code, caught.exception.codigo)

    def tearDown(self):
        for table in ('publicacoes', 'fila_publicacao', 'etapas_publicacao',
                      'historico_publicacao', 'idempotencia_solicitacao_publicacao',
                      'autorizacoes_publicacao_consumidas', 'solicitacoes_publicacao_supervisionadas'):
            self.assertEqual([], self.rows(table), table)

    def test_persistencia_metadados_sem_alterar_originais(self):
        before = self.file.read_bytes(), self.file.stat().st_mtime_ns
        result = self.ingest()
        self.assertEqual('INGESTED_LOCAL', result['status'])
        self.assertFalse(result['publication_allowed'])
        self.assertFalse(result['execution_allowed'])
        content = repositorio.obter_conteudo(result['content_id'])
        assert content is not None
        self.assertEqual('SHORTS', content['tipo'])
        self.assertIsNone(content['drive_file_id'])
        self.assertIsNone(content['id_legado'])
        metadata = repositorio.obter_metadados(content['id'])
        assert metadata is not None
        self.assertEqual(self.payload['metadata']['description'], metadata['descricao'])
        self.assertEqual('#original #outra', metadata['hashtags'])
        self.assertIsNone(metadata['playlist_id'])
        self.assertEqual('Nome manual, não ID', metadata['playlist_nome'])
        ledger = self.rows('ingestoes_locais')[0]
        self.assertEqual(self.payload, json.loads(ledger['payload_json']))
        self.assertEqual(before, (self.file.read_bytes(), self.file.stat().st_mtime_ns))

    def test_consulta_somente_leitura_ausencia_rollback_e_ingestao_existente(self):
        path = self.data / 'autotube.db'
        before = path.read_bytes()
        absent = self.api.consultar_ingestao_local(self.payload['intent_id'])
        self.assertEqual(absent['status'], 'ABSENT')
        self.assertIsNone(absent['result'])
        self.assertEqual(path.read_bytes(), before)
        payload = copy.deepcopy(self.payload)
        payload['project_id'] = 'projeto-ainda-ausente'
        self.error('project_unavailable', payload)
        self.assertEqual(self.api.consultar_ingestao_local(payload['intent_id'])['status'], 'ABSENT')
        with closing(sqlite3.connect(path)) as conn:
            self.assertIsNone(conn.execute("SELECT name FROM sqlite_master WHERE name='ingestoes_locais'").fetchone())
        result = self.ingest()
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("UPDATE projetos SET ativo=0 WHERE id='projeto'")
            conn.commit()
        self.error('project_unavailable')  # This error alone is NOT proof of absence.
        before = path.read_bytes()
        found = self.api.consultar_ingestao_local(self.payload['intent_id'])
        self.assertEqual(found['status'], 'INGESTED_LOCAL')
        self.assertEqual(found['result'], result)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(found['publication_created'])
        self.assertFalse(found['queue_created'])

    def test_repeticao_reabertura_fingerprint_e_ordem_de_chaves(self):
        first = self.ingest()
        self.api = InterfaceAutoTube()
        reverse = dict(reversed(list(self.payload.items())))
        self.assertEqual(first, self.ingest(reverse))
        self.assertEqual(1, len(self.rows('conteudos')))
        self.assertEqual(1, len(self.rows('ingestoes_locais')))

    def test_conflitos_imutaveis(self):
        self.ingest()
        for field, value in (('video_revision', 2), ('intent_revision', 2),
                             ('video_id', 'outro'), ('project_id', 'outro')):
            payload = copy.deepcopy(self.payload)
            payload[field] = value
            self.error('identity_conflict', payload)
        payload = copy.deepcopy(self.payload)
        payload['metadata']['title'] = 'Alterado'
        self.error('identity_conflict', payload)
        self.assertEqual(1, len(self.rows('conteudos')))

    def test_nova_intencao_explicita_mesma_midia_sem_copia(self):
        first = self.ingest()
        self.payload['intent_id'] = 'draft_outra_intencao'
        second = self.ingest()
        self.assertNotEqual(first['content_id'], second['content_id'])
        self.assertEqual(2, len(self.rows('conteudos')))
        self.assertEqual([self.file], list(self.media.iterdir()))

    def test_nova_intencao_nao_aceita_revisao_divergente_do_video(self):
        self.ingest()
        self.payload['intent_id'] = 'outra'
        self.payload['video_revision'] = 2
        self.error('video_conflict')

    def test_concorrencia_idempotente(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.ingest(), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(1, len(self.rows('conteudos')))

    def test_integridade_tamanho_hash_e_replay_revalidado(self):
        self.payload['media']['size_bytes'] += 1
        self.error('integrity_mismatch')
        self.payload['media'] = self.reference(self.file)
        self.ingest()
        self.file.write_bytes(b'x' * self.file.stat().st_size)
        self.error('integrity_mismatch')

    def test_caminhos_extensoes_e_arquivos_recusados(self):
        for name in ('../video.mp4', '/video.mp4', 'C:/video.mp4', 'sub/../video.mp4',
                     'video.mp4:ads', 'sub\\video.mp4', 'NUL.mp4', 'video.mp4.', 'video.exe',
                     'ausente.mp4'):
            with self.subTest(name=name):
                self.payload['media']['relative_path'] = name
                self.error('media_invalid')
        self.payload['media'] = self.reference(self.file)
        self.payload['media']['root_id'] = 'nao-autorizada'
        self.error('media_invalid')

    def test_junction_escape_e_raiz_junction_recusados(self):
        outside = self.base / 'outside'
        outside.mkdir()
        (outside / 'video.mp4').write_bytes(self.file.read_bytes())
        junction = self.media / 'link'
        subprocess.run(['cmd.exe', '/c', 'mklink', '/J', str(junction), str(outside)],
                       check=True, capture_output=True)
        self.addCleanup(lambda: os.rmdir(junction) if junction.exists() else None)
        self.payload['media']['relative_path'] = 'link/video.mp4'
        self.error('media_invalid')
        self.payload['media']['relative_path'] = 'video.mp4'
        with patch.dict(os.environ, {'AUTOTUBE_INGESTION_ROOTS': json.dumps({'canal': str(junction)})}):
            self.error('configuration_invalid')

    def test_thumbnail_preservada_validada_e_nao_copiada(self):
        image = self.media / 'thumb.png'
        image.write_bytes(b'\x89PNG\r\n\x1a\n' + b'sintetica')
        self.payload['metadata']['thumbnail'] = self.reference(image)
        self.ingest()
        self.assertEqual(self.payload, json.loads(self.rows('ingestoes_locais')[0]['payload_json']))
        image.write_bytes(b'invalid')
        self.error('integrity_mismatch')

    def test_contrato_estrito_sem_normalizar_identificadores(self):
        cases = []
        for key, value in (('schema_version', True), ('schema_version', 2),
                           ('video_revision', True), ('intent_revision', 0),
                           ('video_id', ' finished_teste'), ('unknown', 'valor')):
            p = copy.deepcopy(self.payload)
            p[key] = value
            cases.append(p)
        for field, value in (('tags', '#nao-lista'), ('hashtags', ['sem-prefixo']),
                             ('visibility', 'friends'), ('format', 'reel'), ('extra', True)):
            p = copy.deepcopy(self.payload)
            p['metadata'][field] = value
            cases.append(p)
        for payload in cases:
            self.error('contract_invalid', payload)
        self.assertEqual([], self.rows('conteudos'))

    def test_isolamento_fail_closed_antes_de_conectar(self):
        cases = ({'AUTOTUBE_DATA_ROOT': ''}, {'AUTOTUBE_DATA_ROOT': str(self.base)},
                 {'LOCALAPPDATA': ''}, {'AUTOTUBE_INGESTION_ROOTS': ''},
                 {'AUTOTUBE_INGESTION_ROOTS': '{}'}, {'AUTOTUBE_INGESTION_ROOTS': '{bad'})
        for env in cases:
            with patch.dict(os.environ, env), patch.object(database, 'conectar_banco') as connect:
                self.error('configuration_invalid')
                connect.assert_not_called()
        with patch.object(database, 'ARQUIVO_BANCO', self.base / 'errado.db'), \
                patch.object(database, 'conectar_banco') as connect:
            self.error('configuration_invalid')
            connect.assert_not_called()

    def test_registro_explicito_de_projeto_sem_sobrescrita(self):
        self.payload['project_id'] = 'novo'
        self.error('project_unavailable')
        first = self.api.registrar_projeto_local('novo', 'Projeto local')
        self.assertFalse(first['channel_verified'])
        self.assertEqual(first, self.api.registrar_projeto_local('novo', 'Projeto local'))
        from core.ingestao_local import ErroIngestaoLocal
        with self.assertRaises(ErroIngestaoLocal) as caught:
            self.api.registrar_projeto_local('novo', 'Renomeado')
        self.assertEqual('identity_conflict', caught.exception.codigo)
        self.ingest()

    def test_projeto_inativo_recusado(self):
        repositorio.salvar_projeto('projeto', 'Projeto existente', ativo=False)
        self.error('project_unavailable')

    def test_rollback_atomico_e_migracao_retrocompativel(self):
        from core import ingestao_local
        before = self.rows('projetos')
        with patch.object(ingestao_local, 'salvar_metadados', side_effect=sqlite3.IntegrityError('fixture')):
            self.error('storage_unavailable')
        self.assertEqual([], self.rows('conteudos'))
        self.assertEqual(before, self.rows('projetos'))
        self.ingest()
        database.criar_schema()
        self.assertEqual(before, self.rows('projetos'))
        with closing(sqlite3.connect(self.data / 'autotube.db')) as conn:
            self.assertEqual('ok', conn.execute('PRAGMA integrity_check').fetchone()[0])
            self.assertEqual([], conn.execute('PRAGMA foreign_key_check').fetchall())

    def test_drift_do_conteudo_operacional_nao_retorna_falso_sucesso(self):
        result = self.ingest()
        repositorio.salvar_metadados(result['content_id'], titulo='Mudança legada')
        self.error('record_drift')

    def test_entrada_nao_importa_motor_de_publicacao(self):
        code = ('import sys; from core.interface_autotube import InterfaceAutoTube; '
                'assert "core.servico_publicacao_db" not in sys.modules; '
                'assert "core.pipeline" not in sys.modules')
        subprocess.run([sys.executable, '-B', '-c', code], check=True,
                       capture_output=True, env=os.environ.copy())


    def test_identidade_alternativa_da_mesma_midia_e_recusada(self):
        self.ingest()
        self.payload['intent_id'] = 'outra'
        self.payload['video_id'] = 'id_alternativo'
        self.error('video_conflict')
        duplicate = self.media / 'duplicado.mp4'
        duplicate.write_bytes(self.file.read_bytes())
        self.payload['media'] = self.reference(duplicate)
        self.error('video_conflict')

    def test_handles_impedem_troca_e_escrita_durante_validacao(self):
        from core.ingestao_local import _verificar
        with _verificar(self.payload['media'], {'canal': self.media}):
            with self.assertRaises(PermissionError):
                self.file.write_bytes(b'alteracao')
            with self.assertRaises(PermissionError):
                self.media.rename(self.base / 'media_trocada')
        self.ingest()

    def test_banco_hardlink_e_rede_recusados_antes_da_conexao(self):
        from core import ingestao_local
        hardlink = self.base / 'outro.db'
        os.link(self.data / 'autotube.db', hardlink)
        with patch.object(database, 'conectar_banco') as connect:
            self.error('configuration_invalid')
            connect.assert_not_called()
        hardlink.unlink()
        with patch.object(ingestao_local.ctypes, 'WinDLL') as dll, \
                patch.object(database, 'conectar_banco') as connect:
            dll.return_value.GetDriveTypeW.return_value = 4
            self.error('configuration_invalid')
            connect.assert_not_called()

    def test_configuracao_raizes_ambiguas_e_armazenamento_junction(self):
        child = self.media / 'sub'
        child.mkdir()
        cases = ({'a': str(self.media), 'b': str(child)},
                 {'a': str(self.base)}, {'a': 'relativa'}, {'a': str(self.media / '..')})
        for roots in cases:
            with patch.dict(os.environ, {'AUTOTUBE_INGESTION_ROOTS': json.dumps(roots)}):
                self.error('configuration_invalid')
        raw = '{"a": ' + json.dumps(str(self.media)) + ', "a": ' + json.dumps(str(self.media)) + '}'
        with patch.dict(os.environ, {'AUTOTUBE_INGESTION_ROOTS': raw}):
            self.error('configuration_invalid')
        real_data = self.base / 'data-real-fixture'
        self.data.rename(real_data)
        subprocess.run(['cmd.exe', '/c', 'mklink', '/J', str(self.data), str(real_data)],
                       check=True, capture_output=True)
        try:
            with patch.object(database, 'conectar_banco') as connect:
                self.error('configuration_invalid')
                connect.assert_not_called()
        finally:
            os.rmdir(self.data)
            real_data.rename(self.data)

    def test_projeto_desativado_bloqueia_replay(self):
        self.ingest()
        repositorio.salvar_projeto('projeto', 'Projeto existente', ativo=False)
        self.error('project_unavailable')

    def test_falha_final_do_ledger_reverte_conteudo_e_metadados(self):
        self.ingest()
        with closing(database.conectar_banco()) as conn:
            conn.execute('''CREATE TRIGGER falhar_ingestao BEFORE INSERT ON ingestoes_locais
                BEGIN SELECT RAISE(ABORT, 'fixture'); END''')
            conn.commit()
        before = self.rows('conteudos'), self.rows('metadados'), self.rows('ingestoes_locais')
        self.payload['intent_id'] = 'segunda'
        self.error('storage_unavailable')
        self.assertEqual(before, (self.rows('conteudos'), self.rows('metadados'), self.rows('ingestoes_locais')))

    def test_migracao_preserva_registros_legados_e_schema_original(self):
        repositorio.salvar_conteudo('legado', 'projeto', id_legado='YT_0001',
                                   tipo='LONGO', drive_file_id='drive-falso')
        repositorio.salvar_metadados('legado', titulo='Original legado')
        before = self.rows('conteudos'), self.rows('metadados')
        with closing(database.conectar_banco()) as conn:
            schema = conn.execute("SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        self.ingest()
        self.assertEqual(before[0], [r for r in self.rows('conteudos') if r['id'] == 'legado'])
        self.assertEqual(before[1], [r for r in self.rows('metadados') if r['conteudo_id'] == 'legado'])
        with closing(database.conectar_banco()) as conn:
            database.migrar_ingestao_local(conn)
            conn.commit()
            for row in schema:
                actual = conn.execute('SELECT sql FROM sqlite_master WHERE name = ?', (row['name'],)).fetchone()
                self.assertEqual(row['sql'], actual['sql'])

    def test_referencia_ausente_vazia_diretorio_e_thumbnail_invalida(self):
        empty = self.media / 'empty.mp4'
        empty.touch()
        payload = copy.deepcopy(self.payload)
        payload['media'] = self.reference(empty)
        self.error('contract_invalid', payload)
        self.file.unlink()
        self.file.mkdir()
        self.error('media_invalid')
        self.file.rmdir()
        self.file.write_bytes(b'video sintetico para teste local')
        image = self.media / 'thumb.png'
        image.write_bytes(b'nao e imagem')
        self.payload['metadata']['thumbnail'] = self.reference(image)
        self.error('media_invalid')


if __name__ == '__main__':
    unittest.main()
