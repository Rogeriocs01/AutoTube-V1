"""AT-INT-05: consulta pública, exclusivamente SQLite/mídia sintéticos."""
import json
import sqlite3
import unittest
from contextlib import closing
from tests import test_ingestao_local as fixtures


class PainelPublicacoesTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.IngestaoLocalTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.api, self.payload, self.data = fixture.api, fixture.payload, fixture.data
        self.content = self.api.ingerir_conteudo_local(self.payload)['content_id']
        self.path = self.data / 'autotube.db'
        with closing(sqlite3.connect(self.path)) as conn, conn:
            for index, status in enumerate(('AGUARDANDO', 'PROCESSANDO', 'CONCLUIDO', 'ERRO', 'RECONCILIACAO')):
                job = 'pub_' + str(index) * 32
                conn.execute('''INSERT INTO publicacoes(id,conteudo_id,plataforma,canal_id,privacidade,status,external_id,data_criacao,data_atualizacao)
                    VALUES(?,?,'YOUTUBE',?,'private',?,?,?,?)''',
                    (job, self.content, 'UC'+'A'*22, status, 'Abcdef12345' if index == 2 else None,
                     f'2026-12-05T12:00:0{index}', f'2026-12-05T12:00:0{index}'))
                conn.execute('''INSERT INTO fila_publicacao(publicacao_id,status,prioridade,tentativas,max_tentativas,data_criacao,data_atualizacao)
                    VALUES(?,?,100,1,1,'2026-12-05','2026-12-05')''', (job, status))
            conn.execute("INSERT INTO historico_publicacao(publicacao_id,etapa,status,mensagem,detalhes,data_evento) VALUES(?,?,?,?,?,?)",
                ('pub_'+'1'*32, 'UPLOAD','PROCESSANDO','Progresso do envio privado.',json.dumps({'progress_percent':42}),'2026-12-05'))
            conn.execute("INSERT INTO historico_publicacao(publicacao_id,etapa,status,mensagem,detalhes,data_evento) VALUES(?,?,?,?,?,?)",
                ('pub_'+'3'*32, 'UPLOAD','ERRO','SECRET-NEVER-RETURN', 'token=SECRET-NEVER-RETURN','2026-12-05'))

    def test_fila_paginada_estados_progresso_e_eventos_sem_escrita(self):
        before = self.path.read_bytes()
        result = self.api.monitorar_publicacoes({'limit':2, 'offset':0})
        self.assertEqual(result['total'], 5)
        self.assertEqual(len(result['items']), 2)
        self.assertEqual(result['counts'], dict(waiting=1,running=1,completed=1,error=1,uncertain=1))
        self.assertTrue(result['has_more'])
        running = self.api.monitorar_publicacoes({'state':'running'})['items'][0]
        self.assertEqual(running['progress_percent'], 42)
        waiting = self.api.monitorar_publicacoes({'state':'waiting'})['items'][0]
        self.assertIsNone(waiting['progress_percent'])
        receipt = self.api.monitorar_publicacoes({'state':'completed'})['items'][0]
        self.assertEqual(receipt['video_url'], 'https://www.youtube.com/watch?v=Abcdef12345')
        self.assertIsNone(receipt['progress_percent'], 'ID sem evento de upload não inventa percentual')
        detail = self.api.monitorar_publicacoes({'job_id':'pub_'+'3'*32})
        self.assertEqual(detail['event_total'],1)
        self.assertNotIn('SECRET',json.dumps(detail))
        self.assertEqual(before,self.path.read_bytes())

    def test_rejeita_parametros_e_nao_importa_motor(self):
        import sys
        before = set(sys.modules)
        for request in ({'limit':True},{'offset':-1},{'limit':101},{'state':'sql'}, {'execute':True}, {'job_id':'../bad'}):
            with self.subTest(request=request), self.assertRaises(ValueError):
                self.api.monitorar_publicacoes(request)
        self.assertFalse({'core.conexao_youtube','core.pipeline'} & (set(sys.modules)-before))
