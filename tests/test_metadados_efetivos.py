"""AT-INT-04B: contratos e cliente falso; SQLite/mídia exclusivamente temporários."""
import copy
import json
import unittest
from typing import Any
from unittest.mock import Mock, patch

from tests import test_origem_midia as fixtures


class MetadadosEfetivosTests(unittest.TestCase):
    servico: Any
    api: Any
    data: Any
    media: Any
    file: Any
    payload: Any
    setUp = fixtures.OrigemMidiaTests.setUp
    tearDown = fixtures.OrigemMidiaTests.tearDown
    reference = fixtures.OrigemMidiaTests.reference
    rows = fixtures.OrigemMidiaTests.rows
    ingest = fixtures.OrigemMidiaTests.ingest

    def preview(self, **kwargs):
        self.result = self.ingest()
        return self.servico.previsualizar_publicacao(self.result['content_id'], **kwargs)

    def test_contrato_vinculado_payload_exato_sem_escrita(self):
        self.result = self.ingest()
        before = (self.data / 'autotube.db').read_bytes()
        preview = self.servico.previsualizar_publicacao(self.result['content_id'])
        effective = preview['metadados_efetivos']
        self.assertEqual(effective['schema_version'], 1)
        self.assertEqual(effective['binding']['fingerprint'], self.result['fingerprint'])
        self.assertEqual(effective['binding']['snapshot_fingerprint'], preview['snapshot_fingerprint'])
        self.assertEqual(effective['integrated_metadata'], self.payload['metadata'])
        self.assertEqual(effective['youtube']['videos_insert']['body'], {
            'snippet': {'title': 'Título íntegro', 'description': 'Descrição\n#original\n\n#outra',
                        'tags': ['tag nativa', 'outra'], 'categoryId': '22'},
            'status': {'privacyStatus': 'private'}})
        self.assertTrue(effective['ready_for_simulation'])
        self.assertFalse(effective['execution_allowed'])
        self.assertFalse(effective['publication_allowed'])
        self.assertFalse(effective['authentication_verified'])
        self.assertFalse(preview['elegivel'])
        self.assertEqual(before, (self.data / 'autotube.db').read_bytes())
        self.assertNotIn('shorts', effective['youtube']['videos_insert']['body'])

    def test_hashtags_sem_duplicacao_preservam_descricao(self):
        self.payload['metadata'].update(description='Literal  \n#Original texto #outraExtra',
                                        hashtags=['#original', '#outra', '#outra'])
        effective = self.preview()['metadados_efetivos']
        self.assertEqual(effective['youtube']['videos_insert']['body']['snippet']['description'],
                         'Literal  \n#Original texto #outraExtra\n\n#outra')
        self.assertEqual(effective['integrated_metadata']['hashtags'], ['#original', '#outra', '#outra'])

    def test_classificacao_infantil_explicita_propaga(self):
        self.payload['metadata']['made_for_kids'] = True
        effective = self.preview()['metadados_efetivos']
        self.assertIs(effective['youtube']['videos_insert']['body']['status']['selfDeclaredMadeForKids'], True)

    def test_classificacao_nao_infantil_explicita_propaga(self):
        self.payload['metadata']['made_for_kids'] = False
        effective = self.preview()['metadados_efetivos']
        self.assertIs(effective['youtube']['videos_insert']['body']['status']['selfDeclaredMadeForKids'], False)

    def test_classificacao_ausente_nao_e_convertida_em_nao_infantil(self):
        effective = self.preview()['metadados_efetivos']
        self.assertNotIn('selfDeclaredMadeForKids', effective['youtube']['videos_insert']['body']['status'])

    def test_classificacao_invalida_nao_e_coagida_para_booleano(self):
        from core.ingestao_local import ErroIngestaoLocal
        for invalid in ('false', 0, 1, [], {}):
            self.payload['metadata']['made_for_kids'] = invalid
            with self.assertRaises(ErroIngestaoLocal):
                self.ingest()

    def test_categoria_explicita_e_privacidade_nao_sobrescritas(self):
        self.payload['metadata'].update(category='Ciência e tecnologia', visibility='unlisted', playlist='')
        preview = self.preview(privacidade='public')
        effective = preview['metadados_efetivos']
        self.assertEqual(effective['youtube']['videos_insert']['body']['snippet']['categoryId'], '28')
        self.assertEqual(effective['youtube']['videos_insert']['body']['status']['privacyStatus'], 'unlisted')
        self.assertIn('identity_mismatch', [e['code'] for e in effective['errors']])
        self.assertFalse(effective['ready_for_simulation'])

    def test_categoria_desconhecida_e_limites_sao_explicitos(self):
        self.payload['metadata'].update(category='categoria inventada', title='x' * 101)
        effective = self.preview()['metadados_efetivos']
        self.assertEqual({e['code'] for e in effective['errors']}, {'metadata_invalid', 'field_incompatible'})
        self.assertIsNone(effective['youtube']['videos_insert'])
        self.assertFalse(effective['ready_for_simulation'])

    def test_playlist_nome_nao_e_id_e_formato_nao_forca_shorts(self):
        effective = self.preview()['metadados_efetivos']
        playlist = effective['youtube']['playlist']
        self.assertEqual(playlist['reference'], 'Nome manual, não ID')
        self.assertIsNone(playlist['remote_id'])
        self.assertEqual(playlist['status'], 'REMOTE_VALIDATION_REQUIRED')
        self.assertEqual(effective['field_status']['format'], 'PLATFORM_CLASSIFIED')
        self.assertFalse(effective['destination']['channel_verified'])

    def test_thumbnail_revalidada_e_alteracao_e_incompatibilidade(self):
        cover = self.media / 'cover.png'
        cover.write_bytes(b'\x89PNG\r\n\x1a\n' + b'synthetic cover')
        self.payload['metadata']['thumbnail'] = self.reference(cover)
        self.result = self.ingest()
        before = (self.data / 'autotube.db').read_bytes()
        preview = self.servico.previsualizar_publicacao(self.result['content_id'])
        effective = preview['metadados_efetivos']
        self.assertEqual(effective['youtube']['thumbnail']['status'], 'LOCAL_VALIDATED')
        self.assertEqual(effective['youtube']['thumbnail']['reference'], self.reference(cover))
        cover.write_bytes(b'alterada')
        preview = self.servico.previsualizar_publicacao(self.result['content_id'])
        self.assertEqual(preview['preparacao_midia']['status'], 'MEDIA_VALIDATED')
        self.assertIn('thumbnail_invalid', [e['code'] for e in preview['metadados_efetivos']['errors']])
        self.assertFalse(preview['metadados_efetivos']['ready_for_simulation'])
        self.assertEqual(before, (self.data / 'autotube.db').read_bytes())

    def test_revisao_nova_invalida_contrato_e_snapshot(self):
        from core.ingestao_local import _fingerprint
        old = self.preview()
        updated = copy.deepcopy(self.payload)
        updated['intent_revision'] = 2
        updated['metadata']['tags'] = ['nova tag']
        request: dict[str, Any] = dict(schema_version=1, content_id=self.result['content_id'], expected_revision=1,
                       expected_fingerprint=self.result['fingerprint'], content=updated)
        request['update_id'] = 'upd_' + _fingerprint(request).split(':')[1]
        self.api.atualizar_ingestao_local(request)
        new = self.servico.previsualizar_publicacao(self.result['content_id'])
        self.assertNotEqual(old['snapshot_fingerprint'], new['snapshot_fingerprint'])
        self.assertNotEqual(old['metadados_efetivos']['contract_fingerprint'], new['metadados_efetivos']['contract_fingerprint'])
        self.assertEqual(new['metadados_efetivos']['binding']['intent_revision'], 2)
        self.assertEqual(new['metadados_efetivos']['youtube']['videos_insert']['body']['snippet']['tags'], ['nova tag'])

    def test_uploader_real_compartilha_construtor_com_cliente_falso(self):
        from core import youtube
        effective = self.preview()['metadados_efetivos']
        client, media = Mock(), object()
        request = youtube._criar_requisicao_video(client, media, metadados_efetivos=effective)
        self.assertIs(request, client.videos.return_value.insert.return_value)
        client.videos.return_value.insert.assert_called_once_with(
            part='snippet,status', body=effective['youtube']['videos_insert']['body'], media_body=media)
        request.next_chunk.assert_not_called()
        with patch.object(youtube, 'obter_configuracao_youtube', side_effect=AssertionError('sem credenciais/config')):
            with self.assertRaises(Exception) as caught:
                youtube.publicar_video(self.file, 'ignorado', metadados_efetivos=effective)
        self.assertEqual(getattr(caught.exception, 'codigo', None), 'local_execution_blocked')

    def test_contrato_adulterado_recusado_antes_do_cliente(self):
        from core import youtube
        original = self.preview()['metadados_efetivos']
        for change in ('category', 'boolean', 'version'):
            with self.subTest(change=change):
                effective = copy.deepcopy(original)
                if change == 'category':
                    effective['youtube']['videos_insert']['body']['snippet']['categoryId'] = '999'
                elif change == 'boolean':
                    effective['execution_allowed'] = 0
                else:
                    effective['schema_version'] = True
                client = Mock()
                with self.assertRaises(ValueError) as caught:
                    youtube._criar_requisicao_video(client, object(), metadados_efetivos=effective)
                self.assertEqual(getattr(caught.exception, 'codigo', None), 'metadata_invalid')
                client.videos.assert_not_called()

    def test_pos_upload_sao_requisicoes_independentes_do_mesmo_video(self):
        from core import youtube
        client, media = Mock(), object()
        youtube._criar_requisicao_playlist(client, 'fixture-video', 'fixture-playlist')
        youtube._criar_requisicao_thumbnail(client, 'fixture-video', media)
        client.playlistItems.return_value.insert.assert_called_once_with(part='snippet', body={'snippet': {
            'playlistId': 'fixture-playlist', 'resourceId': {'kind': 'youtube#video', 'videoId': 'fixture-video'}}})
        client.thumbnails.return_value.set.assert_called_once_with(videoId='fixture-video', media_body=media)
        client.videos.assert_not_called()

    def test_pipeline_compila_head_e_consumo_direto_do_uploader_sob_lease(self):
        from contextlib import closing
        from core.pipeline import preparar_publicacao_local
        from core import youtube
        self.result = self.ingest()
        request = dict(schema_version=1, content_id=self.result['content_id'], expected_revision=1,
                       expected_fingerprint=self.result['fingerprint'])
        params = dict(conteudo_id=self.result['content_id'], privacidade='private', canal_id=None,
                      plataforma='YOUTUBE', agendado_para=None)
        with preparar_publicacao_local(request, params) as (prepared, effective):
            self.assertEqual(prepared.caminho, self.file)
            media = youtube.MediaFileUpload(str(prepared.caminho), mimetype='video/*', resumable=True)
            with closing(media.stream()):
                self.assertEqual(media.getbytes(0, 100), self.file.read_bytes())
                client = Mock()
                youtube._criar_requisicao_video(client, media, metadados_efetivos=effective)
                self.assertEqual(client.videos.return_value.insert.call_args.kwargs['body']['snippet']['tags'], ['tag nativa', 'outra'])
                with self.assertRaises(OSError):
                    self.file.open('wb').close()
        self.assertEqual(self.file.read_bytes(), b'video sintetico para teste local')

    def test_legacy_google_drive_mantem_corpo_e_consumo_no_uploader_existente(self):
        from contextlib import closing
        from core import youtube
        client = Mock()
        client.videos.return_value.insert.return_value.next_chunk.return_value = (None, {'id': 'fixture-video'})
        media = youtube.MediaFileUpload(str(self.file), mimetype='video/*', resumable=True)
        with closing(media.stream()), patch.object(youtube, 'obter_configuracao_youtube', return_value={'categoria_id': '22'}), \
                patch.object(youtube, 'validar_canal_youtube', return_value=True), \
                patch.object(youtube, 'conectar_youtube', return_value=client), \
                patch.object(youtube, 'MediaFileUpload', return_value=media), \
                patch.object(youtube, 'obter_credenciais_youtube', side_effect=AssertionError('sem credenciais')):
            self.assertEqual(youtube.publicar_video(self.file, 'Legado', 'Literal', 'unlisted'), 'fixture-video')
        client.videos.return_value.insert.assert_called_once_with(part='snippet,status', media_body=media,
            body={'snippet': {'title': 'Legado', 'description': 'Literal', 'categoryId': '22'},
                  'status': {'privacyStatus': 'unlisted', 'selfDeclaredMadeForKids': False}})
        client.videos.return_value.insert.return_value.next_chunk.assert_called_once_with()

    def test_erros_remotos_somente_classificacao_sem_retry_ou_vazamento(self):
        from core.metadados_efetivos import classificar_erro_plataforma
        for status, reason, code in [(400, 'invalidTitle', 'metadata_invalid'),
            (401, 'authError', 'credential_insufficient'), (403, 'insufficientPermissions', 'permission_insufficient'),
            (403, 'quotaExceeded', 'platform_limit'), (429, '', 'platform_limit'), (503, '', 'result_unknown')]:
            with self.subTest(code=code):
                result = classificar_erro_plataforma(status, reason)
                self.assertEqual(result['code'], code)
                self.assertFalse(result['automatic_retry'])
                self.assertTrue(result['guidance'])
                self.assertNotIn('authError', json.dumps(result))
        self.assertEqual(classificar_erro_plataforma(400, 'invalidTitle', external_id='fixture')['code'], 'result_unknown')
