"""AT-INT-04A: somente mídia sintética e SQLite temporário; sem NAS real."""
import copy
import json
import logging
import os
import sqlite3
import subprocess
import unittest
from contextlib import closing
from pathlib import PureWindowsPath
from unittest.mock import patch
from typing import Any, cast

from tests import test_ingestao_local as fixtures


class OrigemMidiaTests(unittest.TestCase):

    reference = fixtures.IngestaoLocalTests.reference
    rows = fixtures.IngestaoLocalTests.rows
    ingest = fixtures.IngestaoLocalTests.ingest
    api: Any
    file: Any
    data: Any
    payload: Any
    media: Any
    base: Any

    def tearDown(self):
        for table in ('publicacoes', 'fila_publicacao', 'etapas_publicacao', 'historico_publicacao',
                      'idempotencia_solicitacao_publicacao', 'autorizacoes_publicacao_consumidas',
                      'solicitacoes_publicacao_supervisionadas'):
            self.assertEqual(len(self.rows(table)), getattr(self, 'expected_counts', {}).get(table, 0), table)

    def setUp(self):
        fixtures.IngestaoLocalTests.setUp(cast(Any, self))
        from core import logger
        context = patch.object(logger, 'obter_logger', return_value=logging.getLogger('fixture.offline'))
        context.start()
        self.addCleanup(context.stop)
        from core.servico_publicacao_db import ServicoPublicacaoDB
        self.servico = ServicoPublicacaoDB()

    def rejected(self, request, code):
        from core.ingestao_local import ErroIngestaoLocal
        with self.assertRaises(ErroIngestaoLocal) as caught:
            self.api.preparar_midia_local(request)
        self.assertEqual(caught.exception.codigo, code)

    def request(self):
        result = self.ingest()
        return {'schema_version': 1, 'content_id': result['content_id'],
                'expected_revision': result['intent_revision'], 'expected_fingerprint': result['fingerprint']}

    def test_preparacao_local_integra_sem_drive_sem_copia_sem_efeitos(self):
        request = self.request()
        before = (self.file.read_bytes(), self.file.stat().st_mtime_ns,
                  (self.data / 'autotube.db').read_bytes())
        result = self.api.preparar_midia_local(request)
        self.assertEqual(result['status'], 'MEDIA_VALIDATED')
        self.assertEqual(result['origin'], 'LOCAL_FILE')
        self.assertEqual(result['intent_revision'], request['expected_revision'])
        self.assertEqual(result['fingerprint'], request['expected_fingerprint'])
        self.assertEqual(result['media'], self.payload['media'])
        self.assertEqual(result['staging'], 'NOT_REQUIRED')
        for key in ('publication_allowed', 'execution_allowed', 'authorization_created', 'publication_created', 'queue_created'):
            self.assertIs(result[key], False)
        self.assertNotIn('physical_path', result)
        self.assertEqual(before, (self.file.read_bytes(), self.file.stat().st_mtime_ns,
                                  (self.data / 'autotube.db').read_bytes()))

    def test_nas_mapeado_e_unc_classificados_sem_acessar_rede(self):
        from core.origem_midia import classificar_arquivo
        request = self.request()
        with patch('core.origem_midia._tipo_unidade', return_value=4):
            self.assertEqual(classificar_arquivo(PureWindowsPath(r'\\servidor-falso\share\finalizados')), 'NAS_FILE')
            self.assertEqual(classificar_arquivo(PureWindowsPath('N:/finalizados')), 'NAS_FILE')
            self.assertEqual(self.api.preparar_midia_local(request)['origin'], 'NAS_FILE')

    def test_ausente_alterado_indisponivel_e_raiz_nao_autorizada(self):
        request = self.request()
        data = self.file.read_bytes()
        self.file.unlink()
        self.rejected(request, 'media_invalid')
        self.file.write_bytes(b'x' * len(data))
        self.rejected(request, 'integrity_mismatch')
        self.file.write_bytes(data)
        with patch('core.origem_midia._tipo_unidade', return_value=1):
            self.rejected(request, 'media_unavailable')
        with patch.dict(os.environ, {'AUTOTUBE_INGESTION_ROOTS': '{}'}):
            self.rejected(request, 'configuration_invalid')
        with patch.dict(os.environ, {'AUTOTUBE_INGESTION_ROOTS': json.dumps({'outro': str(self.media)})}):
            self.rejected(request, 'media_invalid')
        wrong = copy.deepcopy(request)
        wrong['expected_revision'] += 1
        self.rejected(wrong, 'revision_conflict')

    def test_previa_oficial_local_sem_exigir_ids_drive_mas_execucao_bloqueada(self):
        request = self.request()
        result = self.servico.previsualizar_publicacao(request['content_id'])
        self.assertFalse(result['elegivel'])
        self.assertEqual(result['preparacao_midia']['status'], 'MEDIA_VALIDATED')
        self.assertTrue(result['verificacoes_locais']['midia_validada'])
        self.assertFalse(result['verificacoes_locais']['drive_file_id_aplicavel'])
        self.assertIsNotNone(result['snapshot_fingerprint'])
        self.assertEqual([item['codigo'] for item in result['motivos_bloqueio']], ['local_execution_blocked'])
        self.assertEqual(result['efeitos'], dict(solicitacoes_criadas=0, itens_fila_criados=0,
            eventos_criados=0, publicacoes_executadas=0, chamadas_externas=0))

    def test_solicitacao_e_emissao_de_autorizacao_local_bloqueadas(self):
        from core.ingestao_local import ErroIngestaoLocal
        from core.autorizacao_publicacao import EmissorAutorizacaoSupervisionada, ErroAutorizacaoSupervisionada
        request = self.request()
        issuer = EmissorAutorizacaoSupervisionada('fixture-only')
        context = issuer.criar_contexto_operador('fixture-only')
        with self.assertRaises(ErroAutorizacaoSupervisionada):
            issuer.emitir(context, request['content_id'], None, 'YOUTUBE', 'private', 100, None, 'sha256:' + '0' * 64)
        with self.assertRaises(ErroIngestaoLocal) as caught:
            self.servico.criar_solicitacao(request['content_id'])
        self.assertEqual(caught.exception.codigo, 'local_execution_blocked')

    def test_pipeline_e_reparo_drive_nao_recebem_original_local(self):
        from core import pipeline
        from core.ingestao_local import ErroIngestaoLocal
        request = self.request()
        from core import repositorio
        content = repositorio.obter_conteudo(request['content_id'])
        video = self.servico.adaptar_video_pipeline(content)
        with patch.object(pipeline, 'baixar_video') as download, patch.object(pipeline, 'mover_video_para_publicados') as move, \
                patch.object(pipeline, 'publicar_video') as upload, patch.object(pipeline, 'excluir_arquivo_temporario') as cleanup, \
                patch('core.servico_publicacao_db.mover_video_para_publicados') as repair:
            for call in (lambda: pipeline.processar_publicacao(request['content_id'], video, 'private'),
                         lambda: pipeline.preparar_proximo_video(request['content_id'], video),
                         lambda: self.servico.executar_reparo_drive('pub_fixture', content)):
                with self.assertRaises(ErroIngestaoLocal):
                    call()
            for mock in (download, move, upload, cleanup, repair):
                mock.assert_not_called()
        self.assertTrue(self.file.exists())

    def test_repositorio_bloqueia_solicitacao_direta_e_aquisicao_de_fixture_preexistente(self):
        from core.ingestao_local import ErroIngestaoLocal
        from core.repositorio_publicacao import criar_solicitacao_atomica, adquirir_execucao
        request = self.request()
        with self.assertRaises(ErroIngestaoLocal):
            criar_solicitacao_atomica(request['content_id'], 'YOUTUBE', privacidade='private')
        self.assertEqual(self.rows('publicacoes'), [])
        self.assertEqual(self.rows('fila_publicacao'), [])
        with closing(sqlite3.connect(self.data / 'autotube.db')) as conn:
            conn.execute("INSERT INTO publicacoes (id, conteudo_id, plataforma, privacidade, status) VALUES ('pub_fixture', ?, 'YOUTUBE', 'private', 'PENDENTE')", (request['content_id'],))
            conn.execute("INSERT INTO fila_publicacao (publicacao_id, status) VALUES ('pub_fixture', 'PENDENTE')")
            conn.commit()
        self.expected_counts = {'publicacoes': 1, 'fila_publicacao': 1}
        before = self.rows('publicacoes'), self.rows('fila_publicacao')
        with self.assertRaises(ErroIngestaoLocal):
            adquirir_execucao('pub_fixture')
        self.assertEqual(before, (self.rows('publicacoes'), self.rows('fila_publicacao')))

    def test_lease_pinando_original_bloqueia_escrita_e_rename_mas_admite_leitura(self):
        from core.pipeline import preparar_midia_pipeline
        from core.ingestao_local import _DESCRITORES_MIDIA_LEITURA
        from googleapiclient.http import MediaFileUpload
        with preparar_midia_pipeline(self.request()) as prepared:
            self.assertEqual(prepared.caminho.read_bytes(), self.file.read_bytes())
            uploader = MediaFileUpload(str(prepared.caminho), mimetype='video/mp4', resumable=True)
            with closing(uploader.stream()):
                self.assertEqual(uploader.getbytes(0, self.payload['media']['size_bytes']), self.file.read_bytes())
            for action in (lambda: self.file.write_bytes(b'alteracao'), lambda: self.file.rename(self.file.with_name('outro.mp4'))):
                with self.assertRaises(OSError):
                    action()
        self.assertFalse(_DESCRITORES_MIDIA_LEITURA)

    def test_nova_revisao_invalida_preparacao_antiga(self):
        from core.ingestao_local import _fingerprint
        request = self.request()
        before = self.api.preparar_midia_local(request)
        content = copy.deepcopy(self.payload)
        content['intent_revision'] += 1
        content['metadata']['tags'] = ['novas tags']
        revision = dict(request, content=content)
        revision['update_id'] = 'upd_' + _fingerprint(revision).split(':')[1]
        self.api.atualizar_ingestao_local(revision)
        self.rejected(request, 'revision_conflict')
        preview = self.servico.previsualizar_publicacao(request['content_id'])
        self.assertNotEqual(before['media_fingerprint'], preview['preparacao_midia']['media_fingerprint'])

    def test_raiz_substituida_por_junction_recusada(self):
        request = self.request()
        real = self.base / 'midia-fisica'
        self.media.rename(real)
        result = subprocess.run(['cmd', '/c', 'mklink', '/J', str(self.media), str(real)], capture_output=True)
        self.assertEqual(result.returncode, 0)
        self.rejected(request, 'media_invalid')

    def test_previa_arquivo_alterado_ou_ausente_sem_snapshot_reutilizavel(self):
        request = self.request()
        self.file.write_bytes(b'midia substituida')
        changed = self.servico.previsualizar_publicacao(request['content_id'])
        self.assertEqual(changed['preparacao_midia']['status'], 'MEDIA_CHANGED')
        self.assertIsNone(changed['snapshot_fingerprint'])
        self.file.unlink()
        missing = self.servico.previsualizar_publicacao(request['content_id'])
        self.assertEqual(missing['preparacao_midia']['status'], 'MEDIA_UNAVAILABLE')
        self.assertIsNone(missing['snapshot_fingerprint'])

    def test_legado_drive_continua_com_validacoes_e_download_existentes(self):
        from core import pipeline, repositorio
        repositorio.salvar_conteudo('legacy_fixture', 'projeto', id_legado='YT_FIXTURE',
            tipo='LONGO', nome_arquivo='legado.mp4', drive_file_id='drive_fixture')
        repositorio.salvar_metadados('legacy_fixture', titulo='Legado')
        preview = self.servico.previsualizar_publicacao('legacy_fixture')
        self.assertTrue(preview['elegivel'])
        self.assertNotIn('preparacao_midia', preview)
        legacy = self.servico.adaptar_video_pipeline(repositorio.obter_conteudo('legacy_fixture'))
        with patch.object(pipeline, 'baixar_video', return_value=self.file) as download, patch('builtins.print'):
            self.assertEqual(pipeline.preparar_proximo_video('YT_FIXTURE', legacy), self.file)
        download.assert_called_once_with(drive_id='drive_fixture', nome_arquivo='legado.mp4')
