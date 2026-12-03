"""AT-INT-03B.4: referências sintéticas e SQLite temporário, sem publicação."""
import copy
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from typing import Any

from tests import test_ingestao_local as fixtures
from core.ingestao_local import _fingerprint
from core.ingestao_local import ErroIngestaoLocal
from core import repositorio
from core.snapshot_publicacao import calcular_fingerprint_snapshot
from core.repositorio_publicacao import criar_solicitacao_atomica, SnapshotDesatualizadoError


class RevisaoIngestaoTests(unittest.TestCase):
    api: Any
    payload: Any
    data: Any
    media: Any
    file: Any
    setUp = fixtures.IngestaoLocalTests.setUp

    reference = fixtures.IngestaoLocalTests.reference
    rows = fixtures.IngestaoLocalTests.rows
    ingest = fixtures.IngestaoLocalTests.ingest

    def tearDown(self):
        for table in ('publicacoes', 'fila_publicacao', 'etapas_publicacao', 'historico_publicacao',
                      'idempotencia_solicitacao_publicacao', 'autorizacoes_publicacao_consumidas',
                      'solicitacoes_publicacao_supervisionadas'):
            self.assertEqual(len(self.rows(table)), getattr(self, 'expected_counts', {}).get(table, 0), table)

    def rejected(self, request, code):
        with self.assertRaises(ErroIngestaoLocal) as caught:
            self.api.atualizar_ingestao_local(request)
        self.assertEqual(caught.exception.codigo, code)

    def test_publicacao_mesmo_cancelada_bloqueia_atualizacao_sem_apagar_nada(self):
        request = self.request()
        with closing(sqlite3.connect(self.data / 'autotube.db')) as conn:
            conn.execute('''INSERT INTO publicacoes
                (id, conteudo_id, plataforma, privacidade, status) VALUES ('pub_fixture', ?, 'YOUTUBE', 'private', 'CANCELADO')''',
                (request['content_id'],))
            conn.commit()
        self.expected_counts = {'publicacoes': 1}
        before = self.rows('conteudos'), self.rows('metadados'), self.rows('ingestoes_locais')
        self.rejected(request, 'publication_operation_exists')
        self.assertEqual(before, (self.rows('conteudos'), self.rows('metadados'), self.rows('ingestoes_locais')))

    def test_tags_isoladas_invalidam_snapshot_inclusive_no_aba_aba(self):
        original = self.ingest()
        content_id = original['content_id']
        def snapshot():
            return calcular_fingerprint_snapshot(repositorio.obter_conteudo(content_id),
                repositorio.obter_metadados(content_id), {'conteudo_id': content_id, 'privacidade': 'private'})
        first = snapshot()
        updated = self.api.atualizar_ingestao_local(self.request(original, tags=['tag revisada']))
        second = snapshot()
        self.assertNotEqual(first, second)
        self.api.atualizar_ingestao_local(self.request(updated['current'], revision=3, **self.payload['metadata']))
        self.assertNotIn(snapshot(), (first, second))

    def test_concorrencia_mesma_base_tem_um_unico_vencedor(self):
        original = self.ingest()
        requests = [self.request(original, title=title) for title in ('A', 'B')]
        def attempt(request):
            try:
                return self.api.atualizar_ingestao_local(request)['status']
            except ErroIngestaoLocal as error:
                return error.codigo
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, requests))
        self.assertCountEqual(results, ['UPDATED_LOCAL', 'revision_conflict'])
        self.assertEqual(len(self.rows('revisoes_ingestao_local')), 1)

    def test_midia_projeto_e_video_nao_podem_ser_substituidos(self):
        original = self.ingest()
        for key, value in (('video_id', 'outro'), ('video_revision', 2), ('project_id', 'outro')):
            with self.subTest(key=key):
                request = self.request(original)
                request['content'][key] = value
                request['update_id'] = 'upd_' + _fingerprint({k: v for k, v in request.items() if k != 'update_id'}).split(':')[1]
                self.rejected(request, 'identity_change_forbidden')

    def test_thumbnail_todos_metadados_e_referencia_da_midia_preservados(self):
        original = self.ingest()
        image = self.media / 'thumb.png'
        image.write_bytes(b'\x89PNG\r\n\x1a\nfixture sem upload')
        request = self.request(original, title='Outro título', description='Descrição nova', tags=['nativa'],
            hashtags=['#nova'], category='24', playlist='Outra playlist', thumbnail=self.reference(image),
            format='long', visibility='public')
        updated = self.api.atualizar_ingestao_local(request)['current']
        self.assertEqual(updated['metadata'], request['content']['metadata'])
        self.assertEqual(updated['media'], original['media'])
        self.assertEqual(len(self.rows('conteudos')), 1)

    def test_fingerprint_esperado_e_revisao_obsoleta_bloqueados(self):
        original = self.ingest()
        request = self.request(original)
        request['expected_fingerprint'] = 'sha256:' + '0' * 64
        request['update_id'] = 'upd_' + _fingerprint({k: v for k, v in request.items() if k != 'update_id'}).split(':')[1]
        self.rejected(request, 'revision_conflict')
        first = self.request(original)
        self.api.atualizar_ingestao_local(first)
        self.rejected(self.request(original, revision=3), 'revision_conflict')
        self.assertEqual(len(self.rows('revisoes_ingestao_local')), 1)

    def test_snapshot_antigo_recusado_dentro_da_transacao_sem_criar_fila(self):
        original = self.ingest()
        content_id = original['content_id']
        snapshot = calcular_fingerprint_snapshot(repositorio.obter_conteudo(content_id),
            repositorio.obter_metadados(content_id), {'conteudo_id': content_id, 'plataforma': 'YOUTUBE',
            'privacidade': 'private', 'canal_id': None, 'prioridade': 100, 'agendado_para': None})
        self.api.atualizar_ingestao_local(self.request(original, tags=['tag que invalida autorização']))
        with self.assertRaises(SnapshotDesatualizadoError):
            criar_solicitacao_atomica(content_id, 'YOUTUBE', privacidade='private', snapshot_esperado=snapshot)

    def test_fila_orfa_e_resultado_desconhecido_bloqueiam(self):
        request = self.request()
        with closing(sqlite3.connect(self.data / 'autotube.db')) as conn:
            conn.execute("INSERT INTO fila_publicacao (publicacao_id, status) VALUES ('pub_orfa', 'DESCONHECIDO')")
            conn.commit()
        self.expected_counts = {'fila_publicacao': 1}
        self.rejected(request, 'publication_state_unknown')

    def test_solicitacao_supervisionada_orfa_nao_e_tratada_como_ausencia(self):
        request = self.request()
        with closing(sqlite3.connect(self.data / 'autotube.db')) as conn:
            conn.execute("INSERT INTO solicitacoes_publicacao_supervisionadas (publicacao_id, chave_idempotencia) VALUES ('pub_orfa', 'fixture-chave')")
            conn.commit()
        self.expected_counts = {'solicitacoes_publicacao_supervisionadas': 1}
        self.rejected(request, 'publication_state_unknown')

    def test_consulta_nao_migra_nem_grava_e_recusa_schema_extra(self):
        original = self.ingest()
        path = self.data / 'autotube.db'
        before = path.read_bytes()
        evidence = self.api.consultar_revisao_ingestao_local(self.payload['intent_id'])
        self.assertEqual(evidence['current'], original)
        self.assertIsNone(evidence['operation'])
        self.assertEqual(path.read_bytes(), before)
        self.rejected(dict(self.request(original), publish=True), 'contract_invalid')

    def test_autorizacao_duravel_relevante_bloqueia_mesmo_orfa(self):
        request = self.request()
        with closing(sqlite3.connect(self.data / 'autotube.db')) as conn:
            conn.execute('''INSERT INTO autorizacoes_publicacao_consumidas
                (autorizacao_id, publicacao_id, emissor_id, autorizador_id, confirmado_em, expira_em,
                 conteudo_id, plataforma, privacidade, prioridade, snapshot_fingerprint, consumida_em)
                VALUES ('auth_fixture', 'pub_orfa', 'fixture', 'fixture', 'fixture', 'fixture', ?,
                 'YOUTUBE', 'private', 100, 'fixture', 'fixture')''', (request['content_id'],))
            conn.commit()
        self.expected_counts = {'autorizacoes_publicacao_consumidas': 1}
        self.rejected(request, 'publication_operation_exists')

    def test_replay_historico_nao_regride_versao_corrente(self):
        first_request = self.request()
        first = self.api.atualizar_ingestao_local(first_request)
        second = self.api.atualizar_ingestao_local(self.request(first['current'], revision=3, title='Terceira'))
        self.assertEqual(self.api.atualizar_ingestao_local(first_request), first)
        evidence = self.api.consultar_revisao_ingestao_local(self.payload['intent_id'], first_request['update_id'])
        self.assertEqual(evidence['current'], second['current'])
        self.assertEqual(evidence['operation'], first)
        self.assertEqual(len(self.rows('revisoes_ingestao_local')), 2)

    def test_rollback_de_falha_na_persistencia_final(self):
        from unittest.mock import patch
        from core import revisao_ingestao_local as revisions
        original = self.ingest()
        before = self.rows('conteudos'), self.rows('metadados')
        fingerprint = revisions._registro_fingerprint
        calls = []
        def fail(conn, content_id):
            calls.append(content_id)
            if len(calls) == 2:
                raise sqlite3.OperationalError('falha sintética antes de gravar revisão')
            return fingerprint(conn, content_id)
        with patch.object(revisions, '_registro_fingerprint', side_effect=fail):
            self.rejected(self.request(original), 'storage_unavailable')
        self.assertEqual(before, (self.rows('conteudos'), self.rows('metadados')))

    def test_ledger_drift_e_referencia_alternativa_recusados(self):
        original = self.ingest()
        other = self.media / 'outro.mp4'
        other.write_bytes(self.file.read_bytes())
        request = self.request(original)
        request['content']['media'] = self.reference(other)
        request['update_id'] = 'upd_' + _fingerprint({k: v for k, v in request.items() if k != 'update_id'}).split(':')[1]
        self.rejected(request, 'identity_change_forbidden')
        self.api.atualizar_ingestao_local(self.request(original))
        with closing(sqlite3.connect(self.data / 'autotube.db')) as conn:
            conn.execute("UPDATE metadados SET titulo='drift sintético'")
            conn.commit()
        self.rejected(self.request(original, revision=3), 'record_drift')

    def request(self, previous=None, revision=2, **metadata) -> dict[str, Any]:
        previous = previous or self.ingest()
        payload = copy.deepcopy(self.payload)
        payload['intent_revision'] = revision
        payload['metadata'].update(metadata or {'title': 'Título revisado'})
        body = {'schema_version': 1, 'content_id': previous['content_id'],
                'expected_revision': previous['intent_revision'],
                'expected_fingerprint': previous['fingerprint'], 'content': payload}
        return dict(body, update_id='upd_' + _fingerprint(body).split(':')[1])

    def test_atualiza_metadados_preserva_identidades_historico_e_ingestao_v1(self):
        original = self.ingest()
        ledger = self.rows('ingestoes_locais')
        request = self.request(original, tags=['nova tag'], visibility='unlisted', format='long')
        result = self.api.atualizar_ingestao_local(request)
        current = result['current']
        self.assertEqual(result['status'], 'UPDATED_LOCAL')
        for key in ('intent_id', 'content_id', 'video_id', 'video_revision', 'project_id', 'media'):
            self.assertEqual(current[key], original[key], key)
        self.assertEqual(current['intent_revision'], 2)
        self.assertEqual(current['metadata'], request['content']['metadata'])
        self.assertEqual(self.rows('metadados')[0]['titulo'], 'Título íntegro')
        self.assertEqual(self.rows('conteudos')[0]['tipo'], 'LONGO')
        self.assertEqual(self.rows('ingestoes_locais'), ledger)
        self.assertEqual(len(self.rows('revisoes_ingestao_local')), 1)
        self.assertEqual(self.ingest(), original)  # v1 continua replay imutável.
        self.assertEqual(self.api.consultar_ingestao_local(self.payload['intent_id'])['result'], original)
        with self.assertRaises(ErroIngestaoLocal) as caught:
            self.api.ingerir_conteudo_local(request['content'])
        self.assertEqual(caught.exception.codigo, 'identity_conflict')
        self.assertEqual(self.api.atualizar_ingestao_local(request), result)
        evidence = self.api.consultar_revisao_ingestao_local(self.payload['intent_id'], request['update_id'])
        self.assertEqual(evidence['current'], current)
        self.assertEqual(evidence['operation'], result)
        self.assertFalse(result['publication_created'])
        self.assertFalse(result['queue_created'])
