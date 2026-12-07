"""Origem da mídia no motor existente. Preparação 04A não concede execução.

Nenhum staging: caminhos Windows/SMB são compatíveis com o uploader baseado
em arquivo; o lease segura ancestrais/arquivo sem share-delete/share-write.
Evidência serializada é observação, nunca um lease ou autorização reutilizável.
"""
import ctypes
import re
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from core.ingestao_local import (
    _caminho, _configuracao, _erro, _fingerprint, _id, _objeto, _verificar,
)
from core.revisao_ingestao_local import _corrente, _existe, _leitura
from core.snapshot_publicacao import incluir_revisao_ingestao

ORIGEM_LOCAL = 'CREATOR_OS_LOCAL_V1'
BLOQUEIO_EXECUCAO = 'local_execution_blocked'


def usa_origem_local(conteudo):
    return (conteudo.get('origem') in {ORIGEM_LOCAL, 'LOCAL_FILE', 'NAS_FILE'}
            or str(conteudo.get('id') or conteudo.get('conteudo_id') or '').startswith('creatoros_'))


def _tipo_unidade(anchor):
    """DRIVE_FIXED=3, DRIVE_REMOTE=4; outros tipos falham fechados."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    kernel.GetDriveTypeW.restype = ctypes.c_uint
    return kernel.GetDriveTypeW(str(anchor))


def bloquear_execucao_local(conteudo):
    if usa_origem_local(conteudo):
        _erro(BLOQUEIO_EXECUCAO)


def classificar_arquivo(root):
    tipo = _tipo_unidade(root.anchor)
    if tipo == 4:
        return 'NAS_FILE'
    if tipo == 3 and not str(root.anchor).startswith(('\\\\', '//')):
        return 'LOCAL_FILE'
    _erro('media_unavailable')


def _entrada(entrada):
    _objeto(entrada, 'schema_version content_id expected_revision expected_fingerprint')
    if type(entrada['schema_version']) is not int or entrada['schema_version'] != 1:
        _erro('contract_invalid')
    _id(entrada['content_id'])
    if type(entrada['expected_revision']) is not int or not 0 < entrada['expected_revision'] < 2**63:
        _erro('contract_invalid')
    if not isinstance(entrada['expected_fingerprint'], str) or not re.fullmatch('sha256:[0-9a-f]{64}', entrada['expected_fingerprint']):
        _erro('contract_invalid')
    return dict(entrada)


def _atual(conn, content_id):
    row = conn.execute('SELECT * FROM ingestoes_locais WHERE conteudo_id=?', (content_id,)).fetchone() if _existe(conn, 'ingestoes_locais') else None
    if row is None:
        _erro('ingestion_required')
    payload, current = _corrente(conn, row)
    conteudo = dict(conn.execute('SELECT * FROM conteudos WHERE id=?', (content_id,)).fetchone())
    if conteudo['origem'] != ORIGEM_LOCAL:
        _erro('record_drift')
    project = conn.execute('SELECT ativo FROM projetos WHERE id=?', (payload['project_id'],)).fetchone()
    if project is None or project['ativo'] != 1:
        _erro('project_unavailable')
    return payload, current, conteudo


def requisicao_midia_atual(content_id):
    """Somente leitura, sem ler mídia; não comprova disponibilidade."""
    _id(content_id)
    data, _ = _configuracao(verificar_disponibilidade_raizes=False)
    with _leitura(data) as conn:
        payload, current, _ = _atual(conn, content_id)
        return {'schema_version': 1, 'content_id': content_id,
                'expected_revision': payload['intent_revision'], 'expected_fingerprint': current['fingerprint']}


@dataclass(frozen=True)
class MidiaPreparada:
    caminho: Path
    evidencia: dict
    conteudo: dict
    metadados: dict
    payload: dict
    registro: dict


@contextmanager
def preparar_referencia(entrada, *, liberar_banco=False):
    """Lease interno de mídia verificada; caminho original nunca pertence à limpeza."""
    request = _entrada(entrada)
    data, roots = _configuracao(verificar_disponibilidade_raizes=False)
    with ExitStack() as banco, ExitStack() as leases:
        conn = banco.enter_context(_leitura(data))
        payload, current, conteudo = _atual(conn, request['content_id'])
        if (payload['intent_revision'] != request['expected_revision']
                or current['fingerprint'] != request['expected_fingerprint']):
            _erro('revision_conflict')
        ref = payload['media']
        # Mesma política de caminhos da ingestão; não admite uma referência nova.
        _caminho(ref, roots, False)
        origin = classificar_arquivo(roots[ref['root_id']])
        path = leases.enter_context(_verificar(ref, roots))
        identity = {k: current[k] for k in ('content_id', 'intent_id', 'intent_revision',
                   'video_id', 'video_revision', 'project_id', 'fingerprint', 'media')}
        evidence = dict(identity, schema_version=1, status='MEDIA_VALIDATED', origin=origin,
                        media_fingerprint=_fingerprint(identity), staging='NOT_REQUIRED',
                        validated_at=datetime.now(timezone.utc).isoformat(),
                        publication_allowed=False, execution_allowed=False, authorization_created=False,
                        publication_created=False, queue_created=False)
        metadata = dict(conn.execute('SELECT * FROM metadados WHERE conteudo_id=?', (request['content_id'],)).fetchone())
        prepared = MidiaPreparada(path, evidence, incluir_revisao_ingestao(conn, conteudo), metadata, payload, current)
        if liberar_banco:
            # Execução usa CAS transacional, não um SQLite immutable aberto durante escrita.
            # O lease da mídia permanece ativo, inclusive durante o upload.
            banco.close()
        yield prepared


def preparar_midia_local(entrada):
    """Evidência pública sem caminhos físicos, arquivos copiados ou escrita SQLite."""
    with preparar_referencia(entrada) as prepared:
        return prepared.evidencia
