"""Fingerprint verificável para solicitações de publicação."""

import hashlib
import json


CAMPOS_CONTEUDO_SNAPSHOT = (
    "id",
    "projeto_id",
    "id_legado",
    "tipo",
    "nome_arquivo",
    "origem",
    "conteudo_pai_id",
    "drive_file_id",
    "status",
)

CAMPOS_METADADOS_SNAPSHOT = (
    "conteudo_id",
    "titulo",
    "descricao",
    "hashtags",
    "playlist_id",
    "playlist_nome",
    "idioma",
    "categoria",
    "thumbnail_drive_id",
    "thumbnail_nome_arquivo",
)

CAMPOS_PARAMETROS_SNAPSHOT = (
    "conteudo_id",
    "privacidade",
    "canal_id",
    "prioridade",
    "plataforma",
    "agendado_para",
)


def _selecionar_campos(dados, campos):
    return {
        campo: dados.get(campo)
        for campo in campos
    }


def incluir_revisao_ingestao(conexao, conteudo):
    """Inclui head auditável só para conteúdos com revisão local explícita.

    Legado conserva seu fingerprint. A revisão monotônica impede ABA, inclusive
    para tags, thumbnail e visibilidade sem projeção no schema legado.
    """
    if conteudo.get('origem') != 'CREATOR_OS_LOCAL_V1':
        return conteudo
    from core.revisao_ingestao_local import _existe, _corrente
    if not _existe(conexao, 'revisoes_ingestao_local'):
        return conteudo
    original = conexao.execute('SELECT * FROM ingestoes_locais WHERE conteudo_id=?', (conteudo['id'],)).fetchone()
    if original is None:
        raise ValueError('registro de ingestão inconsistente')
    _, current = _corrente(conexao, original)
    if current['intent_revision'] == original['intent_revision']:
        return conteudo
    return dict(conteudo, revisao_ingestao_fingerprint=current['fingerprint'])


def calcular_fingerprint_snapshot(conteudo, metadados, parametros):
    """Calcula SHA-256 sobre uma representação canônica e não volátil."""

    snapshot = {
        "versao": 1,
        "conteudo": _selecionar_campos(
            conteudo,
            CAMPOS_CONTEUDO_SNAPSHOT,
        ),
        "metadados": _selecionar_campos(
            metadados,
            CAMPOS_METADADOS_SNAPSHOT,
        ),
        "parametros": _selecionar_campos(
            parametros,
            CAMPOS_PARAMETROS_SNAPSHOT,
        ),
    }
    if 'revisao_ingestao_fingerprint' in conteudo:
        snapshot['revisao_ingestao_fingerprint'] = conteudo['revisao_ingestao_fingerprint']
    serializado = json.dumps(
        snapshot,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(serializado).hexdigest()
