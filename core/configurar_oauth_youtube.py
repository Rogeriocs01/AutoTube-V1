"""Importação manual local de cliente Desktop para DPAPI. Nunca inicia OAuth.
Uso: python -m core.configurar_oauth_youtube PROJETO ARQUIVO_BAIXADO
Defina AUTOTUBE_DATA_ROOT antes. Não execute em testes com arquivos reais.
"""
import json
import sys
from pathlib import Path

from core.armazenamento_oauth import ErroConexao, _id


DIAGNOSTICOS = {
    'usage': 'Use: python -m core.configurar_oauth_youtube PROJETO ARQUIVO_DESKTOP.',
    'invalid_project_id': 'Identificador inválido. Use de 1 a 120 letras ASCII, números, _ ou -; não use caminhos.',
    'isolated_environment_required': 'Ambiente incorreto. Defina AUTOTUBE_DATA_ROOT como a pasta AutoTube-Integration em LOCALAPPDATA, em disco local fixo no Windows.',
    'file_not_found': 'Arquivo não encontrado. Confira localmente o caminho do JSON baixado.',
    'invalid_file': 'Arquivo inválido. Use um arquivo regular local, sem link, JSON UTF-8 de até 65536 bytes.',
    'file_permission_denied': 'Sem permissão para ler o arquivo. Confira as permissões do download para o usuário atual.',
    'desktop_client_required': 'Formato OAuth incompatível. Baixe um cliente do tipo Aplicativo para computador (Desktop), com endpoints oficiais do Google.',
    'connection_busy': 'Cofre ocupado por outra operação. Aguarde sua conclusão antes de repetir manualmente; não remova o lock.',
    'unsafe_storage_path': 'Ambiente de armazenamento inseguro. Use a raiz isolada em disco local sem links ou reparse points; não contorne a validação.',
    'dpapi_failed': 'Falha DPAPI. Confira a disponibilidade da proteção Windows e o perfil do usuário atual; não copie o cofre entre usuários.',
    'acl_failed': 'Falha de permissões/ACL. Confira a identificação e os direitos do usuário Windows atual na pasta isolada; não desative a proteção nem conceda acesso aberto.',
    'storage_permission_denied': 'Sem permissão no armazenamento isolado. Confira as permissões para o usuário Windows atual; não copie nem remova o cofre.',
    'storage_failed': 'Falha de armazenamento protegido. Confira espaço livre e acesso à pasta isolada; não remova arquivos existentes.',
    'unexpected_error': 'Erro inesperado. Informe somente este código e a etapa ao suporte; não envie JSON, credenciais ou exceções.',
}


def _failure(code, stage):
    # Somente códigos, etapas e mensagens definidos pelo programa; nunca str(error).
    if code not in DIAGNOSTICOS:
        code = 'unexpected_error'
    print(f'Cliente não configurado. [{code}] Etapa: {stage}. {DIAGNOSTICOS[code]}')
    return 1


def main():
    stage = 'argumentos'
    try:
        if len(sys.argv) != 3:
            return _failure('usage', stage)
        stage = 'identificador'
        _id(sys.argv[1])
        stage = 'ambiente'
        from core.conexao_youtube import ConexaoYouTube
        service = ConexaoYouTube()
        stage = 'arquivo'
        path = Path(sys.argv[2])
        if path.is_symlink():
            return _failure('invalid_file', stage)
        info = path.stat()
        if not path.is_file() or info.st_size > 65536:
            return _failure('invalid_file', stage)
        client = json.loads(path.read_text(encoding='utf-8-sig'))
        stage = 'configuracao'
        service.configurar_cliente(sys.argv[1], client)
    except ErroConexao as error:
        code = getattr(error, 'diagnostico', None) or error.codigo
        if stage == 'identificador' and code == 'invalid_connection_request':
            code = 'invalid_project_id'
        elif code == 'secure_storage_unavailable':
            code = 'storage_failed'
        return _failure(code, stage)
    except FileNotFoundError:
        return _failure('file_not_found' if stage == 'arquivo' else 'storage_failed', stage)
    except PermissionError:
        return _failure('file_permission_denied' if stage == 'arquivo' else 'storage_permission_denied', stage)
    except (ValueError, UnicodeError):
        return _failure('invalid_file' if stage == 'arquivo' else 'unexpected_error', stage)
    except OSError:
        return _failure('invalid_file' if stage == 'arquivo' else 'storage_failed', stage)
    except Exception:
        return _failure('unexpected_error', stage)
    print('Cliente Desktop protegido no ambiente isolado. Nenhuma autenticação iniciada.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
