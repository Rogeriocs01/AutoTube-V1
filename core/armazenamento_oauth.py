"""Cofre OAuth isolado: DPAPI do usuário Windows, ACL, lock e replace atômico.
Não lê banco, projetos legados ou credenciais fora do data root autorizado.
"""

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re

import subprocess
import tempfile
from contextlib import contextmanager


class ErroConexao(ValueError):
    def __init__(self, codigo='connection_unavailable', *, diagnostico=None):
        self.codigo = codigo
        # Detalhe interno seguro para a CLI; o código público/DTO não muda.
        self.diagnostico = diagnostico
        super().__init__(codigo)


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', value):
        raise ErroConexao('invalid_connection_request')
    return value


class _Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_ulong), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def _blob(value):
    buffer = ctypes.create_string_buffer(value)
    return _Blob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer


def _dpapi(value, entropy, *, decrypt=False):
    try:
        if os.name != 'nt':
            raise ErroConexao('secure_storage_unavailable')
        source, source_buffer = _blob(value)
        extra, extra_buffer = _blob(entropy)
        output = _Blob()
        api = ctypes.windll.crypt32
        # CRYPTPROTECT_UI_FORBIDDEN, sem escopo machine-wide.
        if decrypt:
            ok = api.CryptUnprotectData(ctypes.byref(source), None, ctypes.byref(extra), None, None, 1, ctypes.byref(output))
        else:
            ok = api.CryptProtectData(ctypes.byref(source), None, ctypes.byref(extra), None, None, 1, ctypes.byref(output))
        if not ok:
            raise ErroConexao('secure_storage_unavailable')
        try:
            return ctypes.string_at(output.data, output.size)
        finally:
            ctypes.windll.kernel32.LocalFree.argtypes = [ctypes.c_void_p]
            ctypes.windll.kernel32.LocalFree(output.data)
    except Exception:
        raise ErroConexao('secure_storage_unavailable', diagnostico='dpapi_failed') from None


def _private_acl(folder):
    """Substitui a DACL (não só adiciona ACE), com herança exclusiva do usuário."""
    try:
        result = subprocess.run(['whoami', '/user', '/fo', 'csv', '/nh'], capture_output=True, check=True)
        matches = re.findall(rb'S-1-\d+(?:-\d+)+', result.stdout)
        if len(matches) != 1:
            raise ErroConexao('secure_storage_unavailable')
        sid = matches[0].decode('ascii')
        if not re.fullmatch(r'S-1-\d+(?:-\d+)+', sid):
            raise ErroConexao('secure_storage_unavailable')
        descriptor = ctypes.c_void_p()
        advapi = ctypes.windll.advapi32
        advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
        advapi.SetFileSecurityW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_void_p]
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(f'D:P(A;OICI;FA;;;{sid})', 1, ctypes.byref(descriptor), None):
            raise ErroConexao('secure_storage_unavailable')
        try:
            if not advapi.SetFileSecurityW(str(folder), 0x80000004, descriptor):
                raise ErroConexao('secure_storage_unavailable')
        finally:
            ctypes.windll.kernel32.LocalFree.argtypes = [ctypes.c_void_p]
            ctypes.windll.kernel32.LocalFree(descriptor)
    except Exception:
        raise ErroConexao('secure_storage_unavailable', diagnostico='acl_failed') from None


class CofreOAuth:
    def __init__(self):
        local, configured = os.environ.get('LOCALAPPDATA'), os.environ.get('AUTOTUBE_DATA_ROOT')
        if os.name != 'nt' or not local or not configured:
            raise ErroConexao('isolated_environment_required')
        expected = Path(local).absolute() / 'AutoTube-Integration'
        supplied = Path(configured).absolute()
        if supplied != expected or str(supplied).startswith(('\\\\', '//')):
            raise ErroConexao('isolated_environment_required')
        drive_type = ctypes.windll.kernel32.GetDriveTypeW
        drive_type.argtypes = [ctypes.c_wchar_p]
        if not Path(configured).is_absolute() or drive_type(supplied.anchor) != 3:
            raise ErroConexao('isolated_environment_required')
        self.root = supplied / 'oauth-youtube'
        self._check_path(self.root)

    @staticmethod
    def _check_path(path):
        for part in (path, *path.parents):
            if part.exists() or part.is_symlink():
                info = part.lstat()
                if part.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
                    raise ErroConexao('secure_storage_unavailable', diagnostico='unsafe_storage_path')

    def caminho(self, project, kind):
        _id(project)
        if kind not in {'state', 'client', 'lock'}:
            raise ErroConexao('invalid_connection_request')
        key = hashlib.sha256(project.encode()).hexdigest()
        path = self.root / f'{key}.{kind}.bin'
        self._check_path(path)
        return path

    @staticmethod
    def _entropy(project, kind):
        return f'AutoTube-Integration:youtube:v1:{project}:{kind}'.encode()

    def ler(self, project, kind):
        path = self.caminho(project, kind)
        try:
            if not path.exists():
                return None
            if not path.is_file() or path.stat().st_size > 4 * 1024 * 1024:
                raise ErroConexao('secure_storage_unavailable')
            return json.loads(_dpapi(path.read_bytes(), self._entropy(project, kind), decrypt=True))
        except ErroConexao:
            raise
        except Exception:
            raise ErroConexao('secure_storage_unavailable') from None

    def _ensure(self):
        self._check_path(self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        _private_acl(self.root)

    def salvar(self, project, kind, value):
        temporary = None
        try:
            path = self.caminho(project, kind)
            self._ensure()
            encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            protected = _dpapi(encoded, self._entropy(project, kind))
            fd, temporary = tempfile.mkstemp(prefix='.oauth-', dir=self.root)
            with os.fdopen(fd, 'wb') as output:
                output.write(protected); output.flush(); os.fsync(output.fileno())
            self._check_path(path)
            os.replace(temporary, path)
        except ErroConexao:
            raise
        except PermissionError:
            raise ErroConexao('secure_storage_unavailable', diagnostico='storage_permission_denied') from None
        except OSError:
            raise ErroConexao('secure_storage_unavailable', diagnostico='storage_failed') from None
        except Exception:
            raise ErroConexao('secure_storage_unavailable', diagnostico='unexpected_error') from None
        finally:
            if temporary and Path(temporary).exists():
                Path(temporary).unlink()

    @contextmanager
    def exclusivo(self, project):
        import msvcrt
        self._ensure()
        path = self.caminho(project, 'lock')
        with path.open('a+b') as stream:
            if not stream.seek(0, 2):
                stream.write(b'0'); stream.flush()
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise ErroConexao('connection_busy') from None
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
