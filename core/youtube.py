from pathlib import Path

from PIL import Image

from googleapiclient.discovery import build

from googleapiclient.errors import (
    HttpError,
    MediaUploadSizeError,
)

from googleapiclient.http import (
    MediaFileUpload,
)

from core.auth import obter_credenciais_youtube
from core.projetos import obter_projeto_ativo


def obter_configuracao_youtube():
    projeto = obter_projeto_ativo()

    if projeto is None:
        print(
            "\nNenhum projeto ativo."
        )
        return None

    plataformas = projeto.get(
        "plataformas",
        {},
    )

    youtube = plataformas.get(
        "youtube",
        {},
    )

    if not youtube:
        print(
            "\nO projeto ativo não possui "
            "configuração do YouTube."
        )
        return None

    if not youtube.get("ativo", False):
        print(
            "\nO YouTube está desativado "
            "para este projeto."
        )
        return None

    return youtube


def criar_cliente_youtube(credenciais):
    """Cliente compartilhado; autenticar e decidir capacidades é responsabilidade do chamador."""
    return build('youtube', 'v3', credentials=credenciais, cache_discovery=False)


def conectar_youtube():
    configuracao = (
        obter_configuracao_youtube()
    )

    if configuracao is None:
        return None

    credenciais = (
        obter_credenciais_youtube()
    )

    if credenciais is None:
        return None

    return criar_cliente_youtube(credenciais)


def listar_canais_youtube():
    projeto = obter_projeto_ativo()

    configuracao = (
        obter_configuracao_youtube()
    )

    if configuracao is None:
        return

    youtube = conectar_youtube()

    if youtube is None:
        print(
            "Não foi possível conectar "
            "ao YouTube."
        )
        return

    try:
        resposta = youtube.channels().list(
            part="snippet,id",
            mine=True,
        ).execute()

    except HttpError as erro:
        print(
            "Erro ao consultar os canais "
            f"do YouTube: {erro}"
        )
        return

    canais = resposta.get(
        "items",
        [],
    )

    print(
        "\n===== CANAIS DISPONÍVEIS "
        "NA API ====="
    )

    if projeto:
        print(
            f"Projeto ativo: "
            f"{projeto['nome']}"
        )

    canal_configurado = configuracao.get(
        "canal_id",
        "",
    )

    if not canais:
        print(
            "Nenhum canal encontrado."
        )
        return

    for canal in canais:
        canal_id = canal["id"]
        nome = canal["snippet"]["title"]

        print(
            f"\nNome: {nome}"
        )

        print(
            f"ID: {canal_id}"
        )

        if canal_id == canal_configurado:
            print(
                "Canal configurado: SIM"
            )

        else:
            print(
                "Canal configurado: NÃO"
            )

        print(
            "-" * 40
        )


def validar_canal_youtube():
    configuracao = (
        obter_configuracao_youtube()
    )

    if configuracao is None:
        return False

    canal_configurado = configuracao.get(
        "canal_id"
    )

    if not canal_configurado:
        print(
            "\nNenhum canal_id foi "
            "configurado no projeto."
        )
        return False

    youtube = conectar_youtube()

    if youtube is None:
        return False

    try:
        resposta = youtube.channels().list(
            part="snippet,id",
            mine=True,
        ).execute()

    except HttpError as erro:
        print(
            "\nErro ao validar canal "
            f"do YouTube: {erro}"
        )
        return False

    canais = resposta.get(
        "items",
        [],
    )

    for canal in canais:
        if canal["id"] == canal_configurado:
            print(
                "\nCanal do YouTube validado:"
            )

            print(
                canal["snippet"]["title"]
            )

            return True

    print(
        "\nATENÇÃO!"
    )

    print(
        "A conta autenticada não "
        "corresponde ao canal configurado "
        "para o projeto ativo."
    )

    return False


def _criar_requisicao_video(youtube, midia, *, corpo_legado=None, metadados_efetivos=None):
    """Fronteira única do cliente; testes usam fake, nunca conecta/autentica aqui."""
    if (corpo_legado is None) == (metadados_efetivos is None):
        raise ValueError('metadata_invalid')
    if metadados_efetivos is not None:
        from core.metadados_efetivos import validar_contrato_efetivo
        request = validar_contrato_efetivo(metadados_efetivos)
        corpo_legado = request['body']
    return youtube.videos().insert(part='snippet,status', body=corpo_legado, media_body=midia)


def _criar_requisicao_playlist(youtube, youtube_id, playlist_id):
    return youtube.playlistItems().insert(part='snippet', body={'snippet': {
        'playlistId': playlist_id, 'resourceId': {'kind': 'youtube#video', 'videoId': youtube_id}}})


def _criar_requisicao_thumbnail(youtube, youtube_id, midia):
    return youtube.thumbnails().set(videoId=youtube_id, media_body=midia)


def publicar_video(
    caminho_video: Path,
    titulo: str,
    descricao: str = "",
    privacidade: str | None = None,
    *,
    metadados_efetivos=None,
    _permissao_local=None,
    callback_etapa=None,
):
    # 04B compila e testa a fronteira, mas NÃO habilita o uploader para ingestão.
    if metadados_efetivos is not None:
        if _permissao_local is not None:
            from core.publicacao_local_supervisionada import validar_permissao_local, UploadLocalIncerto
            from googleapiclient.http import MediaIoBaseUpload
            validar_permissao_local(_permissao_local, conteudo_id=metadados_efetivos['binding']['content_id'])
            if (metadados_efetivos != _permissao_local.effective or privacidade != 'private'
                    or caminho_video != _permissao_local.prepared.caminho):
                raise ValueError('authorization_mismatch')
            youtube_id = None
            if not callable(callback_etapa):
                raise ValueError('audit_callback_required')
            try:
                callback_etapa('UPLOAD', 'PROCESSANDO', 'Enviando vídeo privado.')
                with caminho_video.open('rb') as stream:
                    media = MediaIoBaseUpload(stream, mimetype='video/*', chunksize=8 * 1024 * 1024, resumable=True)
                    request = _criar_requisicao_video(_permissao_local.client, media, metadados_efetivos=metadados_efetivos)
                    response = None
                    last_progress = -1
                    while response is None:
                        progress, response = request.next_chunk(num_retries=0)
                        if progress:
                            percent = max(0, min(100, int(progress.progress() * 100)))
                            if percent != last_progress:
                                callback_etapa('UPLOAD', 'PROCESSANDO', 'Enviando vídeo privado.', {'progress_percent': percent})
                                last_progress = percent
                    import re
                    if not isinstance(response, dict) or not re.fullmatch(r'[A-Za-z0-9_-]{11}', str(response.get('id', ''))):
                        raise ValueError('result_unknown')
                    youtube_id = response['id']
                    callback_etapa('UPLOAD', 'CONCLUIDO', 'Vídeo enviado como privado.', {'youtube_id': youtube_id})
                    return youtube_id
            except Exception:
                raise UploadLocalIncerto(youtube_id) from None
        from core.origem_midia import bloquear_execucao_local
        bloquear_execucao_local({'origem': 'CREATOR_OS_LOCAL_V1'})
    if not caminho_video.exists():
        print(
            f"\nArquivo não encontrado: "
            f"{caminho_video}"
        )
        return None

    configuracao = (
        obter_configuracao_youtube()
    )

    if configuracao is None:
        return None

    if not validar_canal_youtube():
        print(
            "\nUpload cancelado por segurança."
        )
        return None

    youtube = conectar_youtube()

    if youtube is None:
        print(
            "\nNão foi possível conectar "
            "ao YouTube."
        )
        return None

    categoria_id = str(
        configuracao.get(
            "categoria_id",
            "22",
        )
    )

    if privacidade is None:
        privacidade = configuracao.get(
            "privacidade_padrao",
            "private",
        )

    corpo = {
        "snippet": {
            "title": titulo,
            "description": descricao,
            "categoryId": categoria_id,
        },
        "status": {
            "privacyStatus": privacidade,
            "selfDeclaredMadeForKids": False,
        },
    }

    midia = MediaFileUpload(
        str(caminho_video),
        mimetype="video/*",
        chunksize=-1,
        resumable=True,
    )

    try:
        requisicao = _criar_requisicao_video(youtube, midia, corpo_legado=corpo)

        resposta = None

        print(
            "\nEnviando vídeo "
            "para o YouTube..."
        )

        while resposta is None:
            progresso, resposta = (
                requisicao.next_chunk()
            )

            if progresso:
                percentual = int(
                    progresso.progress() * 100
                )

                print(
                    f"\rUpload: "
                    f"{percentual}%",
                    end="",
                    flush=True,
                )

        print(
            "\nUpload concluído "
            "com sucesso!"
        )

        print(
            f"YouTube ID: "
            f"{resposta['id']}"
        )

        print(
            f"Privacidade: "
            f"{privacidade}"
        )

        return resposta["id"]

    except HttpError as erro:
        print(
            f"\nErro da API "
            f"do YouTube: {erro}"
        )

        return None

    except OSError as erro:
        print(
            f"\nErro ao ler "
            f"o arquivo local: {erro}"
        )

        return None


def listar_playlists_youtube():
    projeto = obter_projeto_ativo()

    youtube = conectar_youtube()

    if youtube is None:
        print(
            "\nNão foi possível conectar "
            "ao YouTube."
        )
        return []

    playlists = []
    page_token = None

    try:
        while True:
            resposta = youtube.playlists().list(
                part="snippet,id",
                mine=True,
                maxResults=50,
                pageToken=page_token,
            ).execute()

            for item in resposta.get(
                "items",
                [],
            ):
                playlists.append(
                    {
                        "id": item["id"],
                        "nome": (
                            item["snippet"]["title"]
                        ),
                    }
                )

            page_token = resposta.get(
                "nextPageToken"
            )

            if not page_token:
                break

    except HttpError as erro:
        print(
            "\nErro ao consultar playlists "
            f"do YouTube: {erro}"
        )
        return []

    print(
        "\n===== PLAYLISTS DO YOUTUBE ====="
    )

    if projeto:
        print(
            f"Projeto ativo: "
            f"{projeto['nome']}"
        )

    if not playlists:
        print(
            "\nNenhuma playlist encontrada."
        )
        return []

    for indice, playlist in enumerate(
        playlists,
        start=1,
    ):
        print(
            f"\n{indice} - "
            f"{playlist['nome']}"
        )

        print(
            f"ID: {playlist['id']}"
        )

    print(
        "\n================================"
    )

    return playlists


def adicionar_video_playlist(
    youtube_id: str,
    playlist_id: str,
):
    if not playlist_id:
        print(
            "\nNenhuma playlist definida. "
            "Etapa ignorada."
        )
        return True

    youtube = conectar_youtube()

    if youtube is None:
        print(
            "\nNão foi possível conectar "
            "ao YouTube para adicionar "
            "o vídeo à playlist."
        )
        return False

    try:
        page_token = None

        while True:
            resposta = youtube.playlistItems().list(
                part="snippet",
                playlistId=playlist_id,
                maxResults=50,
                pageToken=page_token,
            ).execute()

            for item in resposta.get(
                "items",
                [],
            ):
                resource_id = (
                    item.get(
                        "snippet",
                        {},
                    )
                    .get(
                        "resourceId",
                        {},
                    )
                )

                if (
                    resource_id.get("videoId")
                    == youtube_id
                ):
                    print(
                        "\nO vídeo já está na playlist. "
                        "Nenhuma inclusão necessária."
                    )
                    return True

            page_token = resposta.get(
                "nextPageToken"
            )

            if not page_token:
                break

        _criar_requisicao_playlist(youtube, youtube_id, playlist_id).execute()

        print(
            "\nVídeo adicionado à playlist "
            "com sucesso."
        )

        return True

    except HttpError as erro:
        print(
            "\nO vídeo foi publicado, "
            "mas não foi possível verificar "
            "ou adicionar o vídeo à playlist."
        )

        print(
            f"Detalhes: {erro}"
        )

        return False


def definir_thumbnail_youtube(
    youtube_id: str,
    caminho_thumbnail: Path,
):
    """
    Define a thumbnail personalizada do vídeo.

    Se a imagem ultrapassar o limite da API,
    cria automaticamente uma versão JPG
    otimizada antes do envio.

    Falhas de thumbnail não derrubam
    o restante do pipeline.
    """

    if caminho_thumbnail is None:
        print(
            "\nNenhuma thumbnail definida. "
            "Etapa ignorada."
        )
        return True

    caminho_thumbnail = Path(
        caminho_thumbnail
    )

    if not caminho_thumbnail.exists():
        print(
            "\nArquivo de thumbnail "
            "não encontrado:"
        )
        print(
            caminho_thumbnail
        )
        return False

    limite_thumbnail = (
        2 * 1024 * 1024
    )

    caminho_envio = caminho_thumbnail
    caminho_otimizado = None

    try:
        tamanho_original = (
            caminho_thumbnail.stat().st_size
        )

        tamanho_mb = (
            tamanho_original
            / 1024
            / 1024
        )

        print(
            f"\nTamanho da thumbnail: "
            f"{tamanho_mb:.2f} MB"
        )

        if (
            tamanho_original
            >= limite_thumbnail
        ):
            print(
                "\nThumbnail acima do limite "
                "de 2 MB."
            )

            print(
                "Otimizando automaticamente..."
            )

            pasta_otimizada = (
                caminho_thumbnail.parent
            )

            caminho_otimizado = (
                pasta_otimizada
                / (
                    caminho_thumbnail.stem
                    + "_otimizada.jpg"
                )
            )

            with Image.open(
                caminho_thumbnail
            ) as imagem:
                if imagem.mode not in (
                    "RGB",
                    "L",
                ):
                    imagem = imagem.convert(
                        "RGB"
                    )

                qualidade = 90

                while qualidade >= 40:
                    imagem.save(
                        caminho_otimizado,
                        format="JPEG",
                        quality=qualidade,
                        optimize=True,
                    )

                    tamanho_otimizado = (
                        caminho_otimizado
                        .stat()
                        .st_size
                    )

                    if (
                        tamanho_otimizado
                        < limite_thumbnail
                    ):
                        break

                    qualidade -= 10

            if (
                not caminho_otimizado.exists()
            ):
                print(
                    "\nNão foi possível criar "
                    "a thumbnail otimizada."
                )
                return False

            tamanho_otimizado = (
                caminho_otimizado
                .stat()
                .st_size
            )

            if (
                tamanho_otimizado
                >= limite_thumbnail
            ):
                print(
                    "\nA thumbnail continuou "
                    "acima de 2 MB após "
                    "a otimização."
                )

                return False

            caminho_envio = (
                caminho_otimizado
            )

            tamanho_final_mb = (
                tamanho_otimizado
                / 1024
                / 1024
            )

            print(
                "Thumbnail otimizada "
                "com sucesso."
            )

            print(
                f"Novo tamanho: "
                f"{tamanho_final_mb:.2f} MB"
            )

        extensao = (
            caminho_envio
            .suffix
            .lower()
        )

        if extensao in {
            ".jpg",
            ".jpeg",
        }:
            mimetype = "image/jpeg"

        elif extensao == ".png":
            mimetype = "image/png"

        else:
            print(
                "\nFormato de thumbnail "
                "não suportado."
            )

            print(
                "Use JPG, JPEG ou PNG."
            )

            return False

        youtube = conectar_youtube()

        if youtube is None:
            print(
                "\nNão foi possível conectar "
                "ao YouTube para enviar "
                "a thumbnail."
            )
            return False

        midia = MediaFileUpload(
            str(caminho_envio),
            mimetype=mimetype,
            resumable=False,
        )

        _criar_requisicao_thumbnail(youtube, youtube_id, midia).execute()

        print(
            "\nThumbnail definida "
            "com sucesso."
        )

        return True

    except MediaUploadSizeError as erro:
        print(
            "\nO vídeo foi publicado, "
            "mas a thumbnail ultrapassou "
            "o limite permitido."
        )

        print(
            f"Detalhes: {erro}"
        )

        return False

    except HttpError as erro:
        print(
            "\nO vídeo foi publicado, "
            "mas não foi possível definir "
            "a thumbnail."
        )

        print(
            f"Detalhes: {erro}"
        )

        return False

    except (
        OSError,
        ValueError,
    ) as erro:
        print(
            "\nErro ao processar "
            "a thumbnail."
        )

        print(
            f"Detalhes: {erro}"
        )

        return False

    except Exception as erro:
        print(
            "\nErro inesperado ao processar "
            "a thumbnail."
        )

        print(
            f"Detalhes: {erro}"
        )

        return False

    finally:
        if (
            caminho_otimizado is not None
            and caminho_otimizado.exists()
        ):
            try:
                caminho_otimizado.unlink()

                print(
                    "Thumbnail otimizada temporária "
                    "excluída."
                )

            except OSError as erro:
                print(
                    "Não foi possível excluir "
                    "a thumbnail otimizada temporária: "
                    f"{erro}"
                )


def obter_canal_youtube_autenticado():
    configuracao = (
        obter_configuracao_youtube()
    )

    if configuracao is None:
        return None

    canal_configurado = configuracao.get(
        "canal_id",
        "",
    )

    youtube = conectar_youtube()

    if youtube is None:
        return None

    try:
        resposta = youtube.channels().list(
            part="snippet,id",
            mine=True,
        ).execute()

    except HttpError as erro:
        print(
            "\nErro ao identificar o canal "
            f"do YouTube: {erro}"
        )
        return None

    for canal in resposta.get(
        "items",
        [],
    ):
        if canal["id"] == canal_configurado:
            return {
                "id": canal["id"],
                "nome": canal["snippet"]["title"],
            }

    return None
