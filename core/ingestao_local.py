"""Ingestão local v1. Não importa nem chama o motor de publicação.

Referências imutáveis por intenção; dados completos no ledger e projeção nos
conteúdos/metadados existentes. Segurança nativa Windows, fail-closed.
"""
import ctypes
import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import NoReturn

from config import EXTENSOES_VIDEO
from core import database
from core.repositorio import salvar_conteudo, salvar_metadados, salvar_projeto

_DESCRITORES_MIDIA_LEITURA = set()


class ErroIngestaoLocal(ValueError):
    """Erro público estável, sem caminho físico ou exceção interna."""

    def __init__(self, codigo):
        self.codigo = codigo
        super().__init__(codigo)


def _erro(codigo) -> NoReturn:
    raise ErroIngestaoLocal(codigo)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False)


def _fingerprint(value):
    return 'sha256:' + hashlib.sha256(_json(value).encode('utf-8')).hexdigest()


def _texto(value, limite, *, vazio=False):
    if (not isinstance(value, str) or len(value) > limite or '\x00' in value
            or (not vazio and not value.strip())):
        _erro('contract_invalid')
    try:
        value.encode('utf-8')
    except UnicodeError:
        _erro('contract_invalid')


def _id(value):
    _texto(value, 200)
    if value != value.strip() or any(ord(char) < 32 for char in value):
        _erro('contract_invalid')


def _objeto(value, keys):
    if type(value) is not dict or set(value) != set(keys.split()):
        _erro('contract_invalid')


def _referencia(value):
    _objeto(value, 'root_id relative_path size_bytes sha256')
    _id(value['root_id'])
    _texto(value['relative_path'], 2048)
    if type(value['size_bytes']) is not int or value['size_bytes'] <= 0:
        _erro('contract_invalid')
    if not isinstance(value['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', value['sha256']):
        _erro('contract_invalid')


def _contrato(entrada):
    _objeto(entrada, 'schema_version video_id video_revision intent_id intent_revision project_id media metadata')
    if type(entrada['schema_version']) is not int or entrada['schema_version'] != 1:
        _erro('contract_invalid')
    for key in ('video_id', 'intent_id', 'project_id'):
        _id(entrada[key])
    for key in ('video_revision', 'intent_revision'):
        if type(entrada[key]) is not int or not 0 < entrada[key] < 2**63:
            _erro('contract_invalid')
    _referencia(entrada['media'])
    metadata = entrada['metadata']
    required = set('title description tags hashtags category playlist visibility format thumbnail'.split())
    if type(metadata) is not dict or not required <= set(metadata) or set(metadata) - required - {'made_for_kids'}:
        _erro('contract_invalid')
    if metadata.get('made_for_kids') is not None and type(metadata['made_for_kids']) is not bool:
        _erro('contract_invalid')
    for key, limit in (('title', 200), ('description', 10000), ('category', 200), ('playlist', 500)):
        _texto(metadata[key], limit, vazio=key in ('description', 'playlist'))
    for key in ('tags', 'hashtags'):
        values = metadata[key]
        if type(values) is not list or len(values) > 100:
            _erro('contract_invalid')
        for value in values:
            _texto(value, 200)
            if key == 'hashtags' and not re.fullmatch(r'#[^\s#]+', value):
                _erro('contract_invalid')
    if metadata['visibility'] not in ('private', 'unlisted', 'public'):
        _erro('contract_invalid')
    if metadata['format'] not in ('shorts', 'long'):
        _erro('contract_invalid')
    if metadata['thumbnail'] is not None:
        _referencia(metadata['thumbnail'])
    # Congela o valor recebido; nenhuma referência mutável do chamador é retida.
    return json.loads(_json(entrada))


def _sem_links(path):
    for part in reversed((path, *path.parents)):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            _erro('configuration_invalid')


def _absoluto(value):
    if not value or not isinstance(value, str):
        _erro('configuration_invalid')
    path = Path(value)
    if (not path.is_absolute() or '..' in path.parts or str(path).startswith(('\\\\?\\', '\\\\.\\'))
            or ':' in str(path)[len(path.anchor):]):
        _erro('configuration_invalid')
    return path


def _pares_unicos(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _erro('configuration_invalid')
        result[key] = value
    return result


def _configuracao(*, verificar_disponibilidade_raizes=True):
    try:
        if os.name != 'nt':
            _erro('configuration_invalid')
        local = _absoluto(os.environ.get('LOCALAPPDATA'))
        data = _absoluto(os.environ.get('AUTOTUBE_DATA_ROOT'))
        expected = local / 'AutoTube-Integration'
        if (data != expected or Path(database.PASTA_AUTOTUBE_DATA) != expected
                or Path(database.ARQUIVO_BANCO) != expected / 'autotube.db'):
            _erro('configuration_invalid')
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
        kernel.GetDriveTypeW.restype = ctypes.c_uint
        if kernel.GetDriveTypeW(data.anchor) != 3:
            _erro('configuration_invalid')
        _sem_links(data / 'autotube.db')
        if (data / 'autotube.db').stat().st_nlink != 1:
            _erro('configuration_invalid')
        for suffix in ('-wal', '-shm', '-journal'):
            sidecar = data / ('autotube.db' + suffix)
            if sidecar.exists() or sidecar.is_symlink():
                _sem_links(sidecar)
                if sidecar.stat().st_nlink != 1:
                    _erro('configuration_invalid')
        roots = json.loads(os.environ.get('AUTOTUBE_INGESTION_ROOTS', ''),
                           object_pairs_hook=_pares_unicos)
        if type(roots) is not dict or not 1 <= len(roots) <= 40:
            _erro('configuration_invalid')
        validated = {}
        for alias, value in roots.items():
            if not re.fullmatch('[a-zA-Z0-9_-]{1,100}', alias):
                _erro('configuration_invalid')
            root = _absoluto(value)
            if verificar_disponibilidade_raizes:
                _sem_links(root)
                if not root.is_dir():
                    _erro('configuration_invalid')
            if root.is_relative_to(data) or data.is_relative_to(root):
                _erro('configuration_invalid')
            for other in validated.values():
                if root.is_relative_to(other) or other.is_relative_to(root):
                    _erro('configuration_invalid')
            validated[alias] = root
        return data, validated
    except (OSError, ValueError, TypeError) as error:
        if isinstance(error, ErroIngestaoLocal):
            raise
        raise ErroIngestaoLocal('configuration_invalid') from None


@contextmanager
def _fixar_caminho(path, *, leitura=False, sem_escrita=False):
    """Abre cada componente SEM seguir reparse points e sem share-delete.

    Ancestrais ficam presos até o fechamento do arquivo; mídia aberta somente
    leitura e sem share-write. Junction/symlink inseridos durante abertura
    também são recusados pelos atributos do próprio handle, não só por lstat.
    """
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    get_info = kernel.GetFileInformationByHandleEx
    get_info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    get_info.restype = wintypes.BOOL

    class Attributes(ctypes.Structure):
        _fields_ = [('attributes', wintypes.DWORD), ('tag', wintypes.DWORD)]

    stream = None
    with ExitStack() as stack:
        for part in reversed((path, *path.parents)):
            leaf = part == path
            access = 0x80000000 if leaf and leitura else 0x80
            handle = create(str(part), access, 1 if leaf and (leitura or sem_escrita) else 3,
                            None, 3, 0x00200000 | 0x02000000, None)
            if handle == ctypes.c_void_p(-1).value:
                raise OSError(ctypes.get_last_error(), 'path_unavailable')
            # O handle é transferido ao fd somente na folha de leitura.
            owned = [True]
            stack.callback(lambda h=handle, o=owned: close(h) if o[0] else None)
            attributes = Attributes()
            if not get_info(handle, 9, ctypes.byref(attributes), ctypes.sizeof(attributes)):
                raise OSError(ctypes.get_last_error(), 'path_unavailable')
            if attributes.attributes & 0x400:
                raise OSError('reparse_point_refused')
            if leaf and leitura:
                if attributes.attributes & 0x10:
                    raise OSError('directory_refused')
                fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
                owned[0] = False
                _DESCRITORES_MIDIA_LEITURA.add(fd)
                try:
                    stream = stack.enter_context(os.fdopen(fd, 'rb'))
                except BaseException:
                    _DESCRITORES_MIDIA_LEITURA.discard(fd)
                    os.close(fd)
                    raise
                stack.callback(_DESCRITORES_MIDIA_LEITURA.discard, fd)
        yield stream if leitura else None


def _caminho(ref, roots, imagem):
    relative = ref['relative_path']
    parts = relative.split('/')
    reserved = {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)),
                *(f'LPT{i}' for i in range(1, 10))}
    if (ref['root_id'] not in roots or '\\' in relative
            or any(not part or part in ('.', '..') or part.endswith((' ', '.'))
                   or any(c in part for c in '<>:"|?*')
                   or any(ord(c) < 32 for c in part)
                   or part.split('.')[0].upper() in reserved for part in parts)):
        _erro('media_invalid')
    root = roots[ref['root_id']]
    path = root.joinpath(*parts)
    extensions = {'.jpg', '.jpeg', '.png'} if imagem else EXTENSOES_VIDEO
    if not path.is_relative_to(root) or path.suffix.lower() not in extensions:
        _erro('media_invalid')
    return path


@contextmanager
def _verificar(ref, roots, *, imagem=False):
    path = _caminho(ref, roots, imagem)
    try:
        with _fixar_caminho(path, leitura=True) as stream:
            assert stream is not None
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                _erro('media_invalid')
            if before.st_size != ref['size_bytes'] or (imagem and before.st_size > 2 * 1024 * 1024):
                _erro('integrity_mismatch')
            digest = hashlib.sha256()
            header = stream.read(8)
            digest.update(header)
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
            after = os.fstat(stream.fileno())
            if (before.st_size, before.st_mtime_ns, before.st_ino) != (
                    after.st_size, after.st_mtime_ns, after.st_ino) or digest.hexdigest() != ref['sha256']:
                _erro('integrity_mismatch')
            if imagem and not (header.startswith(b'\x89PNG\r\n\x1a\n') or header.startswith(b'\xff\xd8\xff')):
                _erro('media_invalid')
            yield path
    except OSError:
        raise ErroIngestaoLocal('media_invalid') from None


@contextmanager
def _transacao(data):
    try:
        # Impede troca do diretório/banco por link entre validação e conexão.
        with _fixar_caminho(data / 'autotube.db'):
            conn = database.conectar_banco()
            try:
                conn.execute('BEGIN IMMEDIATE')
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                conn.close()
    except (sqlite3.Error, OSError):
        raise ErroIngestaoLocal('storage_unavailable') from None


def _registro_fingerprint(conn, content_id):
    records = []
    for table, key in (('conteudos', 'id'), ('metadados', 'conteudo_id')):
        row = conn.execute(f'SELECT * FROM {table} WHERE {key} = ?', (content_id,)).fetchone()
        if row is None:
            _erro('record_drift')
        records.append({k: row[k] for k in row.keys()
                        if k not in ('data_criacao', 'data_atualizacao')})
    return _fingerprint(records)


def ingerir_conteudo_local(entrada):
    """Retorna resultado v1 persistido ou ErroIngestaoLocal.codigo; nunca publica."""
    payload = _contrato(entrada)
    data, roots = _configuracao()
    fingerprint = _fingerprint(payload)
    with ExitStack() as stack:
        video = stack.enter_context(_verificar(payload['media'], roots))
        metadata = payload['metadata']
        if metadata['thumbnail'] is not None:
            stack.enter_context(_verificar(metadata['thumbnail'], roots, imagem=True))
        conn = stack.enter_context(_transacao(data))
        database.migrar_ingestao_local(conn)
        existing = conn.execute('SELECT * FROM ingestoes_locais WHERE intent_id = ?',
                                (payload['intent_id'],)).fetchone()
        if existing is not None:
            if existing['fingerprint'] != fingerprint:
                _erro('identity_conflict')
            from core.revisao_ingestao_local import _corrente
            _corrente(conn, existing)
            project = conn.execute('SELECT ativo FROM projetos WHERE id = ?', (payload['project_id'],)).fetchone()
            if project is None or project['ativo'] != 1:
                _erro('project_unavailable')
            return json.loads(existing['resultado_json'])
        project = conn.execute('SELECT ativo FROM projetos WHERE id = ?', (payload['project_id'],)).fetchone()
        if project is None or project['ativo'] != 1:
            _erro('project_unavailable')
        versions = conn.execute('''SELECT payload_json FROM ingestoes_locais
            WHERE video_id = ? OR media_sha256 = ?
               OR (media_root_id = ? AND media_relative_path = ?)''',
            (payload['video_id'], payload['media']['sha256'], payload['media']['root_id'],
             payload['media']['relative_path'])).fetchall()
        for version in versions:
            previous = json.loads(version['payload_json'])
            if (previous['video_id'] != payload['video_id']
                    or previous['video_revision'] != payload['video_revision']
                    or previous['media'] != payload['media']):
                _erro('video_conflict')
        # IDs de conteúdo representam intenções explícitas, não cópias físicas.
        content_id = 'creatoros_' + hashlib.sha256(payload['intent_id'].encode('utf-8')).hexdigest()
        if conn.execute('SELECT 1 FROM conteudos WHERE id = ?', (content_id,)).fetchone():
            _erro('identity_conflict')
        salvar_conteudo(content_id, payload['project_id'], tipo='SHORTS' if metadata['format'] == 'shorts' else 'LONGO',
                        nome_arquivo=video.name, origem='CREATOR_OS_LOCAL_V1', conexao=conn)
        salvar_metadados(content_id, titulo=metadata['title'], descricao=metadata['description'],
                         hashtags=' '.join(metadata['hashtags']), categoria=metadata['category'],
                         playlist_nome=metadata['playlist'] or None, conexao=conn)
        result = {'schema_version': 1, 'status': 'INGESTED_LOCAL', 'content_id': content_id,
                  'video_id': payload['video_id'], 'video_revision': payload['video_revision'],
                  'intent_id': payload['intent_id'], 'intent_revision': payload['intent_revision'],
                  'project_id': payload['project_id'], 'fingerprint': fingerprint,
                  'metadata': metadata, 'media': payload['media'], 'channel_verified': False,
                  'publication_allowed': False, 'execution_allowed': False,
                  'publication_created': False, 'queue_created': False,
                  'limitations': ['no_staging', 'drive_binding_missing', 'official_preview_not_integrated',
                                  'native_tags_stored_only', 'thumbnail_stored_only',
                                  'category_playlist_format_visibility_not_validated_remotely']}
        conn.execute('''INSERT INTO ingestoes_locais
            (intent_id, video_id, video_revision, intent_revision, projeto_id, conteudo_id,
             fingerprint, payload_json, registro_fingerprint, resultado_json,
             media_sha256, media_root_id, media_relative_path)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (payload['intent_id'], payload['video_id'], payload['video_revision'], payload['intent_revision'],
             payload['project_id'], content_id, fingerprint, _json(payload),
             _registro_fingerprint(conn, content_id), _json(result), payload['media']['sha256'],
             payload['media']['root_id'], payload['media']['relative_path']))
        return result


def consultar_ingestao_local(intent_id):
    """Read-only v1 lookup. ABSENT is a snapshot, not a reservation.

    New ingestion still checks identity atomically. Missing ledger is expected
    before the first successful ingestion, but an orphan content is not absence.
    """
    _id(intent_id)
    data, _ = _configuracao()
    path = data / 'autotube.db'
    try:
        with _fixar_caminho(path, sem_escrita=True):
            if any(Path(str(path) + suffix).exists() and Path(str(path) + suffix).stat().st_size
                   for suffix in ('-wal', '-shm', '-journal')):
                _erro('storage_unavailable')
            conn = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute('PRAGMA query_only=ON')
                conn.execute('BEGIN')
                exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ingestoes_locais'").fetchone()
                row = conn.execute('SELECT * FROM ingestoes_locais WHERE intent_id=?', (intent_id,)).fetchone() if exists else None
                content_id = 'creatoros_' + hashlib.sha256(intent_id.encode('utf-8')).hexdigest()
                if row is None:
                    if conn.execute('SELECT 1 FROM conteudos WHERE id=?', (content_id,)).fetchone():
                        _erro('record_drift')
                    result = None
                else:
                    from core.revisao_ingestao_local import _corrente
                    _corrente(conn, row)
                    result = json.loads(row['resultado_json'])
                return {'schema_version': 1, 'intent_id': intent_id,
                        'status': 'INGESTED_LOCAL' if result else 'ABSENT',
                        'content_id': content_id if result else None,
                        'fingerprint': row['fingerprint'] if row else None, 'result': result,
                        'publication_created': False, 'queue_created': False}
            finally:
                conn.close()
    except (sqlite3.Error, OSError):
        raise ErroIngestaoLocal('storage_unavailable') from None


def registrar_projeto_local(projeto_id, nome):
    """Cadastro imutável explícito; reutiliza projeto existente sem sobrescrevê-lo."""
    _id(projeto_id)
    _texto(nome, 200)
    data, _ = _configuracao()
    with _transacao(data) as conn:
        project = conn.execute('SELECT * FROM projetos WHERE id = ?', (projeto_id,)).fetchone()
        if project is not None:
            if project['nome'] != nome or project['ativo'] != 1:
                _erro('identity_conflict')
        else:
            salvar_projeto(projeto_id, nome, conexao=conn)
        return {'schema_version': 1, 'project_id': projeto_id, 'name': nome,
                'channel_verified': False, 'authentication_verified': False}
