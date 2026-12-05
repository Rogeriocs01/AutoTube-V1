from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from config import (
    ARQUIVO_CREDENTIALS,
    ARQUIVO_TOKEN_DRIVE,
    DRIVE_SCOPES,
    YOUTUBE_SCOPES,
)

from core.projetos import (
    obter_projeto_ativo,
    obter_token_youtube_projeto,
)


def obter_credenciais(
    arquivo_token: Path,
    scopes: list[str],
    nome_servico: str,
):
    credenciais = None

    arquivo_token.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    if arquivo_token.exists():
        try:
            credenciais = (
                Credentials.from_authorized_user_file(
                    str(arquivo_token),
                    scopes,
                )
            )

        except (ValueError, OSError) as erro:
            print(
                f"Não foi possível ler o token "
                f"do {nome_servico}: {erro}"
            )

            credenciais = None

    if not credenciais or not credenciais.valid:

        if (
            credenciais
            and credenciais.expired
            and credenciais.refresh_token
        ):
            try:
                credenciais.refresh(Request())

            except Exception as erro:
                print(
                    f"\nNão foi possível atualizar "
                    f"o token do {nome_servico}."
                )

                print(
                    f"Detalhes: {erro}"
                )

                print(
                    "\nSerá realizada uma nova "
                    "autenticação."
                )

                credenciais = None

        if not credenciais or not credenciais.valid:

            if not ARQUIVO_CREDENTIALS.exists():
                print(
                    "Arquivo credentials.json "
                    "não encontrado."
                )
                return None

            print(
                f"\nSerá aberta a autorização "
                f"do {nome_servico}."
            )

            flow = (
                InstalledAppFlow
                .from_client_secrets_file(
                    str(ARQUIVO_CREDENTIALS),
                    scopes,
                )
            )

            credenciais = flow.run_local_server(
                port=0
            )

        try:
            arquivo_token.write_text(
                credenciais.to_json(),
                encoding="utf-8",
            )

        except OSError as erro:
            print(
                f"Não foi possível salvar "
                f"o token do {nome_servico}: "
                f"{erro}"
            )

            return None

    return credenciais


def obter_credenciais_drive():
    return obter_credenciais(
        arquivo_token=ARQUIVO_TOKEN_DRIVE,
        scopes=DRIVE_SCOPES,
        nome_servico="Google Drive",
    )


def obter_credenciais_youtube():
    projeto = obter_projeto_ativo()

    if projeto is None:
        print(
            "\nNenhum projeto ativo."
        )
        return None

    arquivo_token = (
        obter_token_youtube_projeto()
    )

    return obter_credenciais(
        arquivo_token=arquivo_token,
        scopes=YOUTUBE_SCOPES,
        nome_servico=(
            f"YouTube - {projeto['nome']}"
        ),
    )


class OAuthYouTubeInstalado:
    """Primitivas OAuth existentes, sem fallback implícito para navegador.

    A política/persistência isolada vive em ConexaoYouTube. Este adaptador
    não é chamado por consulta passiva. Somente leitura nesta fase.
    """

    def connect(self, client, scopes):
        flow = InstalledAppFlow.from_client_config(client, scopes, autogenerate_code_verifier=True)
        return flow.run_local_server(host='127.0.0.1', bind_addr='127.0.0.1', port=0,
            open_browser=True, authorization_prompt_message='',
            success_message='Autorização recebida. Retorne ao Creator OS para conferir o canal.',
            timeout_seconds=120, prompt='consent select_account', access_type='offline')

    def restore(self, value):
        from core.armazenamento_oauth import ErroConexao
        if value.get('token_uri') != 'https://oauth2.googleapis.com/token':
            raise ErroConexao('reconnect_required')
        return Credentials.from_authorized_user_info(value)

    def refresh(self, credentials):
        from google.auth.exceptions import RefreshError
        from core.armazenamento_oauth import ErroConexao
        try:
            credentials.refresh(Request())
        except RefreshError:
            raise ErroConexao('reconnect_required') from None

    def _list(self, credentials, resource, **parameters):
        from core.youtube import criar_cliente_youtube
        from core.armazenamento_oauth import ErroConexao
        from google.auth.exceptions import RefreshError
        client = criar_cliente_youtube(credentials)
        try:
            items, seen = [], set()
            while True:
                result = getattr(client, resource)().list(**parameters).execute(num_retries=0)
                if not isinstance(result, dict) or not isinstance(result.get('items'), list):
                    raise ErroConexao('connection_unavailable')
                items.extend(result['items'])
                token = result.get('nextPageToken')
                if not token:
                    return items
                if token in seen or len(seen) >= 100:
                    raise ErroConexao('catalog_incomplete')
                seen.add(token); parameters['pageToken'] = token
        except RefreshError:
            raise ErroConexao('reconnect_required') from None
        except Exception as error:
            if isinstance(error, ErroConexao):
                raise
            status = getattr(getattr(error, 'resp', None), 'status', None)
            reasons = set()
            try:
                import json
                details = json.loads(getattr(error, 'content', b'{}')).get('error', {}).get('errors', [])
                reasons = {item.get('reason') for item in details if isinstance(item, dict)}
            except (AttributeError, TypeError, ValueError):
                pass
            raise ErroConexao('reconnect_required' if status == 401 else
                              'quota_unavailable' if status == 403 and reasons & {'quotaExceeded', 'dailyLimitExceeded', 'rateLimitExceeded', 'userRateLimitExceeded'} else
                              'permission_insufficient' if status == 403 else 'connection_unavailable') from None
        finally:
            client.close()

    def channels(self, credentials):
        return [{'id': item['id'], 'name': item['snippet']['title'],
                 'long_uploads': item.get('status', {}).get('longUploadsStatus', 'unknown')}
                for item in self._list(credentials, 'channels', part='id,snippet,status', mine=True, maxResults=50)]

    def categories(self, credentials, region):
        from core.armazenamento_oauth import ErroConexao
        items = self._list(credentials, 'videoCategories', part='snippet', regionCode=region, hl='pt_BR')
        if any(type(item.get('snippet', {}).get('assignable')) is not bool for item in items):
            raise ErroConexao('catalog_incomplete')
        return [{'id': item['id'], 'name': item['snippet']['title']}
                for item in items if item['snippet']['assignable']]

    def playlists(self, credentials):
        return [{'id': item['id'], 'name': item['snippet']['title']}
                for item in self._list(credentials, 'playlists', part='id,snippet', mine=True, maxResults=50)]